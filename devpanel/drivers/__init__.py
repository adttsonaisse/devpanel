"""Shared low-level utilities for DevPanel service drivers (pure stdlib)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

ALLOWED_ACTIONS = ("start", "stop", "restart", "reload")


def build_runtime_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """Build subprocess environment ensuring ~/.local/bin is in PATH."""
    env = os.environ.copy()
    local_bin = str(Path.home() / ".local" / "bin")
    current_path = env.get("PATH", "")
    parts = [p for p in current_path.split(os.pathsep) if p]
    if local_bin not in parts:
        env["PATH"] = f"{local_bin}{os.pathsep}{current_path}" if current_path else local_bin
    if extra:
        for k, v in extra.items():
            env[str(k)] = str(v)
    return env


def run_cmd(
    cmd: list[str],
    *,
    timeout: int = 10,
    input_text: str | None = None,
    env: dict[str, str] | None = None,
    cwd: str | None = None,
) -> tuple[int, str, str]:
    """Run a command synchronously and return (returncode, stdout, stderr)."""
    try:
        proc = subprocess.run(
            cmd,
            input=input_text,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
            cwd=cwd,
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except subprocess.TimeoutExpired:
        return 124, "", "Perintah melebihi batas waktu (timeout)."
    except FileNotFoundError:
        return 127, "", f"Perintah tidak ditemukan: {cmd[0]}"
    except OSError as exc:
        return 1, "", str(exc)


def read_proc_rss_kb(pid: int) -> int:
    """Read resident memory (VmRSS) in KiB for a single PID from /proc."""
    if pid <= 0:
        return 0
    try:
        text = Path(f"/proc/{pid}/status").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return 0
    for line in text.splitlines():
        if line.startswith("VmRSS:"):
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                return int(parts[1])
            break
    return 0


def format_memory_bytes(num_bytes: int) -> str:
    """Format byte count into a human-friendly MB/GB string."""
    if num_bytes <= 0:
        return "-"
    mb = num_bytes / (1024 * 1024)
    if mb >= 1024:
        return f"{mb / 1024:.2f} GB"
    return f"{mb:.1f} MB"
