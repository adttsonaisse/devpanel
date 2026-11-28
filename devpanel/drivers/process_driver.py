"""Managed process/script service driver for DevPanel (pure stdlib, no psutil)."""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import socket
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

from devpanel import LOG_DIR, RUN_DIR, ensure_runtime_dirs
from devpanel.drivers import (
    ALLOWED_ACTIONS,
    build_runtime_env,
    format_memory_bytes,
    read_proc_rss_kb,
)
from devpanel.models import ActionResult, ServiceConfig, ServiceMode, ServiceStatus

_TRYCLOUDFLARE_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com", re.IGNORECASE)
_NAMED_TUNNEL_LOG_RE = re.compile(r"cloudflare named tunnel", re.IGNORECASE)
_MAX_LOG_BYTES = 2 * 1024 * 1024  # 2 MB soft cap before trimming on next start
_KEEP_LOG_BYTES = 256 * 1024      # Keep last 256 KB when trimming
_STOP_GRACE_SECONDS = 5.0
_STOP_POLL_INTERVAL = 0.15
_WARMUP_BACKEND_SECONDS = 18.0
_WARMUP_TUNNEL_SECONDS = 25.0

# Proxy-free HTTP opener for local health checks
_NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def state_file_path(service_id: str) -> Path:
    return RUN_DIR / f"{service_id}.json"


def default_log_path(service_id: str) -> Path:
    return LOG_DIR / f"{service_id}.log"


def _load_state(service_id: str) -> dict[str, Any] | None:
    path = state_file_path(service_id)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _save_state(service_id: str, payload: dict[str, Any]) -> None:
    ensure_runtime_dirs()
    path = state_file_path(service_id)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _remove_state(service_id: str) -> None:
    try:
        state_file_path(service_id).unlink(missing_ok=True)
    except OSError:
        pass


def _parse_proc_stat(pid: int) -> tuple[str, int, int] | None:
    """Return (state, ppid, pgrp) from /proc/<pid>/stat or None if gone."""
    try:
        raw = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    rparen = raw.rfind(")")
    if rparen == -1:
        return None
    rest = raw[rparen + 2 :].split()
    if len(rest) < 4:
        return None
    proc_state = rest[0]
    try:
        ppid = int(rest[1])
        pgrp = int(rest[2])
    except ValueError:
        return None
    return proc_state, ppid, pgrp


def _read_proc_cmdline(pid: int) -> str:
    try:
        data = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return ""
    if not data:
        return ""
    return " ".join(part.decode("utf-8", errors="replace") for part in data.split(b"\x00") if part)


def _iter_live_procs() -> list[dict[str, Any]]:
    """Scan /proc once and return live non-zombie process metadata."""
    procs: list[dict[str, Any]] = []
    proc_root = Path("/proc")
    try:
        entries = list(proc_root.iterdir())
    except OSError:
        return procs

    for entry in entries:
        name = entry.name
        if not name.isdigit():
            continue
        pid = int(name)
        parsed = _parse_proc_stat(pid)
        if not parsed:
            continue
        proc_state, ppid, pgrp = parsed
        if proc_state == "Z":
            continue
        procs.append({
            "pid": pid,
            "ppid": ppid,
            "pgid": pgrp,
            "state": proc_state,
        })
    return procs


def _get_group_and_descendant_pids(root_pid: int, pgid: int) -> list[dict[str, Any]]:
    """Return all live processes in pgid or descended from root_pid."""
    all_procs = _iter_live_procs()
    children_map: dict[int, list[int]] = {}
    by_pid: dict[int, dict[str, Any]] = {}
    for proc in all_procs:
        by_pid[proc["pid"]] = proc
        children_map.setdefault(proc["ppid"], []).append(proc["pid"])

    matched_pids: set[int] = set()
    if pgid > 1:
        for proc in all_procs:
            if proc["pgid"] == pgid:
                matched_pids.add(proc["pid"])

    # Walk descendants from root_pid in case any child moved to another process group
    if root_pid > 1 and root_pid in by_pid:
        stack = [root_pid]
        while stack:
            cur = stack.pop()
            if cur in matched_pids:
                continue
            matched_pids.add(cur)
            for child in children_map.get(cur, []):
                if child not in matched_pids:
                    stack.append(child)

    results: list[dict[str, Any]] = []
    for pid in sorted(matched_pids):
        proc = by_pid.get(pid)
        if not proc:
            continue
        info = dict(proc)
        info["cmdline"] = _read_proc_cmdline(pid)
        info["rss_kb"] = read_proc_rss_kb(pid)
        results.append(info)
    return results


