"""DevPanel — Universal local development service control panel."""

from __future__ import annotations

from pathlib import Path

APP_NAME = "DevPanel"
APP_SLUG = "devpanel"
VERSION = "1.0.0"

PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = PACKAGE_DIR.parent
SERVICES_FILE = PROJECT_DIR / "services.json"
ASSETS_DIR = PROJECT_DIR / "assets"

# Legacy WP Local path (read-only fallback for default DB credentials & optional apache conf)
LEGACY_WP_DIR = Path("/home/adttsonaisse/Projects/wp-local")
LEGACY_WP_CONFIG = LEGACY_WP_DIR / "config.json"

# User configuration and runtime state paths
CONFIG_DIR = Path.home() / ".config" / APP_SLUG
USER_CONFIG_FILE = CONFIG_DIR / "config.json"

STATE_DIR = Path.home() / ".local" / "state" / APP_SLUG
RUN_DIR = STATE_DIR / "run"
LOG_DIR = STATE_DIR / "logs"


def ensure_runtime_dirs() -> None:
    """Ensure DevPanel config, run-state, and log directories exist."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
