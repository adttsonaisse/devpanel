"""Data contracts shared between DevPanel backend/drivers and UI."""

from __future__ import annotations

import shlex
from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class ServiceMode:
    id: str
    label: str
    command: list[str]
    description: str = ""
    url: str | None = None

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> ServiceMode:
        cmd_raw = raw.get("command", [])
        if isinstance(cmd_raw, str):
            cmd = shlex.split(cmd_raw)
        else:
            cmd = [str(part) for part in cmd_raw]
        return cls(
            id=str(raw.get("id", "default")).strip(),
            label=str(raw.get("label") or raw.get("id") or "Default").strip(),
            command=cmd,
            description=str(raw.get("description", "")),
            url=raw.get("url") or None,
        )

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "id": self.id,
            "label": self.label,
            "command": list(self.command),
            "description": self.description,
        }
        if self.url:
            data["url"] = self.url
        return data


@dataclass
class ServiceConfig:
    id: str
    name: str
    category: str  # "apps" | "database" | "web" | "custom"
    driver: str    # "systemd" | "process"
    description: str = ""
    port_label: str = ""
    unit: str | None = None
    user_unit: bool = False
    workdir: str | None = None
    modes: list[ServiceMode] = field(default_factory=list)
    default_mode: str = "local"
    url: str | None = None
    health_url: str | None = None
    config_path: str | None = None
    log_sources: list[dict[str, str]] = field(default_factory=list)
    optional: bool = False
    include_in_start_all: bool = False
    is_custom: bool = False
    detect_ports: list[int] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    tunnel_modes: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, raw: dict[str, Any], *, is_custom: bool | None = None) -> ServiceConfig:
        modes = [
            m if isinstance(m, ServiceMode) else ServiceMode.from_dict(m)
            for m in (raw.get("modes") or [])
        ]
        log_sources: list[dict[str, str]] = []
        for item in raw.get("log_sources") or []:
            if isinstance(item, dict) and item.get("id") and item.get("path"):
                log_sources.append({
                    "id": str(item["id"]),
                    "label": str(item.get("label") or item["id"]),
                    "path": str(item["path"]),
                })

        detect_ports: list[int] = []
        for p in raw.get("detect_ports") or []:
            try:
                port_int = int(p)
                if 1 <= port_int <= 65535:
                    detect_ports.append(port_int)
            except (TypeError, ValueError):
                continue

        env_raw = raw.get("env") or {}
        env = {str(k): str(v) for k, v in env_raw.items()} if isinstance(env_raw, dict) else {}

        tunnel_modes = [str(m) for m in (raw.get("tunnel_modes") or []) if m]
        custom_flag = bool(raw.get("is_custom", False)) if is_custom is None else is_custom

        return cls(
            id=str(raw["id"]).strip(),
            name=str(raw.get("name") or raw["id"]).strip(),
            category=str(raw.get("category") or "custom").strip().lower(),
            driver=str(raw.get("driver") or "process").strip().lower(),
            description=str(raw.get("description", "")),
            port_label=str(raw.get("port_label", "")),
            unit=raw.get("unit") or None,
            user_unit=bool(raw.get("user_unit", False)),
            workdir=raw.get("workdir") or None,
            modes=modes,
            default_mode=str(raw.get("default_mode") or (modes[0].id if modes else "local")),
            url=raw.get("url") or None,
            health_url=raw.get("health_url") or None,
            config_path=raw.get("config_path") or None,
            log_sources=log_sources,
            optional=bool(raw.get("optional", False)),
            include_in_start_all=bool(raw.get("include_in_start_all", False)),
            is_custom=custom_flag,
            detect_ports=detect_ports,
            env=env,
            tunnel_modes=tunnel_modes,
        )

    def get_mode(self, mode_id: str | None = None) -> ServiceMode | None:
        if not self.modes:
            return None
        target = mode_id or self.default_mode
        for m in self.modes:
            if m.id == target:
                return m
        return self.modes[0]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "category": self.category,
            "driver": self.driver,
            "description": self.description,
            "port_label": self.port_label,
            "unit": self.unit,
            "user_unit": self.user_unit,
            "workdir": self.workdir,
            "modes": [m.to_dict() for m in self.modes],
            "default_mode": self.default_mode,
            "url": self.url,
            "health_url": self.health_url,
            "config_path": self.config_path,
            "log_sources": list(self.log_sources),
            "optional": self.optional,
            "include_in_start_all": self.include_in_start_all,
            "is_custom": self.is_custom,
            "detect_ports": list(self.detect_ports),
            "env": dict(self.env),
            "tunnel_modes": list(self.tunnel_modes),
        }


@dataclass
class ServiceStatus:
    id: str
    name: str
    category: str
    driver: str
    installed: bool
    active: bool
    state: str  # "running" | "stopped" | "starting" | "degraded" | "not-installed" | "external"
    pid: str
    memory: str
    port_label: str
    enabled_autostart: bool
    active_mode: str | None = None
    local_url: str | None = None
    public_url: str | None = None
    sub_statuses: dict[str, str] = field(default_factory=dict)
    extra_note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ActionResult:
    ok: bool
    message: str = ""
    error: str = ""
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class LogResult:
    ok: bool
    source_id: str
    label: str
    path: str
    content: str = ""
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