def _is_tcp_port_open(port: int, host: str = "127.0.0.1", timeout: float = 0.25) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _extract_port_from_url(url: str | None) -> int | None:
    if not url:
        return None
    try:
        parsed = urllib.parse.urlparse(url)
        if parsed.port:
            return parsed.port
        if parsed.scheme == "http":
            return 80
        if parsed.scheme == "https":
            return 443
    except ValueError:
        return None
    return None


def _check_http_health(url: str, timeout: float = 0.6) -> tuple[bool, str]:
    try:
        req = urllib.request.Request(url, method="GET")
        with _NO_PROXY_OPENER.open(req, timeout=timeout) as resp:
            code = getattr(resp, "status", 200)
            return 200 <= code < 400, f"HTTP {code}"
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}"
    except Exception as exc:
        return False, str(exc)


def _read_session_log(log_path: Path, offset: int) -> str:
    if not log_path.exists():
        return ""
    try:
        size = log_path.stat().st_size
        start = offset if 0 <= offset <= size else max(0, size - 65536)
        with log_path.open("rb") as fp:
            fp.seek(start)
            data = fp.read(262144)  # Cap read to 256 KB per poll
        return data.decode("utf-8", errors="replace")
    except OSError:
        return ""


def _parse_tunnel_info(
    log_text: str,
    members: list[dict[str, Any]],
) -> tuple[str | None, bool, bool]:
    """Return (public_url, cloudflared_running, is_named_tunnel)."""
    cf_procs = [m for m in members if "cloudflared" in m.get("cmdline", "")]
    cf_running = len(cf_procs) > 0
    is_named = any("--token" in m.get("cmdline", "") for m in cf_procs) or bool(
        _NAMED_TUNNEL_LOG_RE.search(log_text)
    )

    matches = _TRYCLOUDFLARE_RE.findall(log_text)
    public_url = matches[-1] if matches else None
    return public_url, cf_running, is_named


def _find_external_process_metrics(config: ServiceConfig) -> tuple[str, str]:
    """Best-effort PID & RSS lookup for an externally started process matching workdir."""
    workdir = str(Path(config.workdir).expanduser().resolve()) if config.workdir else ""
    if not workdir:
        return "-", "-"

    matched_pids: list[int] = []
    total_rss_kb = 0
    for proc in _iter_live_procs():
        pid = proc["pid"]
        matched = False
        try:
            cwd = os.readlink(f"/proc/{pid}/cwd")
            if cwd == workdir or cwd.startswith(workdir + os.sep):
                matched = True
        except OSError:
            pass
        if not matched:
            cmdline = _read_proc_cmdline(pid)
            if workdir in cmdline:
                matched = True
        if matched:
            matched_pids.append(pid)
            total_rss_kb += read_proc_rss_kb(pid)

    if not matched_pids:
        return "-", "-"
    pid_str = str(matched_pids[0])
    mem_str = format_memory_bytes(total_rss_kb * 1024) if total_rss_kb > 0 else "-"
    return pid_str, mem_str


def _collect_detect_ports(config: ServiceConfig) -> list[int]:
    ports: list[int] = []
    for p in config.detect_ports:
        if p not in ports:
            ports.append(p)
    for url in (config.health_url, config.url):
        p = _extract_port_from_url(url)
        if p and p not in ports:
            ports.append(p)
    if not ports and config.port_label.isdigit():
        p = int(config.port_label)
        if 1 <= p <= 65535:
            ports.append(p)
    return ports


def is_installed(config: ServiceConfig) -> bool:
    workdir_path: Path | None = None
    if config.workdir:
        workdir_path = Path(config.workdir).expanduser()
        if not workdir_path.is_dir():
            return False

    mode = config.get_mode()
    if not mode or not mode.command:
        return False

    exe = mode.command[0]
    if "/" in exe:
        candidate = Path(exe).expanduser()
        if not candidate.is_absolute() and workdir_path is not None:
            candidate = workdir_path / candidate
        return candidate.exists()

    env = build_runtime_env(config.env)
    return shutil.which(exe, path=env.get("PATH")) is not None


