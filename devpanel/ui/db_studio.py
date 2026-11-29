"""Modern MariaDB Database Studio workspace for DevPanel."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from PyQt6.QtCore import QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QFont, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from devpanel import core as backend
from devpanel.models import ActionResult, ServiceStatus
from devpanel.ui.icons import svg_icon, svg_pixmap
from devpanel.ui.theme import COLORS
from devpanel.ui.widgets import (
    CellInspectorDialog,
    ConfirmDangerDialog,
    CreateDatabaseDialog,
    DbCredentialsDialog,
    SaveSnippetDialog,
    SqlSyntaxHighlighter,
    StatusBadge,
    TaskWorker,
)


def _format_size_mb(size_mb: float) -> str:
    if size_mb <= 0:
        return "0 MB"
    if size_mb < 0.01:
        return "<0.01 MB"
    if size_mb >= 1024:
        return f"{size_mb / 1024.0:.2f} GB"
    return f"{size_mb:.2f} MB"


def _format_rows_compact(count: int) -> str:
    if count >= 1_000_000:
        return f"{count / 1_000_000:.1f}M"
    if count >= 1_000:
        return f"{count / 1_000:.1f}k"
    return str(count)


def _make_table_item(val: Any) -> QTableWidgetItem:
    if val is None:
        item = QTableWidgetItem("NULL")
        font = QFont()
        font.setItalic(True)
        item.setFont(font)
        item.setForeground(QColor("#7e8699"))
        item.setData(Qt.ItemDataRole.UserRole, None)
        return item
    text = str(val)
    single_line = text.replace("\r\n", " ").replace("\n", " ")
    if len(single_line) > 160:
        display = single_line[:157] + "..."
    else:
        display = single_line
    item = QTableWidgetItem(display)
    item.setData(Qt.ItemDataRole.UserRole, text)
    if len(text) > 80 or "\n" in text:
        item.setToolTip("Double-click untuk melihat isi lengkap")
    return item


class DatabaseStudioWidget(QWidget):
    """Full MariaDB Database Studio integrated exclusively with devpanel.core."""

    activity_logged = pyqtSignal(str, bool)  # message, is_error
    start_mariadb_requested = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._workers: list[TaskWorker] = []
        self._online = False
        self._mariadb_status: ServiceStatus | None = None
        self._overview_data: dict[str, Any] = {}

        self._all_databases: list[dict[str, Any]] = []
        self._show_system_dbs = False
        self._selected_db: str = ""

        self._all_tables: list[dict[str, Any]] = []
        self._selected_table: str = ""

        # Data Browser state
        self._browse_offset = 0
        self._browse_limit = 50
        self._browse_total = 0
        self._browse_order_by: str | None = None
        self._browse_order_dir = "ASC"
        self._browse_columns: list[str] = []
        self._browse_rows: list[list[Any]] = []
        self._browse_search_timer = QTimer(self)
        self._browse_search_timer.setSingleShot(True)
        self._browse_search_timer.setInterval(320)
        self._browse_search_timer.timeout.connect(self._on_browse_search_triggered)

        # SQL Console state
        self._sql_columns: list[str] = []
        self._sql_rows: list[list[Any]] = []
        self._history_items: list[dict[str, Any]] = []
        self._snippet_items: list[dict[str, Any]] = []
        self._drawer_visible = True
        self._drawer_mode = "history"  # "history" | "snippets"

        self._active_tab = 0  # 0=Data, 1=Structure, 2=SQL

        self._build_ui()
        self.refresh_credentials_chip()

    # ------------------------------------------------------------------
    # Async Helper & Cleanup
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
                self.activity_logged.emit(err, True)
            _cleanup()

        worker.finished_ok.connect(_handle_ok)
        worker.finished_err.connect(_handle_err)
        worker.start()
        return worker

    def wait_workers(self, timeout_ms: int = 1500) -> None:
        for worker in list(self._workers):
            if worker.isRunning():
                worker.wait(timeout_ms)

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(26, 20, 26, 14)
        root.setSpacing(12)

        # 1. Top Header Bar
        header = QHBoxLayout()
        header.setSpacing(8)

        title = QLabel("Database")
        title.setObjectName("PageTitle")
        header.addWidget(title)

        self.status_badge = StatusBadge("stopped", self)
        header.addWidget(self.status_badge)

        self.header_meta_lbl = QLabel("")
        self.header_meta_lbl.setObjectName("PageMeta")
        header.addWidget(self.header_meta_lbl, 1)

        self.creds_btn = QPushButton("localhost:3306")
        self.creds_btn.setObjectName("CredsChipBtn")
        self.creds_btn.setIcon(svg_icon("plug", color="#7ea6ff", size=12))
        self.creds_btn.setIconSize(QSize(12, 12))
        self.creds_btn.setToolTip("Atur dan tes koneksi MariaDB")
        self.creds_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.creds_btn.clicked.connect(self.open_credentials_dialog)
        header.addWidget(self.creds_btn)

        self.import_sql_btn = QPushButton(" Import .sql")
        self.import_sql_btn.setIcon(svg_icon("upload", color="#a6adbe", size=12))
        self.import_sql_btn.setIconSize(QSize(12, 12))
        self.import_sql_btn.setToolTip("Import file .sql ke database terpilih atau server")
        self.import_sql_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.import_sql_btn.clicked.connect(self._import_sql_dialog)
        header.addWidget(self.import_sql_btn)

        self.new_db_btn = QPushButton(" New DB")
        self.new_db_btn.setObjectName("PrimaryBtn")
        self.new_db_btn.setIcon(svg_icon("plus", color="#ffffff", size=13, stroke_width=2.2))
        self.new_db_btn.setIconSize(QSize(13, 13))
        self.new_db_btn.setToolTip("Buat database baru")
        self.new_db_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.new_db_btn.clicked.connect(self.open_create_database_dialog)
        header.addWidget(self.new_db_btn)

        self.refresh_btn = QPushButton()
        self.refresh_btn.setObjectName("IconBtn")
        self.refresh_btn.setIcon(svg_icon("refresh", color="#a6adbe", size=14))
        self.refresh_btn.setIconSize(QSize(14, 14))
        self.refresh_btn.setToolTip("Refresh overview, databases, dan tabel")
        self.refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refresh_btn.clicked.connect(self.refresh_all)
        header.addWidget(self.refresh_btn)

        root.addLayout(header)

        # 2. Server Overview Strip (visible when online)
        self.overview_strip = self._build_overview_strip()
        self.overview_strip.setVisible(False)
        root.addWidget(self.overview_strip)

        # 3. Body Stack: [0] Offline / Error Card  |  [1] Live Studio Workspace
        self.body_stack = QStackedWidget()
        self.offline_view = self._build_offline_view()
        self.workspace_view = self._build_workspace_view()
        self.body_stack.addWidget(self.offline_view)
        self.body_stack.addWidget(self.workspace_view)
        root.addWidget(self.body_stack, 1)

    def _build_overview_strip(self) -> QFrame:
        strip = QFrame()
        strip.setObjectName("OverviewStrip")
        lay = QHBoxLayout(strip)
        lay.setContentsMargins(14, 9, 14, 9)
        lay.setSpacing(14)

        self._metric_vals: dict[str, QLabel] = {}
        metrics = [
            ("version", "SERVER"),
            ("uptime", "UPTIME"),
            ("connections", "CONNECTIONS"),
            ("databases", "DATABASES"),
            ("size", "TOTAL SIZE"),
            ("charset", "CHARSET"),
        ]
        for idx, (key, label) in enumerate(metrics):
            if idx > 0:
                div = QFrame()
                div.setObjectName("StripDivider")
                lay.addWidget(div)
            col = QVBoxLayout()
            col.setContentsMargins(0, 0, 0, 0)
            col.setSpacing(2)
            lbl = QLabel(label)
            lbl.setObjectName("MetricLabel")
            val = QLabel("-")
            val.setObjectName("MetricValue")
            col.addWidget(lbl)
            col.addWidget(val)
            self._metric_vals[key] = val
            lay.addLayout(col, 1 if key == "version" else 0)

        lay.addStretch(1)
        return strip

    def _build_offline_view(self) -> QWidget:
        wrap = QWidget()
        outer = QVBoxLayout(wrap)
        outer.setContentsMargins(0, 24, 0, 24)
        outer.addStretch(1)

        card = QFrame()
        card.setObjectName("EmptyCard")
        card.setMaximumWidth(480)
        c_lay = QVBoxLayout(card)
        c_lay.setContentsMargins(28, 28, 28, 26)
        c_lay.setSpacing(12)
        c_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)

        ico = QLabel()
        ico.setPixmap(svg_pixmap("database", color="#7ea6ff", size=34, stroke_width=1.6))
        ico.setAlignment(Qt.AlignmentFlag.AlignCenter)
        c_lay.addWidget(ico)

        self.offline_title = QLabel("MariaDB sedang tidak aktif")
        self.offline_title.setObjectName("EmptyTitle")
        self.offline_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        c_lay.addWidget(self.offline_title)

        self.offline_desc = QLabel(
            "Nyalakan service MariaDB untuk mulai mengelola database, browsing data tabel, dan menjalankan query SQL."
        )
        self.offline_desc.setObjectName("EmptyDesc")
        self.offline_desc.setWordWrap(True)
        self.offline_desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        c_lay.addWidget(self.offline_desc)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 8, 0, 0)
        btn_row.setSpacing(8)
        btn_row.addStretch(1)

        self.offline_start_btn = QPushButton(" Start MariaDB")
        self.offline_start_btn.setObjectName("PrimaryBtn")
        self.offline_start_btn.setIcon(svg_icon("play", color="#ffffff", size=11))
        self.offline_start_btn.setIconSize(QSize(11, 11))
        self.offline_start_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.offline_start_btn.clicked.connect(self.start_mariadb_requested.emit)
        btn_row.addWidget(self.offline_start_btn)

        conn_btn = QPushButton(" Connection")
        conn_btn.setIcon(svg_icon("sliders", color="#a6adbe", size=12))
        conn_btn.setIconSize(QSize(12, 12))
        conn_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        conn_btn.clicked.connect(self.open_credentials_dialog)
        btn_row.addWidget(conn_btn)

        retry_btn = QPushButton(" Retry")
        retry_btn.setIcon(svg_icon("refresh", color="#a6adbe", size=12))
        retry_btn.setIconSize(QSize(12, 12))
        retry_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        retry_btn.clicked.connect(self.refresh_all)
        btn_row.addWidget(retry_btn)

        btn_row.addStretch(1)
        c_lay.addLayout(btn_row)

        row_center = QHBoxLayout()
        row_center.addStretch(1)
        row_center.addWidget(card)
        row_center.addStretch(1)
        outer.addLayout(row_center)
        outer.addStretch(1)
        return wrap

    def _build_workspace_view(self) -> QWidget:
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self._build_explorer_pane())
        splitter.addWidget(self._build_right_workspace())
        splitter.setSizes([258, 720])
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        return splitter

    # ------------------------------------------------------------------
    # Left Explorer Pane (Databases + Tables)
    # ------------------------------------------------------------------

    def _build_explorer_pane(self) -> QWidget:
        pane = QWidget()
        pane.setMinimumWidth(235)
        pane.setMaximumWidth(360)
        lay = QVBoxLayout(pane)
        lay.setContentsMargins(0, 0, 2, 0)
        lay.setSpacing(10)

        v_split = QSplitter(Qt.Orientation.Vertical)

        # ---- Databases Panel ----
        db_panel = QFrame()
        db_panel.setObjectName("SurfacePanel")
        db_lay = QVBoxLayout(db_panel)
        db_lay.setContentsMargins(0, 0, 0, 0)
        db_lay.setSpacing(0)

        db_hdr = QFrame()
        db_hdr.setObjectName("SurfaceHeader")
        dh = QHBoxLayout(db_hdr)
        dh.setContentsMargins(10, 7, 6, 7)
        dh.setSpacing(4)

        db_title = QLabel("DATABASES")
        db_title.setObjectName("SectionTitle")
        dh.addWidget(db_title)

        self.db_count_lbl = QLabel("0")
        self.db_count_lbl.setObjectName("SectionCount")
        dh.addWidget(self.db_count_lbl)
        dh.addStretch(1)

        self.sys_db_toggle = QPushButton("Sys")
        self.sys_db_toggle.setObjectName("TogglePillBtn")
        self.sys_db_toggle.setCheckable(True)
        self.sys_db_toggle.setChecked(False)
        self.sys_db_toggle.setToolTip("Tampilkan / sembunyikan system databases")
        self.sys_db_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sys_db_toggle.toggled.connect(self._toggle_system_dbs)
        dh.addWidget(self.sys_db_toggle)

        self.export_db_btn = QPushButton()
        self.export_db_btn.setObjectName("SmallIconBtn")
        self.export_db_btn.setIcon(svg_icon("download", color="#949caf", size=13))
        self.export_db_btn.setIconSize(QSize(13, 13))
        self.export_db_btn.setToolTip("Export database terpilih ke .sql")
        self.export_db_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.export_db_btn.clicked.connect(self._export_selected_db_sql)
        dh.addWidget(self.export_db_btn)

        self.drop_db_btn = QPushButton()
        self.drop_db_btn.setObjectName("SmallIconBtn")
        self.drop_db_btn.setIcon(svg_icon("trash", color="#fca5a5", size=13))
        self.drop_db_btn.setIconSize(QSize(13, 13))
        self.drop_db_btn.setToolTip("Drop database terpilih (nonaktif untuk system DB)")
        self.drop_db_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.drop_db_btn.clicked.connect(self._confirm_drop_selected_db)
        dh.addWidget(self.drop_db_btn)

        db_lay.addWidget(db_hdr)

        db_search_wrap = QWidget()
        dbs_lay = QHBoxLayout(db_search_wrap)
        dbs_lay.setContentsMargins(8, 7, 8, 4)
        self.db_search_input = QLineEdit()
        self.db_search_input.setObjectName("SearchInput")
        self.db_search_input.setPlaceholderText("Filter databases...")
        self.db_search_input.setClearButtonEnabled(True)
        self.db_search_input.textChanged.connect(self._render_databases_list)
        dbs_lay.addWidget(self.db_search_input)
        db_lay.addWidget(db_search_wrap)

        self.db_list = QListWidget()
        self.db_list.setObjectName("EmbeddedList")
        self.db_list.setIconSize(QSize(14, 14))
        self.db_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.db_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.db_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.db_list.customContextMenuRequested.connect(self._open_db_context_menu)
        self.db_list.currentItemChanged.connect(self._on_db_item_changed)
        db_lay.addWidget(self.db_list, 1)

        v_split.addWidget(db_panel)

        # ---- Tables Panel ----
        tbl_panel = QFrame()
        tbl_panel.setObjectName("SurfacePanel")
        tbl_lay = QVBoxLayout(tbl_panel)
        tbl_lay.setContentsMargins(0, 0, 0, 0)
        tbl_lay.setSpacing(0)

        tbl_hdr = QFrame()
        tbl_hdr.setObjectName("SurfaceHeader")
        th = QHBoxLayout(tbl_hdr)
        th.setContentsMargins(10, 7, 6, 7)
        th.setSpacing(4)

        tbl_title = QLabel("TABLES")
        tbl_title.setObjectName("SectionTitle")
        th.addWidget(tbl_title)

        self.tbl_count_lbl = QLabel("0")
        self.tbl_count_lbl.setObjectName("SectionCount")
        th.addWidget(self.tbl_count_lbl)
        th.addStretch(1)

        self.tbl_export_csv_btn = QPushButton()
        self.tbl_export_csv_btn.setObjectName("SmallIconBtn")
        self.tbl_export_csv_btn.setIcon(svg_icon("download", color="#949caf", size=13))
        self.tbl_export_csv_btn.setIconSize(QSize(13, 13))
        self.tbl_export_csv_btn.setToolTip("Export tabel terpilih ke CSV")
        self.tbl_export_csv_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tbl_export_csv_btn.clicked.connect(self._export_selected_table_csv)
        th.addWidget(self.tbl_export_csv_btn)

        self.tbl_truncate_btn = QPushButton()
        self.tbl_truncate_btn.setObjectName("SmallIconBtn")
        self.tbl_truncate_btn.setIcon(svg_icon("eraser", color="#fcd34d", size=13))
        self.tbl_truncate_btn.setIconSize(QSize(13, 13))
        self.tbl_truncate_btn.setToolTip("Truncate tabel terpilih")
        self.tbl_truncate_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tbl_truncate_btn.clicked.connect(self._confirm_truncate_table)
        th.addWidget(self.tbl_truncate_btn)

        self.tbl_drop_btn = QPushButton()
        self.tbl_drop_btn.setObjectName("SmallIconBtn")
        self.tbl_drop_btn.setIcon(svg_icon("trash", color="#fca5a5", size=13))
        self.tbl_drop_btn.setIconSize(QSize(13, 13))
        self.tbl_drop_btn.setToolTip("Drop tabel terpilih")
        self.tbl_drop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tbl_drop_btn.clicked.connect(self._confirm_drop_table)
        th.addWidget(self.tbl_drop_btn)

        tbl_lay.addWidget(tbl_hdr)

        tbl_search_wrap = QWidget()
        ts_lay = QHBoxLayout(tbl_search_wrap)
        ts_lay.setContentsMargins(8, 7, 8, 4)
        self.table_search_input = QLineEdit()
        self.table_search_input.setObjectName("SearchInput")
        self.table_search_input.setPlaceholderText("Filter tables...")
        self.table_search_input.setClearButtonEnabled(True)
        self.table_search_input.textChanged.connect(self._render_tables_list)
        ts_lay.addWidget(self.table_search_input)
        tbl_lay.addWidget(tbl_search_wrap)

        self.tables_list = QListWidget()
        self.tables_list.setObjectName("EmbeddedList")
        self.tables_list.setIconSize(QSize(14, 14))
        self.tables_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tables_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.tables_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tables_list.customContextMenuRequested.connect(self._open_table_context_menu)
        self.tables_list.currentItemChanged.connect(self._on_table_item_changed)
        self.tables_list.itemDoubleClicked.connect(self._on_table_double_clicked)
        tbl_lay.addWidget(self.tables_list, 1)

        v_split.addWidget(tbl_panel)
        v_split.setSizes([210, 310])

        lay.addWidget(v_split, 1)
        return pane

    # ------------------------------------------------------------------
    # Right Multi-Tab Studio Workspace
    # ------------------------------------------------------------------

    def _build_right_workspace(self) -> QWidget:
        right = QWidget()
        lay = QVBoxLayout(right)
        lay.setContentsMargins(2, 0, 0, 0)
        lay.setSpacing(10)

        # Context Bar + Segmented Tabs
        top_bar = QHBoxLayout()
        top_bar.setContentsMargins(0, 0, 0, 0)
        top_bar.setSpacing(10)

        seg_frame = QFrame()
        seg_frame.setObjectName("SegmentedBar")
        seg_lay = QHBoxLayout(seg_frame)
        seg_lay.setContentsMargins(3, 3, 3, 3)
        seg_lay.setSpacing(3)

        self._tab_specs = [
            ("Data Browser", "table"),
            ("Structure && DDL", "columns"),
            ("SQL Console", "terminal"),
        ]
        self._tab_buttons: list[QPushButton] = []
        for idx, (label, icon_name) in enumerate(self._tab_specs):
            btn = QPushButton(f" {label}")
            btn.setObjectName("SegTabBtn")
            btn.setIcon(svg_icon(icon_name, color="#949caf", size=13))
            btn.setIconSize(QSize(13, 13))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setProperty("active", False)
            btn.clicked.connect(lambda _checked=False, i=idx: self.switch_tab(i))
            self._tab_buttons.append(btn)
            seg_lay.addWidget(btn)

        top_bar.addWidget(seg_frame)

        self.breadcrumb_lbl = QLabel("Pilih database & tabel")
        self.breadcrumb_lbl.setObjectName("SurfacePath")
        top_bar.addWidget(self.breadcrumb_lbl, 1)

        lay.addLayout(top_bar)

        self.tab_stack = QStackedWidget()
        self.tab_stack.addWidget(self._build_data_browser_tab())
        self.tab_stack.addWidget(self._build_structure_tab())
        self.tab_stack.addWidget(self._build_sql_console_tab())
        lay.addWidget(self.tab_stack, 1)

        self.switch_tab(0)
        return right

    # ---- Tab 0: Data Browser ----

    def _build_data_browser_tab(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("SurfacePanel")
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        # Toolbar header
        hdr = QFrame()
        hdr.setObjectName("SurfaceHeader")
        h = QHBoxLayout(hdr)
        h.setContentsMargins(10, 7, 10, 7)
        h.setSpacing(7)

        self.browse_search_input = QLineEdit()
        self.browse_search_input.setObjectName("SearchInput")
        self.browse_search_input.setPlaceholderText("Search rows across all columns...")
        self.browse_search_input.setClearButtonEnabled(True)
        self.browse_search_input.textChanged.connect(lambda: self._browse_search_timer.start())
        self.browse_search_input.returnPressed.connect(self._on_browse_search_triggered)
        h.addWidget(self.browse_search_input, 1)

        self.browse_sort_combo = QComboBox()
        self.browse_sort_combo.setMinimumWidth(120)
        self.browse_sort_combo.addItem("Default order", "")
        self.browse_sort_combo.currentIndexChanged.connect(self._on_sort_combo_changed)
        h.addWidget(self.browse_sort_combo)

        self.browse_dir_btn = QPushButton(" ASC")
        self.browse_dir_btn.setIcon(svg_icon("arrow-up", color="#949caf", size=12))
        self.browse_dir_btn.setIconSize(QSize(12, 12))
        self.browse_dir_btn.setToolTip("Toggle urutan ASC / DESC")
        self.browse_dir_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.browse_dir_btn.clicked.connect(self._toggle_sort_dir)
        h.addWidget(self.browse_dir_btn)

        self.browse_limit_combo = QComboBox()
        for size in (25, 50, 100):
            self.browse_limit_combo.addItem(f"{size} / page", size)
        self.browse_limit_combo.setCurrentIndex(1)
        self.browse_limit_combo.currentIndexChanged.connect(self._on_page_size_changed)
        h.addWidget(self.browse_limit_combo)

        self.browse_refresh_btn = QPushButton()
        self.browse_refresh_btn.setObjectName("IconBtn")
        self.browse_refresh_btn.setIcon(svg_icon("refresh", color="#949caf", size=13))
        self.browse_refresh_btn.setIconSize(QSize(13, 13))
        self.browse_refresh_btn.setToolTip("Reload table rows")
        self.browse_refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.browse_refresh_btn.clicked.connect(self.load_table_rows)
        h.addWidget(self.browse_refresh_btn)

        self.browse_export_btn = QPushButton(" Export CSV")
        self.browse_export_btn.setIcon(svg_icon("download", color="#a6adbe", size=12))
        self.browse_export_btn.setIconSize(QSize(12, 12))
        self.browse_export_btn.setToolTip("Export seluruh tabel ke file CSV")
        self.browse_export_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.browse_export_btn.clicked.connect(self._export_selected_table_csv)
        h.addWidget(self.browse_export_btn)

        lay.addWidget(hdr)

        # Inline error/info banner
        self.browse_state_lbl = QLabel()
        self.browse_state_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.browse_state_lbl.setWordWrap(True)
        self.browse_state_lbl.setStyleSheet("color: #8c93a6; padding: 36px; font-size: 13px;")

        self.browse_table = QTableWidget()
        self.browse_table.setAlternatingRowColors(True)
        self.browse_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.browse_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectItems)
        self.browse_table.horizontalHeader().setStretchLastSection(True)
        self.browse_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.browse_table.horizontalHeader().sectionClicked.connect(self._on_browse_header_clicked)
        self.browse_table.verticalHeader().setVisible(False)
        self.browse_table.cellDoubleClicked.connect(self._inspect_browse_cell)
        self.browse_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.browse_table.customContextMenuRequested.connect(
            lambda pos: self._open_grid_context_menu(self.browse_table, self._browse_columns, pos)
        )

        self.browse_stack = QStackedWidget()
        self.browse_stack.addWidget(self.browse_state_lbl)
        self.browse_stack.addWidget(self.browse_table)
        self.browse_state_lbl.setText("Pilih tabel di panel kiri untuk melihat datanya.")
        lay.addWidget(self.browse_stack, 1)

        # Pagination Footer
        footer = QFrame()
        footer.setObjectName("SurfaceFooter")
        f = QHBoxLayout(footer)
        f.setContentsMargins(12, 7, 12, 7)
        f.setSpacing(8)

        self.browse_info_lbl = QLabel("No table selected")
        self.browse_info_lbl.setObjectName("SurfacePath")
        f.addWidget(self.browse_info_lbl, 1)

        self.browse_prev_btn = QPushButton(" Prev")
        self.browse_prev_btn.setIcon(svg_icon("chevron-left", color="#a6adbe", size=12))
        self.browse_prev_btn.setIconSize(QSize(12, 12))
        self.browse_prev_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.browse_prev_btn.clicked.connect(self._prev_page)
        self.browse_prev_btn.setEnabled(False)
        f.addWidget(self.browse_prev_btn)

        self.browse_page_lbl = QLabel("Page 1")
        self.browse_page_lbl.setObjectName("SurfacePath")
        f.addWidget(self.browse_page_lbl)

        self.browse_next_btn = QPushButton("Next ")
        self.browse_next_btn.setIcon(svg_icon("chevron-right", color="#a6adbe", size=12))
        self.browse_next_btn.setIconSize(QSize(12, 12))
        self.browse_next_btn.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.browse_next_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.browse_next_btn.clicked.connect(self._next_page)
        self.browse_next_btn.setEnabled(False)
        f.addWidget(self.browse_next_btn)

        lay.addWidget(footer)
        return panel

    # ---- Tab 1: Structure & DDL ----

    def _build_structure_tab(self) -> QWidget:
        wrap = QWidget()
        lay = QVBoxLayout(wrap)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self.struct_empty_lbl = QLabel("Pilih tabel di panel kiri untuk melihat struktur kolom, index, dan DDL.")
        self.struct_empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.struct_empty_lbl.setStyleSheet(
            "background-color: #15171c; border: 1px solid #232733; border-radius: 10px;"
            " color: #8c93a6; padding: 36px; font-size: 13px;"
        )

        splitter = QSplitter(Qt.Orientation.Vertical)

        # Columns Panel
        cols_panel = QFrame()
        cols_panel.setObjectName("SurfacePanel")
        cp_lay = QVBoxLayout(cols_panel)
        cp_lay.setContentsMargins(0, 0, 0, 0)
        cp_lay.setSpacing(0)

        chdr = QFrame()
        chdr.setObjectName("SurfaceHeader")
        ch = QHBoxLayout(chdr)
        ch.setContentsMargins(12, 7, 10, 7)
        c_title = QLabel("COLUMNS")
        c_title.setObjectName("SectionTitle")
        self.struct_cols_count = QLabel("0")
        self.struct_cols_count.setObjectName("SectionCount")
        ch.addWidget(c_title)
        ch.addWidget(self.struct_cols_count)
        ch.addStretch(1)
        cp_lay.addWidget(chdr)

        self.columns_table = QTableWidget()
        self.columns_table.setAlternatingRowColors(True)
        self.columns_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.columns_table.verticalHeader().setVisible(False)
        self.columns_table.horizontalHeader().setStretchLastSection(True)
        self.columns_table.setColumnCount(7)
        self.columns_table.setHorizontalHeaderLabels(
            ["Column", "Type", "Nullable", "Key", "Default", "Extra", "Collation"]
        )
        cp_lay.addWidget(self.columns_table, 1)
        splitter.addWidget(cols_panel)

        # Indexes Panel
        idx_panel = QFrame()
        idx_panel.setObjectName("SurfacePanel")
        ip_lay = QVBoxLayout(idx_panel)
        ip_lay.setContentsMargins(0, 0, 0, 0)
        ip_lay.setSpacing(0)

        ihdr = QFrame()
        ihdr.setObjectName("SurfaceHeader")
        ih = QHBoxLayout(ihdr)
        ih.setContentsMargins(12, 7, 10, 7)
        i_title = QLabel("INDEXES")
        i_title.setObjectName("SectionTitle")
        self.struct_idx_count = QLabel("0")
        self.struct_idx_count.setObjectName("SectionCount")
        ih.addWidget(i_title)
        ih.addWidget(self.struct_idx_count)
        ih.addStretch(1)
        ip_lay.addWidget(ihdr)

        self.indexes_table = QTableWidget()
        self.indexes_table.setAlternatingRowColors(True)
        self.indexes_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.indexes_table.verticalHeader().setVisible(False)
        self.indexes_table.horizontalHeader().setStretchLastSection(True)
        self.indexes_table.setColumnCount(6)
        self.indexes_table.setHorizontalHeaderLabels(
            ["Index Name", "Column", "Unique", "Seq", "Cardinality", "Type"]
        )
        ip_lay.addWidget(self.indexes_table, 1)
        splitter.addWidget(idx_panel)

        # DDL Panel
        ddl_panel = QFrame()
        ddl_panel.setObjectName("SurfacePanel")
        dp_lay = QVBoxLayout(ddl_panel)
        dp_lay.setContentsMargins(0, 0, 0, 0)
        dp_lay.setSpacing(0)

        dhdr = QFrame()
        dhdr.setObjectName("SurfaceHeader")
        dh = QHBoxLayout(dhdr)
        dh.setContentsMargins(12, 6, 8, 6)
        d_title = QLabel("CREATE TABLE DDL")
        d_title.setObjectName("SectionTitle")
        dh.addWidget(d_title)
        dh.addStretch(1)

        self.copy_ddl_btn = QPushButton(" Copy DDL")
        self.copy_ddl_btn.setObjectName("GhostBtn")
        self.copy_ddl_btn.setIcon(svg_icon("copy", color="#9ba2b5", size=12))
        self.copy_ddl_btn.setIconSize(QSize(12, 12))
        self.copy_ddl_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_ddl_btn.clicked.connect(self._copy_ddl)
        dh.addWidget(self.copy_ddl_btn)
        dp_lay.addWidget(dhdr)

        self.ddl_viewer = QPlainTextEdit()
        self.ddl_viewer.setObjectName("CodeViewer")
        self.ddl_viewer.setReadOnly(True)
        self.ddl_viewer.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self._ddl_highlighter = SqlSyntaxHighlighter(self.ddl_viewer.document())
        dp_lay.addWidget(self.ddl_viewer, 1)
        splitter.addWidget(ddl_panel)

        splitter.setSizes([220, 130, 170])

        self.struct_stack = QStackedWidget()
        self.struct_stack.addWidget(self.struct_empty_lbl)
        self.struct_stack.addWidget(splitter)
        lay.addWidget(self.struct_stack, 1)
        return wrap

    # ---- Tab 2: SQL Console + History & Snippets ----

    def _build_sql_console_tab(self) -> QWidget:
        h_split = QSplitter(Qt.Orientation.Horizontal)

        # Left vertical split: Editor (top) + Results (bottom)
        v_split = QSplitter(Qt.Orientation.Vertical)

        # SQL Editor panel
        sql_panel = QFrame()
        sql_panel.setObjectName("SurfacePanel")
        sql_lay = QVBoxLayout(sql_panel)
        sql_lay.setContentsMargins(0, 0, 0, 0)
        sql_lay.setSpacing(0)

        sql_hdr_frame = QFrame()
        sql_hdr_frame.setObjectName("SurfaceHeader")
        sh = QHBoxLayout(sql_hdr_frame)
        sh.setContentsMargins(10, 6, 8, 6)
        sh.setSpacing(6)

        sql_lbl = QLabel("QUERY")
        sql_lbl.setObjectName("SectionTitle")
        sh.addWidget(sql_lbl)

        self.sql_db_badge = QLabel("no schema")
        self.sql_db_badge.setObjectName("MetaBadge")
        sh.addWidget(self.sql_db_badge)

        sh.addStretch(1)

        clear_btn = QPushButton("Clear")
        clear_btn.setObjectName("GhostBtn")
        clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_btn.clicked.connect(lambda: self.sql_editor.clear())
        sh.addWidget(clear_btn)

        self.save_snippet_btn = QPushButton(" Save")
        self.save_snippet_btn.setIcon(svg_icon("bookmark-plus", color="#a6adbe", size=12))
        self.save_snippet_btn.setIconSize(QSize(12, 12))
        self.save_snippet_btn.setToolTip("Simpan query saat ini sebagai snippet")
        self.save_snippet_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_snippet_btn.clicked.connect(self._open_save_snippet_dialog)
        sh.addWidget(self.save_snippet_btn)

        self.toggle_drawer_btn = QPushButton()
        self.toggle_drawer_btn.setObjectName("IconBtn")
        self.toggle_drawer_btn.setIcon(svg_icon("panel-right", color="#949caf", size=14))
        self.toggle_drawer_btn.setIconSize(QSize(14, 14))
        self.toggle_drawer_btn.setToolTip("Toggle History & Snippets panel")
        self.toggle_drawer_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle_drawer_btn.clicked.connect(self._toggle_sql_drawer)
        sh.addWidget(self.toggle_drawer_btn)

        self.run_sql_btn = QPushButton(" Run")
        self.run_sql_btn.setObjectName("PrimaryBtn")
        self.run_sql_btn.setIcon(svg_icon("play", color="#ffffff", size=10))
        self.run_sql_btn.setIconSize(QSize(10, 10))
        self.run_sql_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.run_sql_btn.setToolTip("Jalankan query SQL (Ctrl+Enter)")
        self.run_sql_btn.clicked.connect(self.run_current_sql)
        sh.addWidget(self.run_sql_btn)

        sql_lay.addWidget(sql_hdr_frame)

        self.sql_editor = QPlainTextEdit()
        self.sql_editor.setObjectName("SqlEditor")
        self.sql_editor.setPlaceholderText("SELECT * FROM table_name LIMIT 50;  (Ctrl+Enter to run)")
        self._sql_highlighter = SqlSyntaxHighlighter(self.sql_editor.document())
        sql_lay.addWidget(self.sql_editor, 1)

        sc1 = QShortcut(QKeySequence("Ctrl+Return"), self.sql_editor)
        sc1.setContext(Qt.ShortcutContext.WidgetShortcut)
        sc1.activated.connect(self.run_current_sql)
        sc2 = QShortcut(QKeySequence("Ctrl+Enter"), self.sql_editor)
        sc2.setContext(Qt.ShortcutContext.WidgetShortcut)
        sc2.activated.connect(self.run_current_sql)

        v_split.addWidget(sql_panel)

        # Results Panel
        res_panel = QFrame()
        res_panel.setObjectName("SurfacePanel")
        res_lay = QVBoxLayout(res_panel)
        res_lay.setContentsMargins(0, 0, 0, 0)
        res_lay.setSpacing(0)

        res_hdr = QFrame()
        res_hdr.setObjectName("SurfaceHeader")
        rh = QHBoxLayout(res_hdr)
        rh.setContentsMargins(12, 6, 8, 6)
        rh.setSpacing(8)

        res_lbl = QLabel("RESULTS")
        res_lbl.setObjectName("SectionTitle")
        rh.addWidget(res_lbl)

        self.sql_time_badge = QLabel("")
        self.sql_time_badge.setObjectName("SuccessBadge")
        self.sql_time_badge.setVisible(False)
        rh.addWidget(self.sql_time_badge)

        self.sql_meta_lbl = QLabel("")
        self.sql_meta_lbl.setObjectName("SurfacePath")
        rh.addWidget(self.sql_meta_lbl, 1)

        self.export_res_csv_btn = QPushButton(" Export CSV")
        self.export_res_csv_btn.setIcon(svg_icon("download", color="#a6adbe", size=12))
        self.export_res_csv_btn.setIconSize(QSize(12, 12))
        self.export_res_csv_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.export_res_csv_btn.setEnabled(False)
        self.export_res_csv_btn.clicked.connect(self._export_sql_results_csv)
        rh.addWidget(self.export_res_csv_btn)

        res_lay.addWidget(res_hdr)

        self.sql_error_lbl = QLabel()
        self.sql_error_lbl.setObjectName("FormError")
        self.sql_error_lbl.setWordWrap(True)
        self.sql_error_lbl.setVisible(False)
        err_wrap = QWidget()
        ew_lay = QVBoxLayout(err_wrap)
        ew_lay.setContentsMargins(10, 8, 10, 0)
        ew_lay.addWidget(self.sql_error_lbl)
        self.sql_error_wrap = err_wrap
        self.sql_error_wrap.setVisible(False)
        res_lay.addWidget(self.sql_error_wrap)

        self.sql_table = QTableWidget()
        self.sql_table.setAlternatingRowColors(True)
        self.sql_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.sql_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectItems)
        self.sql_table.horizontalHeader().setStretchLastSection(True)
        self.sql_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.sql_table.verticalHeader().setVisible(False)
        self.sql_table.cellDoubleClicked.connect(self._inspect_sql_cell)
        self.sql_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.sql_table.customContextMenuRequested.connect(
            lambda pos: self._open_grid_context_menu(self.sql_table, self._sql_columns, pos)
        )
        res_lay.addWidget(self.sql_table, 1)

        v_split.addWidget(res_panel)
        v_split.setSizes([185, 335])
        h_split.addWidget(v_split)

        # Right History & Snippets Side Panel
        self.sql_drawer = self._build_sql_drawer()
        h_split.addWidget(self.sql_drawer)
        h_split.setSizes([500, 235])
        h_split.setStretchFactor(0, 1)
        h_split.setStretchFactor(1, 0)
        return h_split

    def _build_sql_drawer(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("SurfacePanel")
        panel.setMinimumWidth(205)
        panel.setMaximumWidth(340)
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        hdr = QFrame()
        hdr.setObjectName("SurfaceHeader")
        h = QHBoxLayout(hdr)
        h.setContentsMargins(8, 6, 8, 6)
        h.setSpacing(4)

        self.drawer_hist_btn = QPushButton(" History")
        self.drawer_hist_btn.setObjectName("SegTabBtn")
        self.drawer_hist_btn.setIcon(svg_icon("history", color="#949caf", size=12))
        self.drawer_hist_btn.setIconSize(QSize(12, 12))
        self.drawer_hist_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.drawer_hist_btn.clicked.connect(lambda: self._switch_drawer_mode("history"))
        h.addWidget(self.drawer_hist_btn, 1)

        self.drawer_snip_btn = QPushButton(" Snippets")
        self.drawer_snip_btn.setObjectName("SegTabBtn")
        self.drawer_snip_btn.setIcon(svg_icon("bookmark", color="#949caf", size=12))
        self.drawer_snip_btn.setIconSize(QSize(12, 12))
        self.drawer_snip_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.drawer_snip_btn.clicked.connect(lambda: self._switch_drawer_mode("snippets"))
        h.addWidget(self.drawer_snip_btn, 1)

        lay.addWidget(hdr)

        self.drawer_stack = QStackedWidget()

        # History Page
        hist_page = QWidget()
        hp_lay = QVBoxLayout(hist_page)
        hp_lay.setContentsMargins(0, 0, 0, 0)
        hp_lay.setSpacing(0)

        self.history_list = QListWidget()
        self.history_list.setObjectName("EmbeddedList")
        self.history_list.setIconSize(QSize(13, 13))
        self.history_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.history_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.history_list.itemClicked.connect(self._load_history_item)
        self.history_list.itemDoubleClicked.connect(self._run_history_item)
        hp_lay.addWidget(self.history_list, 1)

        hist_foot = QFrame()
        hist_foot.setObjectName("SurfaceFooter")
        hf = QHBoxLayout(hist_foot)
        hf.setContentsMargins(8, 5, 8, 5)
        self.hist_count_lbl = QLabel("0 entries")
        self.hist_count_lbl.setObjectName("SurfacePath")
        hf.addWidget(self.hist_count_lbl, 1)
        self.clear_hist_btn = QPushButton("Clear")
        self.clear_hist_btn.setObjectName("GhostBtn")
        self.clear_hist_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_hist_btn.clicked.connect(self._clear_history)
        hf.addWidget(self.clear_hist_btn)
        hp_lay.addWidget(hist_foot)

        self.drawer_stack.addWidget(hist_page)

        # Snippets Page
        snip_page = QWidget()
        sp_lay = QVBoxLayout(snip_page)
        sp_lay.setContentsMargins(0, 0, 0, 0)
        sp_lay.setSpacing(0)

        self.snippets_list = QListWidget()
        self.snippets_list.setObjectName("EmbeddedList")
        self.snippets_list.setIconSize(QSize(13, 13))
        self.snippets_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.snippets_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.snippets_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.snippets_list.customContextMenuRequested.connect(self._open_snippet_context_menu)
        self.snippets_list.itemClicked.connect(self._load_snippet_item)
        self.snippets_list.itemDoubleClicked.connect(self._run_snippet_item)
        sp_lay.addWidget(self.snippets_list, 1)

        snip_foot = QFrame()
        snip_foot.setObjectName("SurfaceFooter")
        sf = QHBoxLayout(snip_foot)
        sf.setContentsMargins(8, 5, 8, 5)
        self.snip_count_lbl = QLabel("0 saved")
        self.snip_count_lbl.setObjectName("SurfacePath")
        sf.addWidget(self.snip_count_lbl, 1)
        self.del_snip_btn = QPushButton("Delete")
        self.del_snip_btn.setObjectName("GhostBtn")
        self.del_snip_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.del_snip_btn.clicked.connect(self._delete_selected_snippet)
        sf.addWidget(self.del_snip_btn)
        sp_lay.addWidget(snip_foot)

        self.drawer_stack.addWidget(snip_page)

        lay.addWidget(self.drawer_stack, 1)
        self._switch_drawer_mode("history")
        return panel

    # ------------------------------------------------------------------
    # Public Sync & Navigation Methods
    # ------------------------------------------------------------------

    def refresh_credentials_chip(self) -> None:
        creds = backend.get_db_credentials()
        self.creds_btn.setText(f"{creds['user']}@{creds['host']}:{creds['port']}")

    def set_mariadb_service_status(self, status: ServiceStatus) -> None:
        prev_active = self._mariadb_status.active if self._mariadb_status else None
        self._mariadb_status = status
        if not self._online:
            self.status_badge.set_state(status.state)
            self.offline_start_btn.setVisible(status.installed and not status.active)
        if prev_active is not None and prev_active != status.active:
            self.refresh_all()

    def switch_tab(self, index: int) -> None:
        self._active_tab = index
        self.tab_stack.setCurrentIndex(index)
        for i, btn in enumerate(self._tab_buttons):
            active = i == index
            btn.setProperty("active", active)
            icon_name = self._tab_specs[i][1]
            btn.setIcon(svg_icon(icon_name, color="#f5f7fc" if active else "#8c93a6", size=13))
            btn.style().unpolish(btn)
            btn.style().polish(btn)

        if index == 0 and self._selected_db and self._selected_table and not self._browse_columns:
            self.load_table_rows()
        elif index == 1 and self._selected_db and self._selected_table:
            self.load_table_structure()
        elif index == 2:
            self.refresh_queries_drawer()

    def _toggle_sql_drawer(self) -> None:
        self._drawer_visible = not self._drawer_visible
        self.sql_drawer.setVisible(self._drawer_visible)

    def _switch_drawer_mode(self, mode: str) -> None:
        self._drawer_mode = mode
        is_hist = mode == "history"
        self.drawer_stack.setCurrentIndex(0 if is_hist else 1)
        self.drawer_hist_btn.setProperty("active", is_hist)
        self.drawer_snip_btn.setProperty("active", not is_hist)
        self.drawer_hist_btn.setIcon(
            svg_icon("history", color="#f5f7fc" if is_hist else "#8c93a6", size=12)
        )
        self.drawer_snip_btn.setIcon(
            svg_icon("bookmark", color="#f5f7fc" if not is_hist else "#8c93a6", size=12)
        )
        for btn in (self.drawer_hist_btn, self.drawer_snip_btn):
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    # ------------------------------------------------------------------
    # Overview & Database Explorer Refresh
    # ------------------------------------------------------------------

    def refresh_all(self) -> None:
        self.refresh_credentials_chip()
        self.refresh_btn.setEnabled(False)
        self.header_meta_lbl.setText("Checking MariaDB...")

        def _fetch() -> tuple[ActionResult, ActionResult | None]:
            ov = backend.get_db_overview()
            dbs = backend.list_databases_info() if ov.ok else None
            return ov, dbs

        def _done(payload: tuple[ActionResult, ActionResult | None]) -> None:
            self.refresh_btn.setEnabled(True)
            ov, dbs_res = payload
            if not isinstance(ov, ActionResult):
                return

            data = ov.data or {}
            self._overview_data = data
            self._online = bool(ov.ok and data.get("online"))

            if not self._online:
                svc_state = str(data.get("service_state") or "stopped")
                self.status_badge.set_state(svc_state, "Offline")
                self.header_meta_lbl.setText("")
                self.overview_strip.setVisible(False)
                self.import_sql_btn.setEnabled(False)
                self.new_db_btn.setEnabled(False)
                self.body_stack.setCurrentIndex(0)

                if svc_state in ("stopped", "not-installed"):
                    self.offline_title.setText("MariaDB sedang tidak aktif")
                    self.offline_desc.setText(
                        ov.error
                        or "Nyalakan MariaDB untuk mulai mengelola database, browsing data tabel, dan menjalankan SQL."
                    )
                    self.offline_start_btn.setVisible(svc_state != "not-installed")
                else:
                    self.offline_title.setText("Tidak dapat terhubung ke MariaDB")
                    self.offline_desc.setText(ov.error or "Periksa kredensial koneksi MariaDB.")
                    self.offline_start_btn.setVisible(False)
                return

            # Online state!
            self.status_badge.set_state("running", "Online")
            self.overview_strip.setVisible(True)
            self.import_sql_btn.setEnabled(True)
            self.new_db_btn.setEnabled(True)
            self.body_stack.setCurrentIndex(1)

            ver_raw = str(data.get("version") or "MariaDB")
            ver_short = ver_raw.split("-MariaDB")[0]
            if "mariadb" in ver_raw.lower():
                ver_short = f"MariaDB {ver_short}"
            self._metric_vals["version"].setText(ver_short)
            self._metric_vals["version"].setToolTip(ver_raw)
            self._metric_vals["uptime"].setText(str(data.get("uptime_human") or "-"))
            self._metric_vals["connections"].setText(
                f"{data.get('threads_connected', 0)} / {data.get('max_connections', 0)}"
            )
            self._metric_vals["databases"].setText(
                f"{data.get('user_databases', 0)} user · {data.get('total_databases', 0)} total"
            )
            self._metric_vals["size"].setText(_format_size_mb(float(data.get("total_size_mb", 0.0))))
            self._metric_vals["charset"].setText(str(data.get("charset") or "-"))
            self.header_meta_lbl.setText(f"{data.get('total_tables', 0)} tables")

            if isinstance(dbs_res, ActionResult) and dbs_res.ok:
                self._all_databases = list(dbs_res.data.get("databases") or [])
            else:
                self._all_databases = []

            self._render_databases_list()
            self.refresh_queries_drawer()

        def _err(err: str) -> None:
            self.refresh_btn.setEnabled(True)
            self.header_meta_lbl.setText(f"Error: {err}")
            self.activity_logged.emit(f"Database refresh error: {err}", True)

        self._run_worker(_fetch, _done, _err)

    def _toggle_system_dbs(self, checked: bool) -> None:
        self._show_system_dbs = checked
        self._render_databases_list()

    def _render_databases_list(self) -> None:
        q = self.db_search_input.text().strip().lower()
        prev_db = self._selected_db

        visible: list[dict[str, Any]] = []
        for item in self._all_databases:
            if item.get("is_system") and not self._show_system_dbs:
                continue
            if q and q not in str(item.get("name", "")).lower():
                continue
            visible.append(item)

        self.db_list.blockSignals(True)
        self.db_list.clear()
        self.db_count_lbl.setText(str(len(visible)))

        db_icon = svg_icon("database", color="#7ea6ff", size=13)
        sys_icon = svg_icon("shield", color="#7c8396", size=13)

        select_row = -1
        for idx, info in enumerate(visible):
            name = str(info["name"])
            tbl_cnt = int(info.get("table_count", 0))
            size_str = _format_size_mb(float(info.get("size_mb", 0.0)))
            is_sys = bool(info.get("is_system"))
            label = f"{name}  ({tbl_cnt})"
            li = QListWidgetItem(sys_icon if is_sys else db_icon, label)
            li.setData(Qt.ItemDataRole.UserRole, info)
            li.setToolTip(
                f"{name}\nTables: {tbl_cnt}\nSize: {size_str}\n"
                f"Charset: {info.get('charset') or '-'} / {info.get('collation') or '-'}"
                + ("\n(System database)" if is_sys else "")
            )
            if is_sys:
                li.setForeground(QColor("#8c93a6"))
            self.db_list.addItem(li)
            if name == prev_db:
                select_row = idx

        if select_row < 0 and visible:
            select_row = 0

        if select_row >= 0:
            self.db_list.setCurrentRow(select_row)
            chosen_info = visible[select_row]
            self.db_list.blockSignals(False)
            self._select_database(str(chosen_info["name"]))
        else:
            self.db_list.blockSignals(False)
            self._selected_db = ""
            self._all_tables = []
            self._render_tables_list()
            self._sync_explorer_buttons()
            self._update_context_labels()

    def _on_db_item_changed(self, current: QListWidgetItem | None, _prev: QListWidgetItem | None) -> None:
        if current is None:
            return
        info = current.data(Qt.ItemDataRole.UserRole)
        if isinstance(info, dict) and info.get("name"):
            self._select_database(str(info["name"]))

    def _select_database(self, db_name: str) -> None:
        changed = db_name != self._selected_db
        self._selected_db = db_name
        if changed:
            self._selected_table = ""
            self._browse_offset = 0
            self._browse_order_by = None
            self._browse_columns = []
            self._browse_rows = []
            self.browse_search_input.blockSignals(True)
            self.browse_search_input.clear()
            self.browse_search_input.blockSignals(False)

        self._sync_explorer_buttons()
        self._update_context_labels()
        self._load_tables_for_db(db_name)

    def _load_tables_for_db(self, db_name: str) -> None:
        if not db_name:
            self._all_tables = []
            self._render_tables_list()
            return

        def _done(res: ActionResult) -> None:
            if db_name != self._selected_db or not isinstance(res, ActionResult):
                return
            if not res.ok:
                self._all_tables = []
                self._render_tables_list()
                self.activity_logged.emit(res.error or f"Gagal memuat tabel '{db_name}'", True)
                return
            self._all_tables = list(res.data.get("tables") or [])
            self._render_tables_list()

        self._run_worker(lambda: backend.list_tables_info(db_name), _done)

    def _render_tables_list(self) -> None:
        q = self.table_search_input.text().strip().lower()
        prev_tbl = self._selected_table

        visible = [t for t in self._all_tables if not q or q in str(t.get("name", "")).lower()]
        self.tables_list.blockSignals(True)
        self.tables_list.clear()
        self.tbl_count_lbl.setText(str(len(visible)))

        tbl_icon = svg_icon("table", color="#8c93a6", size=13)
        select_row = -1
        for idx, info in enumerate(visible):
            tname = str(info["name"])
            rows_est = _format_rows_compact(int(info.get("estimated_rows", 0)))
            size_str = _format_size_mb(float(info.get("total_size_mb", 0.0)))
            engine = str(info.get("engine") or "")
            li = QListWidgetItem(tbl_icon, f"{tname}   (~{rows_est})")
            li.setData(Qt.ItemDataRole.UserRole, info)
            li.setToolTip(
                f"{tname}\nEngine: {engine or '-'}\nEst. Rows: {info.get('estimated_rows', 0):,}\n"
                f"Size: {size_str} (data {_format_size_mb(float(info.get('data_size_mb', 0.0)))}, "
                f"index {_format_size_mb(float(info.get('index_size_mb', 0.0)))})\n"
                f"Updated: {info.get('update_time') or '-'}"
            )
            self.tables_list.addItem(li)
            if tname == prev_tbl:
                select_row = idx

        if select_row < 0 and visible:
            select_row = 0

        if select_row >= 0:
            self.tables_list.setCurrentRow(select_row)
            chosen_name = str(visible[select_row]["name"])
            self.tables_list.blockSignals(False)
            self._select_table(chosen_name)
        else:
            self.tables_list.blockSignals(False)
            self._selected_table = ""
            self._clear_table_views()
            self._sync_explorer_buttons()
            self._update_context_labels()

    def _on_table_item_changed(self, current: QListWidgetItem | None, _prev: QListWidgetItem | None) -> None:
        if current is None:
            return
        info = current.data(Qt.ItemDataRole.UserRole)
        if isinstance(info, dict) and info.get("name"):
            self._select_table(str(info["name"]))

    def _on_table_double_clicked(self, item: QListWidgetItem) -> None:
        info = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(info, dict) and info.get("name"):
            self._select_table(str(info["name"]))
            self.switch_tab(0)

    def _select_table(self, table_name: str) -> None:
        self._selected_table = table_name
        self._browse_offset = 0
        self._browse_order_by = None
        self._browse_order_dir = "ASC"
        self._browse_columns = []
        self._browse_rows = []
        self._sync_dir_btn()
        self._sync_explorer_buttons()
        self._update_context_labels()

        if self._active_tab == 0:
            self.load_table_rows()
        elif self._active_tab == 1:
            self.load_table_structure()

    def _clear_table_views(self) -> None:
        self._browse_columns = []
        self._browse_rows = []
        self._browse_total = 0
        self.browse_table.clear()
        self.browse_table.setRowCount(0)
        self.browse_table.setColumnCount(0)
        self.browse_state_lbl.setText(
            f"Database '{self._selected_db}' belum memiliki tabel."
            if self._selected_db
            else "Pilih database & tabel di panel kiri."
        )
        self.browse_stack.setCurrentIndex(0)
        self.browse_info_lbl.setText("No table selected")
        self.browse_prev_btn.setEnabled(False)
        self.browse_next_btn.setEnabled(False)
        self.browse_page_lbl.setText("Page 1")
        self.struct_stack.setCurrentIndex(0)

    def _sync_explorer_buttons(self) -> None:
        has_db = bool(self._selected_db)
        is_sys_db = self._selected_db.lower() in backend.SYSTEM_DATABASES
        has_tbl = bool(self._selected_db and self._selected_table)

        self.export_db_btn.setEnabled(has_db)
        self.drop_db_btn.setEnabled(has_db and not is_sys_db)
        self.tbl_export_csv_btn.setEnabled(has_tbl)
        self.tbl_truncate_btn.setEnabled(has_tbl and not is_sys_db)
        self.tbl_drop_btn.setEnabled(has_tbl and not is_sys_db)
        self.browse_export_btn.setEnabled(has_tbl)

    def _update_context_labels(self) -> None:
        if self._selected_db and self._selected_table:
            self.breadcrumb_lbl.setText(f"{self._selected_db} / {self._selected_table}")
        elif self._selected_db:
            self.breadcrumb_lbl.setText(f"{self._selected_db}")
        else:
            self.breadcrumb_lbl.setText("No schema selected")
        self.sql_db_badge.setText(self._selected_db or "no schema")

    # ------------------------------------------------------------------
    # Explorer Context Menus & Actions
    # ------------------------------------------------------------------

    def _open_db_context_menu(self, pos: Any) -> None:
        item = self.db_list.itemAt(pos)
        if item is None:
            return
        self.db_list.setCurrentItem(item)
        info = item.data(Qt.ItemDataRole.UserRole) or {}
        db_name = str(info.get("name") or "")
        is_sys = bool(info.get("is_system"))
        if not db_name:
            return

        menu = QMenu(self)
        act_new = QAction("New Database...", self)
        act_new.triggered.connect(self.open_create_database_dialog)
        menu.addAction(act_new)

        menu.addSeparator()

        act_exp = QAction(f"Export '{db_name}' to .sql...", self)
        act_exp.triggered.connect(self._export_selected_db_sql)
        menu.addAction(act_exp)

        act_imp = QAction(f"Import .sql into '{db_name}'...", self)
        act_imp.setEnabled(not is_sys)
        act_imp.triggered.connect(self._import_sql_dialog)
        menu.addAction(act_imp)

        menu.addSeparator()

        act_drop = QAction(f"Drop Database '{db_name}'...", self)
        act_drop.setEnabled(not is_sys)
        act_drop.triggered.connect(self._confirm_drop_selected_db)
        menu.addAction(act_drop)

        menu.exec(self.db_list.viewport().mapToGlobal(pos))

    def _open_table_context_menu(self, pos: Any) -> None:
        item = self.tables_list.itemAt(pos)
        if item is None:
            return
        self.tables_list.setCurrentItem(item)
        info = item.data(Qt.ItemDataRole.UserRole) or {}
        tbl_name = str(info.get("name") or "")
        if not tbl_name:
            return
        is_sys = self._selected_db.lower() in backend.SYSTEM_DATABASES

        menu = QMenu(self)
        act_browse = QAction("Browse Data", self)
        act_browse.triggered.connect(lambda: self.switch_tab(0))
        menu.addAction(act_browse)

        act_struct = QAction("Inspect Structure & DDL", self)
        act_struct.triggered.connect(lambda: self.switch_tab(1))
        menu.addAction(act_struct)

        act_sql = QAction("Open SELECT in SQL Console", self)
        act_sql.triggered.connect(lambda: self._load_table_select_in_console(tbl_name))
        menu.addAction(act_sql)

        menu.addSeparator()

        act_csv = QAction("Export Table to CSV...", self)
        act_csv.triggered.connect(self._export_selected_table_csv)
        menu.addAction(act_csv)

        menu.addSeparator()

        act_trunc = QAction(f"Truncate '{tbl_name}'...", self)
        act_trunc.setEnabled(not is_sys)
        act_trunc.triggered.connect(self._confirm_truncate_table)
        menu.addAction(act_trunc)

        act_drop = QAction(f"Drop Table '{tbl_name}'...", self)
        act_drop.setEnabled(not is_sys)
        act_drop.triggered.connect(self._confirm_drop_table)
        menu.addAction(act_drop)

        menu.exec(self.tables_list.viewport().mapToGlobal(pos))

    def _load_table_select_in_console(self, tbl_name: str) -> None:
        quoted = tbl_name.replace("`", "``")
        self.sql_editor.setPlainText(f"SELECT * FROM `{quoted}` LIMIT 50;")
        self.switch_tab(2)
        self.run_current_sql()

    # ------------------------------------------------------------------
    # Dialogs & Database Management Actions
    # ------------------------------------------------------------------

    def open_credentials_dialog(self) -> None:
        creds = backend.get_db_credentials()
        dlg = DbCredentialsDialog(
            creds,
            backend.save_db_credentials,
            test_fn=backend.test_db_connection,
            parent=self,
        )
        if dlg.exec() and dlg.saved_result:
            self.refresh_credentials_chip()
            self.activity_logged.emit(dlg.saved_result.message, False)
            self.refresh_all()

    def open_create_database_dialog(self) -> None:
        dlg = CreateDatabaseDialog(backend.create_database, self)
        if dlg.exec() and dlg.created_result:
            new_name = str(dlg.created_result.data.get("name") or "")
            self.activity_logged.emit(dlg.created_result.message, False)
            if new_name:
                self._selected_db = new_name
            self.refresh_all()

    def _confirm_drop_selected_db(self) -> None:
        db = self._selected_db
        if not db or db.lower() in backend.SYSTEM_DATABASES:
            return
        dlg = ConfirmDangerDialog(
            f"Drop Database '{db}'",
            f"Seluruh tabel dan data di dalam database '{db}' akan dihapus permanen. Aksi ini tidak bisa dibatalkan.",
            confirm_label="Drop Database",
            is_danger=True,
            require_text=db,
            parent=self,
        )
        if not dlg.exec():
            return

        def _done(res: ActionResult) -> None:
            if isinstance(res, ActionResult):
                self.activity_logged.emit(res.message if res.ok else res.error, not res.ok)
                if res.ok:
                    self._selected_db = ""
                    self._selected_table = ""
                    self.refresh_all()

        self._run_worker(lambda: backend.drop_database(db), _done)

    def _confirm_truncate_table(self) -> None:
        db, tbl = self._selected_db, self._selected_table
        if not db or not tbl or db.lower() in backend.SYSTEM_DATABASES:
            return
        dlg = ConfirmDangerDialog(
            f"Truncate Table '{tbl}'",
            f"Semua baris data pada tabel '{db}.{tbl}' akan dikosongkan (struktur tabel tetap ada).",
            confirm_label="Truncate Table",
            is_danger=True,
            parent=self,
        )
        if not dlg.exec():
            return

        def _done(res: ActionResult) -> None:
            if isinstance(res, ActionResult):
                self.activity_logged.emit(res.message if res.ok else res.error, not res.ok)
                if res.ok:
                    self._browse_offset = 0
                    self.load_table_rows()
                    self._load_tables_for_db(db)

        self._run_worker(lambda: backend.truncate_table(db, tbl), _done)

    def _confirm_drop_table(self) -> None:
        db, tbl = self._selected_db, self._selected_table
        if not db or not tbl or db.lower() in backend.SYSTEM_DATABASES:
            return
        dlg = ConfirmDangerDialog(
            f"Drop Table '{tbl}'",
            f"Tabel '{db}.{tbl}' beserta seluruh datanya akan dihapus permanen.",
            confirm_label="Drop Table",
            is_danger=True,
            parent=self,
        )
        if not dlg.exec():
            return

        def _done(res: ActionResult) -> None:
            if isinstance(res, ActionResult):
                self.activity_logged.emit(res.message if res.ok else res.error, not res.ok)
                if res.ok:
                    self._selected_table = ""
                    self._load_tables_for_db(db)

        self._run_worker(lambda: backend.drop_table(db, tbl), _done)

    def _export_selected_db_sql(self) -> None:
        db = self._selected_db
        if not db:
            return
        default_path = str(Path.home() / "Downloads" / f"{db}.sql")
        out_path, _ = QFileDialog.getSaveFileName(
            self,
            f"Export Database '{db}'",
            default_path,
            "SQL Dump (*.sql);;All Files (*)",
        )
        if not out_path:
            return
        self.activity_logged.emit(f"Exporting '{db}' to {out_path}...", False)

        def _done(res: ActionResult) -> None:
            if isinstance(res, ActionResult):
                self.activity_logged.emit(res.message if res.ok else res.error, not res.ok)

        self._run_worker(lambda: backend.export_database_sql(db, out_path), _done)

    def _import_sql_dialog(self) -> None:
        start_dir = str(Path.home() / "Downloads")
        sql_path, _ = QFileDialog.getOpenFileName(
            self,
            "Import SQL File",
            start_dir,
            "SQL Files (*.sql);;All Files (*)",
        )
        if not sql_path:
            return
        target_db = self._selected_db
        if target_db.lower() in backend.SYSTEM_DATABASES:
            target_db = ""
        target_label = f"'{target_db}'" if target_db else "server MariaDB"
        self.activity_logged.emit(f"Importing {Path(sql_path).name} into {target_label}...", False)

        def _done(res: ActionResult) -> None:
            if isinstance(res, ActionResult):
                self.activity_logged.emit(res.message if res.ok else res.error, not res.ok)
                if res.ok:
                    self.refresh_all()

        self._run_worker(lambda: backend.import_sql_file(target_db, sql_path), _done)

    def _export_selected_table_csv(self) -> None:
        db, tbl = self._selected_db, self._selected_table
        if not db or not tbl:
            return
        default_path = str(Path.home() / "Downloads" / f"{db}_{tbl}.csv")
        out_path, _ = QFileDialog.getSaveFileName(
            self,
            f"Export Table '{tbl}' to CSV",
            default_path,
            "CSV Files (*.csv);;All Files (*)",
        )
        if not out_path:
            return
        self.activity_logged.emit(f"Exporting '{db}.{tbl}' to CSV...", False)

        def _done(res: ActionResult) -> None:
            if isinstance(res, ActionResult):
                self.activity_logged.emit(res.message if res.ok else res.error, not res.ok)

        self._run_worker(lambda: backend.export_table_csv(db, tbl, out_path), _done)

    # ------------------------------------------------------------------
    # Tab 0: Data Browser Logic
    # ------------------------------------------------------------------

    def _on_browse_search_triggered(self) -> None:
        self._browse_offset = 0
        self.load_table_rows()

    def _on_sort_combo_changed(self) -> None:
        col = str(self.browse_sort_combo.currentData() or "")
        self._browse_order_by = col or None
        self._browse_offset = 0
        self.load_table_rows()

    def _toggle_sort_dir(self) -> None:
        self._browse_order_dir = "DESC" if self._browse_order_dir == "ASC" else "ASC"
        self._sync_dir_btn()
        if self._browse_order_by:
            self._browse_offset = 0
            self.load_table_rows()

    def _sync_dir_btn(self) -> None:
        is_asc = self._browse_order_dir == "ASC"
        self.browse_dir_btn.setText(" ASC" if is_asc else " DESC")
        self.browse_dir_btn.setIcon(
            svg_icon("arrow-up" if is_asc else "arrow-down", color="#7ea6ff", size=12)
        )

    def _on_page_size_changed(self) -> None:
        self._browse_limit = int(self.browse_limit_combo.currentData() or 50)
        self._browse_offset = 0
        self.load_table_rows()

    def _on_browse_header_clicked(self, logical_index: int) -> None:
        if 0 <= logical_index < len(self._browse_columns):
            col = self._browse_columns[logical_index]
            if self._browse_order_by == col:
                self._browse_order_dir = "DESC" if self._browse_order_dir == "ASC" else "ASC"
            else:
                self._browse_order_by = col
                self._browse_order_dir = "ASC"
            self._sync_dir_btn()
            self._sync_sort_combo_selection()
            self._browse_offset = 0
            self.load_table_rows()

    def _sync_sort_combo_selection(self) -> None:
        self.browse_sort_combo.blockSignals(True)
        idx = self.browse_sort_combo.findData(self._browse_order_by or "")
        if idx >= 0:
            self.browse_sort_combo.setCurrentIndex(idx)
        self.browse_sort_combo.blockSignals(False)

    def _prev_page(self) -> None:
        if self._browse_offset <= 0:
            return
        self._browse_offset = max(0, self._browse_offset - self._browse_limit)
        self.load_table_rows()

    def _next_page(self) -> None:
        if self._browse_offset + self._browse_limit >= self._browse_total:
            return
        self._browse_offset += self._browse_limit
        self.load_table_rows()

    def load_table_rows(self) -> None:
        db, tbl = self._selected_db, self._selected_table
        if not db or not tbl:
            self._clear_table_views()
            return

        search = self.browse_search_input.text().strip()
        limit = self._browse_limit
        offset = self._browse_offset
        order_by = self._browse_order_by
        order_dir = self._browse_order_dir

        self.browse_info_lbl.setText(f"Loading '{tbl}'...")
        self.browse_refresh_btn.setEnabled(False)

        def _done(res: ActionResult) -> None:
            self.browse_refresh_btn.setEnabled(True)
            if db != self._selected_db or tbl != self._selected_table or not isinstance(res, ActionResult):
                return
            if not res.ok:
                self.browse_state_lbl.setText(f"Gagal memuat data '{tbl}':\n{res.error}")
                self.browse_stack.setCurrentIndex(0)
                self.browse_info_lbl.setText("Error loading rows")
                self.activity_logged.emit(res.error or f"Gagal memuat '{tbl}'", True)
                return

            d = res.data or {}
            cols: list[str] = list(d.get("columns") or [])
            rows: list[list[Any]] = list(d.get("rows") or [])
            total = int(d.get("total_rows", 0))
            elapsed = float(d.get("elapsed_ms", 0.0))

            self._browse_columns = cols
            self._browse_rows = rows
            self._browse_total = total

            # Refresh sort combo columns without triggering reload
            self.browse_sort_combo.blockSignals(True)
            self.browse_sort_combo.clear()
            self.browse_sort_combo.addItem("Default order", "")
            for c in cols:
                self.browse_sort_combo.addItem(f"Sort: {c}", c)
            idx = self.browse_sort_combo.findData(self._browse_order_by or "")
            self.browse_sort_combo.setCurrentIndex(idx if idx >= 0 else 0)
            self.browse_sort_combo.blockSignals(False)

            if total == 0:
                msg = (
                    f"Tidak ada baris di '{tbl}' yang cocok dengan pencarian '{search}'."
                    if search
                    else f"Tabel '{tbl}' masih kosong (0 baris)."
                )
                self.browse_state_lbl.setText(msg)
                self.browse_stack.setCurrentIndex(0)
                self.browse_info_lbl.setText(f"Showing 0 of 0 rows · {elapsed:.1f} ms")
                self.browse_page_lbl.setText("Page 1 of 1")
                self.browse_prev_btn.setEnabled(False)
                self.browse_next_btn.setEnabled(False)
                return

            self.browse_table.clear()
            self.browse_table.setColumnCount(len(cols))
            self.browse_table.setRowCount(len(rows))
            header_labels = []
            for c in cols:
                if self._browse_order_by == c:
                    arrow = " ↑" if self._browse_order_dir == "ASC" else " ↓"
                    header_labels.append(f"{c}{arrow}")
                else:
                    header_labels.append(c)
            self.browse_table.setHorizontalHeaderLabels(header_labels)

            for r_idx, row in enumerate(rows):
                for c_idx, val in enumerate(row):
                    if c_idx >= len(cols):
                        break
                    self.browse_table.setItem(r_idx, c_idx, _make_table_item(val))

            self.browse_table.resizeColumnsToContents()
            for c_idx in range(len(cols)):
                if self.browse_table.columnWidth(c_idx) > 280:
                    self.browse_table.setColumnWidth(c_idx, 280)

            self.browse_stack.setCurrentIndex(1)

            start_row = offset + 1
            end_row = offset + len(rows)
            total_pages = max(1, (total + limit - 1) // limit)
            cur_page = (offset // limit) + 1
            self.browse_info_lbl.setText(
                f"Showing {start_row:,}-{end_row:,} of {total:,} rows · {elapsed:.1f} ms"
            )
            self.browse_page_lbl.setText(f"Page {cur_page} of {total_pages}")
            self.browse_prev_btn.setEnabled(offset > 0)
            self.browse_next_btn.setEnabled(end_row < total)

        self._run_worker(
            lambda: backend.preview_table_rows(
                db,
                tbl,
                limit=limit,
                offset=offset,
                search=search,
                order_by=order_by,
                order_dir=order_dir,
            ),
            _done,
        )

    def _inspect_browse_cell(self, row: int, col: int) -> None:
        if 0 <= row < len(self._browse_rows) and 0 <= col < len(self._browse_columns):
            val = self._browse_rows[row][col] if col < len(self._browse_rows[row]) else None
            dlg = CellInspectorDialog(self._browse_columns[col], val, self)
            dlg.exec()

    # ------------------------------------------------------------------
    # Tab 1: Structure & DDL Logic
    # ------------------------------------------------------------------

    def load_table_structure(self) -> None:
        db, tbl = self._selected_db, self._selected_table
        if not db or not tbl:
            self.struct_stack.setCurrentIndex(0)
            return

        def _fetch() -> tuple[ActionResult, ActionResult, ActionResult]:
            return (
                backend.describe_table(db, tbl),
                backend.get_table_indexes(db, tbl),
                backend.get_table_ddl(db, tbl),
            )

        def _done(payload: tuple[ActionResult, ActionResult, ActionResult]) -> None:
            if db != self._selected_db or tbl != self._selected_table:
                return
            col_res, idx_res, ddl_res = payload

            if not col_res.ok:
                self.struct_empty_lbl.setText(f"Gagal membaca struktur '{tbl}':\n{col_res.error}")
                self.struct_stack.setCurrentIndex(0)
                return

            cols = list(col_res.data.get("columns") or [])
            self.struct_cols_count.setText(str(len(cols)))
            self.columns_table.setRowCount(len(cols))
            for r, c in enumerate(cols):
                name_item = QTableWidgetItem(str(c.get("name", "")))
                name_font = QFont()
                name_font.setWeight(QFont.Weight.DemiBold)
                name_item.setFont(name_font)
                self.columns_table.setItem(r, 0, name_item)

                type_item = QTableWidgetItem(str(c.get("type", "")))
                type_item.setForeground(QColor("#c4b5fd"))
                self.columns_table.setItem(r, 1, type_item)

                null_item = QTableWidgetItem("YES" if c.get("nullable") else "NO")
                null_item.setForeground(QColor("#8c93a6" if c.get("nullable") else "#e2e6f0"))
                self.columns_table.setItem(r, 2, null_item)

                key_val = str(c.get("key", ""))
                key_item = QTableWidgetItem(key_val)
                if key_val == "PRI":
                    key_item.setForeground(QColor("#fcd34d"))
                elif key_val == "UNI":
                    key_item.setForeground(QColor("#6ee7b7"))
                elif key_val == "MUL":
                    key_item.setForeground(QColor("#7ea6ff"))
                self.columns_table.setItem(r, 3, key_item)

                self.columns_table.setItem(r, 4, _make_table_item(c.get("default")))
                self.columns_table.setItem(r, 5, QTableWidgetItem(str(c.get("extra", ""))))
                self.columns_table.setItem(r, 6, _make_table_item(c.get("collation")))
            self.columns_table.resizeColumnsToContents()
            for c_idx in range(self.columns_table.columnCount()):
                if self.columns_table.columnWidth(c_idx) > 160:
                    self.columns_table.setColumnWidth(c_idx, 160)

            indexes = list(idx_res.data.get("indexes") or []) if idx_res.ok else []
            self.struct_idx_count.setText(str(len(indexes)))
            self.indexes_table.setRowCount(len(indexes))
            for r, ix in enumerate(indexes):
                self.indexes_table.setItem(r, 0, QTableWidgetItem(str(ix.get("name", ""))))
                self.indexes_table.setItem(r, 1, QTableWidgetItem(str(ix.get("column", ""))))
                u_item = QTableWidgetItem("UNIQUE" if ix.get("unique") else "NON-UNIQUE")
                u_item.setForeground(QColor("#6ee7b7" if ix.get("unique") else "#8c93a6"))
                self.indexes_table.setItem(r, 2, u_item)
                self.indexes_table.setItem(r, 3, QTableWidgetItem(str(ix.get("seq_in_index", ""))))
                self.indexes_table.setItem(r, 4, _make_table_item(ix.get("cardinality")))
                self.indexes_table.setItem(r, 5, QTableWidgetItem(str(ix.get("index_type", ""))))
            self.indexes_table.resizeColumnsToContents()

            ddl_text = str(ddl_res.data.get("ddl") or "") if ddl_res.ok else f"-- {ddl_res.error}"
            self.ddl_viewer.setPlainText(ddl_text)
            self.struct_stack.setCurrentIndex(1)

        self._run_worker(_fetch, _done)

    def _copy_ddl(self) -> None:
        text = self.ddl_viewer.toPlainText().strip()
        if not text:
            return
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(text)
            self.activity_logged.emit(f"DDL '{self._selected_table}' copied to clipboard", False)
            self.copy_ddl_btn.setText(" Copied")
            self.copy_ddl_btn.setIcon(svg_icon("check", color="#34d399", size=12))
            QTimer.singleShot(
                1400,
                lambda: (
                    self.copy_ddl_btn.setText(" Copy DDL"),
                    self.copy_ddl_btn.setIcon(svg_icon("copy", color="#9ba2b5", size=12)),
                ),
            )

    # ------------------------------------------------------------------
    # Tab 2: SQL Console, History & Snippets
    # ------------------------------------------------------------------

    def run_current_sql(self) -> None:
        sql = self.sql_editor.toPlainText().strip()
        if not sql:
            self.sql_meta_lbl.setText("Empty query")
            return
        db_name = self._selected_db
        self.run_sql_btn.setEnabled(False)
        self.run_sql_btn.setText(" Running...")
        self.sql_error_wrap.setVisible(False)
        self.sql_time_badge.setVisible(False)
        self.sql_meta_lbl.setText("Executing...")

        def _done(res: ActionResult) -> None:
            self.run_sql_btn.setEnabled(True)
            self.run_sql_btn.setText(" Run")
            if not isinstance(res, ActionResult):
                return
            self.refresh_queries_drawer()

            elapsed = float(res.data.get("elapsed_ms", 0.0)) if res.data else 0.0
            if not res.ok:
                self.sql_error_lbl.setText(res.error or "Query error")
                self.sql_error_wrap.setVisible(True)
                self.sql_meta_lbl.setText(f"Failed ({elapsed:.1f} ms)")
                self.activity_logged.emit(f"SQL error: {res.error}", True)
                return

            cols: list[str] = list(res.data.get("columns") or [])
            rows: list[list[Any]] = list(res.data.get("rows") or [])
            self._sql_columns = cols
            self._sql_rows = rows
            self.export_res_csv_btn.setEnabled(bool(cols))

            self.sql_table.clear()
            self.sql_table.setColumnCount(len(cols))
            self.sql_table.setRowCount(len(rows))
            self.sql_table.setHorizontalHeaderLabels(cols)

            for r_idx, row in enumerate(rows):
                for c_idx, val in enumerate(row):
                    if c_idx >= len(cols):
                        break
                    self.sql_table.setItem(r_idx, c_idx, _make_table_item(val))

            self.sql_table.resizeColumnsToContents()
            for c_idx in range(len(cols)):
                if self.sql_table.columnWidth(c_idx) > 280:
                    self.sql_table.setColumnWidth(c_idx, 280)

            self.sql_time_badge.setText(f"{elapsed:.1f} ms")
            self.sql_time_badge.setVisible(True)
            self.sql_meta_lbl.setText(res.message)

            # Refresh explorer automatically if DDL/schema command executed
            upper = sql.lstrip().upper()
            if upper.startswith(("CREATE ", "DROP ", "ALTER ", "TRUNCATE ")):
                self.refresh_all()

        self._run_worker(lambda: backend.run_sql_query(db_name, sql), _done)

    def _inspect_sql_cell(self, row: int, col: int) -> None:
        if 0 <= row < len(self._sql_rows) and 0 <= col < len(self._sql_columns):
            val = self._sql_rows[row][col] if col < len(self._sql_rows[row]) else None
            dlg = CellInspectorDialog(self._sql_columns[col], val, self)
            dlg.exec()

    def _open_grid_context_menu(self, table: QTableWidget, cols: list[str], pos: Any) -> None:
        item = table.itemAt(pos)
        if item is None:
            return
        row = item.row()
        col = item.column()
        raw_val = item.data(Qt.ItemDataRole.UserRole)
        col_name = cols[col] if 0 <= col < len(cols) else f"col_{col}"

        menu = QMenu(self)
        act_inspect = QAction("Inspect Full Value", self)
        act_inspect.triggered.connect(lambda: CellInspectorDialog(col_name, raw_val, self).exec())
        menu.addAction(act_inspect)

        act_copy = QAction("Copy Cell Value", self)
        act_copy.triggered.connect(lambda: self._copy_text("" if raw_val is None else str(raw_val), "Cell"))
        menu.addAction(act_copy)

        def _copy_row_json() -> None:
            obj: dict[str, Any] = {}
            for c_idx, cname in enumerate(cols):
                cell = table.item(row, c_idx)
                obj[cname] = cell.data(Qt.ItemDataRole.UserRole) if cell else None
            self._copy_text(json.dumps(obj, indent=2, ensure_ascii=False), "Row JSON")

        act_json = QAction("Copy Row as JSON", self)
        act_json.triggered.connect(_copy_row_json)
        menu.addAction(act_json)
        menu.exec(table.viewport().mapToGlobal(pos))

    def _copy_text(self, text: str, label: str) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(text)
            self.activity_logged.emit(f"{label} copied to clipboard", False)

    def _export_sql_results_csv(self) -> None:
        if not self._sql_columns:
            return
        default_path = str(Path.home() / "Downloads" / "query_result.csv")
        out_path, _ = QFileDialog.getSaveFileName(
            self,
            "Export Query Results to CSV",
            default_path,
            "CSV Files (*.csv);;All Files (*)",
        )
        if not out_path:
            return
        cols = list(self._sql_columns)
        rows = list(self._sql_rows)

        def _done(res: ActionResult) -> None:
            if isinstance(res, ActionResult):
                self.activity_logged.emit(res.message if res.ok else res.error, not res.ok)

        self._run_worker(lambda: backend.export_rows_csv(cols, rows, out_path), _done)

    def refresh_queries_drawer(self) -> None:
        self._history_items = backend.list_query_history()
        self._snippet_items = backend.list_saved_queries()

        self.history_list.clear()
        ok_icon = svg_icon("check", color="#34d399", size=12)
        err_icon = svg_icon("alert", color="#f87171", size=12)
        for entry in self._history_items:
            sql_one = " ".join(str(entry.get("sql", "")).split())
            if len(sql_one) > 54:
                sql_one = sql_one[:51] + "..."
            db_tag = entry.get("db_name") or "-"
            ms = float(entry.get("elapsed_ms", 0.0))
            rows = int(entry.get("row_count", 0))
            li = QListWidgetItem(ok_icon if entry.get("ok") else err_icon, sql_one)
            li.setData(Qt.ItemDataRole.UserRole, entry)
            li.setToolTip(
                f"DB: {db_tag}\nStatus: {'OK' if entry.get('ok') else 'Error'}\n"
                f"Rows: {rows} | Time: {ms:.1f} ms\nAt: {entry.get('executed_at', '-')}\n\n{entry.get('sql', '')}"
            )
            self.history_list.addItem(li)
        self.hist_count_lbl.setText(f"{len(self._history_items)} entries")
        self.clear_hist_btn.setEnabled(bool(self._history_items))

        self.snippets_list.clear()
        snip_icon = svg_icon("bookmark", color="#7ea6ff", size=12)
        for snip in self._snippet_items:
            name = str(snip.get("name", "Untitled"))
            db_tag = str(snip.get("db_name") or "")
            label = f"{name}  [{db_tag}]" if db_tag else name
            li = QListWidgetItem(snip_icon, label)
            li.setData(Qt.ItemDataRole.UserRole, snip)
            li.setToolTip(f"{name}\nDB: {db_tag or 'any'}\n\n{snip.get('sql', '')}")
            self.snippets_list.addItem(li)
        self.snip_count_lbl.setText(f"{len(self._snippet_items)} saved")
        self.del_snip_btn.setEnabled(bool(self._snippet_items))

    def _load_history_item(self, item: QListWidgetItem) -> None:
        entry = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(entry, dict) and entry.get("sql"):
            self.sql_editor.setPlainText(str(entry["sql"]))

    def _run_history_item(self, item: QListWidgetItem) -> None:
        self._load_history_item(item)
        self.run_current_sql()

    def _clear_history(self) -> None:
        if not self._history_items:
            return
        dlg = ConfirmDangerDialog(
            "Clear Query History",
            "Hapus seluruh riwayat eksekusi query SQL? Saved snippets tidak akan terhapus.",
            confirm_label="Clear History",
            is_danger=True,
            parent=self,
        )
        if not dlg.exec():
            return
        res = backend.clear_query_history()
        self.activity_logged.emit(res.message if res.ok else res.error, not res.ok)
        self.refresh_queries_drawer()

    def _open_save_snippet_dialog(self) -> None:
        sql = self.sql_editor.toPlainText().strip()
        if not sql:
            self.sql_meta_lbl.setText("Tulis query SQL dulu sebelum menyimpan snippet.")
            return
        dlg = SaveSnippetDialog(sql, self._selected_db, backend.save_query_snippet, self)
        if dlg.exec() and dlg.saved_result:
            self.activity_logged.emit(dlg.saved_result.message, False)
            self.refresh_queries_drawer()
            self._switch_drawer_mode("snippets")

    def _load_snippet_item(self, item: QListWidgetItem) -> None:
        snip = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(snip, dict) and snip.get("sql"):
            self.sql_editor.setPlainText(str(snip["sql"]))

    def _run_snippet_item(self, item: QListWidgetItem) -> None:
        self._load_snippet_item(item)
        self.run_current_sql()

    def _open_snippet_context_menu(self, pos: Any) -> None:
        item = self.snippets_list.itemAt(pos)
        if item is None:
            return
        self.snippets_list.setCurrentItem(item)
        menu = QMenu(self)
        act_load = QAction("Load into Editor", self)
        act_load.triggered.connect(lambda: self._load_snippet_item(item))
        menu.addAction(act_load)

        act_run = QAction("Load & Run", self)
        act_run.triggered.connect(lambda: self._run_snippet_item(item))
        menu.addAction(act_run)

        menu.addSeparator()
        act_del = QAction("Delete Snippet", self)
        act_del.triggered.connect(self._delete_selected_snippet)
        menu.addAction(act_del)
        menu.exec(self.snippets_list.viewport().mapToGlobal(pos))

    def _delete_selected_snippet(self) -> None:
        item = self.snippets_list.currentItem()
        if item is None:
            return
        snip = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(snip, dict) or not snip.get("id"):
            return
        res = backend.delete_saved_query(str(snip["id"]))
        self.activity_logged.emit(res.message if res.ok else res.error, not res.ok)
        self.refresh_queries_drawer()
