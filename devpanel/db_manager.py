"""Universal MariaDB database management module for DevPanel (pure Python stdlib)."""

from __future__ import annotations

import csv
import json
import os
import re
import shutil
import subprocess
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from devpanel import (
    CONFIG_DIR,
    LEGACY_WP_CONFIG,
    USER_CONFIG_FILE,
    ensure_runtime_dirs,
)
from devpanel.models import ActionResult

DB_QUERIES_FILE = CONFIG_DIR / "db_queries.json"

SYSTEM_DATABASES: frozenset[str] = frozenset(
    {"information_schema", "mysql", "performance_schema", "sys"}
)

_LOCAL_HOSTS: frozenset[str] = frozenset({"localhost", "127.0.0.1", "::1", ""})

# Strict identifier patterns (MariaDB max identifier length = 64)
_IDENT_RE = re.compile(r"^[A-Za-z0-9_$][A-Za-z0-9_$-]{0,63}$")
_CREATE_DB_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$-]{0,63}$")
_CHARSET_RE = re.compile(r"^[A-Za-z0-9_]{1,64}$")

_TSV_ESCAPE_RE = re.compile(r"\\([tn0\\])")
_TSV_UNESCAPE_MAP = {"t": "\t", "n": "\n", "0": "\x00", "\\": "\\"}

_MAX_SQL_ROWS = 300
_MAX_PREVIEW_LIMIT = 500
_MAX_HISTORY_ENTRIES = 50


# ---------------------------------------------------------------------------
# Identifier & SQL Escaping Helpers
# ---------------------------------------------------------------------------

def _validate_identifier(name: str, label: str = "Identifier", *, strict_create: bool = False) -> tuple[str | None, str]:
    clean = str(name or "").strip()
    if not clean:
        return None, f"{label} wajib diisi."
    pattern = _CREATE_DB_RE if strict_create else _IDENT_RE
    if not pattern.fullmatch(clean):
        if strict_create:
            return (
                None,
                f"{label} '{clean}' tidak valid (harus diawali huruf/'_' dan hanya berisi huruf, angka, '_', '-', '$', maks 64 karakter).",
            )
        return (
            None,
            f"{label} '{clean}' tidak valid (hanya boleh berisi huruf, angka, '_', '-', '$', maks 64 karakter).",
        )
    return clean, ""


def _quote_ident(name: str) -> str:
    return "`" + name.replace("`", "``") + "`"


def _quote_sql_str(value: str) -> str:
    escaped = (
        value.replace("\\", "\\\\")
        .replace("'", "\\'")
        .replace("\x00", "\\0")
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\x1a", "\\Z")
    )
    return f"'{escaped}'"


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _is_system_db(name: str) -> bool:
    return name.strip().lower() in SYSTEM_DATABASES


def _format_uptime(seconds: int) -> str:
    if seconds < 0:
        return "-"
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    parts: list[str] = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if minutes:
        parts.append(f"{minutes}m")
    if not parts or secs:
        parts.append(f"{secs}s")
    return " ".join(parts[:3])


def _safe_int(val: Any, default: int = 0) -> int:
    if val is None or val == "":
        return default
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def _safe_float(val: Any, default: float = 0.0) -> float:
    if val is None or val == "":
        return default
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------------------
# Credentials Persistence (~/.config/devpanel/config.json)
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
    return ActionResult(
        ok=True,
        message=f"Kredensial MariaDB disimpan ({user_clean}@{host_clean}:{port_int}).",
    )


# ---------------------------------------------------------------------------
# Low-level MariaDB CLI Execution (password passed only via MYSQL_PWD env)
# ---------------------------------------------------------------------------

def _find_mariadb_cli() -> str | None:
    return shutil.which("mariadb") or shutil.which("mysql")


def _find_dump_cli() -> str | None:
    return shutil.which("mariadb-dump") or shutil.which("mysqldump")


def _local_mariadb_service_state() -> tuple[bool, bool, str]:
    """Return (installed, active, state) for local MariaDB service via core."""
    try:
        from devpanel.core import get_service_status

        st = get_service_status("mariadb")
        return st.installed, st.active, st.state
    except Exception:
        return False, True, "unknown"


def _check_local_service_ready(creds: dict[str, Any]) -> str:
    host = str(creds.get("host") or "localhost").strip().lower()
    if host in _LOCAL_HOSTS:
        installed, active, _ = _local_mariadb_service_state()
        if installed and not active:
            return "MariaDB sedang tidak aktif. Nyalakan MariaDB terlebih dahulu di halaman Services."
    return ""


def _build_cli_env(password: str | None) -> dict[str, str]:
    env = os.environ.copy()
    if password:
        env["MYSQL_PWD"] = str(password)
    else:
        env.pop("MYSQL_PWD", None)
    return env


def _build_base_cli_args(cli: str, creds: dict[str, Any], *, batch: bool = True) -> list[str]:
    cmd = [cli]
    if batch:
        cmd.append("--batch")
    cmd.extend(
        [
            "--default-character-set=utf8mb4",
            f"--host={creds['host']}",
            f"--port={creds['port']}",
            f"--user={creds['user']}",
        ]
    )
    return cmd


def _unescape_tsv_cell(cell: str) -> str | None:
    if cell == "NULL":
        return None
    return _TSV_ESCAPE_RE.sub(lambda m: _TSV_UNESCAPE_MAP[m.group(1)], cell)


def _parse_tsv_output(
    raw_stdout: str, *, max_rows: int | None = _MAX_SQL_ROWS
) -> tuple[list[str], list[list[str | None]], int, bool]:
    trimmed = raw_stdout.rstrip("\r\n")
    if not trimmed:
        return [], [], 0, False

    lines = trimmed.split("\n")
    columns = [_unescape_tsv_cell(col) or "" for col in lines[0].rstrip("\r").split("\t")]
    data_lines = lines[1:]
    total_rows = len(data_lines)

    if max_rows is not None and total_rows > max_rows:
        truncated = True
        sliced = data_lines[:max_rows]
    else:
        truncated = False
        sliced = data_lines

    col_count = len(columns)
    rows: list[list[str | None]] = []
    for line in sliced:
        cells = [_unescape_tsv_cell(cell) for cell in line.rstrip("\r").split("\t")]
        if len(cells) < col_count:
            cells.extend([None] * (col_count - len(cells)))
        rows.append(cells)

    return columns, rows, total_rows, truncated


