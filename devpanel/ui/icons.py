"""Crisp Lucide-style SVG icon helpers for DevPanel."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PyQt6.QtCore import QByteArray, QRectF, Qt
from PyQt6.QtGui import QIcon, QPainter, QPixmap
from PyQt6.QtSvg import QSvgRenderer

_UI_ASSETS_DIR = Path(__file__).resolve().parent / "assets"

# Clean 24x24 viewBox stroke icons (1.75px stroke, round caps/joins)
_ICON_PATHS: dict[str, str] = {
    "layers": (
        '<path d="m12.83 2.18a2 2 0 0 0-1.66 0L2.6 6.08a1 1 0 0 0 0 1.83l8.58 3.91a2 2 0 0 0 1.66 0l8.58-3.9a1 1 0 0 0 0-1.83Z"/>'
        '<path d="m22 12.65-9.17 4.16a2 2 0 0 1-1.66 0L2 12.65"/>'
        '<path d="m22 17.65-9.17 4.16a2 2 0 0 1-1.66 0L2 17.65"/>'
    ),
    "server": (
        '<rect width="20" height="8" x="2" y="2" rx="2" ry="2"/>'
        '<rect width="20" height="8" x="2" y="14" rx="2" ry="2"/>'
        '<line x1="6" x2="6.01" y1="6" y2="6"/>'
        '<line x1="6" x2="6.01" y1="18" y2="18"/>'
    ),
    "terminal": (
        '<polyline points="4 17 10 11 4 5"/>'
        '<line x1="12" x2="20" y1="19" y2="19"/>'
    ),
    "database": (
        '<ellipse cx="12" cy="5" rx="9" ry="3"/>'
        '<path d="M3 5V19A9 3 0 0 0 21 19V5"/>'
        '<path d="M3 12A9 3 0 0 0 21 12"/>'
    ),
    "play": (
        '<polygon points="6 4 20 12 6 20 6 4" fill="currentColor" stroke="none"/>'
    ),
    "square": (
        '<rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor" stroke="none"/>'
    ),
    "rotate-cw": (
        '<path d="M21 12a9 9 0 1 1-2.64-6.36"/>'
        '<path d="M21 3v6h-6"/>'
    ),
    "refresh": (
        '<path d="M21 12a9 9 0 0 0-9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/>'
        '<path d="M3 3v5h5"/>'
        '<path d="M3 12a9 9 0 0 0 9 9 9.75 9.75 0 0 0 6.74-2.74L21 16"/>'
        '<path d="M16 16h5v5"/>'
    ),
    "plus": (
        '<path d="M12 5v14"/>'
        '<path d="M5 12h14"/>'
    ),
    "more": (
        '<circle cx="12" cy="12" r="1.4" fill="currentColor" stroke="none"/>'
        '<circle cx="19" cy="12" r="1.4" fill="currentColor" stroke="none"/>'
        '<circle cx="5" cy="12" r="1.4" fill="currentColor" stroke="none"/>'
    ),
    "copy": (
        '<rect width="13" height="13" x="9" y="9" rx="2" ry="2"/>'
        '<path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>'
    ),
    "check": (
        '<polyline points="20 6 9 17 4 12"/>'
    ),
    "external-link": (
        '<path d="M15 3h6v6"/>'
        '<path d="M10 14 21 3"/>'
        '<path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>'
    ),
    "globe": (
        '<circle cx="12" cy="12" r="9"/>'
        '<path d="M3.6 9h16.8"/>'
        '<path d="M3.6 15h16.8"/>'
        '<path d="M11.5 3a17 17 0 0 0 0 18"/>'
        '<path d="M12.5 3a17 17 0 0 1 0 18"/>'
    ),
    "link": (
        '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/>'
        '<path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>'
    ),
    "chevron-up": (
        '<path d="m18 15-6-6-6 6"/>'
    ),
    "chevron-down": (
        '<path d="m6 9 6 6 6-6"/>'
    ),
    "sliders": (
        '<line x1="21" x2="14" y1="4" y2="4"/>'
        '<line x1="10" x2="3" y1="4" y2="4"/>'
        '<line x1="21" x2="12" y1="12" y2="12"/>'
        '<line x1="8" x2="3" y1="12" y2="12"/>'
        '<line x1="21" x2="16" y1="20" y2="20"/>'
        '<line x1="12" x2="3" y1="20" y2="20"/>'
        '<line x1="14" x2="14" y1="2" y2="6"/>'
        '<line x1="8" x2="8" y1="10" y2="14"/>'
        '<line x1="16" x2="16" y1="18" y2="22"/>'
    ),
    "alert": (
        '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/>'
        '<path d="M12 9v4"/>'
        '<path d="M12 17h.01"/>'
    ),
    "download": (
        '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>'
        '<polyline points="7 10 12 15 17 10"/>'
        '<line x1="12" x2="12" y1="15" y2="3"/>'
    ),
    "folder": (
        '<path d="M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z"/>'
    ),
    "trash": (
        '<path d="M3 6h18"/>'
        '<path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/>'
        '<path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/>'
    ),
    "table": (
        '<path d="M12 3v18"/>'
        '<rect width="18" height="18" x="3" y="3" rx="2"/>'
        '<path d="M3 9h18"/>'
        '<path d="M3 15h18"/>'
    ),
    "activity": (
        '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>'
    ),
    "switch": (
        '<path d="m17 2 4 4-4 4"/>'
        '<path d="M3 11v-1a4 4 0 0 1 4-4h14"/>'
        '<path d="m7 22-4-4 4-4"/>'
        '<path d="M21 13v1a4 4 0 0 1-4 4H3"/>'
    ),
}


def build_svg_markup(name: str, color: str = "#a1a1aa", stroke_width: float = 1.85) -> str:
    body = _ICON_PATHS.get(name, _ICON_PATHS["layers"]).replace("currentColor", color)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
        f'fill="none" stroke="{color}" stroke-width="{stroke_width}" '
        f'stroke-linecap="round" stroke-linejoin="round">{body}</svg>'
    )


@lru_cache(maxsize=256)
def svg_pixmap(name: str, color: str = "#a1a1aa", size: int = 16, stroke_width: float = 1.85) -> QPixmap:
    svg_bytes = QByteArray(build_svg_markup(name, color=color, stroke_width=stroke_width).encode("utf-8"))
    renderer = QSvgRenderer(svg_bytes)
    scale = 2
    pm = QPixmap(size * scale, size * scale)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    renderer.render(painter, QRectF(0, 0, size * scale, size * scale))
    painter.end()
    pm.setDevicePixelRatio(float(scale))
    return pm


@lru_cache(maxsize=256)
def svg_icon(name: str, color: str = "#a1a1aa", size: int = 16, stroke_width: float = 1.85) -> QIcon:
    return QIcon(svg_pixmap(name, color=color, size=size, stroke_width=stroke_width))


def ensure_qss_svg_assets() -> dict[str, str]:
    """Write small static SVG assets used by Qt QSS (combo chevron & checkbox tick)."""
    _UI_ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    specs = {
        "chevron_down": ("chevron-down", "#8b8b96", 2.0),
        "chevron_up": ("chevron-up", "#8b8b96", 2.0),
        "check_dark": ("check", "#111113", 2.8),
    }
    paths: dict[str, str] = {}
    for key, (icon_name, color, stroke) in specs.items():
        path = _UI_ASSETS_DIR / f"{key}.svg"
        content = build_svg_markup(icon_name, color=color, stroke_width=stroke)
        if not path.exists() or path.read_text(encoding="utf-8") != content:
            path.write_text(content, encoding="utf-8")
        paths[key] = path.as_posix()
    return paths
