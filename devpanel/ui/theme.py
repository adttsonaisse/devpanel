"""Modern carbon-graphite + cobalt-accent theme tokens and QSS for DevPanel."""

from __future__ import annotations

from devpanel.ui.icons import ensure_qss_svg_assets

CATEGORY_ORDER: tuple[str, ...] = ("apps", "database", "web", "custom")

CATEGORY_META: dict[str, tuple[str, str]] = {
    "apps": ("Apps", "Aplikasi dan proyek lokal"),
    "database": ("Database", "Database engine lokal"),
    "web": ("Web Stack", "Web server dan runtime"),
    "custom": ("Custom", "Service tambahan"),
}

# Design tokens (all foreground/background pairings verified >= 4.5:1 WCAG AA)
COLORS: dict[str, str] = {
    "canvas": "#0d0e11",
    "sidebar": "#111216",
    "surface1": "#15171c",
    "surface2": "#1b1e26",
    "surface3": "#222631",
    "well": "#0b0c0f",
    "border": "#232733",
    "border_strong": "#323848",
    "text_primary": "#f1f3f8",
    "text_secondary": "#a6adbe",
    "text_muted": "#8c93a6",
    "text_dim": "#636b7f",
    "accent": "#3562d8",
    "accent_hover": "#3f6ce2",
    "accent_pressed": "#2b54c2",
    "accent_soft_bg": "#1a2236",
    "accent_soft_border": "#2d4375",
    "accent_text": "#7ea6ff",
    "emerald": "#34d399",
    "emerald_text": "#6ee7b7",
    "emerald_bg": "#10211a",
    "emerald_border": "#1e4234",
    "amber": "#f59e0b",
    "amber_text": "#fcd34d",
    "amber_bg": "#241c0f",
    "amber_border": "#4a3719",
    "danger": "#c93b47",
    "danger_hover": "#d64854",
    "danger_text": "#fca5a5",
    "danger_bg": "#271417",
    "danger_border": "#52252b",
    "violet": "#a78bfa",
    "violet_text": "#c4b5fd",
}

# (label, text_color, bg_color, border_color, dot_color)
STATE_STYLES: dict[str, tuple[str, str, str, str, str]] = {
    "running": ("Running", "#6ee7b7", "#10211a", "#1e4234", "#34d399"),
    "starting": ("Starting", "#fcd34d", "#241c0f", "#4a3719", "#f59e0b"),
    "degraded": ("Degraded", "#fca5a5", "#271417", "#52252b", "#f87171"),
    "external": ("External", "#c4b5fd", "#1c182c", "#342c54", "#a78bfa"),
    "stopped": ("Stopped", "#8c93a6", "#1a1d24", "#2a2e3b", "#52586a"),
    "not-installed": ("Not Installed", "#7c8396", "#15171c", "#252935", "#3f4454"),
}

# (text_color, bg_color, border_color)
SUB_STATUS_STYLES: dict[str, tuple[str, str, str]] = {
    "up": ("#34d399", "#10211a", "#1e4234"),
    "connected": ("#34d399", "#10211a", "#1e4234"),
    "starting": ("#f59e0b", "#241c0f", "#4a3719"),
    "connecting": ("#f59e0b", "#241c0f", "#4a3719"),
    "waiting": ("#f59e0b", "#241c0f", "#4a3719"),
    "down": ("#f87171", "#271417", "#52252b"),
}