def get_status(config: ServiceConfig) -> ServiceStatus:
    installed = is_installed(config)
    if not installed:
        return ServiceStatus(
            id=config.id,
            name=config.name,
            category=config.category,
            driver=config.driver,
            installed=False,
            active=False,
            state="not-installed",
            pid="-",
            memory="-",
            port_label=config.port_label,
            enabled_autostart=False,
            local_url=config.url,
            extra_note="Folder proyek atau script tidak ditemukan",
        )

    state_data = _load_state(config.id)
    if state_data:
        root_pid = int(state_data.get("pid") or 0)
        pgid = int(state_data.get("pgid") or root_pid)
        active_mode_id = str(state_data.get("mode") or config.default_mode)
        started_at = float(state_data.get("started_at") or 0.0)
        log_path = Path(state_data.get("log_path") or default_log_path(config.id))
        log_offset = int(state_data.get("log_offset") or 0)

        members = _get_group_and_descendant_pids(root_pid, pgid)
        if members:
            elapsed = max(0.0, time.time() - started_at) if started_at > 0 else 999.0
            total_rss_kb = sum(m["rss_kb"] for m in members)
            display_pid = (
                str(root_pid)
                if any(m["pid"] == root_pid for m in members)
                else str(members[0]["pid"])
            )
            mem_str = format_memory_bytes(total_rss_kb * 1024) if total_rss_kb > 0 else "-"

            mode_obj = config.get_mode(active_mode_id)
            local_url = (mode_obj.url if mode_obj and mode_obj.url else config.url)
            public_url: str | None = None
            sub_statuses: dict[str, str] = {}
            notes: list[str] = []

            # Backend health check
            backend_ok = True
            if config.health_url:
                health_ok, _ = _check_http_health(config.health_url)
                if health_ok:
                    sub_statuses["backend"] = "up"
                elif elapsed < _WARMUP_BACKEND_SECONDS:
                    sub_statuses["backend"] = "starting"
                    backend_ok = False
                else:
                    sub_statuses["backend"] = "down"
                    backend_ok = False

            # Dev frontend port check (e.g. Vite 5173 when mode URL port differs from health port)
            if mode_obj and mode_obj.url:
                mode_port = _extract_port_from_url(mode_obj.url)
                health_port = _extract_port_from_url(config.health_url)
                if mode_port and mode_port != health_port:
                    if _is_tcp_port_open(mode_port):
                        sub_statuses["frontend"] = "up"
                    elif elapsed < _WARMUP_BACKEND_SECONDS:
                        sub_statuses["frontend"] = "starting"
                    else:
                        sub_statuses["frontend"] = "down"

            # Tunnel status & URL parsing
            tunnel_state: str | None = None
            if active_mode_id in config.tunnel_modes:
                log_text = _read_session_log(log_path, log_offset)
                public_url, cf_running, is_named = _parse_tunnel_info(log_text, members)
                if cf_running and public_url:
                    tunnel_state = "connected"
                elif cf_running and is_named:
                    tunnel_state = "connected"
                    notes.append("Named Cloudflare Tunnel aktif")
                elif cf_running:
                    tunnel_state = "connecting"
                    notes.append("Menunggu URL trycloudflare.com...")
                elif elapsed < _WARMUP_TUNNEL_SECONDS:
                    tunnel_state = "waiting"
                    notes.append("Menunggu backend siap sebelum membuka tunnel...")
                else:
                    tunnel_state = "down"
                    notes.append("Proses cloudflared tidak aktif")
                sub_statuses["tunnel"] = tunnel_state

            # Compute overall state
            if sub_statuses.get("backend") == "down" or tunnel_state == "down":
                overall_state = "degraded"
            elif (
                sub_statuses.get("backend") == "starting"
                or sub_statuses.get("frontend") == "starting"
                or tunnel_state in ("connecting", "waiting")
            ):
                overall_state = "starting"
            elif not backend_ok:
                overall_state = "starting"
            else:
                overall_state = "running"

            return ServiceStatus(
                id=config.id,
                name=config.name,
                category=config.category,
                driver=config.driver,
                installed=True,
                active=True,
                state=overall_state,
                pid=display_pid,
                memory=mem_str,
                port_label=config.port_label,
                enabled_autostart=False,
                active_mode=active_mode_id,
                local_url=local_url,
                public_url=public_url,
                sub_statuses=sub_statuses,
                extra_note="; ".join(notes),
            )

        # Managed process exited; clean up stale state file
        _remove_state(config.id)

    # Check if service is running externally (outside DevPanel)
    external_detected = False
    sub_statuses_ext: dict[str, str] = {}
    if config.health_url:
        health_ok, _ = _check_http_health(config.health_url, timeout=0.4)
        if health_ok:
            external_detected = True
            sub_statuses_ext["backend"] = "up"

    if not external_detected:
        for port in _collect_detect_ports(config):
            if _is_tcp_port_open(port, timeout=0.25):
                external_detected = True
                break

    if external_detected:
        ext_pid, ext_mem = _find_external_process_metrics(config)
        return ServiceStatus(
            id=config.id,
            name=config.name,
            category=config.category,
            driver=config.driver,
            installed=True,
            active=True,
            state="external",
            pid=ext_pid,
            memory=ext_mem,
            port_label=config.port_label,
            enabled_autostart=False,
            active_mode=None,
            local_url=config.url,
            public_url=None,
            sub_statuses=sub_statuses_ext,
            extra_note="Berjalan di luar DevPanel (eksternal)",
        )

    return ServiceStatus(
        id=config.id,
        name=config.name,
        category=config.category,
        driver=config.driver,
        installed=True,
        active=False,
        state="stopped",
        pid="-",
        memory="-",
        port_label=config.port_label,
        enabled_autostart=False,
        active_mode=None,
        local_url=config.url,
        public_url=None,
    )