def _exec_mariadb(
    sql: str,
    db_name: str = "",
    *,
    timeout: int = 15,
    max_rows: int | None = _MAX_SQL_ROWS,
    creds_override: dict[str, Any] | None = None,
) -> ActionResult:
    creds = creds_override if creds_override is not None else get_db_credentials()
    inactive_err = _check_local_service_ready(creds)
    if inactive_err:
        return ActionResult(ok=False, error=inactive_err)

    cli = _find_mariadb_cli()
    if not cli:
        return ActionResult(ok=False, error="Client CLI 'mariadb' / 'mysql' tidak ditemukan di sistem.")

    cmd = _build_base_cli_args(cli, creds, batch=True)
    if db_name:
        cmd.append(db_name)

    env = _build_cli_env(creds.get("password"))
    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            cmd,
            input=sql,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
        )
    except subprocess.TimeoutExpired:
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return ActionResult(
            ok=False,
            error="Eksekusi query melebihi batas waktu (timeout).",
            data={"elapsed_ms": elapsed_ms},
        )
    except FileNotFoundError:
        return ActionResult(ok=False, error=f"Perintah tidak ditemukan: {cli}")
    except OSError as exc:
        return ActionResult(ok=False, error=str(exc))

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    if proc.returncode != 0:
        clean_err = proc.stderr.strip() or proc.stdout.strip() or "Gagal mengeksekusi query MariaDB."
        return ActionResult(ok=False, error=clean_err, data={"elapsed_ms": elapsed_ms})

    columns, rows, total_rows, truncated = _parse_tsv_output(proc.stdout, max_rows=max_rows)
    if not columns:
        return ActionResult(
            ok=True,
            message="Query berhasil dieksekusi.",
            data={
                "columns": [],
                "rows": [],
                "row_count": 0,
                "truncated": False,
                "elapsed_ms": elapsed_ms,
            },
        )

    suffix = f" (ditampilkan {max_rows} teratas)" if (truncated and max_rows is not None) else ""
    return ActionResult(
        ok=True,
        message=f"{total_rows} baris dikembalikan.{suffix}",
        data={
            "columns": columns,
            "rows": rows,
            "row_count": total_rows,
            "truncated": truncated,
            "elapsed_ms": elapsed_ms,
        },
    )


# ---------------------------------------------------------------------------
# 1. Server & Connection Info
# ---------------------------------------------------------------------------

def test_db_connection(
    host: str | None = None,
    port: int | None = None,
    user: str | None = None,
    password: str | None = None,
) -> ActionResult:
    """Test MariaDB connectivity using saved credentials or optional overrides."""
    base = get_db_credentials()
    try:
        resolved_port = int(port) if port is not None else int(base["port"])
        if not (1 <= resolved_port <= 65535):
            raise ValueError
    except (TypeError, ValueError):
        return ActionResult(ok=False, error="Port database tidak valid.", data={"connected": False})

    creds = {
        "host": (host.strip() or "localhost") if host is not None else base["host"],
        "port": resolved_port,
        "user": user.strip() if user is not None else base["user"],
        "password": password if password is not None else base["password"],
        "source": "override" if any(v is not None for v in (host, port, user, password)) else base["source"],
    }
    if not creds["user"]:
        return ActionResult(ok=False, error="Username database wajib diisi.", data={"connected": False})

    res = _exec_mariadb(
        "SELECT VERSION(), @@hostname, CURRENT_USER(), @@character_set_server;",
        timeout=8,
        creds_override=creds,
    )
    if not res.ok:
        return ActionResult(
            ok=False,
            error=res.error,
            data={
                "connected": False,
                "host": creds["host"],
                "port": creds["port"],
                "user": creds["user"],
                "latency_ms": res.data.get("elapsed_ms", 0.0),
            },
        )

    rows = res.data.get("rows") or []
    row = rows[0] if rows else ["", "", "", ""]
    latency_ms = float(res.data.get("elapsed_ms", 0.0))
    version = str(row[0] or "")
    return ActionResult(
        ok=True,
        message=f"Koneksi berhasil ke {version or 'MariaDB'} ({latency_ms:.1f} ms).",
        data={
            "connected": True,
            "version": version,
            "hostname": str(row[1] or ""),
            "current_user": str(row[2] or ""),
            "charset": str(row[3] or ""),
            "latency_ms": latency_ms,
            "host": creds["host"],
            "port": creds["port"],
            "user": creds["user"],
        },
    )


