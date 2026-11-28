"""Core backend facade for DevPanel (services, logs, custom apps, universal MariaDB)."""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
from pathlib import Path
from typing import Any

from devpanel import (
    LEGACY_WP_CONFIG,
    LEGACY_WP_DIR,
    SERVICES_FILE,
    USER_CONFIG_FILE,
    ensure_runtime_dirs,
)
from devpanel.drivers import ALLOWED_ACTIONS, process_driver, run_cmd, systemd_driver
from devpanel.models import (
    ActionResult,
    LogResult,
    ServiceConfig,
    ServiceMode,
    ServiceStatus,
)

_SERVICE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,31}$")
_VALID_CATEGORIES = ("apps", "database", "web", "custom")
_VALID_DRIVERS = ("systemd", "process")
_TSV_ESCAPE_RE = re.compile(r"\\([tn0\\])")
_TSV_UNESCAPE_MAP = {"t": "\t", "n": "\n", "0": "\x00", "\\": "\\"}
_MAX_SQL_ROWS = 300


# ---------------------------------------------------------------------------
# Configuration persistence (~/.config/devpanel/config.json)
# ---------------------------------------------------------------------------

def _load_user_config() -> dict[str, Any]:
    if not USER_CONFIG_FILE.exists():
        return {"custom_services": [], "db": {}}
    try:
        data = json.loads(USER_CONFIG_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {"custom_services": [], "db": {}}
        data.setdefault("custom_services", [])
        data.setdefault("db", {})
        return data
    except (OSError, json.JSONDecodeError):
        return {"custom_services": [], "db": {}}


def _save_user_config(cfg: dict[str, Any]) -> None:
    ensure_runtime_dirs()
    tmp = USER_CONFIG_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, USER_CONFIG_FILE)
    os.chmod(USER_CONFIG_FILE, 0o600)


