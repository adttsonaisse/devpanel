"""Neutral obsidian-graphite theme, design tokens, and category metadata for DevPanel."""

from __future__ import annotations

from devpanel.ui.icons import ensure_qss_svg_assets

CATEGORY_ORDER: tuple[str, ...] = ("apps", "database", "web", "custom")

CATEGORY_META: dict[str, tuple[str, str]] = {
    "apps": ("Apps", "Aplikasi & proyek lokal"),
    "database": ("Database", "Database engine lokal"),
    "web": ("Web Stack", "Web server & runtime"),
    "custom": ("Custom", "Service tambahan"),
}

# (label, text_color, bg_color, border_color, dot_color)
STATE_STYLES: dict[str, tuple[str, str, str, str, str]] = {
    "running": ("Running", "#a7f3d0", "#13211b", "#1e3a2d", "#34d399"),
    "starting": ("Starting", "#fde68a", "#231d12", "#3e3119", "#f59e0b"),
    "degraded": ("Degraded", "#fca5a5", "#261618", "#452327", "#f87171"),
    "external": ("External", "#c4b5fd", "#1c1a2a", "#322c4d", "#a78bfa"),
    "stopped": ("Stopped", "#8b8b96", "#1c1c20", "#2a2a30", "#4b4b55"),
    "not-installed": ("Not Installed", "#63636e", "#17171a", "#25252b", "#383840"),
}

# (text_color, bg_color, border_color)
SUB_STATUS_STYLES: dict[str, tuple[str, str, str]] = {
    "up": ("#34d399", "#13211b", "#1e3a2d"),
    "connected": ("#34d399", "#13211b", "#1e3a2d"),
    "starting": ("#f59e0b", "#231d12", "#3e3119"),
    "connecting": ("#f59e0b", "#231d12", "#3e3119"),
    "waiting": ("#f59e0b", "#231d12", "#3e3119"),
    "down": ("#f87171", "#261618", "#452327"),
}