def get_db_overview() -> ActionResult:
    """Return MariaDB server overview (status, version, uptime, charset, totals, connections)."""
    creds = get_db_credentials()
    _, _, svc_state = _local_mariadb_service_state()

    meta_res = _exec_mariadb(
        "SELECT VERSION(), @@character_set_server, @@collation_server, @@max_connections, @@hostname;",
        timeout=10,
        creds_override=creds,
    )
    if not meta_res.ok:
        return ActionResult(
            ok=False,
            error=meta_res.error,
            data={
                "online": False,
                "service_state": svc_state,
                "host": creds["host"],
                "port": creds["port"],
                "user": creds["user"],
                "source": creds["source"],
                "version": "",
                "uptime_seconds": 0,
                "uptime_human": "-",
                "charset": "",
                "collation": "",
                "total_databases": 0,
                "user_databases": 0,
                "total_tables": 0,
                "total_size_mb": 0.0,
                "threads_connected": 0,
                "threads_running": 0,
                "max_connections": 0,
            },
        )

    meta_row = (meta_res.data.get("rows") or [["", "", "", "0", ""]])[0]
    version = str(meta_row[0] or "")
    charset = str(meta_row[1] or "")
    collation = str(meta_row[2] or "")
    max_connections = _safe_int(meta_row[3], 0)
    hostname = str(meta_row[4] or "")

    status_res = _exec_mariadb(
        "SHOW GLOBAL STATUS WHERE Variable_name IN "
        "('Uptime', 'Threads_connected', 'Threads_running', 'Questions');",
        timeout=10,
        creds_override=creds,
    )
    status_map: dict[str, str] = {}
    if status_res.ok:
        for row in status_res.data.get("rows") or []:
            if len(row) >= 2 and row[0]:
                status_map[str(row[0])] = str(row[1] or "")

    uptime_seconds = _safe_int(status_map.get("Uptime"), 0)
    threads_connected = _safe_int(status_map.get("Threads_connected"), 0)
    threads_running = _safe_int(status_map.get("Threads_running"), 0)

    agg_sql = (
        "SELECT "
        "COUNT(DISTINCT s.SCHEMA_NAME) AS total_dbs, "
        "COUNT(DISTINCT CASE WHEN LOWER(s.SCHEMA_NAME) NOT IN "
        "('information_schema','mysql','performance_schema','sys') THEN s.SCHEMA_NAME END) AS user_dbs, "
        "COUNT(t.TABLE_NAME) AS total_tables, "
        "ROUND(COALESCE(SUM(t.DATA_LENGTH + t.INDEX_LENGTH), 0) / 1048576, 2) AS total_mb "
        "FROM information_schema.SCHEMATA s "
        "LEFT JOIN information_schema.TABLES t ON t.TABLE_SCHEMA = s.SCHEMA_NAME;"
    )
    agg_res = _exec_mariadb(agg_sql, timeout=15, creds_override=creds)
    agg_row = (agg_res.data.get("rows") or [["0", "0", "0", "0"]])[0] if agg_res.ok else ["0", "0", "0", "0"]

    total_databases = _safe_int(agg_row[0], 0)
    user_databases = _safe_int(agg_row[1], 0)
    total_tables = _safe_int(agg_row[2], 0)
    total_size_mb = round(_safe_float(agg_row[3], 0.0), 2)

    return ActionResult(
        ok=True,
        message=f"MariaDB online ({version}, {total_databases} database, {total_size_mb:.2f} MB).",
        data={
            "online": True,
            "service_state": svc_state,
            "host": creds["host"],
            "port": creds["port"],
            "user": creds["user"],
            "source": creds["source"],
            "hostname": hostname,
            "version": version,
            "uptime_seconds": uptime_seconds,
            "uptime_human": _format_uptime(uptime_seconds),
            "charset": charset,
            "collation": collation,
            "total_databases": total_databases,
            "user_databases": user_databases,
            "total_tables": total_tables,
            "total_size_mb": total_size_mb,
            "threads_connected": threads_connected,
            "threads_running": threads_running,
            "max_connections": max_connections,
        },
    )


# ---------------------------------------------------------------------------
# 2. Database Management
# ---------------------------------------------------------------------------

def list_databases() -> ActionResult:
    """List all accessible databases on local MariaDB (backward-compatible format)."""
    res = _exec_mariadb("SHOW DATABASES;", max_rows=None)
    if not res.ok:
        return res
    dbs = [row[0] for row in res.data.get("rows", []) if row and row[0]]
    return ActionResult(
        ok=True,
        message=f"Ditemukan {len(dbs)} database.",
        data={"databases": dbs},
    )


def list_databases_info() -> ActionResult:
    """List all accessible databases with table count, total size MB, charset, collation, and system flag."""
    sql = (
        "SELECT "
        "s.SCHEMA_NAME, "
        "COUNT(t.TABLE_NAME) AS table_count, "
        "ROUND(COALESCE(SUM(t.DATA_LENGTH + t.INDEX_LENGTH), 0) / 1048576, 2) AS size_mb, "
        "COALESCE(s.DEFAULT_CHARACTER_SET_NAME, '') AS charset, "
        "COALESCE(s.DEFAULT_COLLATION_NAME, '') AS collation "
        "FROM information_schema.SCHEMATA s "
        "LEFT JOIN information_schema.TABLES t ON t.TABLE_SCHEMA = s.SCHEMA_NAME "
        "GROUP BY s.SCHEMA_NAME, s.DEFAULT_CHARACTER_SET_NAME, s.DEFAULT_COLLATION_NAME "
        "ORDER BY s.SCHEMA_NAME ASC;"
    )
    res = _exec_mariadb(sql, max_rows=None)
    if not res.ok:
        return res

    databases: list[dict[str, Any]] = []
    for row in res.data.get("rows") or []:
        name = str(row[0] or "")
        if not name:
            continue
        databases.append(
            {
                "name": name,
                "table_count": _safe_int(row[1], 0),
                "size_mb": round(_safe_float(row[2], 0.0), 2),
                "charset": str(row[3] or ""),
                "collation": str(row[4] or ""),
                "is_system": _is_system_db(name),
            }
        )

    return ActionResult(
        ok=True,
        message=f"Ditemukan {len(databases)} database.",
        data={"databases": databases},
    )


def create_database(
    name: str,
    charset: str = "utf8mb4",
    collation: str = "utf8mb4_unicode_ci",
) -> ActionResult:
    """Create a new database with strict identifier, charset, and collation validation."""
    clean_name, err = _validate_identifier(name, "Nama database", strict_create=True)
    if err or not clean_name:
        return ActionResult(ok=False, error=err)

    if _is_system_db(clean_name):
        return ActionResult(
            ok=False,
            error=f"Nama '{clean_name}' adalah database sistem dan tidak boleh digunakan.",
        )

    clean_charset = str(charset or "utf8mb4").strip()
    clean_collation = str(collation or "utf8mb4_unicode_ci").strip()
    if not _CHARSET_RE.fullmatch(clean_charset):
        return ActionResult(ok=False, error=f"Charset tidak valid: {clean_charset}")
    if not _CHARSET_RE.fullmatch(clean_collation):
        return ActionResult(ok=False, error=f"Collation tidak valid: {clean_collation}")

    sql = (
        f"CREATE DATABASE {_quote_ident(clean_name)} "
        f"CHARACTER SET {clean_charset} COLLATE {clean_collation};"
    )
    res = _exec_mariadb(sql)
    if not res.ok:
        return res

    return ActionResult(
        ok=True,
        message=f"Database '{clean_name}' berhasil dibuat ({clean_charset} / {clean_collation}).",
        data={
            "name": clean_name,
            "charset": clean_charset,
            "collation": clean_collation,
        },
    )