def _load_builtin_service_configs() -> list[ServiceConfig]:
    if not SERVICES_FILE.exists():
        return []
    try:
        raw = json.loads(SERVICES_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    items = raw.get("services") if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        return []
    return [ServiceConfig.from_dict(item, is_custom=False) for item in items if isinstance(item, dict) and item.get("id")]


# ---------------------------------------------------------------------------
# Service Registry & Status
# ---------------------------------------------------------------------------

def list_service_configs() -> list[ServiceConfig]:
    """Return all registered services (built-in services.json + user custom services)."""
    builtins = _load_builtin_service_configs()
    seen = {svc.id for svc in builtins}

    user_cfg = _load_user_config()
    customs: list[ServiceConfig] = []
    for raw in user_cfg.get("custom_services") or []:
        if not isinstance(raw, dict) or not raw.get("id"):
            continue
        cfg = ServiceConfig.from_dict(raw, is_custom=True)
        if cfg.id not in seen:
            customs.append(cfg)
            seen.add(cfg.id)

    return builtins + customs


def get_service_config(service_id: str) -> ServiceConfig | None:
    for cfg in list_service_configs():
        if cfg.id == service_id:
            return cfg
    return None


def _status_for_config(cfg: ServiceConfig) -> ServiceStatus:
    if cfg.driver == "systemd":
        return systemd_driver.get_status(cfg)
    if cfg.driver == "process":
        return process_driver.get_status(cfg)
    return ServiceStatus(
        id=cfg.id,
        name=cfg.name,
        category=cfg.category,
        driver=cfg.driver,
        installed=False,
        active=False,
        state="not-installed",
        pid="-",
        memory="-",
        port_label=cfg.port_label,
        enabled_autostart=False,
        extra_note=f"Driver tidak dikenal: {cfg.driver}",
    )


def get_service_status(service_id: str) -> ServiceStatus:
    """Return live status for a single service by id."""
    cfg = get_service_config(service_id)
    if cfg is None:
        return ServiceStatus(
            id=service_id,
            name=service_id,
            category="custom",
            driver="unknown",
            installed=False,
            active=False,
            state="not-installed",
            pid="-",
            memory="-",
            port_label="",
            enabled_autostart=False,
            extra_note="Service tidak terdaftar",
        )
    return _status_for_config(cfg)


def get_all_statuses() -> list[ServiceStatus]:
    """Return live statuses for all registered services."""
    return [_status_for_config(cfg) for cfg in list_service_configs()]


# ---------------------------------------------------------------------------
# Service Control
# ---------------------------------------------------------------------------

def control_service(service_id: str, action: str, mode: str | None = None) -> ActionResult:
    """Start, stop, restart, or reload a single service."""
    if action not in ALLOWED_ACTIONS:
        return ActionResult(ok=False, error=f"Aksi tidak valid: {action}")

    cfg = get_service_config(service_id)
    if cfg is None:
        return ActionResult(ok=False, error=f"Service '{service_id}' tidak ditemukan.")

    if cfg.driver == "systemd":
        return systemd_driver.control(cfg, action)
    if cfg.driver == "process":
        return process_driver.control(cfg, action, mode=mode)
    return ActionResult(ok=False, error=f"Driver tidak dikenal: {cfg.driver}")


def control_all(action: str) -> ActionResult:
    """Batch start/stop/restart services according to DevPanel rules.

    - start: only starts services with include_in_start_all=True that are installed & inactive.
    - stop: stops all active managed services (skips external ones with a note).
    - restart: restarts active managed services, or starts include_in_start_all if none active.
    """
    if action not in ("start", "stop", "restart"):
        return ActionResult(ok=False, error=f"Aksi massal tidak valid: {action}")

    configs = list_service_configs()
    statuses = {cfg.id: _status_for_config(cfg) for cfg in configs}

    targets: list[ServiceConfig] = []
    skipped_external: list[str] = []

    if action == "start":
        for cfg in configs:
            st = statuses[cfg.id]
            if cfg.include_in_start_all and st.installed and not st.active:
                targets.append(cfg)
    elif action == "stop":
        for cfg in configs:
            st = statuses[cfg.id]
            if st.state == "external":
                skipped_external.append(cfg.name)
            elif st.active:
                targets.append(cfg)
    elif action == "restart":
        active_targets = []
        for cfg in configs:
            st = statuses[cfg.id]
            if st.state == "external":
                skipped_external.append(cfg.name)
            elif st.active:
                active_targets.append(cfg)
        if active_targets:
            targets = active_targets
        else:
            targets = [cfg for cfg in configs if cfg.include_in_start_all and statuses[cfg.id].installed]

    if not targets:
        if action == "start":
            msg = "Semua service utama sudah berjalan."
        elif action == "stop":
            msg = "Tidak ada service aktif yang perlu dihentikan."
            if skipped_external:
                msg += f" (Eksternal dilewati: {', '.join(skipped_external)})"
        else:
            msg = "Tidak ada service yang perlu di-restart."
        return ActionResult(ok=True, message=msg, data={"results": []})

    results: list[dict[str, Any]] = []
    errors: list[str] = []
    succeeded: list[str] = []

    for cfg in targets:
        res = control_service(cfg.id, action)
        results.append({"id": cfg.id, "name": cfg.name, "ok": res.ok, "message": res.message, "error": res.error})
        if res.ok:
            succeeded.append(cfg.name)
        else:
            errors.append(f"{cfg.name}: {res.error}")

    if errors and not succeeded:
        return ActionResult(
            ok=False,
            error="; ".join(errors),
            data={"results": results},
        )

    parts: list[str] = []
    if succeeded:
        parts.append(f"{action.capitalize()} berhasil: {', '.join(succeeded)}")
    if skipped_external:
        parts.append(f"Eksternal dilewati: {', '.join(skipped_external)}")
    if errors:
        parts.append(f"Sebagian gagal: {'; '.join(errors)}")

    return ActionResult(
        ok=len(errors) == 0,
        message=". ".join(parts),
        error="; ".join(errors) if errors else "",
        data={"results": results},
    )


# ---------------------------------------------------------------------------
# Custom Services Management
# ---------------------------------------------------------------------------

def _slugify_id(name: str) -> str:
    slug = re.sub(r"[^a-z0-9_-]+", "-", name.strip().lower()).strip("-_")
    return slug[:32]


def add_custom_service(payload: dict[str, Any]) -> ActionResult:
    """Register a new custom service in ~/.config/devpanel/config.json."""
    if not isinstance(payload, dict):
        return ActionResult(ok=False, error="Payload service tidak valid.")

    name = str(payload.get("name", "")).strip()
    if not name:
        return ActionResult(ok=False, error="Nama service wajib diisi.")

    svc_id = str(payload.get("id") or _slugify_id(name)).strip().lower()
    if not _SERVICE_ID_RE.fullmatch(svc_id):
        return ActionResult(
            ok=False,
            error="ID service hanya boleh huruf kecil, angka, '-' atau '_' (2-32 karakter).",
        )

    if get_service_config(svc_id) is not None:
        return ActionResult(ok=False, error=f"Service dengan ID '{svc_id}' sudah ada.")

    driver = str(payload.get("driver") or "process").strip().lower()
    if driver not in _VALID_DRIVERS:
        return ActionResult(ok=False, error=f"Driver harus salah satu dari: {', '.join(_VALID_DRIVERS)}.")

    category = str(payload.get("category") or ("apps" if driver == "process" else "custom")).strip().lower()
    if category not in _VALID_CATEGORIES:
        category = "custom"

    modes: list[ServiceMode] = []
    default_mode = str(payload.get("default_mode") or "").strip()
    unit: str | None = None
    workdir: str | None = str(payload.get("workdir") or "").strip() or None

    if driver == "systemd":
        unit = str(payload.get("unit") or svc_id).strip()
        if not unit:
            return ActionResult(ok=False, error="Nama unit systemd wajib diisi.")
    else:
        raw_modes = payload.get("modes")
        if isinstance(raw_modes, list) and raw_modes:
            for item in raw_modes:
                if isinstance(item, dict) and item.get("command"):
                    modes.append(ServiceMode.from_dict(item))
        elif payload.get("command"):
            cmd_raw = payload["command"]
            cmd_list = shlex.split(cmd_raw) if isinstance(cmd_raw, str) else [str(c) for c in cmd_raw]
            if cmd_list:
                modes.append(
                    ServiceMode(
                        id="default",
                        label="Default",
                        command=cmd_list,
                        description=str(payload.get("description") or ""),
                        url=str(payload.get("url") or "").strip() or None,
                    )
                )

        if not modes:
            return ActionResult(ok=False, error="Command untuk service process wajib diisi.")

        if workdir and not Path(workdir).expanduser().is_dir():
            return ActionResult(ok=False, error=f"Folder working directory tidak ditemukan: {workdir}")

        if not default_mode or all(m.id != default_mode for m in modes):
            default_mode = modes[0].id

    log_sources = list(payload.get("log_sources") or [])
    if driver == "process" and not log_sources:
        log_sources = [
            {
                "id": svc_id,
                "label": f"{name} (Process Log)",
                "path": str(process_driver.default_log_path(svc_id)),
            }
        ]

    detect_ports: list[int] = []
    raw_ports = payload.get("detect_ports")
    if isinstance(raw_ports, list):
        for p in raw_ports:
            try:
                p_int = int(p)
                if 1 <= p_int <= 65535:
                    detect_ports.append(p_int)
            except (TypeError, ValueError):
                pass
    elif isinstance(payload.get("port_label"), str) and payload["port_label"].strip().isdigit():
        p_int = int(payload["port_label"].strip())
        if 1 <= p_int <= 65535:
            detect_ports.append(p_int)

    new_cfg = ServiceConfig(
        id=svc_id,
        name=name,
        category=category,
        driver=driver,
        description=str(payload.get("description") or "").strip(),
        port_label=str(payload.get("port_label") or "").strip(),
        unit=unit,
        user_unit=bool(payload.get("user_unit", False)),
        workdir=workdir,
        modes=modes,
        default_mode=default_mode or "local",
        url=str(payload.get("url") or "").strip() or None,
        health_url=str(payload.get("health_url") or "").strip() or None,
        config_path=str(payload.get("config_path") or "").strip() or None,
        log_sources=log_sources,
        optional=bool(payload.get("optional", False)),
        include_in_start_all=bool(payload.get("include_in_start_all", False)),
        is_custom=True,
        detect_ports=detect_ports,
        env=dict(payload.get("env") or {}) if isinstance(payload.get("env"), dict) else {},
        tunnel_modes=[str(m) for m in (payload.get("tunnel_modes") or []) if m],
    )

    user_cfg = _load_user_config()
    user_cfg.setdefault("custom_services", []).append(new_cfg.to_dict())
    _save_user_config(user_cfg)

    return ActionResult(
        ok=True,
        message=f"Service '{name}' berhasil ditambahkan.",
        data={"service": new_cfg.to_dict()},
    )


def remove_custom_service(service_id: str) -> ActionResult:
    """Remove a user-added custom service (stops it first if managed and running)."""
    cfg = get_service_config(service_id)
    if cfg is None:
        return ActionResult(ok=False, error=f"Service '{service_id}' tidak ditemukan.")
    if not cfg.is_custom:
        return ActionResult(ok=False, error=f"Service bawaan '{cfg.name}' tidak dapat dihapus.")

    if cfg.driver == "process":
        st = process_driver.get_status(cfg)
        if st.active and st.state != "external":
            process_driver.control(cfg, "stop")

    user_cfg = _load_user_config()
    before = user_cfg.get("custom_services") or []
    after = [item for item in before if not (isinstance(item, dict) and item.get("id") == service_id)]
    if len(after) == len(before):
        return ActionResult(ok=False, error=f"Service custom '{service_id}' tidak ditemukan di konfigurasi.")

    user_cfg["custom_services"] = after
    _save_user_config(user_cfg)
    return ActionResult(ok=True, message=f"Service '{cfg.name}' berhasil dihapus.")


# ---------------------------------------------------------------------------
# Autostart & Optional Apache Installer
# ---------------------------------------------------------------------------

def get_autostart_units() -> list[str]:
    """Return names of installed systemd service units currently enabled at boot."""
    enabled: list[str] = []
    for cfg in list_service_configs():
        if cfg.driver != "systemd":
            continue
        st = systemd_driver.get_status(cfg)
        if st.installed and st.enabled_autostart:
            enabled.append(cfg.unit or cfg.id)
    return enabled


def disable_autostart() -> ActionResult:
    """Disable boot autostart for all currently enabled managed systemd services."""
    system_units: list[str] = []
    user_units: list[str] = []
    for cfg in list_service_configs():
        if cfg.driver != "systemd":
            continue
        st = systemd_driver.get_status(cfg)
        if st.installed and st.enabled_autostart:
            unit_name = cfg.unit or cfg.id
            if cfg.user_unit:
                user_units.append(unit_name)
            else:
                system_units.append(unit_name)

    if not system_units and not user_units:
        return ActionResult(ok=True, message="Semua service sudah non-autostart (default OFF saat boot).")

    messages: list[str] = []
    if system_units:
        res = systemd_driver.disable_autostart(system_units, user_unit=False)
        if not res.ok:
            return res
        messages.append(res.message)
    if user_units:
        res_u = systemd_driver.disable_autostart(user_units, user_unit=True)
        if not res_u.ok:
            return res_u
        messages.append(res_u.message)

    return ActionResult(
        ok=True,
        message=" ".join(messages),
        data={"units": system_units + user_units},
    )


def install_apache() -> ActionResult:
    """Install optional Apache (httpd) package and keep it disabled at boot."""
    legacy_conf = LEGACY_WP_DIR / "apache" / "wordpress-apache.conf"
    steps = [
        "pacman -S --noconfirm --needed apache",
        "sed -i 's/^#LoadModule proxy_module/LoadModule proxy_module/' /etc/httpd/conf/httpd.conf",
        "sed -i 's/^#LoadModule proxy_fcgi_module/LoadModule proxy_fcgi_module/' /etc/httpd/conf/httpd.conf",
        "sed -i 's/^#LoadModule rewrite_module/LoadModule rewrite_module/' /etc/httpd/conf/httpd.conf",
    ]
    if legacy_conf.exists():
        steps.extend([
            f"cp '{legacy_conf}' /etc/httpd/conf/extra/wordpress-apache.conf",
            "(grep -q 'wordpress-apache.conf' /etc/httpd/conf/httpd.conf || "
            "echo 'Include conf/extra/wordpress-apache.conf' >> /etc/httpd/conf/httpd.conf)",
        ])
    steps.append("apachectl configtest")
    steps.append("systemctl disable httpd >/dev/null 2>&1 || true")

    script = " && ".join(steps)
    rc, out, err = run_cmd(["pkexec", "bash", "-c", script], timeout=180)
    if rc != 0:
        return ActionResult(ok=False, error=err or out or "Gagal memasang Apache (httpd).")
    return ActionResult(
        ok=True,
        message="Apache (httpd) berhasil dipasang (default OFF, port 8080). Klik Start di panel untuk menyalakan.",
    )


# ---------------------------------------------------------------------------
# Dynamic Logs Reader
# ---------------------------------------------------------------------------

def list_log_sources() -> list[dict[str, Any]]:
    """Collect log sources dynamically from all built-in and custom services."""
    sources: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for cfg in list_service_configs():
        if cfg.log_sources:
            for item in cfg.log_sources:
                src_id = item["id"]
                if src_id in seen_ids:
                    continue
                seen_ids.add(src_id)
                resolved = Path(item["path"]).expanduser()
                sources.append({
                    "id": src_id,
                    "label": item.get("label") or src_id,
                    "path": str(resolved),
                    "service_id": cfg.id,
                    "exists": resolved.exists(),
                })
        elif cfg.driver == "process":
            src_id = cfg.id
            if src_id not in seen_ids:
                seen_ids.add(src_id)
                resolved = process_driver.default_log_path(cfg.id)
                sources.append({
                    "id": src_id,
                    "label": f"{cfg.name} (Process Log)",
                    "path": str(resolved),
                    "service_id": cfg.id,
                    "exists": resolved.exists(),
                })

    return sources


def get_service_log_source_id(service_id: str) -> str | None:
    """Return the primary log source_id for a given service_id, if any."""
    for src in list_log_sources():
        if src["service_id"] == service_id:
            return src["id"]
    return None


def read_log(source_id: str, lines: int = 150) -> LogResult:
    """Read the last N lines from a registered log source."""
    target = next((s for s in list_log_sources() if s["id"] == source_id), None)
    if target is None:
        return LogResult(
            ok=False,
            source_id=source_id,
            label=source_id,
            path="",
            content="",
            error=f"Sumber log '{source_id}' tidak ditemukan.",
        )

    path = Path(target["path"])
    if not path.exists():
        return LogResult(
            ok=True,
            source_id=target["id"],
            label=target["label"],
            path=str(path),
            content="(File log belum ada atau masih kosong)",
        )

    try:
        # Read tail efficiently (up to last 1 MB) to stay snappy on large log files
        file_size = path.stat().st_size
        max_bytes = 1024 * 1024
        with path.open("rb") as fp:
            if file_size > max_bytes:
                fp.seek(file_size - max_bytes)
            raw = fp.read()
        text = raw.decode("utf-8", errors="replace")
        tail_lines = text.splitlines()[-max(1, lines) :]
        content = "\n".join(tail_lines) if tail_lines else "(Kosong)"
        return LogResult(
            ok=True,
            source_id=target["id"],
            label=target["label"],
            path=str(path),
            content=content,
        )
    except PermissionError:
        return LogResult(
            ok=False,
            source_id=target["id"],
            label=target["label"],
            path=str(path),
            content="",
            error=f"Izin baca ditolak untuk {path}.",
        )
    except OSError as exc:
        return LogResult(
            ok=False,
            source_id=target["id"],
            label=target["label"],
            path=str(path),
            content="",
            error=f"Gagal membaca log: {exc}",
        )


# ---------------------------------------------------------------------------
# Universal MariaDB Helper (no wp-config.php dependency)
# ---------------------------------------------------------------------------

def get_db_credentials() -> dict[str, Any]:
    """Load MariaDB credentials from DevPanel user config, falling back to legacy config.json."""
    user_cfg = _load_user_config()
    db_cfg = user_cfg.get("db") if isinstance(user_cfg.get("db"), dict) else {}
    if db_cfg.get("user"):
        return {
            "host": str(db_cfg.get("host") or "localhost"),
            "port": int(db_cfg.get("port") or 3306),
            "user": str(db_cfg.get("user") or "root"),
            "password": str(db_cfg.get("password") or ""),
            "source": "devpanel",
        }

    # Read-only fallback to legacy wp-local/config.json default_db
    if LEGACY_WP_CONFIG.exists():
        try:
            legacy = json.loads(LEGACY_WP_CONFIG.read_text(encoding="utf-8"))
            default_db = legacy.get("default_db") if isinstance(legacy, dict) else None
            if isinstance(default_db, dict) and default_db.get("user"):
                return {
                    "host": str(default_db.get("host") or "localhost"),
                    "port": int(default_db.get("port") or 3306),
                    "user": str(default_db.get("user") or "root"),
                    "password": str(default_db.get("password") or ""),
                    "source": "legacy",
                }
        except (OSError, json.JSONDecodeError, ValueError):
            pass

    return {
        "host": "localhost",
        "port": 3306,
        "user": "root",
        "password": "",
        "source": "default",
    }


def save_db_credentials(
    host: str,
    user: str,
    password: str,
    port: int = 3306,
) -> ActionResult:
    """Save universal MariaDB connection settings in ~/.config/devpanel/config.json."""
    host_clean = host.strip() or "localhost"
    user_clean = user.strip()
    if not user_clean:
        return ActionResult(ok=False, error="Username database wajib diisi.")
    try:
        port_int = int(port)
        if not (1 <= port_int <= 65535):
            raise ValueError
    except (TypeError, ValueError):
        return ActionResult(ok=False, error="Port database tidak valid.")

    user_cfg = _load_user_config()
    user_cfg["db"] = {
        "host": host_clean,
        "port": port_int,
        "user": user_clean,
        "password": password,
    }
    _save_user_config(user_cfg)
    return ActionResult(ok=True, message=f"Kredensial MariaDB disimpan ({user_clean}@{host_clean}:{port_int}).")


def _find_mariadb_cli() -> str | None:
    return shutil.which("mariadb") or shutil.which("mysql")


def _unescape_tsv_cell(cell: str) -> str | None:
    if cell == "NULL":
        return None
    return _TSV_ESCAPE_RE.sub(lambda m: _TSV_UNESCAPE_MAP[m.group(1)], cell)


def _exec_mariadb(sql: str, db_name: str = "") -> ActionResult:
    mariadb_st = get_service_status("mariadb")
    if mariadb_st.installed and not mariadb_st.active:
        return ActionResult(
            ok=False,
            error="MariaDB sedang tidak aktif. Nyalakan MariaDB terlebih dahulu di halaman Services.",
        )

    cli = _find_mariadb_cli()
    if not cli:
        return ActionResult(ok=False, error="Client CLI 'mariadb' / 'mysql' tidak ditemukan di sistem.")

    creds = get_db_credentials()
    cmd = [
        cli,
        "--batch",
        "--default-character-set=utf8mb4",
        f"--host={creds['host']}",
        f"--port={creds['port']}",
        f"--user={creds['user']}",
    ]
    if db_name:
        cmd.append(db_name)

    env = os.environ.copy()
    if creds.get("password"):
        env["MYSQL_PWD"] = str(creds["password"])
    else:
        env.pop("MYSQL_PWD", None)

    rc, out, err = run_cmd(cmd, timeout=15, input_text=sql, env=env)
    if rc != 0:
        clean_err = err or out or "Gagal mengeksekusi query MariaDB."
        return ActionResult(ok=False, error=clean_err)

    if not out:
        return ActionResult(
            ok=True,
            message="Query berhasil dieksekusi.",
            data={"columns": [], "rows": [], "row_count": 0, "truncated": False},
        )

    lines = out.splitlines()
    columns = [_unescape_tsv_cell(col) or "" for col in lines[0].split("\t")]
    data_lines = lines[1:]
    total_rows = len(data_lines)
    truncated = total_rows > _MAX_SQL_ROWS
    rows = [
        [_unescape_tsv_cell(cell) for cell in line.split("\t")]
        for line in data_lines[:_MAX_SQL_ROWS]
    ]
    return ActionResult(
        ok=True,
        message=f"{total_rows} baris dikembalikan." + (f" (ditampilkan {_MAX_SQL_ROWS} teratas)" if truncated else ""),
        data={
            "columns": columns,
            "rows": rows,
            "row_count": total_rows,
            "truncated": truncated,
        },
    )


def list_databases() -> ActionResult:
    """List all accessible databases on local MariaDB."""
    res = _exec_mariadb("SHOW DATABASES;")
    if not res.ok:
        return res
    dbs = [row[0] for row in res.data.get("rows", []) if row and row[0]]
    return ActionResult(
        ok=True,
        message=f"Ditemukan {len(dbs)} database.",
        data={"databases": dbs},
    )


def list_db_tables(db_name: str) -> ActionResult:
    """List all tables inside a given MariaDB database."""
    clean_db = db_name.strip()
    if not clean_db:
        return ActionResult(ok=False, error="Nama database wajib dipilih.")
    res = _exec_mariadb("SHOW TABLES;", db_name=clean_db)
    if not res.ok:
        return res
    tables = [row[0] for row in res.data.get("rows", []) if row and row[0]]
    return ActionResult(
        ok=True,
        message=f"Ditemukan {len(tables)} tabel di '{clean_db}'.",
        data={"database": clean_db, "tables": tables},
    )


def run_sql_query(db_name: str, sql: str) -> ActionResult:
    """Run an arbitrary SQL query on the selected MariaDB database (or server-wide if db_name is empty)."""
    query = sql.strip()
    if not query:
        return ActionResult(ok=False, error="Query SQL tidak boleh kosong.")
    return _exec_mariadb(query, db_name=db_name.strip())
