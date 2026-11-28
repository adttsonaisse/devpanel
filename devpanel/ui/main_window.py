"""Main window, minimalist sidebar navigation, async polling, and system tray for DevPanel."""

from __future__ import annotations

import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from PyQt6.QtCore import QSize, Qt, QTimer, QUrl
from PyQt6.QtGui import QAction, QCloseEvent, QColor, QDesktopServices, QIcon, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QStackedWidget,
    QSystemTrayIcon,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from devpanel import APP_NAME, ASSETS_DIR, VERSION
from devpanel import core as backend
from devpanel.models import ActionResult, LogResult, ServiceConfig, ServiceStatus
from devpanel.ui.icons import svg_icon, svg_pixmap
from devpanel.ui.theme import CATEGORY_META, CATEGORY_ORDER, DARK_STYLESHEET
from devpanel.ui.widgets import (
    AddServiceDialog,
    DbCredentialsDialog,
    ServiceRowCard,
    StatusBadge,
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
        return "~" + path[len(home):]
    return path


class DevPanelWindow(QMainWindow):
    """Universal local service & project control panel."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1060, 720)
        self.setMinimumSize(860, 560)

        self._icon = self._load_app_icon()
        if not self._icon.isNull():
            self.setWindowIcon(self._icon)

        self._workers: list[TaskWorker] = []
        self._poll_in_flight = False
        self._quitting = False
        self._tray_hint_shown = False
        self._configs: list[ServiceConfig] = []
        self._cards: dict[str, ServiceRowCard] = {}
        self._statuses: dict[str, ServiceStatus] = {}
        self._log_sources: list[dict[str, Any]] = []
        self._db_loaded_once = False
        self._last_auto_sql = ""
        self._activity_expanded = False
        self._log_autorefresh_enabled = True

        # ---- Root layout: minimalist left rail + main workspace + IDE status drawer ----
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
        self.database_page = self._build_database_page()
        self.pages.addWidget(self.services_page)
        self.pages.addWidget(self.logs_page)
        self.pages.addWidget(self.database_page)
        right_layout.addWidget(self.pages, 1)

        self.activity_drawer = self._build_activity_drawer()
        right_layout.addWidget(self.activity_drawer)

        root.addWidget(right_container, 1)

        # Shortcuts
        quit_shortcut = QShortcut(QKeySequence("Ctrl+Q"), self)
        quit_shortcut.activated.connect(self.quit_app)

        # System tray
        self.tray: QSystemTrayIcon | None = None
        self._tray_menu: QMenu | None = None
        self._setup_tray()

        # Initial UI setup
        self._switch_page(0)
        self._rebuild_service_cards(backend.list_service_configs())
        self._refresh_log_sources_combo()
        self._refresh_db_credentials_label()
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
        sidebar.setFixedWidth(198)

        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(12, 16, 12, 12)
        layout.setSpacing(4)

        # Compact brand header
        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(4, 2, 4, 10)
        brand_row.setSpacing(9)

        icon_lbl = QLabel()
        icon_lbl.setFixedSize(26, 26)
        if not self._icon.isNull():
            icon_lbl.setPixmap(self._icon.pixmap(26, 26))
        brand_row.addWidget(icon_lbl)

        title_lbl = QLabel(APP_NAME)
        title_lbl.setObjectName("BrandTitle")
        brand_row.addWidget(title_lbl)

        ver_lbl = QLabel(f"v{VERSION.rsplit('.', 1)[0]}")
        ver_lbl.setObjectName("BrandVersion")
        brand_row.addWidget(ver_lbl)
        brand_row.addStretch(1)
        layout.addLayout(brand_row)

        layout.addSpacing(4)

        # Navigation buttons with crisp SVG icons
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

        # Minimal footer readout (zero box-inside-box clutter)
        footer = QFrame()
        footer.setObjectName("SidebarFooter")
        foot_layout = QVBoxLayout(footer)
        foot_layout.setContentsMargins(6, 12, 6, 4)
        foot_layout.setSpacing(4)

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

        ram_row = QHBoxLayout()
        ram_row.setContentsMargins(19, 0, 0, 0)
        ram_row.setSpacing(0)
        self.stat_ram_val = QLabel("0 MB memory")
        self.stat_ram_val.setObjectName("SidebarFooterMeta")
        ram_row.addWidget(self.stat_ram_val)
        ram_row.addStretch(1)
        foot_layout.addLayout(ram_row)

        layout.addWidget(footer)
        return sidebar

    def _make_nav_btn(self, text: str, icon_name: str, page_index: int) -> QPushButton:
        btn = QPushButton(f"  {text}")
        btn.setObjectName("NavBtn")
        btn.setIcon(svg_icon(icon_name, color="#8e8e98", size=15))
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
            btn.setIcon(svg_icon(icon_name, color="#f4f4f6" if active else "#7c7c88", size=15))
            btn.style().unpolish(btn)
            btn.style().polish(btn)

        if index == 1:
            self._refresh_log_sources_combo(preserve_selection=True)
            self.load_selected_log()
        elif index == 2 and not self._db_loaded_once:
            self._db_loaded_once = True
            self.refresh_databases()

    # ------------------------------------------------------------------
    # Page 0: Services
    # ------------------------------------------------------------------

    def _build_services_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(28, 22, 28, 16)
        layout.setSpacing(16)

        # Clean top toolbar (quiet hierarchy, monochrome primary CTA)
        header = QHBoxLayout()
        header.setSpacing(8)

        title_row = QHBoxLayout()
        title_row.setSpacing(10)
        title = QLabel("Services")
        title.setObjectName("PageTitle")
        self.services_meta_lbl = QLabel("")
        self.services_meta_lbl.setObjectName("PageMeta")
        title_row.addWidget(title)
        title_row.addWidget(self.services_meta_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addStretch(1)
        header.addLayout(title_row, 1)

        self.start_all_btn = QPushButton("Start All")
        self.start_all_btn.setIcon(svg_icon("play", color="#34d399", size=11))
        self.start_all_btn.setIconSize(QSize(11, 11))
        self.start_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_all_btn.setToolTip("Nyalakan service utama (TeleCloud & MariaDB)")
        self.start_all_btn.clicked.connect(lambda: self._run_control_all("start"))
        header.addWidget(self.start_all_btn)

        self.stop_all_btn = QPushButton("Stop All")
        self.stop_all_btn.setObjectName("StopBtn")
        self.stop_all_btn.setIcon(svg_icon("square", color="#f87171", size=10))
        self.stop_all_btn.setIconSize(QSize(10, 10))
        self.stop_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_all_btn.setToolTip("Matikan semua service yang sedang aktif")
        self.stop_all_btn.clicked.connect(lambda: self._run_control_all("stop"))
        header.addWidget(self.stop_all_btn)

        refresh_btn = QPushButton()
        refresh_btn.setObjectName("IconBtn")
        refresh_btn.setIcon(svg_icon("refresh", color="#9898a4", size=14))
        refresh_btn.setIconSize(QSize(14, 14))
        refresh_btn.setToolTip("Refresh status")
        refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        refresh_btn.clicked.connect(self.refresh_all)
        header.addWidget(refresh_btn)

        self.add_service_btn = QPushButton("Add Service")
        self.add_service_btn.setObjectName("PrimaryBtn")
        self.add_service_btn.setIcon(svg_icon("plus", color="#111113", size=13, stroke_width=2.2))
        self.add_service_btn.setIconSize(QSize(13, 13))
        self.add_service_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_service_btn.clicked.connect(self._open_add_service_dialog)
        header.addWidget(self.add_service_btn)

        layout.addLayout(header)

        # Autostart notice banner (subtle amber strip, hidden unless systemd autostart is enabled)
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

        # Scrollable grouped service sections
        self.services_scroll = QScrollArea()
        self.services_scroll.setWidgetResizable(True)
        self.services_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self.services_canvas = QWidget()
        self.services_canvas.setObjectName("ScrollCanvas")
        self.services_list_layout = QVBoxLayout(self.services_canvas)
        self.services_list_layout.setContentsMargins(0, 2, 6, 14)
        self.services_list_layout.setSpacing(18)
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
            sec_hdr.setSpacing(6)

            title_lbl = QLabel(label.upper())
            title_lbl.setObjectName("SectionTitle")
            sec_hdr.addWidget(title_lbl)

            count_lbl = QLabel(str(len(items)))
            count_lbl.setObjectName("SectionCount")
            sec_hdr.addWidget(count_lbl)
            sec_hdr.addStretch(1)
            sec_layout.addLayout(sec_hdr)

            # Single grouped container with crisp hairline dividers between rows
            group_box = QFrame(sec_widget)
            group_box.setObjectName("GroupBox")
            group_layout = QVBoxLayout(group_box)
            group_layout.setContentsMargins(0, 0, 0, 0)
            group_layout.setSpacing(0)

            total = len(items)
            for idx, cfg in enumerate(items):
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

            sec_layout.addWidget(group_box)
            self.services_list_layout.addWidget(sec_widget)

        self.services_list_layout.addStretch(1)

    # ------------------------------------------------------------------
    # Page 1: Logs (Unified Terminal Inspector)
    # ------------------------------------------------------------------

    def _build_logs_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(28, 22, 28, 16)
        layout.setSpacing(14)

        # Compact single-row header + toolbar
        header = QHBoxLayout()
        header.setSpacing(8)

        title = QLabel("Logs")
        title.setObjectName("PageTitle")
        header.addWidget(title)
        header.addSpacing(8)

        self.log_source_combo = QComboBox()
        self.log_source_combo.setMinimumWidth(240)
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
        self.log_live_btn.setToolTip("Auto-refresh log tiap 2.5 detik")
        self.log_live_btn.toggled.connect(self._toggle_log_live)
        self._sync_log_live_btn()
        header.addWidget(self.log_live_btn)

        copy_log_btn = QPushButton(" Copy")
        copy_log_btn.setIcon(svg_icon("copy", color="#9898a4", size=12))
        copy_log_btn.setIconSize(QSize(12, 12))
        copy_log_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        copy_log_btn.clicked.connect(
            lambda: self._copy_to_clipboard(self.log_console.toPlainText(), "Log")
        )
        header.addWidget(copy_log_btn)

        self.log_refresh_btn = QPushButton()
        self.log_refresh_btn.setObjectName("IconBtn")
        self.log_refresh_btn.setIcon(svg_icon("refresh", color="#9898a4", size=14))
        self.log_refresh_btn.setIconSize(QSize(14, 14))
        self.log_refresh_btn.setToolTip("Refresh log")
        self.log_refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.log_refresh_btn.clicked.connect(self.load_selected_log)
        header.addWidget(self.log_refresh_btn)

        layout.addLayout(header)

        # Unified Terminal Surface (integrated path bar + console)
        surface = QFrame()
        surface.setObjectName("SurfacePanel")
        surf_layout = QVBoxLayout(surface)
        surf_layout.setContentsMargins(0, 0, 0, 0)
        surf_layout.setSpacing(0)

        surf_hdr = QFrame()
        surf_hdr.setObjectName("SurfaceHeader")
        hdr_layout = QHBoxLayout(surf_hdr)
        hdr_layout.setContentsMargins(14, 8, 12, 8)
        hdr_layout.setSpacing(8)

        term_ico = QLabel()
        term_ico.setPixmap(svg_pixmap("terminal", color="#6e6e79", size=13))
        term_ico.setFixedSize(14, 14)
        hdr_layout.addWidget(term_ico)

        self.log_path_lbl = QLabel("-")
        self.log_path_lbl.setObjectName("SurfacePath")
        self.log_path_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        hdr_layout.addWidget(self.log_path_lbl, 1)

        surf_layout.addWidget(surf_hdr)

        self.log_console = QPlainTextEdit()
        self.log_console.setObjectName("LogConsole")
        self.log_console.setReadOnly(True)
        self.log_console.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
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
        self.log_live_btn.setIcon(svg_icon("activity", color="#34d399" if on else "#6e6e79", size=12))
        self.log_live_btn.setIconSize(QSize(12, 12))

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
            self.log_console.setPlainText("(Belum ada sumber log terdaftar)")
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
                sb = self.log_console.verticalScrollBar()
                at_bottom = sb.value() >= sb.maximum() - 10
                self.log_console.setPlainText(res.content)
                if at_bottom:
                    sb.setValue(sb.maximum())
            else:
                self.log_console.setPlainText(f"[Error] {res.error}")

        self._run_worker(_fetch, _done)

    # ------------------------------------------------------------------
    # Page 2: Database (TablePlus-inspired MariaDB Explorer)
    # ------------------------------------------------------------------

    def _build_database_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(28, 22, 28, 16)
        layout.setSpacing(14)

        # Compact top bar: Title + status + clickable connection chip + Refresh
        header = QHBoxLayout()
        header.setSpacing(10)

        title = QLabel("Database")
        title.setObjectName("PageTitle")
        header.addWidget(title)

        self.db_mariadb_badge = StatusBadge("stopped")
        header.addWidget(self.db_mariadb_badge)

        self.db_status_msg = QLabel("")
        self.db_status_msg.setObjectName("PageMeta")
        header.addWidget(self.db_status_msg, 1)

        self.db_start_mariadb_btn = QPushButton("Start MariaDB")
        self.db_start_mariadb_btn.setObjectName("StartBtn")
        self.db_start_mariadb_btn.setIcon(svg_icon("play", color="#34d399", size=11))
        self.db_start_mariadb_btn.setIconSize(QSize(11, 11))
        self.db_start_mariadb_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.db_start_mariadb_btn.clicked.connect(
            lambda: self._run_service_action("mariadb", "start", None)
        )
        self.db_start_mariadb_btn.setVisible(False)
        header.addWidget(self.db_start_mariadb_btn)

        self.db_creds_btn = QPushButton("localhost:3306")
        self.db_creds_btn.setObjectName("CredsChipBtn")
        self.db_creds_btn.setIcon(svg_icon("sliders", color="#8b8b96", size=12))
        self.db_creds_btn.setIconSize(QSize(12, 12))
        self.db_creds_btn.setToolTip("Atur kredensial koneksi MariaDB")
        self.db_creds_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.db_creds_btn.clicked.connect(self._open_db_credentials_dialog)
        header.addWidget(self.db_creds_btn)

        self.db_refresh_btn = QPushButton()
        self.db_refresh_btn.setObjectName("IconBtn")
        self.db_refresh_btn.setIcon(svg_icon("refresh", color="#9898a4", size=14))
        self.db_refresh_btn.setIconSize(QSize(14, 14))
        self.db_refresh_btn.setToolTip("Refresh database & tabel")
        self.db_refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.db_refresh_btn.clicked.connect(self.refresh_databases)
        header.addWidget(self.db_refresh_btn)

        layout.addLayout(header)

        # Main horizontal splitter: Left (Schema Explorer) | Right (Query + Grid)
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # Left explorer pane
        left_pane = QWidget()
        left_layout = QVBoxLayout(left_pane)
        left_layout.setContentsMargins(0, 0, 2, 0)
        left_layout.setSpacing(8)

        db_lbl = QLabel("SCHEMA")
        db_lbl.setObjectName("SectionTitle")
        left_layout.addWidget(db_lbl)

        self.db_combo = QComboBox()
        self.db_combo.currentTextChanged.connect(self._on_db_selected)
        left_layout.addWidget(self.db_combo)

        left_layout.addSpacing(4)

        tables_hdr = QHBoxLayout()
        tables_hdr.setContentsMargins(2, 0, 2, 0)
        tables_hdr.setSpacing(6)
        tbl_lbl = QLabel("TABLES")
        tbl_lbl.setObjectName("SectionTitle")
        self.tables_count_lbl = QLabel("0")
        self.tables_count_lbl.setObjectName("SectionCount")
        tables_hdr.addWidget(tbl_lbl)
        tables_hdr.addWidget(self.tables_count_lbl)
        tables_hdr.addStretch(1)
        left_layout.addLayout(tables_hdr)

        self.tables_list = QListWidget()
        self.tables_list.setIconSize(QSize(13, 13))
        self.tables_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tables_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.tables_list.itemClicked.connect(self._on_table_clicked)
        self.tables_list.itemDoubleClicked.connect(self._on_table_double_clicked)
        left_layout.addWidget(self.tables_list, 1)

        splitter.addWidget(left_pane)

        # Right vertical splitter: SQL Editor panel (top) + Result Grid panel (bottom)
        right_splitter = QSplitter(Qt.Orientation.Vertical)

        # SQL Editor Surface
        sql_panel = QFrame()
        sql_panel.setObjectName("SurfacePanel")
        sql_layout = QVBoxLayout(sql_panel)
        sql_layout.setContentsMargins(0, 0, 0, 0)
        sql_layout.setSpacing(0)

        sql_hdr_frame = QFrame()
        sql_hdr_frame.setObjectName("SurfaceHeader")
        sql_hdr = QHBoxLayout(sql_hdr_frame)
        sql_hdr.setContentsMargins(12, 6, 8, 6)
        sql_hdr.setSpacing(8)

        sql_lbl = QLabel("SQL")
        sql_lbl.setObjectName("SectionTitle")
        sql_hdr.addWidget(sql_lbl)

        hint_lbl = QLabel("Ctrl+Enter to run")
        hint_lbl.setObjectName("SurfacePath")
        sql_hdr.addWidget(hint_lbl)
        sql_hdr.addStretch(1)

        clear_sql_btn = QPushButton("Clear")
        clear_sql_btn.setObjectName("GhostBtn")
        clear_sql_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_sql_btn.clicked.connect(lambda: self.sql_editor.clear())
        sql_hdr.addWidget(clear_sql_btn)

        self.run_sql_btn = QPushButton("Run")
        self.run_sql_btn.setObjectName("PrimaryBtn")
        self.run_sql_btn.setIcon(svg_icon("play", color="#111113", size=10))
        self.run_sql_btn.setIconSize(QSize(10, 10))
        self.run_sql_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.run_sql_btn.setToolTip("Jalankan query (Ctrl+Enter)")
        self.run_sql_btn.clicked.connect(self.run_current_sql)
        sql_hdr.addWidget(self.run_sql_btn)

        sql_layout.addWidget(sql_hdr_frame)

        self.sql_editor = QPlainTextEdit()
        self.sql_editor.setObjectName("SqlEditor")
        self.sql_editor.setPlaceholderText("SELECT * FROM table_name LIMIT 50;")
        sql_layout.addWidget(self.sql_editor, 1)

        run_sc1 = QShortcut(QKeySequence("Ctrl+Return"), self.sql_editor)
        run_sc1.setContext(Qt.ShortcutContext.WidgetShortcut)
        run_sc1.activated.connect(self.run_current_sql)
        run_sc2 = QShortcut(QKeySequence("Ctrl+Enter"), self.sql_editor)
        run_sc2.setContext(Qt.ShortcutContext.WidgetShortcut)
        run_sc2.activated.connect(self.run_current_sql)

        right_splitter.addWidget(sql_panel)

        # Results Grid Surface
        res_panel = QFrame()
        res_panel.setObjectName("SurfacePanel")
        res_layout = QVBoxLayout(res_panel)
        res_layout.setContentsMargins(0, 0, 0, 0)
        res_layout.setSpacing(0)

        res_hdr_frame = QFrame()
        res_hdr_frame.setObjectName("SurfaceHeader")
        res_hdr = QHBoxLayout(res_hdr_frame)
        res_hdr.setContentsMargins(12, 7, 12, 7)
        res_hdr.setSpacing(8)

        res_lbl = QLabel("RESULTS")
        res_lbl.setObjectName("SectionTitle")
        self.sql_meta_lbl = QLabel("")
        self.sql_meta_lbl.setObjectName("SurfacePath")
        res_hdr.addWidget(res_lbl)
        res_hdr.addStretch(1)
        res_hdr.addWidget(self.sql_meta_lbl)
        res_layout.addWidget(res_hdr_frame)

        self.sql_table = QTableWidget()
        self.sql_table.setAlternatingRowColors(True)
        self.sql_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.sql_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectItems)
        self.sql_table.horizontalHeader().setStretchLastSection(True)
        self.sql_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.sql_table.verticalHeader().setVisible(False)
        res_layout.addWidget(self.sql_table, 1)

        right_splitter.addWidget(res_panel)
        right_splitter.setSizes([160, 380])

        splitter.addWidget(right_splitter)
        splitter.setSizes([220, 620])

        layout.addWidget(splitter, 1)
        return page

    def _refresh_db_credentials_label(self) -> None:
        creds = backend.get_db_credentials()
        self.db_creds_btn.setText(f"{creds['user']}@{creds['host']}:{creds['port']}")

    def _open_db_credentials_dialog(self) -> None:
        creds = backend.get_db_credentials()
        dlg = DbCredentialsDialog(creds, backend.save_db_credentials, self)
        if dlg.exec() and dlg.saved_result:
            self._refresh_db_credentials_label()
            self._log_activity(dlg.saved_result.message)
            self.refresh_databases()

    def refresh_databases(self) -> None:
        self.db_status_msg.setText("Loading...")
        self.db_refresh_btn.setEnabled(False)

        def _done(res: ActionResult) -> None:
            self.db_refresh_btn.setEnabled(True)
            if not isinstance(res, ActionResult):
                return
            if not res.ok:
                self.db_status_msg.setText(res.error or "Failed to load databases")
                self.db_combo.blockSignals(True)
                self.db_combo.clear()
                self.db_combo.blockSignals(False)
                self.tables_list.clear()
                self.tables_count_lbl.setText("0")
                return

            dbs: list[str] = res.data.get("databases") or []
            prev = self.db_combo.currentText()
            self.db_combo.blockSignals(True)
            self.db_combo.clear()
            for db in dbs:
                self.db_combo.addItem(db)
            if prev and prev in dbs:
                self.db_combo.setCurrentText(prev)
            elif dbs:
                sys_dbs = {"information_schema", "mysql", "performance_schema", "sys"}
                preferred = next((d for d in dbs if d not in sys_dbs), dbs[0])
                self.db_combo.setCurrentText(preferred)
            self.db_combo.blockSignals(False)

            self.db_status_msg.setText(f"{len(dbs)} schemas")
            if self.db_combo.currentText():
                self._on_db_selected(self.db_combo.currentText())
            else:
                self.tables_list.clear()
                self.tables_count_lbl.setText("0")

        self._run_worker(backend.list_databases, _done)

    def _on_db_selected(self, db_name: str) -> None:
        clean = db_name.strip()
        if not clean:
            self.tables_list.clear()
            self.tables_count_lbl.setText("0")
            return
        self.db_status_msg.setText(f"Loading '{clean}'...")

        def _done(res: ActionResult) -> None:
            if not isinstance(res, ActionResult):
                return
            self.tables_list.clear()
            if not res.ok:
                self.tables_count_lbl.setText("0")
                self.db_status_msg.setText(res.error)
                return
            tables: list[str] = res.data.get("tables") or []
            tbl_icon = svg_icon("table", color="#6c6c77", size=13)
            for tbl in tables:
                item = QListWidgetItem(tbl_icon, tbl)
                self.tables_list.addItem(item)
            self.tables_count_lbl.setText(str(len(tables)))
            self.db_status_msg.setText(f"{clean} · {len(tables)} tables")

        self._run_worker(lambda: backend.list_db_tables(clean), _done)

    def _on_table_clicked(self, item: QListWidgetItem) -> None:
        table_name = item.text().replace("`", "``")
        preview_sql = f"SELECT * FROM `{table_name}` LIMIT 50;"
        cur = self.sql_editor.toPlainText().strip()
        if not cur or cur == self._last_auto_sql:
            self.sql_editor.setPlainText(preview_sql)
            self._last_auto_sql = preview_sql

    def _on_table_double_clicked(self, item: QListWidgetItem) -> None:
        table_name = item.text().replace("`", "``")
        preview_sql = f"SELECT * FROM `{table_name}` LIMIT 50;"
        self.sql_editor.setPlainText(preview_sql)
        self._last_auto_sql = preview_sql
        self.run_current_sql()

    def run_current_sql(self) -> None:
        sql = self.sql_editor.toPlainText().strip()
        if not sql:
            self.sql_meta_lbl.setText("Empty query")
            return
        db_name = self.db_combo.currentText().strip()
        self.run_sql_btn.setEnabled(False)
        self.sql_meta_lbl.setText("Running...")

        def _done(res: ActionResult) -> None:
            self.run_sql_btn.setEnabled(True)
            if not isinstance(res, ActionResult):
                return
            if not res.ok:
                self.sql_meta_lbl.setText(f"Error: {res.error}")
                self._log_activity(f"SQL error: {res.error}", is_error=True)
                return

            cols: list[str] = res.data.get("columns") or []
            rows: list[list[Any]] = res.data.get("rows") or []
            self.sql_table.clear()
            self.sql_table.setColumnCount(len(cols))
            self.sql_table.setRowCount(len(rows))
            self.sql_table.setHorizontalHeaderLabels(cols)

            null_color = QColor("#63636e")
            for r_idx, row in enumerate(rows):
                for c_idx, val in enumerate(row):
                    if c_idx >= len(cols):
                        break
                    if val is None:
                        cell = QTableWidgetItem("NULL")
                        cell.setForeground(null_color)
                    else:
                        cell = QTableWidgetItem(str(val))
                    self.sql_table.setItem(r_idx, c_idx, cell)

            self.sql_table.resizeColumnsToContents()
            self.sql_meta_lbl.setText(res.message)

        self._run_worker(lambda: backend.run_sql_query(db_name, sql), _done)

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
        bar.setContentsMargins(14, 4, 14, 4)
        bar.setSpacing(10)

        self.activity_toggle_btn = QPushButton("Activity")
        self.activity_toggle_btn.setObjectName("ActivityToggleBtn")
        self.activity_toggle_btn.setIcon(svg_icon("chevron-up", color="#7e7e88", size=13))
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
        self.activity_console.setFixedHeight(136)
        self.activity_console.setVisible(False)
        layout.addWidget(self.activity_console)

        return drawer

    def _toggle_activity_drawer(self) -> None:
        self._activity_expanded = not self._activity_expanded
        self.activity_console.setVisible(self._activity_expanded)
        self.activity_clear_btn.setVisible(self._activity_expanded)
        self.activity_toggle_btn.setIcon(
            svg_icon("chevron-down" if self._activity_expanded else "chevron-up", color="#7e7e88", size=13)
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
            "color: #fca5a5;" if is_error else "color: #6e6e79;"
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
        total_ram_mb = 0.0
        autostart_units: list[str] = []

        for st in statuses:
            if st.installed:
                installed_count += 1
            if st.active:
                active_count += 1
                total_ram_mb += _parse_memory_mb(st.memory)
            if st.driver == "systemd" and st.installed and st.enabled_autostart:
                autostart_units.append(st.name)

            card = self._cards.get(st.id)
            if card is not None:
                card.update_status(st)

        # Sidebar footer & Services inline summary
        ram_str = _format_total_memory(total_ram_mb)
        self.footer_dot.set_state("running" if active_count > 0 else "stopped")
        self.stat_active_val.setText(
            f"{active_count} running" if active_count > 0 else "All stopped"
        )
        self.stat_ram_val.setText(f"{ram_str} · {active_count}/{installed_count}")
        self.services_meta_lbl.setText(
            f"{active_count} of {installed_count} running · {ram_str}"
            if active_count > 0
            else f"{installed_count} installed"
        )

        # Autostart banner
        if autostart_units:
            self.autostart_lbl.setText(
                f"Boot autostart enabled: {', '.join(autostart_units)}. Disable to keep services off on startup."
            )
            self.autostart_banner.setVisible(True)
        else:
            self.autostart_banner.setVisible(False)

        # Update Database page MariaDB status
        mariadb_st = self._statuses.get("mariadb")
        if mariadb_st:
            self.db_mariadb_badge.set_state(mariadb_st.state)
            self.db_start_mariadb_btn.setVisible(mariadb_st.installed and not mariadb_st.active)

        # Update Tray tooltip & quick menu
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
                self.refresh_databases()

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
                    self._log_activity(res.error or res.message or f"{action} all partial error", is_error=True)
            self.refresh_statuses()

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
        reply = QMessageBox.question(
            self,
            "Install Apache (httpd)",
            "Pasang paket Apache (httpd) opsional di port 8080? Proses ini akan meminta izin root (pkexec).",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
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
        reply = QMessageBox.question(
            self,
            "Remove Custom Service",
            f"Hapus service '{name}' dari DevPanel? Jika sedang berjalan, service akan dihentikan terlebih dahulu.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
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
        self.tray.setToolTip(f"{APP_NAME} — Local Services")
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