def drop_database(name: str) -> ActionResult:
    """Drop a user database while strictly protecting MariaDB system databases."""
    clean_name, err = _validate_identifier(name, "Nama database")
    if err or not clean_name:
        return ActionResult(ok=False, error=err)

    if _is_system_db(clean_name):
        return ActionResult(
            ok=False,
            error=f"Database sistem '{clean_name}' dilindungi dan tidak boleh dihapus.",
        )

    res = _exec_mariadb(f"DROP DATABASE {_quote_ident(clean_name)};")
    if not res.ok:
        return res

    return ActionResult(
        ok=True,
        message=f"Database '{clean_name}' berhasil dihapus.",
        data={"name": clean_name},
    )


# ---------------------------------------------------------------------------
# 3. Table Explorer & Schema Inspector
# ---------------------------------------------------------------------------

def list_db_tables(db_name: str) -> ActionResult:
    """List all tables inside a given MariaDB database (backward-compatible format)."""
    clean_db = db_name.strip()
    if not clean_db:
        return ActionResult(ok=False, error="Nama database wajib dipilih.")
    valid_db, err = _validate_identifier(clean_db, "Nama database")
    if err or not valid_db:
        return ActionResult(ok=False, error=err)

    res = _exec_mariadb("SHOW TABLES;", db_name=valid_db, max_rows=None)
    if not res.ok:
        return res
    tables = [row[0] for row in res.data.get("rows", []) if row and row[0]]
    return ActionResult(
        ok=True,
        message=f"Ditemukan {len(tables)} tabel di '{valid_db}'.",
        data={"database": valid_db, "tables": tables},
    )


def list_tables_info(db_name: str) -> ActionResult:
    """List all tables in a database with engine, estimated rows, data/index size MB, and update time."""
    clean_db, err = _validate_identifier(db_name, "Nama database")
    if err or not clean_db:
        return ActionResult(ok=False, error=err)

    sql = (
        "SELECT "
        "TABLE_NAME, "
        "COALESCE(TABLE_TYPE, '') AS table_type, "
        "COALESCE(ENGINE, '') AS engine, "
        "COALESCE(TABLE_ROWS, 0) AS est_rows, "
        "ROUND(COALESCE(DATA_LENGTH, 0) / 1048576, 3) AS data_mb, "
        "ROUND(COALESCE(INDEX_LENGTH, 0) / 1048576, 3) AS index_mb, "
        "ROUND(COALESCE(DATA_LENGTH + INDEX_LENGTH, 0) / 1048576, 3) AS total_mb, "
        "DATE_FORMAT(UPDATE_TIME, '%Y-%m-%d %H:%i:%s') AS update_time, "
        "COALESCE(TABLE_COLLATION, '') AS collation "
        "FROM information_schema.TABLES "
        f"WHERE TABLE_SCHEMA = {_quote_sql_str(clean_db)} "
        "ORDER BY TABLE_NAME ASC;"
    )
    res = _exec_mariadb(sql, max_rows=None)
    if not res.ok:
        return res

    tables: list[dict[str, Any]] = []
    for row in res.data.get("rows") or []:
        tname = str(row[0] or "")
        if not tname:
            continue
        tables.append(
            {
                "name": tname,
                "table_type": str(row[1] or ""),
                "engine": str(row[2] or ""),
                "estimated_rows": _safe_int(row[3], 0),
                "data_size_mb": round(_safe_float(row[4], 0.0), 3),
                "index_size_mb": round(_safe_float(row[5], 0.0), 3),
                "total_size_mb": round(_safe_float(row[6], 0.0), 3),
                "update_time": str(row[7]) if row[7] else None,
                "collation": str(row[8] or ""),
            }
        )

    return ActionResult(
        ok=True,
        message=f"Ditemukan {len(tables)} tabel di '{clean_db}'.",
        data={"database": clean_db, "tables": tables},
    )


def describe_table(db_name: str, table_name: str) -> ActionResult:
    """Inspect column schema of a table via SHOW FULL COLUMNS."""
    clean_db, err = _validate_identifier(db_name, "Nama database")
    if err or not clean_db:
        return ActionResult(ok=False, error=err)
    clean_tbl, err = _validate_identifier(table_name, "Nama tabel")
    if err or not clean_tbl:
        return ActionResult(ok=False, error=err)

    sql = f"SHOW FULL COLUMNS FROM {_quote_ident(clean_db)}.{_quote_ident(clean_tbl)};"
    res = _exec_mariadb(sql, max_rows=None)
    if not res.ok:
        return res

    columns: list[dict[str, Any]] = []
    for row in res.data.get("rows") or []:
        # Field, Type, Collation, Null, Key, Default, Extra, Privileges, Comment
        columns.append(
            {
                "name": str(row[0] or ""),
                "type": str(row[1] or ""),
                "collation": row[2] if len(row) > 2 else None,
                "nullable": (str(row[3] or "").upper() == "YES") if len(row) > 3 else False,
                "key": str(row[4] or "") if len(row) > 4 else "",
                "default": row[5] if len(row) > 5 else None,
                "extra": str(row[6] or "") if len(row) > 6 else "",
                "comment": str(row[8] or "") if len(row) > 8 else "",
            }
        )

    return ActionResult(
        ok=True,
        message=f"Tabel '{clean_tbl}' memiliki {len(columns)} kolom.",
        data={"database": clean_db, "table": clean_tbl, "columns": columns},
    )