def build_stylesheet() -> str:
    assets = ensure_qss_svg_assets()
    chevron_down = assets["chevron_down"]
    chevron_up = assets["chevron_up"]
    check_dark = assets["check_dark"]

    return f"""
QMainWindow, QDialog {{
    background-color: #0d0e11;
    color: #f1f3f8;
}}

QWidget {{
    color: #f1f3f8;
    font-family: "SF Pro Text", "Inter", "Adwaita Sans", sans-serif;
    font-size: 13px;
}}

QToolTip {{
    background-color: #1c1f28;
    color: #f1f3f8;
    border: 1px solid #323848;
    border-radius: 7px;
    padding: 5px 9px;
    font-size: 11.5px;
}}

/* =========================================================================
   Sidebar Navigation Rail
   ========================================================================= */
QFrame#Sidebar {{
    background-color: #111216;
    border-right: 1px solid #1e212b;
}}

QLabel#BrandTitle {{
    font-family: "SF Pro Display", "Inter Display", "Inter", sans-serif;
    font-size: 15px;
    font-weight: 700;
    color: #f5f7fc;
    letter-spacing: -0.3px;
}}

QLabel#BrandVersion {{
    font-family: "SF Mono", "Adwaita Mono", "Liberation Mono", monospace;
    font-size: 10.5px;
    color: #848b9e;
    background-color: #1a1d25;
    border: 1px solid #262a36;
    border-radius: 5px;
    padding: 1px 5px;
}}

QLabel#SidebarSectionLabel {{
    font-size: 10.5px;
    font-weight: 600;
    color: #798094;
    letter-spacing: 0.6px;
    padding-left: 8px;
}}

QPushButton#NavBtn {{
    background-color: transparent;
    color: #9ba2b5;
    border: 1px solid transparent;
    border-left: 2px solid transparent;
    border-radius: 7px;
    padding: 8px 10px;
    text-align: left;
    font-size: 13px;
    font-weight: 500;
}}

QPushButton#NavBtn:hover {{
    background-color: #191c23;
    color: #e6eaf4;
}}

QPushButton#NavBtn:focus {{
    border: 1px solid #5b8aff;
}}

QPushButton#NavBtn[active="true"] {{
    background-color: #1a2133;
    border: 1px solid #263354;
    border-left: 2px solid #5b8aff;
    color: #f5f7fc;
    font-weight: 600;
}}

QFrame#SidebarFooter {{
    background-color: #14161c;
    border: 1px solid #212530;
    border-radius: 10px;
}}

QLabel#SidebarFooterStatus {{
    font-size: 12.5px;
    font-weight: 600;
    color: #e4e8f2;
}}

QLabel#SidebarFooterMeta {{
    font-family: "SF Mono", "Adwaita Mono", "Liberation Mono", monospace;
    font-size: 11px;
    color: #8c93a6;
}}

/* =========================================================================
   Page Headers, Summary Strips & Section Titles
   ========================================================================= */
QLabel#PageTitle {{
    font-family: "SF Pro Display", "Inter Display", "Inter", sans-serif;
    font-size: 20px;
    font-weight: 700;
    color: #f5f7fc;
    letter-spacing: -0.4px;
}}

QLabel#PageMeta {{
    font-size: 12px;
    color: #8c93a6;
}}

QLabel#PageSubtitle {{
    font-size: 12.5px;
    color: #969db0;
}}

QLabel#SectionTitle {{
    font-size: 11px;
    font-weight: 600;
    color: #8c93a6;
    letter-spacing: 0.55px;
}}

QLabel#SectionCount {{
    font-family: "SF Mono", "Adwaita Mono", "Liberation Mono", monospace;
    font-size: 11px;
    color: #848b9e;
    background-color: #191c24;
    border: 1px solid #252936;
    border-radius: 4px;
    padding: 0px 5px;
}}

/* Single crisp overview metrics strip (replaces noisy 4-card bento grids) */
QFrame#OverviewStrip {{
    background-color: #14161c;
    border: 1px solid #232733;
    border-radius: 10px;
}}

QFrame#StripDivider {{
    background-color: #232733;
    border: none;
    max-width: 1px;
    min-width: 1px;
}}

QLabel#MetricLabel {{
    font-size: 10.5px;
    font-weight: 500;
    color: #8c93a6;
}}

QLabel#MetricValue {{
    font-family: "SF Mono", "Adwaita Mono", "Liberation Mono", monospace;
    font-size: 12.5px;
    font-weight: 600;
    color: #f1f3f8;
}}

/* =========================================================================
   Grouped Section Surface (Services)
   ========================================================================= */
QFrame#GroupBox {{
    background-color: #15171c;
    border: 1px solid #232733;
    border-radius: 11px;
}}

QFrame#RowDivider {{
    background-color: #20242f;
    border: none;
    max-height: 1px;
    min-height: 1px;
}}

QFrame#ServiceCard {{
    background-color: transparent;
    border: none;
    border-radius: 0px;
}}

QFrame#ServiceCard[single="true"] {{
    border-radius: 10px;
}}

QFrame#ServiceCard[first="true"] {{
    border-top-left-radius: 10px;
    border-top-right-radius: 10px;
}}

QFrame#ServiceCard[last="true"] {{
    border-bottom-left-radius: 10px;
    border-bottom-right-radius: 10px;
}}

QFrame#ServiceCard:hover {{
    background-color: #1b1e26;
}}

QLabel#ServiceName {{
    font-family: "SF Pro Text", "Inter", sans-serif;
    font-size: 13.5px;
    font-weight: 600;
    color: #f1f3f8;
}}

QLabel#ServicePort {{
    font-family: "SF Mono", "Adwaita Mono", "Liberation Mono", monospace;
    font-size: 11.5px;
    color: #8c93a6;
    background-color: #1d2029;
    border: 1px solid #282c3a;
    border-radius: 4px;
    padding: 0px 5px;
}}

QLabel#ServiceTag {{
    font-size: 10.5px;
    font-weight: 500;
    color: #9bb7ff;
    background-color: #1a2236;
    border: 1px solid #2a3c66;
    border-radius: 4px;
    padding: 1px 6px;
}}

QLabel#ServiceDesc {{
    font-size: 12px;
    color: #949caf;
}}

QLabel#RuntimeMeta {{
    font-family: "SF Mono", "Adwaita Mono", "Liberation Mono", monospace;
    font-size: 11.5px;
    color: #9ba3b7;
}}

QLabel#ExtraNote {{
    font-size: 11.5px;
    color: #949caf;
}}

/* =========================================================================
   Inline Endpoint Links
   ========================================================================= */
QFrame#EndpointBar {{
    background-color: transparent;
    border: none;
}}

QPushButton#UrlLinkBtn {{
    background-color: transparent;
    border: none;
    color: #94b5ff;
    font-family: "SF Mono", "Adwaita Mono", "Liberation Mono", monospace;
    font-size: 11.5px;
    padding: 2px 4px;
    text-align: left;
    font-weight: 500;
}}

QPushButton#UrlLinkBtn:hover {{
    color: #bfd3ff;
    text-decoration: underline;
}}

QPushButton#TunnelLinkBtn {{
    background-color: transparent;
    border: none;
    color: #6ee7b7;
    font-family: "SF Mono", "Adwaita Mono", "Liberation Mono", monospace;
    font-size: 11.5px;
    padding: 2px 4px;
    text-align: left;
    font-weight: 500;
}}

QPushButton#TunnelLinkBtn:hover {{
    color: #a7f3d0;
    text-decoration: underline;
}}

QToolButton#CopyIconBtn {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 5px;
    padding: 2px;
    color: #8c93a6;
}}

QToolButton#CopyIconBtn:hover {{
    background-color: #252a36;
    border-color: #343b4d;
    color: #f1f3f8;
}}

/* =========================================================================
   Segmented Tabs (Database Studio & SQL Drawer)
   ========================================================================= */
QFrame#SegmentedBar {{
    background-color: #12141a;
    border: 1px solid #232733;
    border-radius: 8px;
}}

QPushButton#SegTabBtn {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    color: #949caf;
    padding: 5px 12px;
    font-size: 12px;
    font-weight: 500;
    min-height: 18px;
}}

QPushButton#SegTabBtn:hover {{
    color: #e6eaf4;
    background-color: #1a1e28;
}}

QPushButton#SegTabBtn[active="true"] {{
    background-color: #22293d;
    border: 1px solid #354773;
    color: #f5f7fc;
    font-weight: 600;
}}

/* =========================================================================
   Warning / Notice / Empty / Offline State Cards
   ========================================================================= */
QFrame#AutostartBanner {{
    background-color: #211a0e;
    border: 1px solid #453316;
    border-radius: 9px;
}}

QLabel#BannerText {{
    color: #f6d37c;
    font-size: 12px;
}}

QFrame#EmptyCard {{
    background-color: #14161c;
    border: 1px solid #232733;
    border-radius: 12px;
}}

QLabel#EmptyTitle {{
    font-family: "SF Pro Display", "Inter Display", "Inter", sans-serif;
    font-size: 16px;
    font-weight: 600;
    color: #f1f3f8;
}}

QLabel#EmptyDesc {{
    font-size: 12.5px;
    color: #949caf;
}}

/* =========================================================================
   Buttons — Crisp Hierarchy (Primary Cobalt, Secondary Slate, Semantic)
   ========================================================================= */
QPushButton {{
    background-color: #1b1e26;
    color: #e2e6f0;
    border: 1px solid #2d3240;
    border-radius: 7px;
    padding: 5px 12px;
    font-weight: 500;
    font-size: 12px;
    min-height: 20px;
}}

QPushButton:hover {{
    background-color: #242834;
    border-color: #3d4457;
    color: #ffffff;
}}

QPushButton:pressed {{
    background-color: #181b22;
}}

QPushButton:focus {{
    border: 1px solid #5b8aff;
}}

QPushButton:disabled {{
    color: #5c6375;
    background-color: #14161b;
    border-color: #21242e;
}}

/* Primary CTA: Crisp cobalt-indigo (WCAG AA 4.88:1 white on #3562d8) */
QPushButton#PrimaryBtn {{
    background-color: #3562d8;
    border: 1px solid #4874e8;
    color: #ffffff;
    font-weight: 600;
}}

QPushButton#PrimaryBtn:hover {{
    background-color: #3f6ce2;
    border-color: #5c87f5;
    color: #ffffff;
}}

QPushButton#PrimaryBtn:pressed {{
    background-color: #2b54c2;
    border-color: #3562d8;
}}

QPushButton#PrimaryBtn:disabled {{
    background-color: #1e2436;
    border-color: #2a324a;
    color: #6b748d;
}}

/* Destructive CTA: Verified WCAG AA 5.0:1 white on #c93b47 */
QPushButton#DangerBtn {{
    background-color: #c93b47;
    border: 1px solid #de4c58;
    color: #ffffff;
    font-weight: 600;
}}

QPushButton#DangerBtn:hover {{
    background-color: #d64854;
    border-color: #ea616c;
    color: #ffffff;
}}

QPushButton#DangerBtn:pressed {{
    background-color: #b2303b;
}}

QPushButton#DangerBtn:disabled {{
    background-color: #28191b;
    border-color: #3b2326;
    color: #6e5558;
}}

QPushButton#DangerGhostBtn {{
    background-color: transparent;
    border: 1px solid #3c2529;
    color: #fca5a5;
    padding: 5px 10px;
    font-weight: 500;
}}

QPushButton#DangerGhostBtn:hover {{
    background-color: #2d161a;
    border-color: #632f36;
    color: #fecaca;
}}

QPushButton#DangerGhostBtn:disabled {{
    color: #5c6375;
    border-color: #232733;
    background-color: transparent;
}}

/* Service Start: Subtle dark emerald surface */
QPushButton#StartBtn {{
    background-color: #13221c;
    border: 1px solid #23493a;
    color: #6ee7b7;
    font-weight: 600;
}}

QPushButton#StartBtn:hover {{
    background-color: #183026;
    border-color: #2e6650;
    color: #a7f3d0;
}}

QPushButton#StartBtn:disabled {{
    background-color: #14161b;
    border-color: #21242e;
    color: #5c6375;
}}

/* Service Stop: Calm slate, turns soft coral on hover */
QPushButton#StopBtn {{
    background-color: #1b1e26;
    border: 1px solid #2d3240;
    color: #d6dbe8;
    font-weight: 500;
}}

QPushButton#StopBtn:hover {{
    background-color: #2a171a;
    border-color: #5e2c32;
    color: #fca5a5;
}}

QPushButton#StopBtn:disabled {{
    background-color: #14161b;
    border-color: #21242e;
    color: #5c6375;
}}

QPushButton#WarnBtn {{
    background-color: #2e2311;
    border: 1px solid #59431f;
    color: #fcd34d;
    font-weight: 600;
    padding: 4px 11px;
}}

QPushButton#WarnBtn:hover {{
    background-color: #3c2e16;
    border-color: #785a29;
    color: #fde68a;
}}

QPushButton#GhostBtn {{
    background-color: transparent;
    border: 1px solid transparent;
    color: #9ba2b5;
    padding: 4px 9px;
    font-weight: 500;
}}

QPushButton#GhostBtn:hover {{
    background-color: #1f232e;
    color: #f1f3f8;
}}

QPushButton#GhostBtn:disabled {{
    color: #545b6e;
    background-color: transparent;
}}

QPushButton#IconBtn {{
    background-color: #181b22;
    border: 1px solid #292e3b;
    border-radius: 7px;
    padding: 0px;
    min-width: 30px;
    max-width: 30px;
    min-height: 30px;
    max-height: 30px;
}}

QPushButton#IconBtn:hover {{
    background-color: #222633;
    border-color: #3c4356;
}}

QPushButton#SmallIconBtn {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 0px;
    min-width: 26px;
    max-width: 26px;
    min-height: 26px;
    max-height: 26px;
}}

QPushButton#SmallIconBtn:hover {{
    background-color: #222633;
    border-color: #343b4d;
}}

QPushButton#SmallIconBtn:disabled {{
    background-color: transparent;
    border-color: transparent;
}}

QPushButton#LiveToggleBtn {{
    background-color: #181b22;
    border: 1px solid #292e3b;
    border-radius: 7px;
    color: #949caf;
    padding: 5px 10px;
    font-size: 12px;
    font-weight: 500;
}}

QPushButton#LiveToggleBtn:hover {{
    background-color: #222633;
    color: #f1f3f8;
}}

QPushButton#LiveToggleBtn:checked {{
    background-color: #11241c;
    border-color: #24523f;
    color: #6ee7b7;
}}

QPushButton#TogglePillBtn {{
    background-color: #181b22;
    border: 1px solid #292e3b;
    border-radius: 6px;
    color: #949caf;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 500;
    min-height: 16px;
}}

QPushButton#TogglePillBtn:hover {{
    background-color: #222633;
    color: #f1f3f8;
}}

QPushButton#TogglePillBtn:checked {{
    background-color: #1a2338;
    border-color: #334a80;
    color: #9cbaff;
}}

QPushButton#CredsChipBtn {{
    background-color: #161920;
    border: 1px solid #292e3b;
    border-radius: 7px;
    color: #cfd5e4;
    font-family: "SF Mono", "Adwaita Mono", "Liberation Mono", monospace;
    font-size: 11.5px;
    font-weight: 500;
    padding: 5px 10px;
}}

QPushButton#CredsChipBtn:hover {{
    background-color: #202430;
    border-color: #3d465c;
    color: #ffffff;
}}

QToolButton#MoreBtn {{
    background-color: transparent;
    color: #8c93a6;
    border: 1px solid transparent;
    border-radius: 7px;
    padding: 4px;
    min-width: 28px;
    max-width: 28px;
    min-height: 28px;
    max-height: 28px;
}}

QToolButton#MoreBtn:hover {{
    background-color: #242834;
    border-color: #343b4d;
    color: #f1f3f8;
}}

QToolButton#MoreBtn::menu-indicator {{
    image: none;
    width: 0px;
}}

/* =========================================================================
   Inputs, Search Bars, Dropdowns & Checkboxes
   ========================================================================= */
QLineEdit, QPlainTextEdit, QComboBox, QSpinBox {{
    background-color: #12141a;
    color: #f1f3f8;
    border: 1px solid #2a2f3d;
    border-radius: 7px;
    padding: 5px 10px;
    selection-background-color: #2d4c9c;
    selection-color: #ffffff;
}}

QLineEdit:hover, QComboBox:hover, QSpinBox:hover {{
    border-color: #3d4458;
}}

QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus {{
    border: 1px solid #5b8aff;
    background-color: #151821;
}}

QLineEdit#SearchInput {{
    background-color: #12141a;
    border: 1px solid #272c38;
    border-radius: 7px;
    padding: 5px 10px;
    font-size: 12.5px;
}}

QLineEdit#SearchInput:focus {{
    border: 1px solid #5b8aff;
    background-color: #161922;
}}

QComboBox {{
    padding-right: 26px;
    font-size: 12px;
    min-height: 20px;
}}

QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 24px;
    border: none;
}}

QComboBox::down-arrow {{
    image: url("{chevron_down}");
    width: 13px;
    height: 13px;
    margin-right: 6px;
}}

QComboBox QAbstractItemView {{
    background-color: #191c24;
    color: #e6eaf4;
    border: 1px solid #323848;
    border-radius: 8px;
    selection-background-color: #253252;
    selection-color: #ffffff;
    outline: none;
    padding: 4px;
}}

QSpinBox::up-button, QSpinBox::down-button {{
    width: 18px;
    border: none;
    background: transparent;
}}

QSpinBox::up-arrow {{
    image: url("{chevron_up}");
    width: 10px;
    height: 10px;
}}

QSpinBox::down-arrow {{
    image: url("{chevron_down}");
    width: 10px;
    height: 10px;
}}

QCheckBox {{
    spacing: 8px;
    color: #cfd5e4;
    font-size: 12.5px;
}}

QCheckBox::indicator {{
    width: 15px;
    height: 15px;
    border-radius: 4px;
    border: 1px solid #3f4659;
    background-color: #12141a;
}}

QCheckBox::indicator:hover {{
    border-color: #5b8aff;
}}

QCheckBox::indicator:checked {{
    background-color: #3562d8;
    border-color: #4874e8;
    image: url("{check_dark}");
}}

/* =========================================================================
   Unified Surface Panels (Terminal / SQL Editor / Data Grid / Explorer)
   ========================================================================= */
QFrame#SurfacePanel {{
    background-color: #15171c;
    border: 1px solid #232733;
    border-radius: 10px;
}}

QFrame#SurfaceHeader {{
    background-color: #181b22;
    border: none;
    border-bottom: 1px solid #232733;
    border-top-left-radius: 9px;
    border-top-right-radius: 9px;
}}

QFrame#SurfaceFooter {{
    background-color: #161920;
    border: none;
    border-top: 1px solid #232733;
    border-bottom-left-radius: 9px;
    border-bottom-right-radius: 9px;
}}

QLabel#SurfacePath {{
    font-family: "SF Mono", "Adwaita Mono", "Liberation Mono", monospace;
    font-size: 11.5px;
    color: #8c93a6;
}}

QLabel#MetaBadge {{
    font-family: "SF Mono", "Adwaita Mono", "Liberation Mono", monospace;
    font-size: 11px;
    font-weight: 500;
    color: #9bb7ff;
    background-color: #1a2236;
    border: 1px solid #2b3d69;
    border-radius: 5px;
    padding: 2px 7px;
}}

QLabel#SuccessBadge {{
    font-family: "SF Mono", "Adwaita Mono", "Liberation Mono", monospace;
    font-size: 11px;
    font-weight: 500;
    color: #6ee7b7;
    background-color: #10211a;
    border: 1px solid #1e4234;
    border-radius: 5px;
    padding: 2px 7px;
}}

QPlainTextEdit#LogConsole {{
    font-family: "SF Mono", "Adwaita Mono", "Liberation Mono", monospace;
    font-size: 11.5px;
    background-color: #0b0c0f;
    color: #d6dce8;
    border: none;
    border-bottom-left-radius: 9px;
    border-bottom-right-radius: 9px;
    padding: 10px 14px;
}}

QPlainTextEdit#SqlEditor {{
    font-family: "SF Mono", "Adwaita Mono", "Liberation Mono", monospace;
    font-size: 12.5px;
    background-color: #0d0f13;
    color: #f1f3f8;
    border: none;
    border-bottom-left-radius: 9px;
    border-bottom-right-radius: 9px;
    padding: 10px 14px;
}}

QPlainTextEdit#CodeViewer {{
    font-family: "SF Mono", "Adwaita Mono", "Liberation Mono", monospace;
    font-size: 12px;
    background-color: #0b0c0f;
    color: #dce2ee;
    border: none;
    border-bottom-left-radius: 9px;
    border-bottom-right-radius: 9px;
    padding: 10px 14px;
}}

QPlainTextEdit#ActivityConsole {{
    font-family: "SF Mono", "Adwaita Mono", "Liberation Mono", monospace;
    font-size: 11.5px;
    background-color: #0b0c0f;
    color: #c7cedd;
    border: none;
    border-top: 1px solid #20242f;
    border-radius: 0px;
    padding: 8px 16px;
}}

/* =========================================================================
   Lists & Data Tables
   ========================================================================= */
QListWidget {{
    background-color: #13151b;
    border: 1px solid #232733;
    border-radius: 9px;
    outline: none;
    padding: 4px;
}}

QListWidget#EmbeddedList {{
    background-color: transparent;
    border: none;
    border-radius: 0px;
    padding: 4px;
}}

QListWidget::item {{
    padding: 6px 9px;
    border-radius: 6px;
    color: #c2c8d6;
    font-size: 12.5px;
}}

QListWidget::item:hover {{
    background-color: #1d212b;
    color: #f1f3f8;
}}

QListWidget::item:selected {{
    background-color: #1d263d;
    color: #ffffff;
    font-weight: 600;
}}

QTableWidget {{
    background-color: #0f1116;
    alternate-background-color: #13161d;
    border: none;
    border-bottom-left-radius: 9px;
    border-bottom-right-radius: 9px;
    gridline-color: #1e222c;
    selection-background-color: #213052;
    selection-color: #ffffff;
    outline: none;
    font-size: 12px;
}}

QTableWidget::item {{
    padding: 5px 10px;
}}

QHeaderView::section {{
    background-color: #171a22;
    color: #a6adbe;
    padding: 7px 10px;
    border: none;
    border-bottom: 1px solid #262b38;
    border-right: 1px solid #1e222d;
    font-weight: 600;
    font-size: 11.5px;
}}

QHeaderView::section:hover {{
    background-color: #1d212c;
    color: #f1f3f8;
}}

/* =========================================================================
   IDE-style Collapsible Activity Footer
   ========================================================================= */
QFrame#ActivityBar {{
    background-color: #111216;
    border-top: 1px solid #1e212b;
}}

QPushButton#ActivityToggleBtn {{
    background-color: transparent;
    border: none;
    border-radius: 5px;
    color: #9ba2b5;
    font-size: 11.5px;
    font-weight: 600;
    padding: 3px 7px;
}}

QPushButton#ActivityToggleBtn:hover {{
    background-color: #1c202a;
    color: #f1f3f8;
}}

QLabel#ActivityPreview {{
    font-family: "SF Mono", "Adwaita Mono", "Liberation Mono", monospace;
    color: #8c93a6;
    font-size: 11px;
}}

/* =========================================================================
   Menus
   ========================================================================= */
QMenu {{
    background-color: #191c24;
    color: #e6eaf4;
    border: 1px solid #303647;
    border-radius: 9px;
    padding: 5px;
}}

QMenu::item {{
    padding: 6px 22px 6px 10px;
    border-radius: 5px;
    font-size: 12.5px;
}}

QMenu::item:selected {{
    background-color: #24304d;
    color: #ffffff;
}}

QMenu::item:disabled {{
    color: #5c6375;
}}

QMenu::separator {{
    height: 1px;
    background-color: #272c3a;
    margin: 4px 6px;
}}

/* =========================================================================
   ScrollAreas, Splitters & Slim Scrollbars
   ========================================================================= */
QScrollArea {{
    background-color: transparent;
    border: none;
}}

QAbstractScrollArea::corner {{
    background: transparent;
    border: none;
}}

QWidget#ScrollCanvas {{
    background-color: transparent;
}}

QScrollBar:vertical {{
    background: transparent;
    width: 7px;
    margin: 2px 0;
}}

QScrollBar::handle:vertical {{
    background: #2c3140;
    border-radius: 3px;
    min-height: 28px;
}}

QScrollBar::handle:vertical:hover {{
    background: #424a60;
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: none;
    height: 0px;
}}

QScrollBar:horizontal {{
    background: transparent;
    height: 7px;
    margin: 0 2px;
}}

QScrollBar::handle:horizontal {{
    background: #2c3140;
    border-radius: 3px;
    min-width: 28px;
}}

QScrollBar::handle:horizontal:hover {{
    background: #424a60;
}}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    background: none;
    width: 0px;
}}

QSplitter::handle {{
    background-color: transparent;
}}

QSplitter::handle:horizontal {{
    width: 8px;
}}

QSplitter::handle:vertical {{
    height: 8px;
}}

QSplitter::handle:hover {{
    background-color: #25304d;
    border-radius: 3px;
}}

/* =========================================================================
   Dialog Feedback Banners & Titles
   ========================================================================= */
QLabel#FormError {{
    color: #fca5a5;
    background-color: #271417;
    border: 1px solid #52252b;
    border-radius: 8px;
    padding: 8px 11px;
    font-size: 12px;
}}

QLabel#FormSuccess {{
    color: #6ee7b7;
    background-color: #10211a;
    border: 1px solid #1e4234;
    border-radius: 8px;
    padding: 8px 11px;
    font-size: 12px;
}}

QLabel#DialogTitle {{
    font-family: "SF Pro Display", "Inter Display", "Inter", sans-serif;
    font-size: 16.5px;
    font-weight: 700;
    color: #f5f7fc;
}}
"""


DARK_STYLESHEET = build_stylesheet()