def _prepare_log_file(log_path: Path, service_id: str, mode: ServiceMode) -> int:
    """Rotate if oversized, write a session header, and return byte offset after header."""
    ensure_runtime_dirs()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    if log_path.exists():
        try:
            if log_path.stat().st_size > _MAX_LOG_BYTES:
                data = log_path.read_bytes()[-_KEEP_LOG_BYTES:]
                log_path.write_bytes(data)
        except OSError:
            pass

    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    header = f"\n=== [DevPanel] Start {service_id} (mode={mode.id}) at {stamp} ===\n"
    with log_path.open("ab") as fp:
        fp.write(header.encode("utf-8"))
        fp.flush()
        return fp.tell()


def _start_process(config: ServiceConfig, mode_id: str | None = None) -> ActionResult:
    if not is_installed(config):
        return ActionResult(
            ok=False,
            error=f"{config.name} tidak ditemukan (folder/script belum tersedia).",
        )

    current = get_status(config)
    if current.state == "external":
        return ActionResult(
            ok=False,
            error=(
                f"{config.name} sudah berjalan di luar DevPanel (eksternal). "
                "Hentikan proses eksternalnya terlebih dahulu agar port tidak bentrok."
            ),
        )
    if current.active:
        return ActionResult(
            ok=False,
            error=f"{config.name} sudah berjalan (mode: {current.active_mode or config.default_mode}).",
        )

    selected_mode = config.get_mode(mode_id)
    if not selected_mode or not selected_mode.command:
        return ActionResult(ok=False, error=f"Mode untuk {config.name} tidak ditemukan.")

    workdir = str(Path(config.workdir).expanduser().resolve()) if config.workdir else str(Path.home())
    env = build_runtime_env(config.env)
    log_path = default_log_path(config.id)
    log_offset = _prepare_log_file(log_path, config.id, selected_mode)

    try:
        with log_path.open("ab") as log_fp:
            proc = subprocess.Popen(
                selected_mode.command,
                cwd=workdir,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=log_fp,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                close_fds=True,
            )
    except OSError as exc:
        return ActionResult(ok=False, error=f"Gagal menjalankan {config.name}: {exc}")

    try:
        pgid = os.getpgid(proc.pid)
    except OSError:
        pgid = proc.pid

    # Brief check to catch immediate startup failures (syntax error, missing binary, etc.)
    time.sleep(0.35)
    rc = proc.poll()
    if rc is not None:
        snippet = _read_session_log(log_path, log_offset).strip()
        tail_lines = snippet.splitlines()[-4:] if snippet else []
        detail = " | ".join(tail_lines) if tail_lines else f"exit code {rc}"
        return ActionResult(
            ok=False,
            error=f"{config.name} langsung berhenti saat start ({detail}).",
            data={"returncode": rc, "log_path": str(log_path)},
        )

    _save_state(
        config.id,
        {
            "service_id": config.id,
            "pid": proc.pid,
            "pgid": pgid,
            "mode": selected_mode.id,
            "command": selected_mode.command,
            "workdir": workdir,
            "started_at": time.time(),
            "log_path": str(log_path),
            "log_offset": log_offset,
        },
    )

    return ActionResult(
        ok=True,
        message=f"{config.name} (mode: {selected_mode.label}) mulai dijalankan.",
        data={
            "pid": proc.pid,
            "pgid": pgid,
            "mode": selected_mode.id,
            "log_path": str(log_path),
        },
    )