def get_table_indexes(db_name: str, table_name: str) -> ActionResult:
    """Inspect indexes of a table via SHOW INDEX."""
    clean_db, err = _validate_identifier(db_name, "Nama database")
    if err or not clean_db:
        return ActionResult(ok=False, error=err)
    clean_tbl, err = _validate_identifier(table_name, "Nama tabel")
    if err or not clean_tbl:
        return ActionResult(ok=False, error=err)

    sql = f"SHOW INDEX FROM {_quote_ident(clean_db)}.{_quote_ident(clean_tbl)};"
    res = _exec_mariadb(sql, max_rows=None)
    if not res.ok:
        return res

    col_names = [c.lower() for c in (res.data.get("columns") or [])]

    def _idx(col_key: str, fallback: int) -> int:
        try:
            return col_names.index(col_key)
        except ValueError:
            return fallback

    i_non_unique = _idx("non_unique", 1)
    i_key_name = _idx("key_name", 2)
    i_seq = _idx("seq_in_index", 3)
    i_col = _idx("column_name", 4)
    i_card = _idx("cardinality", 6)
    i_null = _idx("null", 9)
    i_type = _idx("index_type", 10)
    i_comment = _idx("index_comment", 12)

    indexes: list[dict[str, Any]] = []
    for row in res.data.get("rows") or []:
        def _at(pos: int) -> Any:
            return row[pos] if pos < len(row) else None

        card_raw = _at(i_card)
        indexes.append(
            {
                "name": str(_at(i_key_name) or ""),
                "column": str(_at(i_col) or ""),
                "unique": _safe_int(_at(i_non_unique), 1) == 0,
                "seq_in_index": _safe_int(_at(i_seq), 1),
                "cardinality": _safe_int(card_raw) if card_raw is not None else None,
                "nullable": str(_at(i_null) or "").upper() == "YES",
                "index_type": str(_at(i_type) or ""),
                "comment": str(_at(i_comment) or ""),
            }
        )

    return ActionResult(
        ok=True,
        message=f"Ditemukan {len(indexes)} entri index pada '{clean_tbl}'.",
        data={"database": clean_db, "table": clean_tbl, "indexes": indexes},
    )


def get_table_ddl(db_name: str, table_name: str) -> ActionResult:
    """Return CREATE TABLE / CREATE VIEW DDL statement via SHOW CREATE TABLE."""
    clean_db, err = _validate_identifier(db_name, "Nama database")
    if err or not clean_db:
        return ActionResult(ok=False, error=err)
    clean_tbl, err = _validate_identifier(table_name, "Nama tabel")
    if err or not clean_tbl:
        return ActionResult(ok=False, error=err)

    sql = f"SHOW CREATE TABLE {_quote_ident(clean_db)}.{_quote_ident(clean_tbl)};"
    res = _exec_mariadb(sql, max_rows=5)
    if not res.ok:
        return res

    rows = res.data.get("rows") or []
    ddl = str(rows[0][1] or "") if rows and len(rows[0]) > 1 else ""
    return ActionResult(
        ok=True,
        message=f"DDL tabel '{clean_tbl}' berhasil diambil.",
        data={"database": clean_db, "table": clean_tbl, "ddl": ddl},
    )


def preview_table_rows(
    db_name: str,
    table_name: str,
    limit: int = 50,
    offset: int = 0,
    search: str = "",
    order_by: str | None = None,
    order_dir: str = "ASC",
) -> ActionResult:
    """Browse table rows with pagination, full-row search, and validated column sorting."""
    clean_db, err = _validate_identifier(db_name, "Nama database")
    if err or not clean_db:
        return ActionResult(ok=False, error=err)
    clean_tbl, err = _validate_identifier(table_name, "Nama tabel")
    if err or not clean_tbl:
        return ActionResult(ok=False, error=err)

    try:
        clean_limit = max(1, min(int(limit), _MAX_PREVIEW_LIMIT))
    except (TypeError, ValueError):
        clean_limit = 50
    try:
        clean_offset = max(0, int(offset))
    except (TypeError, ValueError):
        clean_offset = 0

    clean_dir = "DESC" if str(order_dir or "ASC").strip().upper() == "DESC" else "ASC"
    clean_search = str(search or "").strip()
    clean_order_by = str(order_by or "").strip() or None

    # Fetch table columns to validate order_by, build safe search predicates, and provide headers if empty
    desc_res = describe_table(clean_db, clean_tbl)
    if not desc_res.ok:
        return desc_res

    table_cols = [c["name"] for c in desc_res.data.get("columns", []) if c.get("name")]
    if clean_order_by is not None:
        if clean_order_by not in table_cols:
            return ActionResult(
                ok=False,
                error=f"Kolom urutan '{clean_order_by}' tidak ditemukan di tabel '{clean_tbl}'.",
            )

    fq_table = f"{_quote_ident(clean_db)}.{_quote_ident(clean_tbl)}"
    where_clause = ""
    if clean_search and table_cols:
        like_lit = _quote_sql_str(f"%{_escape_like(clean_search)}%")
        predicates = [f"CAST({_quote_ident(col)} AS CHAR) LIKE {like_lit}" for col in table_cols]
        where_clause = " WHERE " + " OR ".join(predicates)

    order_clause = ""
    if clean_order_by:
        order_clause = f" ORDER BY {_quote_ident(clean_order_by)} {clean_dir}"

    count_res = _exec_mariadb(f"SELECT COUNT(*) FROM {fq_table}{where_clause};", max_rows=5)
    if not count_res.ok:
        return count_res
    count_rows = count_res.data.get("rows") or []
    total_rows = _safe_int(count_rows[0][0], 0) if count_rows and count_rows[0] else 0

    data_sql = f"SELECT * FROM {fq_table}{where_clause}{order_clause} LIMIT {clean_limit} OFFSET {clean_offset};"
    data_res = _exec_mariadb(data_sql, max_rows=clean_limit)
    if not data_res.ok:
        return data_res

    columns = data_res.data.get("columns") or table_cols
    rows = data_res.data.get("rows") or []
    elapsed_ms = float(data_res.data.get("elapsed_ms", 0.0))

    return ActionResult(
        ok=True,
        message=f"Menampilkan {len(rows)} dari {total_rows} baris pada '{clean_tbl}'.",
        data={
            "database": clean_db,
            "table": clean_tbl,
            "columns": columns,
            "rows": rows,
            "row_count": len(rows),
            "total_rows": total_rows,
            "limit": clean_limit,
            "offset": clean_offset,
            "search": clean_search,
            "order_by": clean_order_by,
            "order_dir": clean_dir,
            "elapsed_ms": elapsed_ms,
        },
    )


