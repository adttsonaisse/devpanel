"""Main window, modern sidebar shell, async polling, logs inspector, and tray for DevPanel."""

from __future__ import annotations

import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from PyQt6.QtCore import QSize, Qt, QTimer, QUrl
from PyQt6.QtGui import QAction, QCloseEvent, QDesktopServices, QIcon, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from devpanel import APP_NAME, ASSETS_DIR, VERSION
from devpanel import core as backend
from devpanel.models import ActionResult, LogResult, ServiceConfig, ServiceStatus
from devpanel.ui.db_studio import DatabaseStudioWidget
from devpanel.ui.icons import svg_icon, svg_pixmap
from devpanel.ui.theme import CATEGORY_META, CATEGORY_ORDER, DARK_STYLESHEET
from devpanel.ui.widgets import (
    AddServiceDialog,
    ConfirmDangerDialog,
    LogSyntaxHighlighter,
    ServiceRowCard,
    StatusDot,
    TaskWorker,
)

POLL_INTERVAL_MS = 2500


def _open_url_or_path(target: str) -> None:
    if not target:
        return
    expanded = str(Path(target).expanduser()) if not target.startswith(("http://", "https://")) else target
    if target.startswith(("http://", "https://")):
        url = QUrl(target)
    else:
        url = QUrl.fromLocalFile(expanded)
    if not QDesktopServices.openUrl(url):
        if shutil.which("xdg-open"):
            subprocess.Popen(
                ["xdg-open", expanded],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )


def _open_terminal_in(workdir: str) -> bool:
    folder = str(Path(workdir).expanduser())
    if not Path(folder).is_dir():
        return False
    candidates: list[tuple[str, list[str]]] = [
        ("konsole", ["konsole", "--workdir", folder]),
        ("kitty", ["kitty", "--directory", folder]),
        ("alacritty", ["alacritty", "--working-directory", folder]),
        ("ghostty", ["ghostty", f"--working-directory={folder}"]),
        ("wezterm", ["wezterm", "start", "--cwd", folder]),
        ("xfce4-terminal", ["xfce4-terminal", f"--working-directory={folder}"]),
        ("gnome-terminal", ["gnome-terminal", f"--working-directory={folder}"]),
        ("xterm", ["xterm"]),
    ]
    for binary, cmd in candidates:
        if shutil.which(binary):
            subprocess.Popen(
                cmd,
                cwd=folder,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return True
    return False


def _parse_memory_mb(mem_str: str) -> float:
    text = (mem_str or "").strip().upper()
    if not text or text == "-":
        return 0.0
    parts = text.split()
    if len(parts) != 2:
        return 0.0
    try:
        val = float(parts[0])
    except ValueError:
        return 0.0
    unit = parts[1]
    if unit == "GB":
        return val * 1024.0
    if unit == "MB":
        return val
    if unit == "KB":
        return val / 1024.0
    if unit == "B":
        return val / (1024.0 * 1024.0)
    return 0.0


def _format_total_memory(mb: float) -> str:
    if mb <= 0.0:
        return "0 MB"
    if mb >= 1024.0:
        return f"{mb / 1024.0:.2f} GB"
    return f"{mb:.1f} MB"


def _shorten_home(path: str) -> str:
    if not path:
        return "-"
    home = str(Path.home())
    if path.startswith(home + "/"):
        return "~" + path[len(home) :]
    return path


class DevPanelWindow(QMainWindow):
    """Universal local service, log inspector, and MariaDB studio control panel."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1180, 760)
        self.setMinimumSize(920, 600)

        self._icon = self._load_app_icon()
        if not self._icon.isNull():
            self.setWindowIcon(self._icon)

        self._workers: list[TaskWorker] = []
        self._poll_in_flight = False
        self._quitting = False
        self._tray_hint_shown = False
        self._configs: list[ServiceConfig] = []
        self._cards: dict[str, ServiceRowCard] = {}
        self._section_widgets: list[tuple[QWidget, list[tuple[ServiceRowCard, QFrame | None]]]] = []
        self._statuses: dict[str, ServiceStatus] = {}
        self._log_sources: list[dict[str, Any]] = []
        self._raw_log_text: str = ""
        self._db_loaded_once = False
        self._activity_expanded = False
        self._log_autorefresh_enabled = True

        # ---- Root layout: sidebar rail + stacked pages + collapsible activity footer ----
        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.sidebar = self._build_sidebar()
        root.addWidget(self.sidebar)

        right_container = QWidget()
        right_layout = QVBoxLayout(right_container)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)

        self.pages = QStackedWidget()
        self.services_page = self._build_services_page()
        self.logs_page = self._build_logs_page()
        self.database_page = DatabaseStudioWidget(self)
        self.database_page.activity_logged.connect(
            lambda msg, is_err: self._log_activity(msg, is_error=is_err)
        )
        self.database_page.start_mariadb_requested.connect(
            lambda: self._run_service_action("mariadb", "start", None)
        )
        self.pages.addWidget(self.services_page)
        self.pages.addWidget(self.logs_page)
        self.pages.addWidget(self.database_page)
        right_layout.addWidget(self.pages, 1)

        self.activity_drawer = self._build_activity_drawer()
        right_layout.addWidget(self.activity_drawer)

        root.addWidget(right_container, 1)

        # Keyboard shortcuts
        QShortcut(QKeySequence("Ctrl+Q"), self).activated.connect(self.quit_app)
        QShortcut(QKeySequence("Ctrl+1"), self).activated.connect(lambda: self._switch_page(0))
        QShortcut(QKeySequence("Ctrl+2"), self).activated.connect(lambda: self._switch_page(1))
        QShortcut(QKeySequence("Ctrl+3"), self).activated.connect(lambda: self._switch_page(2))

        # System tray
        self.tray: QSystemTrayIcon | None = None
        self._tray_menu: QMenu | None = None
        self._setup_tray()

        # Initial state
        self._switch_page(0)
        self._rebuild_service_cards(backend.list_service_configs())
        self._refresh_log_sources_combo()
        self._log_activity(f"{APP_NAME} v{VERSION} ready")

        # Initial async fetch + periodic polling
        self.refresh_all()
        self.poll_timer = QTimer(self)
        self.poll_timer.timeout.connect(self._on_poll_tick)
        self.poll_timer.start(POLL_INTERVAL_MS)

    # ------------------------------------------------------------------
    # App Icon & Sidebar
    # ------------------------------------------------------------------

    def _load_app_icon(self) -> QIcon:
        icon_path = ASSETS_DIR / "icon.png"
        if icon_path.exists():
            return QIcon(str(icon_path))
        return QIcon()

    def _build_sidebar(self) -> QFrame:
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(214)

        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(12, 16, 12, 12)
        layout.setSpacing(6)

        # Brand header
        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(4, 2, 4, 10)
        brand_row.setSpacing(9)

        icon_lbl = QLabel()
        icon_lbl.setFixedSize(28, 28)
        if not self._icon.isNull():
            icon_lbl.setPixmap(self._icon.pixmap(28, 28))
        brand_row.addWidget(icon_lbl)

        title_lbl = QLabel(APP_NAME)
        title_lbl.setObjectName("BrandTitle")
        brand_row.addWidget(title_lbl)

        ver_lbl = QLabel(f"v{VERSION.rsplit('.', 1)[0]}")
        ver_lbl.setObjectName("BrandVersion")
        brand_row.addWidget(ver_lbl)
        brand_row.addStretch(1)
        layout.addLayout(brand_row)

        # Workspace navigation group
        nav_hdr = QLabel("WORKSPACE")
        nav_hdr.setObjectName("SidebarSectionLabel")
        layout.addWidget(nav_hdr)

        self._nav_specs = [
            ("Services", "server"),
            ("Logs", "terminal"),
            ("Database", "database"),
        ]
        self._nav_buttons: list[QPushButton] = []
        for idx, (label, icon_name) in enumerate(self._nav_specs):
            btn = self._make_nav_btn(label, icon_name, idx)
            self._nav_buttons.append(btn)
            layout.addWidget(btn)

        self.nav_services_btn, self.nav_logs_btn, self.nav_db_btn = self._nav_buttons

        layout.addStretch(1)

        # Compact Runtime Status & Global Controls Card
        footer = QFrame()
        footer.setObjectName("SidebarFooter")
        foot_layout = QVBoxLayout(footer)
        foot_layout.setContentsMargins(11, 11, 11, 11)
        foot_layout.setSpacing(8)

        status_row = QHBoxLayout()
        status_row.setContentsMargins(0, 0, 0, 0)
        status_row.setSpacing(6)
        self.footer_dot = StatusDot("stopped", diameter=7, parent=footer)
        status_row.addWidget(self.footer_dot)
        self.stat_active_val = QLabel("All stopped")
        self.stat_active_val.setObjectName("SidebarFooterStatus")
        status_row.addWidget(self.stat_active_val)
        status_row.addStretch(1)
        foot_layout.addLayout(status_row)

        self.stat_ram_val = QLabel("0 MB · 0/0")
        self.stat_ram_val.setObjectName("SidebarFooterMeta")
        self.stat_ram_val.setContentsMargins(18, 0, 0, 0)
        foot_layout.addWidget(self.stat_ram_val)

        ctrl_row = QHBoxLayout()
        ctrl_row.setContentsMargins(0, 2, 0, 0)
        ctrl_row.setSpacing(6)

        self.start_all_btn = QPushButton(" Start All")
        self.start_all_btn.setObjectName("StartBtn")
        self.start_all_btn.setIcon(svg_icon("play", color="#34d399", size=10))
        self.start_all_btn.setIconSize(QSize(10, 10))
        self.start_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_all_btn.setToolTip("Nyalakan service utama (TeleCloud dan MariaDB)")
        self.start_all_btn.clicked.connect(lambda: self._run_control_all("start"))
        ctrl_row.addWidget(self.start_all_btn, 1)

        self.stop_all_btn = QPushButton(" Stop")
        self.stop_all_btn.setObjectName("StopBtn")
        self.stop_all_btn.setIcon(svg_icon("square", color="#f87171", size=9))
        self.stop_all_btn.setIconSize(QSize(9, 9))
        self.stop_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_all_btn.setToolTip("Matikan semua service yang sedang aktif")
        self.stop_all_btn.clicked.connect(lambda: self._run_control_all("stop"))
        ctrl_row.addWidget(self.stop_all_btn, 1)

        foot_layout.addLayout(ctrl_row)
        layout.addWidget(footer)
        return sidebar

    def _make_nav_btn(self, text: str, icon_name: str, page_index: int) -> QPushButton:
        btn = QPushButton(f"  {text}")
        btn.setObjectName("NavBtn")
        btn.setIcon(svg_icon(icon_name, color="#8c93a6", size=15))
        btn.setIconSize(QSize(15, 15))
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setProperty("active", False)
        btn.clicked.connect(lambda: self._switch_page(page_index))
        return btn

    def _switch_page(self, index: int) -> None:
        self.pages.setCurrentIndex(index)
        for i, btn in enumerate(self._nav_buttons):
            active = i == index
            btn.setProperty("active", active)
            icon_name = self._nav_specs[i][1]
            btn.setIcon(svg_icon(icon_name, color="#7ea6ff" if active else "#8c93a6", size=15))
            if not active and btn.hasFocus():
                btn.clearFocus()
            btn.style().unpolish(btn)
            btn.style().polish(btn)

        if index == 1:
            self._refresh_log_sources_combo(preserve_selection=True)
            self.load_selected_log()
        elif index == 2 and not self._db_loaded_once:
            self._db_loaded_once = True
            self.database_page.refresh_all()

    # ------------------------------------------------------------------
    # Page 0: Services
    # ------------------------------------------------------------------

    def _build_services_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(26, 20, 26, 14)
        layout.setSpacing(14)

        # Header row: Title + Search + Refresh + Primary CTA
        header = QHBoxLayout()
        header.setSpacing(8)

        title = QLabel("Services")
        title.setObjectName("PageTitle")
        header.addWidget(title)

        header.addSpacing(8)

        self.service_search_input = QLineEdit()
        self.service_search_input.setObjectName("SearchInput")
        self.service_search_input.setPlaceholderText("Filter services by name, port, or state...")
        self.service_search_input.setClearButtonEnabled(True)
        self.service_search_input.setMaximumWidth(300)
        self.service_search_input.textChanged.connect(self._apply_service_filter)
        header.addWidget(self.service_search_input, 1)

        header.addStretch(1)

        refresh_btn = QPushButton()
        refresh_btn.setObjectName("IconBtn")
        refresh_btn.setIcon(svg_icon("refresh", color="#a6adbe", size=14))
        refresh_btn.setIconSize(QSize(14, 14))
        refresh_btn.setToolTip("Refresh status semua service")
        refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        refresh_btn.clicked.connect(self.refresh_all)
        header.addWidget(refresh_btn)

        self.add_service_btn = QPushButton(" Add Service")
        self.add_service_btn.setObjectName("PrimaryBtn")
        self.add_service_btn.setIcon(svg_icon("plus", color="#ffffff", size=13, stroke_width=2.2))
        self.add_service_btn.setIconSize(QSize(13, 13))
        self.add_service_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_service_btn.clicked.connect(self._open_add_service_dialog)
        header.addWidget(self.add_service_btn)

        layout.addLayout(header)

        # Compact inline summary strip (real live metrics only)
        summary_strip = QFrame()
        summary_strip.setObjectName("OverviewStrip")
        s_lay = QHBoxLayout(summary_strip)
        s_lay.setContentsMargins(14, 9, 14, 9)
        s_lay.setSpacing(16)

        self._svc_metrics: dict[str, QLabel] = {}
        for idx, (key, label) in enumerate(
            [("active", "RUNNING"), ("memory", "MEMORY"), ("installed", "INSTALLED"), ("tunnels", "ENDPOINTS")]
        ):
            if idx > 0:
                div = QFrame()
                div.setObjectName("StripDivider")
                s_lay.addWidget(div)
            col = QVBoxLayout()
            col.setContentsMargins(0, 0, 0, 0)
            col.setSpacing(2)
            l_lbl = QLabel(label)
            l_lbl.setObjectName("MetricLabel")
            v_lbl = QLabel("-")
            v_lbl.setObjectName("MetricValue")
            col.addWidget(l_lbl)
            col.addWidget(v_lbl)
            self._svc_metrics[key] = v_lbl
            s_lay.addLayout(col)

        s_lay.addStretch(1)
        self.services_meta_lbl = QLabel("")
        self.services_meta_lbl.setObjectName("PageMeta")
        s_lay.addWidget(self.services_meta_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(summary_strip)

        # Autostart notice banner
        self.autostart_banner = QFrame()
        self.autostart_banner.setObjectName("AutostartBanner")
        banner_layout = QHBoxLayout(self.autostart_banner)
        banner_layout.setContentsMargins(12, 9, 12, 9)
        banner_layout.setSpacing(10)

        warn_icon = QLabel()
        warn_icon.setPixmap(svg_pixmap("alert", color="#f59e0b", size=15))
        warn_icon.setFixedSize(16, 16)
        banner_layout.addWidget(warn_icon)

        self.autostart_lbl = QLabel()
        self.autostart_lbl.setObjectName("BannerText")
        self.autostart_lbl.setWordWrap(True)
        banner_layout.addWidget(self.autostart_lbl, 1)

        self.disable_autostart_btn = QPushButton("Disable Autostart")
        self.disable_autostart_btn.setObjectName("WarnBtn")
        self.disable_autostart_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.disable_autostart_btn.clicked.connect(self._run_disable_autostart)
        banner_layout.addWidget(self.disable_autostart_btn)

        self.autostart_banner.setVisible(False)
        layout.addWidget(self.autostart_banner)

        # Empty filter notice (hidden unless search matches 0 cards)
        self.service_empty_filter = QFrame()
        self.service_empty_filter.setObjectName("EmptyCard")
        ef_lay = QHBoxLayout(self.service_empty_filter)
        ef_lay.setContentsMargins(18, 16, 18, 16)
        ef_lay.setSpacing(12)
        self.service_empty_lbl = QLabel("Tidak ada service yang cocok dengan pencarian.")
        self.service_empty_lbl.setObjectName("EmptyDesc")
        ef_lay.addWidget(self.service_empty_lbl, 1)
        reset_filter_btn = QPushButton("Reset Filter")
        reset_filter_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        reset_filter_btn.clicked.connect(lambda: self.service_search_input.clear())
        ef_lay.addWidget(reset_filter_btn)
        self.service_empty_filter.setVisible(False)
        layout.addWidget(self.service_empty_filter)

        # Scrollable grouped service sections
        self.services_scroll = QScrollArea()
        self.services_scroll.setWidgetResizable(True)
        self.services_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self.services_canvas = QWidget()
        self.services_canvas.setObjectName("ScrollCanvas")
        self.services_list_layout = QVBoxLayout(self.services_canvas)
        self.services_list_layout.setContentsMargins(0, 2, 6, 14)
        self.services_list_layout.setSpacing(16)
        self.services_scroll.setWidget(self.services_canvas)

        layout.addWidget(self.services_scroll, 1)
        return page

    def _clear_layout(self, layout: QVBoxLayout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            sub_layout = item.layout()
            if widget is not None:
                widget.deleteLater()
            elif sub_layout is not None:
                self._clear_layout(sub_layout)  # type: ignore[arg-type]

    def _rebuild_service_cards(self, configs: list[ServiceConfig]) -> None:
        self._configs = list(configs)
        self._cards.clear()
        self._section_widgets.clear()
        self._clear_layout(self.services_list_layout)

        grouped: dict[str, list[ServiceConfig]] = {cat: [] for cat in CATEGORY_ORDER}
        for cfg in self._configs:
            cat = cfg.category if cfg.category in grouped else "custom"
            grouped[cat].append(cfg)

        for cat in CATEGORY_ORDER:
            items = grouped[cat]
            if not items:
                continue

            sec_widget = QWidget()
            sec_layout = QVBoxLayout(sec_widget)
            sec_layout.setContentsMargins(0, 0, 0, 0)
            sec_layout.setSpacing(7)

            label, _desc = CATEGORY_META.get(cat, (cat.capitalize(), ""))
            sec_hdr = QHBoxLayout()
            sec_hdr.setContentsMargins(4, 0, 4, 0)
            sec_hdr.setSpacing(7)

            title_lbl = QLabel(label.upper())
            title_lbl.setObjectName("SectionTitle")
            sec_hdr.addWidget(title_lbl)

            count_lbl = QLabel(str(len(items)))
            count_lbl.setObjectName("SectionCount")
            sec_hdr.addWidget(count_lbl)
            sec_hdr.addStretch(1)
            sec_layout.addLayout(sec_hdr)

            group_box = QFrame(sec_widget)
            group_box.setObjectName("GroupBox")
            group_layout = QVBoxLayout(group_box)
            group_layout.setContentsMargins(0, 0, 0, 0)
            group_layout.setSpacing(0)

            sec_cards: list[tuple[ServiceRowCard, QFrame | None]] = []
            total = len(items)
            for idx, cfg in enumerate(items):
                div: QFrame | None = None
                if idx > 0:
                    div = QFrame(group_box)
                    div.setObjectName("RowDivider")
                    group_layout.addWidget(div)

                card = ServiceRowCard(cfg, group_box)
                card.set_group_position(first=(idx == 0), last=(idx == total - 1))
                card.action_requested.connect(self._run_service_action)
                card.install_apache_requested.connect(self._run_install_apache)
                card.view_logs_requested.connect(self._open_logs_for_service)
                card.open_url_requested.connect(self._handle_open_url)
                card.open_path_requested.connect(self._handle_open_path)
                card.open_terminal_requested.connect(self._handle_open_terminal)
                card.remove_requested.connect(self._confirm_remove_service)
                card.copy_requested.connect(self._copy_to_clipboard)

                if cfg.id in self._statuses:
                    card.update_status(self._statuses[cfg.id])

                group_layout.addWidget(card)
                self._cards[cfg.id] = card
                sec_cards.append((card, div))

            sec_layout.addWidget(group_box)
            self.services_list_layout.addWidget(sec_widget)
            self._section_widgets.append((sec_widget, sec_cards))

        self.services_list_layout.addStretch(1)
        self._apply_service_filter()

    def _apply_service_filter(self) -> None:
        query = self.service_search_input.text().strip()
        total_visible = 0

        for sec_widget, sec_cards in self._section_widgets:
            visible_cards: list[ServiceRowCard] = []
            for card, div in sec_cards:
                matched = card.matches_filter(query)
                card.setVisible(matched)
                if div is not None:
                    div.setVisible(matched and len(visible_cards) > 0)
                if matched:
                    visible_cards.append(card)
                    total_visible += 1

            for idx, card in enumerate(visible_cards):
                card.set_group_position(first=(idx == 0), last=(idx == len(visible_cards) - 1))
            sec_widget.setVisible(bool(visible_cards))

        show_empty = bool(query) and total_visible == 0
        self.service_empty_filter.setVisible(show_empty)
        if show_empty:
            self.service_empty_lbl.setText(f"Tidak ada service yang cocok dengan '{query}'.")

    # ------------------------------------------------------------------
    # Page 1: Logs (Modern Terminal Inspector with Search & Highlighting)
    # ------------------------------------------------------------------

    def _build_logs_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(26, 20, 26, 14)
        layout.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(8)

        title = QLabel("Logs")
        title.setObjectName("PageTitle")
        header.addWidget(title)
        header.addSpacing(6)

        self.log_source_combo = QComboBox()
        self.log_source_combo.setMinimumWidth(220)
        self.log_source_combo.currentIndexChanged.connect(self.load_selected_log)
        header.addWidget(self.log_source_combo, 1)

        self.log_lines_combo = QComboBox()
        for count in (100, 150, 300, 500):
            self.log_lines_combo.addItem(f"{count} lines", count)
        self.log_lines_combo.setCurrentIndex(1)
        self.log_lines_combo.currentIndexChanged.connect(self.load_selected_log)
        header.addWidget(self.log_lines_combo)

        self.log_live_btn = QPushButton(" Live")
        self.log_live_btn.setObjectName("LiveToggleBtn")
        self.log_live_btn.setCheckable(True)
        self.log_live_btn.setChecked(True)
        self.log_live_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.log_live_btn.setToolTip("Auto-refresh log setiap 2.5 detik")
        self.log_live_btn.toggled.connect(self._toggle_log_live)
        self._sync_log_live_btn()
        header.addWidget(self.log_live_btn)

        copy_log_btn = QPushButton(" Copy")
        copy_log_btn.setIcon(svg_icon("copy", color="#a6adbe", size=12))
        copy_log_btn.setIconSize(QSize(12, 12))
        copy_log_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        copy_log_btn.clicked.connect(
            lambda: self._copy_to_clipboard(self.log_console.toPlainText(), "Log")
        )
        header.addWidget(copy_log_btn)

        clear_log_btn = QPushButton("Clear")
        clear_log_btn.setObjectName("GhostBtn")
        clear_log_btn.setToolTip("Bersihkan tampilan konsol (file log asli tetap aman)")
        clear_log_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_log_btn.clicked.connect(self._clear_log_view)
        header.addWidget(clear_log_btn)

        self.log_refresh_btn = QPushButton()
        self.log_refresh_btn.setObjectName("IconBtn")
        self.log_refresh_btn.setIcon(svg_icon("refresh", color="#a6adbe", size=14))
        self.log_refresh_btn.setIconSize(QSize(14, 14))
        self.log_refresh_btn.setToolTip("Refresh log sekarang")
        self.log_refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.log_refresh_btn.clicked.connect(self.load_selected_log)
        header.addWidget(self.log_refresh_btn)

        layout.addLayout(header)

        # Unified Terminal Surface (integrated path + search filter + line counter + highlighter)
        surface = QFrame()
        surface.setObjectName("SurfacePanel")
        surf_layout = QVBoxLayout(surface)
        surf_layout.setContentsMargins(0, 0, 0, 0)
        surf_layout.setSpacing(0)

        surf_hdr = QFrame()
        surf_hdr.setObjectName("SurfaceHeader")
        hdr_layout = QHBoxLayout(surf_hdr)
        hdr_layout.setContentsMargins(14, 7, 10, 7)
        hdr_layout.setSpacing(10)

        term_ico = QLabel()
        term_ico.setPixmap(svg_pixmap("terminal", color="#7ea6ff", size=13))
        term_ico.setFixedSize(14, 14)
        hdr_layout.addWidget(term_ico)

        self.log_path_lbl = QLabel("-")
        self.log_path_lbl.setObjectName("SurfacePath")
        self.log_path_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        hdr_layout.addWidget(self.log_path_lbl, 1)

        self.log_line_count_lbl = QLabel("0 lines")
        self.log_line_count_lbl.setObjectName("SectionCount")
        hdr_layout.addWidget(self.log_line_count_lbl)

        self.log_filter_input = QLineEdit()
        self.log_filter_input.setObjectName("SearchInput")
        self.log_filter_input.setPlaceholderText("Filter log lines...")
        self.log_filter_input.setClearButtonEnabled(True)
        self.log_filter_input.setFixedWidth(210)
        self.log_filter_input.textChanged.connect(self._render_filtered_log)
        hdr_layout.addWidget(self.log_filter_input)

        surf_layout.addWidget(surf_hdr)

        self.log_console = QPlainTextEdit()
        self.log_console.setObjectName("LogConsole")
        self.log_console.setReadOnly(True)
        self.log_console.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self._log_highlighter = LogSyntaxHighlighter(self.log_console.document())
        surf_layout.addWidget(self.log_console, 1)

        layout.addWidget(surface, 1)
        return page

    def _toggle_log_live(self, checked: bool) -> None:
        self._log_autorefresh_enabled = checked
        self._sync_log_live_btn()
        if self._log_autorefresh_enabled:
            self.load_selected_log()

    def _sync_log_live_btn(self) -> None:
        on = self._log_autorefresh_enabled
        self.log_live_btn.setIcon(svg_icon("activity", color="#34d399" if on else "#8c93a6", size=12))
        self.log_live_btn.setIconSize(QSize(12, 12))

    def _clear_log_view(self) -> None:
        self._raw_log_text = ""
        self.log_console.clear()
        self.log_line_count_lbl.setText("0 lines")

    def _render_filtered_log(self) -> None:
        q = self.log_filter_input.text().strip().lower()
        all_lines = self._raw_log_text.splitlines() if self._raw_log_text else []
        if q:
            shown_lines = [ln for ln in all_lines if q in ln.lower()]
            content = "\n".join(shown_lines) if shown_lines else f"(Tidak ada baris log yang cocok dengan '{q}')"
            self.log_line_count_lbl.setText(f"{len(shown_lines)} / {len(all_lines)} lines")
        else:
            content = self._raw_log_text
            self.log_line_count_lbl.setText(f"{len(all_lines)} lines")

        sb = self.log_console.verticalScrollBar()
        at_bottom = sb.value() >= sb.maximum() - 10
        if self.log_console.toPlainText() != content:
            self.log_console.setPlainText(content)
            if at_bottom:
                sb.setValue(sb.maximum())

    def _refresh_log_sources_combo(self, preserve_selection: bool = False) -> None:
        current_id = self.log_source_combo.currentData() if preserve_selection else None
        self._log_sources = backend.list_log_sources()

        self.log_source_combo.blockSignals(True)
        self.log_source_combo.clear()
        for src in self._log_sources:
            suffix = "" if src.get("exists") else " (empty)"
            self.log_source_combo.addItem(f"{src['label']}{suffix}", src["id"])

        if current_id:
            idx = self.log_source_combo.findData(current_id)
            if idx >= 0:
                self.log_source_combo.setCurrentIndex(idx)
        self.log_source_combo.blockSignals(False)

    def _open_logs_for_service(self, service_id: str) -> None:
        self._refresh_log_sources_combo(preserve_selection=False)
        src_id = backend.get_service_log_source_id(service_id)
        if src_id:
            idx = self.log_source_combo.findData(src_id)
            if idx >= 0:
                self.log_source_combo.setCurrentIndex(idx)
        self._switch_page(1)

    def load_selected_log(self) -> None:
        src_id = self.log_source_combo.currentData()
        if not src_id:
            self.log_path_lbl.setText("-")
            self._raw_log_text = "(Belum ada sumber log terdaftar)"
            self._render_filtered_log()
            return
        lines = int(self.log_lines_combo.currentData() or 150)

        def _fetch() -> LogResult:
            return backend.read_log(str(src_id), lines=lines)

        def _done(res: LogResult) -> None:
            if not isinstance(res, LogResult):
                return
            full_path = res.path or "-"
            self.log_path_lbl.setText(_shorten_home(full_path))
            self.log_path_lbl.setToolTip(full_path)
            if res.ok:
                self._raw_log_text = res.content
            else:
                self._raw_log_text = f"[Error] {res.error}"
            self._render_filtered_log()

        self._run_worker(_fetch, _done)

    # ------------------------------------------------------------------
    # IDE-style Collapsible Activity Footer
    # ------------------------------------------------------------------

    def _build_activity_drawer(self) -> QFrame:
        drawer = QFrame()
        drawer.setObjectName("ActivityBar")
        layout = QVBoxLayout(drawer)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        bar_wrap = QWidget()
        bar = QHBoxLayout(bar_wrap)
        bar.setContentsMargins(14, 5, 14, 5)
        bar.setSpacing(10)

        self.activity_toggle_btn = QPushButton(" Activity")
        self.activity_toggle_btn.setObjectName("ActivityToggleBtn")
        self.activity_toggle_btn.setIcon(svg_icon("chevron-up", color="#8c93a6", size=13))
        self.activity_toggle_btn.setIconSize(QSize(13, 13))
        self.activity_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.activity_toggle_btn.clicked.connect(self._toggle_activity_drawer)
        bar.addWidget(self.activity_toggle_btn)

        self.activity_preview_lbl = QLabel("")
        self.activity_preview_lbl.setObjectName("ActivityPreview")
        bar.addWidget(self.activity_preview_lbl, 1)

        self.activity_clear_btn = QPushButton("Clear")
        self.activity_clear_btn.setObjectName("GhostBtn")
        self.activity_clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.activity_clear_btn.clicked.connect(self._clear_activity_log)
        self.activity_clear_btn.setVisible(False)
        bar.addWidget(self.activity_clear_btn)

        layout.addWidget(bar_wrap)

        self.activity_console = QPlainTextEdit()
        self.activity_console.setObjectName("ActivityConsole")
        self.activity_console.setReadOnly(True)
        self.activity_console.setFixedHeight(140)
        self.activity_console.setVisible(False)
        layout.addWidget(self.activity_console)

        return drawer

    def _toggle_activity_drawer(self) -> None:
        self._activity_expanded = not self._activity_expanded
        self.activity_console.setVisible(self._activity_expanded)
        self.activity_clear_btn.setVisible(self._activity_expanded)
        self.activity_toggle_btn.setIcon(
            svg_icon("chevron-down" if self._activity_expanded else "chevron-up", color="#8c93a6", size=13)
        )

    def _clear_activity_log(self) -> None:
        self.activity_console.clear()
        self.activity_preview_lbl.setText("")

    def _log_activity(self, message: str, *, is_error: bool = False) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        prefix = "ERR" if is_error else "OK"
        line = f"{stamp}  [{prefix}]  {message}"
        self.activity_console.appendPlainText(line)
        self.activity_preview_lbl.setText(f"{stamp}  ·  {message}")
        self.activity_preview_lbl.setStyleSheet(
            "color: #fca5a5;" if is_error else "color: #8c93a6;"
        )

    # ------------------------------------------------------------------
    # Async Worker & Periodic Polling
    # ------------------------------------------------------------------

    def _run_worker(
        self,
        fn: Callable[[], Any],
        on_ok: Callable[[Any], None] | None = None,
        on_err: Callable[[str], None] | None = None,
    ) -> TaskWorker:
        worker = TaskWorker(fn, self)
        self._workers.append(worker)

        def _cleanup() -> None:
            if worker in self._workers:
                self._workers.remove(worker)
            worker.deleteLater()

        def _handle_ok(res: Any) -> None:
            if on_ok:
                on_ok(res)
            _cleanup()

        def _handle_err(err: str) -> None:
            if on_err:
                on_err(err)
            else:
                self._log_activity(err, is_error=True)
            _cleanup()

        worker.finished_ok.connect(_handle_ok)
        worker.finished_err.connect(_handle_err)
        worker.start()
        return worker

    def _on_poll_tick(self) -> None:
        self.refresh_statuses()
        if self.pages.currentIndex() == 1 and self._log_autorefresh_enabled:
            self.load_selected_log()

    def refresh_all(self) -> None:
        self.refresh_statuses(include_configs=True)

    def refresh_statuses(self, *, include_configs: bool = False) -> None:
        if self._poll_in_flight:
            return
        self._poll_in_flight = True

        def _fetch() -> tuple[list[ServiceConfig] | None, list[ServiceStatus]]:
            cfgs = backend.list_service_configs() if include_configs else None
            statuses = backend.get_all_statuses()
            return cfgs, statuses

        def _done(payload: tuple[list[ServiceConfig] | None, list[ServiceStatus]]) -> None:
            self._poll_in_flight = False
            cfgs, statuses = payload
            if cfgs is not None:
                old_ids = [c.id for c in self._configs]
                new_ids = [c.id for c in cfgs]
                if old_ids != new_ids:
                    self._rebuild_service_cards(cfgs)
            self._apply_statuses(statuses)

        def _err(err: str) -> None:
            self._poll_in_flight = False
            self._log_activity(f"Refresh gagal: {err}", is_error=True)

        self._run_worker(_fetch, _done, _err)

    def _apply_statuses(self, statuses: list[ServiceStatus]) -> None:
        self._statuses = {st.id: st for st in statuses}

        active_count = 0
        installed_count = 0
        endpoints_count = 0
        total_ram_mb = 0.0
        autostart_units: list[str] = []

        for st in statuses:
            if st.installed:
                installed_count += 1
            if st.active:
                active_count += 1
                total_ram_mb += _parse_memory_mb(st.memory)
                if st.local_url:
                    endpoints_count += 1
                if st.public_url:
                    endpoints_count += 1
            if st.driver == "systemd" and st.installed and st.enabled_autostart:
                autostart_units.append(st.name)

            card = self._cards.get(st.id)
            if card is not None:
                card.update_status(st)

        ram_str = _format_total_memory(total_ram_mb)
        self.footer_dot.set_state("running" if active_count > 0 else "stopped")
        self.stat_active_val.setText(f"{active_count} running" if active_count > 0 else "All stopped")
        self.stat_ram_val.setText(f"{ram_str} · {active_count}/{installed_count}")

        self._svc_metrics["active"].setText(f"{active_count} / {installed_count}")
        self._svc_metrics["memory"].setText(ram_str)
        self._svc_metrics["installed"].setText(f"{installed_count} services")
        self._svc_metrics["tunnels"].setText(f"{endpoints_count} live" if endpoints_count else "None")
        self.services_meta_lbl.setText(
            f"Updated {datetime.now().strftime('%H:%M:%S')}"
        )

        if autostart_units:
            self.autostart_lbl.setText(
                f"Boot autostart enabled: {', '.join(autostart_units)}. Disable to keep services off on startup."
            )
            self.autostart_banner.setVisible(True)
        else:
            self.autostart_banner.setVisible(False)

        mariadb_st = self._statuses.get("mariadb")
        if mariadb_st:
            self.database_page.set_mariadb_service_status(mariadb_st)

        if self.service_search_input.text().strip():
            self._apply_service_filter()

        self._update_tray_menu(active_count, installed_count)

    # ------------------------------------------------------------------
    # Service Actions & Dialogs
    # ------------------------------------------------------------------

    def _run_service_action(self, service_id: str, action: str, mode: object) -> None:
        mode_str = str(mode) if mode else None
        card = self._cards.get(service_id)
        busy_text = {
            "start": "Starting...",
            "stop": "Stopping...",
            "restart": "Restarting...",
            "reload": "Reloading...",
        }.get(action, "Working...")
        if card:
            card.set_busy(True, busy_text)

        self._log_activity(f"{action} {service_id}" + (f" ({mode_str})" if mode_str else "") + "...")

        def _done(res: ActionResult) -> None:
            if card:
                card.set_busy(False)
            if isinstance(res, ActionResult):
                if res.ok:
                    self._log_activity(res.message or f"{service_id}: {action} ok")
                else:
                    self._log_activity(res.error or f"Failed to {action} {service_id}", is_error=True)
            self.refresh_statuses()
            if service_id == "mariadb" and self.pages.currentIndex() == 2:
                self.database_page.refresh_all()

        def _err(err: str) -> None:
            if card:
                card.set_busy(False)
            self._log_activity(f"Error {action} {service_id}: {err}", is_error=True)
            self.refresh_statuses()

        self._run_worker(lambda: backend.control_service(service_id, action, mode=mode_str), _done, _err)

    def _run_control_all(self, action: str) -> None:
        self.start_all_btn.setEnabled(False)
        self.stop_all_btn.setEnabled(False)
        self._log_activity(f"{action} all...")

        def _done(res: ActionResult) -> None:
            self.start_all_btn.setEnabled(True)
            self.stop_all_btn.setEnabled(True)
            if isinstance(res, ActionResult):
                if res.ok:
                    self._log_activity(res.message or f"{action} all done")
                else:
                    self._log_activity(
                        res.error or res.message or f"{action} all partial error",
                        is_error=True,
                    )
            self.refresh_statuses()
            if self.pages.currentIndex() == 2:
                self.database_page.refresh_all()

        def _err(err: str) -> None:
            self.start_all_btn.setEnabled(True)
            self.stop_all_btn.setEnabled(True)
            self._log_activity(f"Error {action} all: {err}", is_error=True)
            self.refresh_statuses()

        self._run_worker(lambda: backend.control_all(action), _done, _err)

    def _run_disable_autostart(self) -> None:
        self.disable_autostart_btn.setEnabled(False)
        self._log_activity("Disabling systemd autostart...")

        def _done(res: ActionResult) -> None:
            self.disable_autostart_btn.setEnabled(True)
            if isinstance(res, ActionResult):
                self._log_activity(res.message if res.ok else res.error, is_error=not res.ok)
            self.refresh_statuses()

        def _err(err: str) -> None:
            self.disable_autostart_btn.setEnabled(True)
            self._log_activity(f"Failed disabling autostart: {err}", is_error=True)

        self._run_worker(backend.disable_autostart, _done, _err)

    def _run_install_apache(self) -> None:
        dlg = ConfirmDangerDialog(
            "Install Apache (httpd)",
            "Pasang paket Apache (httpd) opsional di port 8080? Proses ini akan meminta izin root (pkexec).",
            confirm_label="Install Apache",
            is_danger=False,
            parent=self,
        )
        if not dlg.exec():
            return

        card = self._cards.get("httpd")
        if card:
            card.set_busy(True, "Installing...")
        self._log_activity("Installing Apache (httpd)...")

        def _done(res: ActionResult) -> None:
            if card:
                card.set_busy(False)
            if isinstance(res, ActionResult):
                self._log_activity(res.message if res.ok else res.error, is_error=not res.ok)
            self.refresh_all()

        def _err(err: str) -> None:
            if card:
                card.set_busy(False)
            self._log_activity(f"Apache install failed: {err}", is_error=True)

        self._run_worker(backend.install_apache, _done, _err)

    def _open_add_service_dialog(self) -> None:
        dlg = AddServiceDialog(backend.add_custom_service, self)
        if dlg.exec() and dlg.created_result:
            self._log_activity(dlg.created_result.message)
            self._refresh_log_sources_combo(preserve_selection=True)
            self.refresh_all()

    def _confirm_remove_service(self, service_id: str) -> None:
        card = self._cards.get(service_id)
        name = card.config.name if card else service_id
        dlg = ConfirmDangerDialog(
            f"Remove Service '{name}'",
            f"Hapus service '{name}' dari DevPanel? Jika sedang berjalan, service akan dihentikan terlebih dahulu.",
            confirm_label="Remove Service",
            is_danger=True,
            parent=self,
        )
        if not dlg.exec():
            return

        def _done(res: ActionResult) -> None:
            if isinstance(res, ActionResult):
                self._log_activity(res.message if res.ok else res.error, is_error=not res.ok)
            self._refresh_log_sources_combo(preserve_selection=True)
            self.refresh_all()

        self._run_worker(lambda: backend.remove_custom_service(service_id), _done)

    # ------------------------------------------------------------------
    # URL, Path, Terminal, Clipboard Helpers
    # ------------------------------------------------------------------

    def _handle_open_url(self, url: str) -> None:
        _open_url_or_path(url)

    def _handle_open_path(self, path: str) -> None:
        _open_url_or_path(path)

    def _handle_open_terminal(self, workdir: str) -> None:
        if not _open_terminal_in(workdir):
            self._log_activity(f"Terminal emulator tidak ditemukan untuk {workdir}", is_error=True)

    def _copy_to_clipboard(self, text: str, label: str = "Text") -> None:
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(text)
            self._log_activity(f"{label} copied to clipboard")

    # ------------------------------------------------------------------
    # System Tray & Lifecycle
    # ------------------------------------------------------------------

    def _setup_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(self._icon, self)
        self.tray.setToolTip(f"{APP_NAME} · Local Services")
        self._tray_menu = QMenu(self)
        self.tray.setContextMenu(self._tray_menu)
        self.tray.activated.connect(self._on_tray_activated)
        self._update_tray_menu(0, len(self._configs))
        self.tray.show()

    def _update_tray_menu(self, active_count: int, installed_count: int) -> None:
        if self.tray is None or self._tray_menu is None:
            return
        self.tray.setToolTip(f"{APP_NAME} · {active_count}/{installed_count} running")

        menu = self._tray_menu
        menu.clear()

        act_open = QAction(f"Open {APP_NAME}", self)
        act_open.triggered.connect(self._restore_from_tray)
        menu.addAction(act_open)

        menu.addSeparator()

        act_start_all = QAction("Start All", self)
        act_start_all.triggered.connect(lambda: self._run_control_all("start"))
        menu.addAction(act_start_all)

        act_stop_all = QAction("Stop All", self)
        act_stop_all.triggered.connect(lambda: self._run_control_all("stop"))
        menu.addAction(act_stop_all)

        quick_configs = [c for c in self._configs if c.include_in_start_all] or self._configs[:3]
        if quick_configs:
            menu.addSeparator()
            for cfg in quick_configs:
                st = self._statuses.get(cfg.id)
                is_active = bool(st and st.active)
                state_dot = "●" if is_active else "○"
                action_verb = "Stop" if is_active else "Start"
                act = QAction(f"{state_dot} {action_verb} {cfg.name}", self)
                if st and st.state == "external":
                    act.setText(f"● {cfg.name} (External)")
                    act.setEnabled(False)
                else:
                    target_action = "stop" if is_active else "start"
                    act.triggered.connect(
                        lambda _checked=False, sid=cfg.id, a=target_action: self._run_service_action(
                            sid, a, None
                        )
                    )
                menu.addAction(act)

        menu.addSeparator()

        act_quit = QAction("Quit", self)
        act_quit.triggered.connect(self.quit_app)
        menu.addAction(act_quit)

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            if self.isVisible() and not self.isMinimized():
                self.hide()
            else:
                self._restore_from_tray()

    def _restore_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def quit_app(self) -> None:
        self._quitting = True
        self.poll_timer.stop()
        self.database_page.wait_workers(1500)
        for worker in list(self._workers):
            if worker.isRunning():
                worker.wait(1500)
        if self.tray is not None:
            self.tray.hide()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if not self._quitting and self.tray is not None and self.tray.isVisible():
            event.ignore()
            self.hide()
            if not self._tray_hint_shown:
                self._tray_hint_shown = True
                self.tray.showMessage(
                    APP_NAME,
                    "DevPanel tetap berjalan di system tray. Klik ikon tray untuk membuka kembali.",
                    QSystemTrayIcon.MessageIcon.Information,
                    2200,
                )
            return
        self.poll_timer.stop()
        self.database_page.wait_workers(1500)
        for worker in list(self._workers):
            if worker.isRunning():
                worker.wait(1500)
        event.accept()


def run_app() -> int:
    """Launch the DevPanel PyQt6 desktop application."""
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setDesktopFileName("devpanel")
    app.setQuitOnLastWindowClosed(False)
    app.setStyleSheet(DARK_STYLESHEET)

    icon_path = ASSETS_DIR / "icon.png"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))

    win = DevPanelWindow()
    win.show()
    return app.exec()
