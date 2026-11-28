"""Systemd service driver for DevPanel (pure stdlib, no psutil)."""

from __future__ import annotations

import shutil

from devpanel.drivers import (
    ALLOWED_ACTIONS,
    format_memory_bytes,
    read_proc_rss_kb,
    run_cmd,
)
from devpanel.models import ActionResult, ServiceConfig, ServiceStatus

# systemd reports UINT64_MAX when MemoryCurrent is unset/unlimited
_UNSET_MEMORY_THRESHOLD = 1 << 62


def _systemctl_prefix(user_unit: bool) -> list[str]:
    return ["systemctl", "--user"] if user_unit else ["systemctl"]


def _show_unit_properties(unit: str, user_unit: bool = False) -> dict[str, str]:
    cmd = _systemctl_prefix(user_unit) + [
        "show",
        unit,
        "--property=LoadState,ActiveState,SubState,MainPID,MemoryCurrent,UnitFileState",
    ]
    rc, out, _ = run_cmd(cmd, timeout=5)
    props: dict[str, str] = {}
    if rc == 0 and out:
        for line in out.splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                props[k.strip()] = v.strip()
    return props


def is_unit_installed(config: ServiceConfig) -> bool:
    unit = config.unit or config.id
    if unit == "httpd" and shutil.which("httpd") is None:
        return False
    props = _show_unit_properties(unit, config.user_unit)
    load_state = props.get("LoadState", "")
    return bool(load_state) and load_state != "not-found"


def get_status(config: ServiceConfig) -> ServiceStatus:
    unit = config.unit or config.id
    if unit == "httpd" and shutil.which("httpd") is None:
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
            extra_note="Belum terpasang",
        )

    props = _show_unit_properties(unit, config.user_unit)
    load_state = props.get("LoadState", "")
    if not load_state or load_state == "not-found":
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
            extra_note="Unit systemd tidak ditemukan",
        )

    active_state = props.get("ActiveState", "inactive")
    sub_state = props.get("SubState", "")
    unit_file_state = props.get("UnitFileState", "")

    if active_state == "active":
        state = "running"
        active = True
    elif active_state in ("activating", "reloading"):
        state = "starting"
        active = False
    elif active_state == "failed":
        state = "degraded"
        active = False
    else:
        state = "stopped"
        active = False

    main_pid_raw = props.get("MainPID", "0")
    main_pid_int = int(main_pid_raw) if main_pid_raw.isdigit() else 0
    pid_str = str(main_pid_int) if (active and main_pid_int > 0) else "-"

    mem_str = "-"
    if active:
        mem_raw = props.get("MemoryCurrent", "")
        if mem_raw.isdigit():
            mem_val = int(mem_raw)
            if 0 < mem_val < _UNSET_MEMORY_THRESHOLD:
                mem_str = format_memory_bytes(mem_val)
        if mem_str == "-" and main_pid_int > 0:
            rss_kb = read_proc_rss_kb(main_pid_int)
            if rss_kb > 0:
                mem_str = format_memory_bytes(rss_kb * 1024)

    enabled_autostart = unit_file_state in ("enabled", "enabled-runtime")
    extra_note = f"SubState: {sub_state}" if state == "degraded" and sub_state else ""

    return ServiceStatus(
        id=config.id,
        name=config.name,
        category=config.category,
        driver=config.driver,
        installed=True,
        active=active,
        state=state,
        pid=pid_str,
        memory=mem_str,
        port_label=config.port_label,
        enabled_autostart=enabled_autostart,
        local_url=config.url,
        extra_note=extra_note,
    )


def control(config: ServiceConfig, action: str) -> ActionResult:
    if action not in ALLOWED_ACTIONS:
        return ActionResult(ok=False, error=f"Aksi tidak valid: {action}")

    unit = config.unit or config.id
    if not is_unit_installed(config):
        return ActionResult(ok=False, error=f"{config.name} belum terpasang di sistem.")

    unit_action = "restart" if (unit == "mariadb" and action == "reload") else action

    if config.user_unit:
        rc, out, err = run_cmd(["systemctl", "--user", unit_action, unit], timeout=25)
        if rc != 0:
            return ActionResult(
                ok=False,
                error=err or out or f"Gagal menjalankan {unit_action} pada {config.name}.",
            )
        return ActionResult(
            ok=True,
            message=f"{config.name}: {unit_action} berhasil.",
            data={"unit": unit, "action": unit_action},
        )

    # Prefer passwordless sudo (/etc/sudoers.d/wp-panel), fallback to pkexec
    rc, out, err = run_cmd(["sudo", "-n", "systemctl", unit_action, unit], timeout=20)
    if rc != 0:
        rc2, out2, err2 = run_cmd(["pkexec", "systemctl", unit_action, unit], timeout=45)
        if rc2 != 0:
            return ActionResult(
                ok=False,
                error=err2 or err or out2 or f"Gagal menjalankan {unit_action} pada {config.name}.",
            )
    return ActionResult(
        ok=True,
        message=f"{config.name}: {unit_action} berhasil.",
        data={"unit": unit, "action": unit_action},
    )


def disable_autostart(units: list[str], *, user_unit: bool = False) -> ActionResult:
    if not units:
        return ActionResult(ok=True, message="Tidak ada service systemd dengan autostart aktif.")

    if user_unit:
        rc, out, err = run_cmd(["systemctl", "--user", "disable", *units], timeout=30)
        if rc != 0:
            return ActionResult(ok=False, error=err or out or "Gagal menonaktifkan autostart user unit.")
        return ActionResult(
            ok=True,
            message=f"Autostart dimatikan untuk: {', '.join(units)}.",
            data={"units": list(units)},
        )

    rc, out, err = run_cmd(["sudo", "-n", "systemctl", "disable", *units], timeout=20)
    if rc != 0:
        rc2, out2, err2 = run_cmd(["pkexec", "systemctl", "disable", *units], timeout=45)
        if rc2 != 0:
            return ActionResult(
                ok=False,
                error=err2 or err or out2 or "Gagal menonaktifkan autostart.",
            )
    return ActionResult(
        ok=True,
        message=f"Autostart dimatikan untuk: {', '.join(units)}. Semua service kini default OFF saat boot.",
        data={"units": list(units)},
    )