def truncate_table(db_name: str, table_name: str) -> ActionResult:
    """Truncate all rows in a user table (protected against system databases)."""
    clean_db, err = _validate_identifier(db_name, "Nama database")
    if err or not clean_db:
        return ActionResult(ok=False, error=err)
    if _is_system_db(clean_db):
        return ActionResult(
            ok=False,
            error=f"Operasi truncate ditolak pada database sistem '{clean_db}'.",
        )
    clean_tbl, err = _validate_identifier(table_name, "Nama tabel")
    if err or not clean_tbl:
        return ActionResult(ok=False, error=err)

    res = _exec_mariadb(f"TRUNCATE TABLE {_quote_ident(clean_db)}.{_quote_ident(clean_tbl)};")
    if not res.ok:
        return res

    return ActionResult(
        ok=True,
        message=f"Tabel '{clean_db}.{clean_tbl}' berhasil dikosongkan (TRUNCATE).",
        data={"database": clean_db, "table": clean_tbl},
    )


def drop_table(db_name: str, table_name: str) -> ActionResult:
    """Drop a table from a user database (protected against system databases)."""
    clean_db, err = _validate_identifier(db_name, "Nama database")
    if err or not clean_db:
        return ActionResult(ok=False, error=err)
    if _is_system_db(clean_db):
        return ActionResult(
            ok=False,
            error=f"Operasi drop tabel ditolak pada database sistem '{clean_db}'.",
        )
    clean_tbl, err = _validate_identifier(table_name, "Nama tabel")
    if err or not clean_tbl:
        return ActionResult(ok=False, error=err)

    res = _exec_mariadb(f"DROP TABLE {_quote_ident(clean_db)}.{_quote_ident(clean_tbl)};")
    if not res.ok:
        return res

    return ActionResult(
        ok=True,
        message=f"Tabel '{clean_db}.{clean_tbl}' berhasil dihapus (DROP).",
        data={"database": clean_db, "table": clean_tbl},
    )


# ---------------------------------------------------------------------------
# 4. Import & Export (.sql & .csv)
# ---------------------------------------------------------------------------

def export_database_sql(db_name: str, output_path: str | Path) -> ActionResult:
    """Export a full database dump to a .sql file using mariadb-dump/mysqldump."""
    clean_db, err = _validate_identifier(db_name, "Nama database")
    if err or not clean_db:
        return ActionResult(ok=False, error=err)

    out_str = str(output_path or "").strip()
    if not out_str:
        return ActionResult(ok=False, error="Path file output wajib diisi.")

    creds = get_db_credentials()
    inactive_err = _check_local_service_ready(creds)
    if inactive_err:
        return ActionResult(ok=False, error=inactive_err)

    dump_cli = _find_dump_cli()
    if not dump_cli:
        return ActionResult(ok=False, error="CLI 'mariadb-dump' / 'mysqldump' tidak ditemukan di sistem.")

    out_path = Path(out_str).expanduser()
    try:
        out_path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return ActionResult(ok=False, error=f"Gagal membuat folder tujuan: {exc}")

    cmd = [
        dump_cli,
        "--single-transaction",
        "--routines",
        "--triggers",
        "--default-character-set=utf8mb4",
        f"--host={creds['host']}",
        f"--port={creds['port']}",
        f"--user={creds['user']}",
        clean_db,
    ]
    env = _build_cli_env(creds.get("password"))
    tmp_path = out_path.with_name(f".{out_path.name}.tmp")
    t0 = time.perf_counter()

    try:
        with tmp_path.open("wb") as out_fp:
            proc = subprocess.run(
                cmd,
                stdout=out_fp,
                stderr=subprocess.PIPE,
                env=env,
                timeout=300,
            )
    except subprocess.TimeoutExpired:
        tmp_path.unlink(missing_ok=True)
        return ActionResult(ok=False, error="Export SQL melebihi batas waktu (timeout 300s).")
    except OSError as exc:
        tmp_path.unlink(missing_ok=True)
        return ActionResult(ok=False, error=f"Gagal menjalankan export SQL: {exc}")

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    if proc.returncode != 0:
        tmp_path.unlink(missing_ok=True)
        err_text = proc.stderr.decode("utf-8", errors="replace").strip()
        return ActionResult(
            ok=False,
            error=err_text or f"Gagal mengekspor database '{clean_db}'.",
            data={"elapsed_ms": elapsed_ms},
        )

    try:
        os.replace(tmp_path, out_path)
        size_bytes = out_path.stat().st_size
    except OSError as exc:
        tmp_path.unlink(missing_ok=True)
        return ActionResult(ok=False, error=f"Gagal menyimpan file export: {exc}")

    return ActionResult(
        ok=True,
        message=f"Database '{clean_db}' berhasil diekspor ke {out_path} ({size_bytes:,} bytes).",
        data={
            "database": clean_db,
            "path": str(out_path),
            "size_bytes": size_bytes,
            "elapsed_ms": elapsed_ms,
        },
    )