def _signal_group_and_pids(pgid: int, pids: set[int], sig: int) -> None:
    my_pgid = os.getpgrp()
    if pgid > 1 and pgid != my_pgid:
        try:
            os.killpg(pgid, sig)
        except ProcessLookupError:
            pass
        except PermissionError:
            pass

    my_pid = os.getpid()
    for pid in pids:
        if pid <= 1 or pid == my_pid:
            continue
        try:
            os.kill(pid, sig)
        except (ProcessLookupError, PermissionError):
            pass


def _stop_process(config: ServiceConfig) -> ActionResult:
    state_data = _load_state(config.id)
    if not state_data:
        current = get_status(config)
        if current.state == "external":
            return ActionResult(
                ok=False,
                error=f"{config.name} berjalan di luar DevPanel (eksternal) sehingga tidak dikelola di sini.",
            )
        return ActionResult(ok=True, message=f"{config.name} sudah dalam keadaan berhenti.")

    root_pid = int(state_data.get("pid") or 0)
    pgid = int(state_data.get("pgid") or root_pid)

    members = _get_group_and_descendant_pids(root_pid, pgid)
    if not members:
        _remove_state(config.id)
        return ActionResult(ok=True, message=f"{config.name} sudah berhenti.")

    tracked_pids = {m["pid"] for m in members}
    _signal_group_and_pids(pgid, tracked_pids, signal.SIGTERM)

    deadline = time.monotonic() + _STOP_GRACE_SECONDS
    while time.monotonic() < deadline:
        remaining = _get_group_and_descendant_pids(root_pid, pgid)
        # Also verify tracked descendants that might have escaped pgid
        extra_alive = {
            pid for pid in tracked_pids
            if (parsed := _parse_proc_stat(pid)) is not None and parsed[0] != "Z"
        }
        if not remaining and not extra_alive:
            break
        time.sleep(_STOP_POLL_INTERVAL)

    # Force kill any stubborn survivors (SIGKILL) to guarantee zero orphan processes
    remaining = _get_group_and_descendant_pids(root_pid, pgid)
    survivor_pids = {m["pid"] for m in remaining} | {
        pid for pid in tracked_pids
        if (parsed := _parse_proc_stat(pid)) is not None and parsed[0] != "Z"
    }
    forced = False
    if survivor_pids:
        forced = True
        _signal_group_and_pids(pgid, survivor_pids, signal.SIGKILL)
        kill_deadline = time.monotonic() + 1.5
        while time.monotonic() < kill_deadline:
            still_alive = {
                pid for pid in survivor_pids
                if (parsed := _parse_proc_stat(pid)) is not None and parsed[0] != "Z"
            }
            if not still_alive and not _get_group_and_descendant_pids(root_pid, pgid):
                break
            time.sleep(0.1)

    _remove_state(config.id)

    # Append stop marker to log
    log_path = Path(state_data.get("log_path") or default_log_path(config.id))
    try:
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        note = " (SIGKILL fallback)" if forced else ""
        with log_path.open("ab") as fp:
            fp.write(f"=== [DevPanel] Stop {config.id} at {stamp}{note} ===\n".encode("utf-8"))
    except OSError:
        pass

    return ActionResult(
        ok=True,
        message=f"{config.name} berhasil dihentikan." + (" (dipaksa berhenti)" if forced else ""),
        data={"forced": forced},
    )


def control(config: ServiceConfig, action: str, mode: str | None = None) -> ActionResult:
    if action not in ALLOWED_ACTIONS:
        return ActionResult(ok=False, error=f"Aksi tidak valid: {action}")

    if action == "start":
        return _start_process(config, mode_id=mode)

    if action == "stop":
        return _stop_process(config)

    if action in ("restart", "reload"):
        state_data = _load_state(config.id)
        target_mode = mode or (state_data.get("mode") if state_data else None) or config.default_mode
        if state_data:
            stop_res = _stop_process(config)
            if not stop_res.ok:
                return stop_res
            time.sleep(0.2)
        return _start_process(config, mode_id=target_mode)

    return ActionResult(ok=False, error=f"Aksi tidak didukung: {action}")