def build_stylesheet() -> str:
    assets = ensure_qss_svg_assets()
    chevron_down = assets["chevron_down"]
    chevron_up = assets["chevron_up"]
    check_dark = assets["check_dark"]

    return f"""
QMainWindow, QDialog {{
    background-color: #111113;
    color: #ededf0;
}}

QWidget {{
    color: #ededf0;
    font-family: "SF Pro Text", "Inter", "Noto Sans", sans-serif;
    font-size: 13px;
}}

QToolTip {{
    background-color: #1f1f24;
    color: #ededf0;
    border: 1px solid #32323a;
    border-radius: 6px;
    padding: 4px 8px;
    font-size: 11.5px;
}}

/* =========================================================================
   Sidebar (Linear / OrbStack minimalist rail)
   ========================================================================= */
QFrame#Sidebar {{
    background-color: #151517;
    border-right: 1px solid #232328;
}}

QLabel#BrandTitle {{
    font-family: "SF Pro Display", "Inter", sans-serif;
    font-size: 14.5px;
    font-weight: 600;
    color: #f4f4f6;
    letter-spacing: -0.2px;
}}

QLabel#BrandVersion {{
    font-family: "SF Mono", "Adwaita Mono", "Liberation Mono", monospace;
    font-size: 10.5px;
    color: #63636e;
}}

QPushButton#NavBtn {{
    background-color: transparent;
    color: #8e8e98;
    border: 1px solid transparent;
    border-radius: 7px;
    padding: 7px 10px;
    text-align: left;
    font-size: 13px;
    font-weight: 500;
}}

QPushButton#NavBtn:hover {{
    background-color: #1d1d21;
    color: #e4e4e8;
}}

QPushButton#NavBtn[active="true"] {{
    background-color: #232329;
    color: #f4f4f6;
    font-weight: 600;
}}

QFrame#SidebarFooter {{
    background-color: transparent;
    border-top: 1px solid #222227;
}}

QLabel#SidebarFooterStatus {{
    font-size: 12px;
    font-weight: 500;
    color: #c8c8d0;
}}

QLabel#SidebarFooterMeta {{
    font-family: "SF Mono", "Adwaita Mono", "Liberation Mono", monospace;
    font-size: 11px;
    color: #70707b;
}}

/* =========================================================================
   Page Headers & Section Titles
   ========================================================================= */
QLabel#PageTitle {{
    font-family: "SF Pro Display", "Inter", sans-serif;
    font-size: 19px;
    font-weight: 600;
    color: #f4f4f6;
    letter-spacing: -0.35px;
}}

QLabel#PageMeta {{
    font-size: 12px;
    color: #7a7a85;
}}

QLabel#PageSubtitle {{
    font-size: 12px;
    color: #7e7e88;
}}

QLabel#SectionTitle {{
    font-size: 11px;
    font-weight: 600;
    color: #6e6e79;
    letter-spacing: 0.6px;
}}

QLabel#SectionCount {{
    font-family: "SF Mono", "Adwaita Mono", "Liberation Mono", monospace;
    font-size: 11px;
    color: #5a5a64;
}}

/* =========================================================================
   Grouped Section Surface (Single rounded box + hairline row dividers)
   ========================================================================= */
QFrame#GroupBox {{
    background-color: #17171a;
    border: 1px solid #25252b;
    border-radius: 10px;
}}

QFrame#RowDivider {{
    background-color: #222228;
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
    border-radius: 9px;
}}

QFrame#ServiceCard[first="true"] {{
    border-top-left-radius: 9px;
    border-top-right-radius: 9px;
}}

QFrame#ServiceCard[last="true"] {{
    border-bottom-left-radius: 9px;
    border-bottom-right-radius: 9px;
}}

QFrame#ServiceCard:hover {{
    background-color: #1d1d22;
}}

QLabel#ServiceName {{
    font-family: "SF Pro Text", "Inter", sans-serif;
    font-size: 13.5px;
    font-weight: 600;
    color: #f2f2f5;
}}

QLabel#ServicePort {{
    font-family: "SF Mono", "Adwaita Mono", "Liberation Mono", monospace;
    font-size: 11.5px;
    color: #6c6c76;
}}

QLabel#ServiceTag {{
    font-size: 10.5px;
    font-weight: 500;
    color: #82828e;
    background-color: #222228;
    border-radius: 4px;
    padding: 1px 6px;
}}

QLabel#ServiceDesc {{
    font-size: 12px;
    color: #7c7c87;
}}

QLabel#RuntimeMeta {{
    font-family: "SF Mono", "Adwaita Mono", "Liberation Mono", monospace;
    font-size: 11px;
    color: #858590;
}}

QLabel#ExtraNote {{
    font-size: 11.5px;
    color: #8b8b96;
}}

/* =========================================================================
   Inline Endpoint Links (zero nested boxes!)
   ========================================================================= */
QFrame#EndpointBar {{
    background-color: transparent;
    border: none;
}}

QPushButton#UrlLinkBtn {{
    background-color: transparent;
    border: none;
    color: #b4b4be;
    font-family: "SF Mono", "Adwaita Mono", "Liberation Mono", monospace;
    font-size: 11.5px;
    padding: 2px 4px;
    text-align: left;
    font-weight: 400;
}}

QPushButton#UrlLinkBtn:hover {{
    color: #f4f4f6;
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
    color: #787884;
}}

QToolButton#CopyIconBtn:hover {{
    background-color: #27272e;
    border-color: #32323b;
    color: #e4e4e8;
}}

/* =========================================================================
   Warning / Notice Banner
   ========================================================================= */
QFrame#AutostartBanner {{
    background-color: #1c1811;
    border: 1px solid #352a16;
    border-radius: 8px;
}}

QLabel#BannerText {{
    color: #e6c67c;
    font-size: 12px;
}}

/* =========================================================================
   Buttons — Refined Neutral Monochrome Hierarchy
   ========================================================================= */
QPushButton {{
    background-color: #1e1e23;
    color: #dcdce2;
    border: 1px solid #2e2e36;
    border-radius: 7px;
    padding: 5px 12px;
    font-weight: 500;
    font-size: 12px;
    min-height: 18px;
}}

QPushButton:hover {{
    background-color: #27272e;
    border-color: #3d3d47;
    color: #f5f5f7;
}}

QPushButton:pressed {{
    background-color: #1b1b20;
}}

QPushButton:disabled {{
    color: #54545e;
    background-color: #16161a;
    border-color: #232329;
}}

/* Primary CTA: Crisp high-contrast monochrome (Linear / Vercel / Raycast style) */
QPushButton#PrimaryBtn {{
    background-color: #ededf0;
    border: 1px solid #ededf0;
    color: #111113;
    font-weight: 600;
}}

QPushButton#PrimaryBtn:hover {{
    background-color: #ffffff;
    border-color: #ffffff;
    color: #0b0b0d;
}}

QPushButton#PrimaryBtn:pressed {{
    background-color: #d8d8de;
    border-color: #d8d8de;
}}

QPushButton#PrimaryBtn:disabled {{
    background-color: #26262c;
    border-color: #2e2e36;
    color: #5c5c66;
}}

/* Service Start: Subtle dark control with emerald accent hover */
QPushButton#StartBtn {{
    background-color: #1c1f1e;
    border: 1px solid #293832;
    color: #a7f3d0;
    font-weight: 500;
}}

QPushButton#StartBtn:hover {{
    background-color: #1a2d24;
    border-color: #2f5c47;
    color: #d1fae5;
}}

QPushButton#StartBtn:disabled {{
    background-color: #16161a;
    border-color: #232329;
    color: #54545e;
}}

/* Service Stop: Quiet neutral surface, turns soft coral on hover */
QPushButton#StopBtn {{
    background-color: #1e1e23;
    border: 1px solid #2e2e36;
    color: #d4d4dc;
    font-weight: 500;
}}

QPushButton#StopBtn:hover {{
    background-color: #2b191b;
    border-color: #5c2a2e;
    color: #fca5a5;
}}

QPushButton#StopBtn:disabled {{
    background-color: #16161a;
    border-color: #232329;
    color: #54545e;
}}

QPushButton#WarnBtn {{
    background-color: #2a2214;
    border: 1px solid #4a3a1e;
    color: #f3d082;
    font-weight: 500;
    padding: 4px 10px;
}}

QPushButton#WarnBtn:hover {{
    background-color: #362b18;
    border-color: #634d26;
    color: #fde68a;
}}

QPushButton#GhostBtn {{
    background-color: transparent;
    border: 1px solid transparent;
    color: #8e8e98;
    padding: 5px 9px;
    font-weight: 500;
}}

QPushButton#GhostBtn:hover {{
    background-color: #1f1f25;
    color: #ededf0;
}}

QPushButton#GhostBtn:disabled {{
    color: #4c4c56;
    background-color: transparent;
}}

QPushButton#IconBtn {{
    background-color: transparent;
    border: 1px solid #2a2a31;
    border-radius: 7px;
    padding: 0px;
    min-width: 30px;
    max-width: 30px;
    min-height: 30px;
    max-height: 30px;
}}

QPushButton#IconBtn:hover {{
    background-color: #222228;
    border-color: #3a3a44;
}}

QPushButton#LiveToggleBtn {{
    background-color: #1b1b20;
    border: 1px solid #2a2a32;
    border-radius: 7px;
    color: #8b8b96;
    padding: 5px 10px;
    font-size: 12px;
    font-weight: 500;
}}

QPushButton#LiveToggleBtn:hover {{
    background-color: #232329;
    color: #e4e4e8;
}}

QPushButton#LiveToggleBtn:checked {{
    background-color: #13231c;
    border-color: #254b3a;
    color: #a7f3d0;
}}

QPushButton#CredsChipBtn {{
    background-color: #19191d;
    border: 1px solid #292930;
    border-radius: 7px;
    color: #c6c6d0;
    font-family: "SF Mono", "Adwaita Mono", "Liberation Mono", monospace;
    font-size: 11.5px;
    font-weight: 400;
    padding: 5px 10px;
}}

QPushButton#CredsChipBtn:hover {{
    background-color: #222228;
    border-color: #393944;
    color: #f4f4f6;
}}

QToolButton#MoreBtn {{
    background-color: transparent;
    color: #82828e;
    border: 1px solid transparent;
    border-radius: 7px;
    padding: 4px;
    min-width: 28px;
    max-width: 28px;
    min-height: 28px;
    max-height: 28px;
}}

QToolButton#MoreBtn:hover {{
    background-color: #25252c;
    border-color: #32323c;
    color: #f4f4f6;
}}

QToolButton#MoreBtn::menu-indicator {{
    image: none;
    width: 0px;
}}

/* =========================================================================
   Inputs, Dropdowns & Checkboxes (with crisp SVG arrows & ticks!)
   ========================================================================= */
QLineEdit, QPlainTextEdit, QComboBox, QSpinBox {{
    background-color: #161619;
    color: #ededf0;
    border: 1px solid #2a2a31;
    border-radius: 7px;
    padding: 5px 10px;
    selection-background-color: #343442;
    selection-color: #ffffff;
}}

QLineEdit:hover, QComboBox:hover, QSpinBox:hover {{
    border-color: #3a3a44;
}}

QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus {{
    border: 1px solid #5c5c6a;
    background-color: #19191d;
}}

QComboBox {{
    padding-right: 26px;
    font-size: 12px;
    min-height: 18px;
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
    background-color: #1b1b20;
    color: #e4e4e8;
    border: 1px solid #32323b;
    border-radius: 8px;
    selection-background-color: #2a2a33;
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
    color: #c8c8d2;
    font-size: 12.5px;
}}

QCheckBox::indicator {{
    width: 15px;
    height: 15px;
    border-radius: 4px;
    border: 1px solid #3c3c46;
    background-color: #161619;
}}

QCheckBox::indicator:hover {{
    border-color: #5c5c6a;
}}

QCheckBox::indicator:checked {{
    background-color: #ededf0;
    border-color: #ededf0;
    image: url("{check_dark}");
}}

/* =========================================================================
   Unified Surface Cards (Terminal / SQL Editor / Data Grid)
   ========================================================================= */
QFrame#SurfacePanel {{
    background-color: #161619;
    border: 1px solid #25252b;
    border-radius: 10px;
}}

QFrame#SurfaceHeader {{
    background-color: #1a1a1f;
    border: none;
    border-bottom: 1px solid #24242a;
    border-top-left-radius: 9px;
    border-top-right-radius: 9px;
}}

QLabel#SurfacePath {{
    font-family: "SF Mono", "Adwaita Mono", "Liberation Mono", monospace;
    font-size: 11px;
    color: #7c7c88;
}}

QPlainTextEdit#LogConsole {{
    font-family: "SF Mono", "Adwaita Mono", "Liberation Mono", monospace;
    font-size: 11.5px;
    background-color: #0e0e11;
    color: #d4d4dc;
    border: none;
    border-bottom-left-radius: 9px;
    border-bottom-right-radius: 9px;
    padding: 10px 12px;
}}

QPlainTextEdit#SqlEditor {{
    font-family: "SF Mono", "Adwaita Mono", "Liberation Mono", monospace;
    font-size: 12px;
    background-color: #111114;
    color: #ededf0;
    border: none;
    border-bottom-left-radius: 9px;
    border-bottom-right-radius: 9px;
    padding: 10px 12px;
}}

QPlainTextEdit#ActivityConsole {{
    font-family: "SF Mono", "Adwaita Mono", "Liberation Mono", monospace;
    font-size: 11.5px;
    background-color: #0e0e11;
    color: #c2c2cc;
    border: none;
    border-top: 1px solid #222228;
    border-radius: 0px;
    padding: 8px 16px;
}}

/* =========================================================================
   Lists & Tables (TablePlus / Linear clean data grid)
   ========================================================================= */
QListWidget {{
    background-color: #151518;
    border: 1px solid #24242a;
    border-radius: 9px;
    outline: none;
    padding: 4px;
}}

QListWidget::item {{
    padding: 6px 9px;
    border-radius: 6px;
    color: #b6b6c2;
    font-size: 12.5px;
}}

QListWidget::item:hover {{
    background-color: #1e1e24;
    color: #ededf0;
}}

QListWidget::item:selected {{
    background-color: #272730;
    color: #ffffff;
    font-weight: 500;
}}

QTableWidget {{
    background-color: #131316;
    alternate-background-color: #16161a;
    border: none;
    border-bottom-left-radius: 9px;
    border-bottom-right-radius: 9px;
    gridline-color: #212127;
    selection-background-color: #2a2a34;
    selection-color: #ffffff;
    outline: none;
    font-size: 12px;
}}

QTableWidget::item {{
    padding: 4px 8px;
}}

QHeaderView::section {{
    background-color: #18181c;
    color: #9898a4;
    padding: 6px 10px;
    border: none;
    border-bottom: 1px solid #26262e;
    border-right: 1px solid #202026;
    font-weight: 600;
    font-size: 11.5px;
}}

/* =========================================================================
   IDE-style Collapsible Activity Footer
   ========================================================================= */
QFrame#ActivityBar {{
    background-color: #141416;
    border-top: 1px solid #232328;
}}

QPushButton#ActivityToggleBtn {{
    background-color: transparent;
    border: none;
    border-radius: 5px;
    color: #8b8b96;
    font-size: 11.5px;
    font-weight: 500;
    padding: 3px 6px;
}}

QPushButton#ActivityToggleBtn:hover {{
    background-color: #1e1e24;
    color: #ededf0;
}}

QLabel#ActivityPreview {{
    font-family: "SF Mono", "Adwaita Mono", "Liberation Mono", monospace;
    color: #6e6e79;
    font-size: 11px;
}}

/* =========================================================================
   Menus
   ========================================================================= */
QMenu {{
    background-color: #1c1c21;
    color: #e4e4e8;
    border: 1px solid #303039;
    border-radius: 8px;
    padding: 4px;
}}

QMenu::item {{
    padding: 6px 20px 6px 10px;
    border-radius: 5px;
    font-size: 12.5px;
}}

QMenu::item:selected {{
    background-color: #2b2b34;
    color: #ffffff;
}}

QMenu::item:disabled {{
    color: #5c5c66;
}}

QMenu::separator {{
    height: 1px;
    background-color: #2a2a32;
    margin: 4px 6px;
}}

/* =========================================================================
   ScrollAreas & Ultra-Thin Scrollbars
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
    background: #2b2b33;
    border-radius: 3px;
    min-height: 28px;
}}

QScrollBar::handle:vertical:hover {{
    background: #3f3f4b;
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
    background: #2b2b33;
    border-radius: 3px;
    min-width: 28px;
}}

QScrollBar::handle:horizontal:hover {{
    background: #3f3f4b;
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
    width: 10px;
}}

QSplitter::handle:vertical {{
    height: 10px;
}}

QLabel#FormError {{
    color: #fca5a5;
    background-color: #261618;
    border: 1px solid #4c2327;
    border-radius: 7px;
    padding: 7px 10px;
    font-size: 12px;
}}

QLabel#DialogTitle {{
    font-family: "SF Pro Display", "Inter", sans-serif;
    font-size: 16px;
    font-weight: 600;
    color: #f4f4f6;
}}
"""


DARK_STYLESHEET = build_stylesheet()