def import_sql_file(db_name: str, sql_path: str | Path) -> ActionResult:
    """Import a .sql file by streaming directly into mariadb stdin (safe for large dumps)."""
    clean_db = str(db_name or "").strip()
    if clean_db:
        valid_db, err = _validate_identifier(clean_db, "Nama database")
        if err or not valid_db:
            return ActionResult(ok=False, error=err)
        if _is_system_db(valid_db):
            return ActionResult(
                ok=False,
                error=f"Import langsung ke database sistem '{valid_db}' tidak diizinkan.",
            )
        clean_db = valid_db

    src_str = str(sql_path or "").strip()
    if not src_str:
        return ActionResult(ok=False, error="Path file SQL wajib diisi.")
    src_path = Path(src_str).expanduser()
    if not src_path.is_file():
        return ActionResult(ok=False, error=f"File SQL tidak ditemukan: {src_path}")

    creds = get_db_credentials()
    inactive_err = _check_local_service_ready(creds)
    if inactive_err:
        return ActionResult(ok=False, error=inactive_err)

    cli = _find_mariadb_cli()
    if not cli:
        return ActionResult(ok=False, error="Client CLI 'mariadb' / 'mysql' tidak ditemukan di sistem.")

    cmd = _build_base_cli_args(cli, creds, batch=False)
    if clean_db:
        cmd.append(clean_db)

    env = _build_cli_env(creds.get("password"))
    size_bytes = src_path.stat().st_size
    t0 = time.perf_counter()

    try:
        with src_path.open("rb") as in_fp:
            proc = subprocess.run(
                cmd,
                stdin=in_fp,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
                timeout=300,
            )
    except subprocess.TimeoutExpired:
        return ActionResult(ok=False, error="Import SQL melebihi batas waktu (timeout 300s).")
    except OSError as exc:
        return ActionResult(ok=False, error=f"Gagal membaca file SQL: {exc}")

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    if proc.returncode != 0:
        err_text = proc.stderr.decode("utf-8", errors="replace").strip()
        out_text = proc.stdout.decode("utf-8", errors="replace").strip()
        return ActionResult(
            ok=False,
            error=err_text or out_text or "Gagal mengimpor file SQL.",
            data={"elapsed_ms": elapsed_ms},
        )

    target_label = f"ke database '{clean_db}'" if clean_db else "ke server MariaDB"
    return ActionResult(
        ok=True,
        message=f"File '{src_path.name}' berhasil diimpor {target_label} ({elapsed_ms:.1f} ms).",
        data={
            "database": clean_db,
            "path": str(src_path),
            "size_bytes": size_bytes,
            "elapsed_ms": elapsed_ms,
        },
    )


def export_rows_csv(
    columns: list[str],
    rows: list[list[Any]],
    output_path: str | Path,
) -> ActionResult:
    """Export an in-memory result set (columns + rows) to a UTF-8 CSV file."""
    out_str = str(output_path or "").strip()
    if not out_str:
        return ActionResult(ok=False, error="Path file CSV wajib diisi.")

    out_path = Path(out_str).expanduser()
    try:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with out_path.open("w", encoding="utf-8", newline="") as fp:
            writer = csv.writer(fp)
            if columns:
                writer.writerow([str(c) for c in columns])
            for row in rows:
                writer.writerow(["" if cell is None else str(cell) for cell in row])
        size_bytes = out_path.stat().st_size
    except OSError as exc:
        return ActionResult(ok=False, error=f"Gagal menulis file CSV: {exc}")

    return ActionResult(
        ok=True,
        message=f"{len(rows)} baris berhasil diekspor ke {out_path}.",
        data={
            "path": str(out_path),
            "row_count": len(rows),
            "column_count": len(columns),
            "size_bytes": size_bytes,
        },
    )


def export_table_csv(
    db_name: str,
    table_name: str,
    output_path: str | Path,
) -> ActionResult:
    """Stream all rows of a MariaDB table directly into a UTF-8 CSV file."""
    clean_db, err = _validate_identifier(db_name, "Nama database")
    if err or not clean_db:
        return ActionResult(ok=False, error=err)
    clean_tbl, err = _validate_identifier(table_name, "Nama tabel")
    if err or not clean_tbl:
        return ActionResult(ok=False, error=err)

    out_str = str(output_path or "").strip()
    if not out_str:
        return ActionResult(ok=False, error="Path file CSV wajib diisi.")

    creds = get_db_credentials()
    inactive_err = _check_local_service_ready(creds)
    if inactive_err:
        return ActionResult(ok=False, error=inactive_err)

    cli = _find_mariadb_cli()
    if not cli:
        return ActionResult(ok=False, error="Client CLI 'mariadb' / 'mysql' tidak ditemukan di sistem.")

    out_path = Path(out_str).expanduser()
    try:
        out_path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return ActionResult(ok=False, error=f"Gagal membuat folder tujuan: {exc}")

    sql = f"SELECT * FROM {_quote_ident(clean_db)}.{_quote_ident(clean_tbl)};"
    cmd = _build_base_cli_args(cli, creds, batch=True)
    cmd.extend(["--quick", "-e", sql])
    env = _build_cli_env(creds.get("password"))

    tmp_path = out_path.with_name(f".{out_path.name}.tmp")
    t0 = time.perf_counter()
    columns: list[str] = []
    row_count = 0

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
        )
        assert proc.stdout is not None
        assert proc.stderr is not None

        with tmp_path.open("w", encoding="utf-8", newline="") as fp:
            writer = csv.writer(fp)
            first_line = True
            for raw_line in proc.stdout:
                line = raw_line.rstrip("\r\n")
                if first_line:
                    first_line = False
                    columns = [_unescape_tsv_cell(c) or "" for c in line.split("\t")]
                    writer.writerow(columns)
                else:
                    cells = [_unescape_tsv_cell(c) for c in line.split("\t")]
                    writer.writerow(["" if c is None else c for c in cells])
                    row_count += 1

        stderr_text = proc.stderr.read().strip()
        rc = proc.wait(timeout=300)
    except subprocess.TimeoutExpired:
        proc.kill()
        tmp_path.unlink(missing_ok=True)
        return ActionResult(ok=False, error="Export CSV melebihi batas waktu (timeout 300s).")
    except OSError as exc:
        tmp_path.unlink(missing_ok=True)
        return ActionResult(ok=False, error=f"Gagal mengekspor tabel ke CSV: {exc}")

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    if rc != 0:
        tmp_path.unlink(missing_ok=True)
        return ActionResult(
            ok=False,
            error=stderr_text or f"Gagal mengekspor tabel '{clean_db}.{clean_tbl}'.",
            data={"elapsed_ms": elapsed_ms},
        )

    # Empty table produces no stdout in mariadb --batch: write schema headers so CSV is still valid
    if not columns:
        desc_res = describe_table(clean_db, clean_tbl)
        if desc_res.ok:
            columns = [c["name"] for c in desc_res.data.get("columns", []) if c.get("name")]
            try:
                with tmp_path.open("w", encoding="utf-8", newline="") as fp:
                    csv.writer(fp).writerow(columns)
            except OSError as exc:
                tmp_path.unlink(missing_ok=True)
                return ActionResult(ok=False, error=f"Gagal menulis header CSV: {exc}")

    try:
        os.replace(tmp_path, out_path)
        size_bytes = out_path.stat().st_size
    except OSError as exc:
        tmp_path.unlink(missing_ok=True)
        return ActionResult(ok=False, error=f"Gagal menyimpan file CSV: {exc}")

    return ActionResult(
        ok=True,
        message=f"Tabel '{clean_tbl}' ({row_count} baris) berhasil diekspor ke {out_path}.",
        data={
            "database": clean_db,
            "table": clean_tbl,
            "path": str(out_path),
            "row_count": row_count,
            "column_count": len(columns),
            "size_bytes": size_bytes,
            "elapsed_ms": elapsed_ms,
        },
    )


# ---------------------------------------------------------------------------
# 5. Query History, Saved Snippets & SQL Runner
# ---------------------------------------------------------------------------

def _load_queries_store() -> dict[str, list[dict[str, Any]]]:
    if not DB_QUERIES_FILE.exists():
        return {"history": [], "snippets": []}
    try:
        raw = json.loads(DB_QUERIES_FILE.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return {"history": [], "snippets": []}
        history = raw.get("history") if isinstance(raw.get("history"), list) else []
        snippets = raw.get("snippets") if isinstance(raw.get("snippets"), list) else []
        return {
            "history": [item for item in history if isinstance(item, dict)],
            "snippets": [item for item in snippets if isinstance(item, dict)],
        }
    except (OSError, json.JSONDecodeError):
        return {"history": [], "snippets": []}


def _save_queries_store(store: dict[str, list[dict[str, Any]]]) -> None:
    ensure_runtime_dirs()
    tmp = DB_QUERIES_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(store, indent=2, ensure_ascii=False), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, DB_QUERIES_FILE)
    os.chmod(DB_QUERIES_FILE, 0o600)


def list_query_history() -> list[dict[str, Any]]:
    """Return recent SQL query history entries (newest first, up to 50)."""
    return _load_queries_store()["history"][:_MAX_HISTORY_ENTRIES]


def add_query_history(
    db_name: str,
    sql: str,
    ok: bool,
    elapsed_ms: float = 0.0,
    row_count: int = 0,
) -> dict[str, Any]:
    """Append a query execution entry to local history (capped at 50 newest entries)."""
    entry: dict[str, Any] = {
        "id": uuid.uuid4().hex[:12],
        "db_name": str(db_name or "").strip(),
        "sql": str(sql or "").strip(),
        "ok": bool(ok),
        "elapsed_ms": round(float(elapsed_ms or 0.0), 2),
        "row_count": int(row_count or 0),
        "executed_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    store = _load_queries_store()
    history = [entry] + store["history"]
    store["history"] = history[:_MAX_HISTORY_ENTRIES]
    _save_queries_store(store)
    return entry


def clear_query_history() -> ActionResult:
    """Clear all stored SQL query history entries (keeps saved snippets)."""
    store = _load_queries_store()
    removed = len(store["history"])
    store["history"] = []
    _save_queries_store(store)
    return ActionResult(
        ok=True,
        message=f"Riwayat query dibersihkan ({removed} entri dihapus).",
        data={"removed": removed},
    )


def list_saved_queries() -> list[dict[str, Any]]:
    """Return all user-saved SQL snippets."""
    return _load_queries_store()["snippets"]


def save_query_snippet(name: str, sql: str, db_name: str = "") -> ActionResult:
    """Save a reusable SQL snippet to ~/.config/devpanel/db_queries.json."""
    clean_name = str(name or "").strip()
    clean_sql = str(sql or "").strip()
    clean_db = str(db_name or "").strip()

    if not clean_name:
        return ActionResult(ok=False, error="Nama snippet wajib diisi.")
    if not clean_sql:
        return ActionResult(ok=False, error="Query SQL snippet tidak boleh kosong.")

    now_iso = datetime.now().astimezone().isoformat(timespec="seconds")
    snippet: dict[str, Any] = {
        "id": uuid.uuid4().hex[:12],
        "name": clean_name,
        "sql": clean_sql,
        "db_name": clean_db,
        "created_at": now_iso,
        "updated_at": now_iso,
    }
    store = _load_queries_store()
    store["snippets"].insert(0, snippet)
    _save_queries_store(store)
    return ActionResult(
        ok=True,
        message=f"Snippet '{clean_name}' berhasil disimpan.",
        data={"snippet": snippet},
    )


def delete_saved_query(snippet_id: str) -> ActionResult:
    """Delete a saved SQL snippet by its id."""
    clean_id = str(snippet_id or "").strip()
    if not clean_id:
        return ActionResult(ok=False, error="ID snippet wajib diisi.")

    store = _load_queries_store()
    before = store["snippets"]
    after = [s for s in before if str(s.get("id", "")) != clean_id]
    if len(after) == len(before):
        return ActionResult(ok=False, error=f"Snippet dengan ID '{clean_id}' tidak ditemukan.")

    store["snippets"] = after
    _save_queries_store(store)
    return ActionResult(
        ok=True,
        message="Snippet berhasil dihapus.",
        data={"id": clean_id},
    )


def run_sql_query(
    db_name: str,
    sql: str,
    *,
    record_history: bool = True,
) -> ActionResult:
    """Run an arbitrary SQL query and return columns, rows, row_count, truncated, and elapsed_ms."""
    query = sql.strip()
    if not query:
        return ActionResult(ok=False, error="Query SQL tidak boleh kosong.")

    clean_db = db_name.strip()
    if clean_db:
        valid_db, err = _validate_identifier(clean_db, "Nama database")
        if err or not valid_db:
            return ActionResult(ok=False, error=err)
        clean_db = valid_db

    res = _exec_mariadb(query, db_name=clean_db)
    elapsed_ms = float(res.data.get("elapsed_ms", 0.0))
    row_count = int(res.data.get("row_count", 0))
    res.data.setdefault("elapsed_ms", elapsed_ms)
    res.data.setdefault("row_count", row_count)

    if record_history:
        try:
            add_query_history(clean_db, query, res.ok, elapsed_ms=elapsed_ms, row_count=row_count)
        except OSError:
            pass

    return res
