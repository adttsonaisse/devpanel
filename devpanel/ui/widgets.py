"""Reusable PyQt6 widgets and dialogs for DevPanel."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable

from PyQt6.QtCore import QSize, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QPainter, QPaintEvent
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from devpanel.models import ActionResult, ServiceConfig, ServiceStatus
from devpanel.ui.icons import svg_icon, svg_pixmap
from devpanel.ui.theme import STATE_STYLES, SUB_STATUS_STYLES

_SLUG_RE = re.compile(r"[^a-z0-9_-]+")


class TaskWorker(QThread):
    """Run a blocking backend call off the main Qt event loop."""

    finished_ok = pyqtSignal(object)
    finished_err = pyqtSignal(str)

    def __init__(self, fn: Callable[[], Any], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._fn = fn

    def run(self) -> None:
        try:
            result = self._fn()
            self.finished_ok.emit(result)
        except Exception as exc:
            self.finished_err.emit(str(exc))


class StatusDot(QWidget):
    """Antialiased crisp status dot with subtle halo when active."""

    def __init__(self, state: str = "stopped", diameter: int = 8, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._state = state
        self._diameter = diameter
        self.setFixedSize(diameter + 6, diameter + 6)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def set_state(self, state: str) -> None:
        if state != self._state:
            self._state = state
            self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        dot_hex = STATE_STYLES.get(self._state, STATE_STYLES["stopped"])[4]
        color = QColor(dot_hex)

        cx = self.width() / 2.0
        cy = self.height() / 2.0
        r = self._diameter / 2.0

        # Subtle soft halo only for live / attention states
        if self._state in ("running", "starting", "degraded", "external"):
            halo = QColor(color)
            halo.setAlpha(42)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(halo)
            painter.drawEllipse(int(cx - r - 2.5), int(cy - r - 2.5), int((r + 2.5) * 2), int((r + 2.5) * 2))

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawEllipse(int(cx - r), int(cy - r), int(r * 2), int(r * 2))
        painter.end()


class StatusBadge(QWidget):
    """Minimal inline status indicator (crisp dot + clean label, zero bulky pill)."""

    def __init__(self, state: str = "stopped", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)

        self._dot = StatusDot(state, diameter=7, parent=self)
        self._label = QLabel()
        layout.addWidget(self._dot)
        layout.addWidget(self._label)
        self.set_state(state)

    def set_state(self, state: str) -> None:
        label, fg, _bg, _border, _dot = STATE_STYLES.get(state, STATE_STYLES["stopped"])
        self._dot.set_state(state)
        self._label.setText(label)
        self._label.setStyleSheet(f"color: {fg}; font-size: 12px; font-weight: 500;")


class SubStatusChip(QWidget):
    """Whisper-quiet inline sub-component health indicator (tiny dot + label, no box)."""

    def __init__(self, key: str, value: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        fg, _bg, _border = SUB_STATUS_STYLES.get(value, ("#858590", "", ""))

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        dot = QLabel()
        dot.setFixedSize(6, 6)
        dot.setStyleSheet(f"background-color: {fg}; border-radius: 3px; border: none;")
        layout.addWidget(dot)

        text = key if value in ("up", "connected") else f"{key}: {value}"
        lbl = QLabel(text)
        text_color = "#a8a8b4" if value in ("up", "connected") else fg
        lbl.setStyleSheet(
            f"color: {text_color};"
            " font-family: 'SF Mono', 'Adwaita Mono', 'Liberation Mono', monospace;"
            " font-size: 11px;"
        )
        layout.addWidget(lbl)
        self.setToolTip(f"{key}: {value}")


class EndpointLinkWidget(QFrame):
    """Clean borderless inline URL with crisp SVG icon and one-click Copy."""

    open_clicked = pyqtSignal(str)
    copy_clicked = pyqtSignal(str, str)

    def __init__(
        self,
        prefix: str,
        url: str,
        *,
        is_tunnel: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._url = url
        self._prefix = prefix
        self._is_tunnel = is_tunnel
        self.setObjectName("EndpointBar")
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        icon_lbl = QLabel()
        icon_name = "globe" if is_tunnel else "link"
        icon_color = "#34d399" if is_tunnel else "#6c6c77"
        icon_lbl.setPixmap(svg_pixmap(icon_name, color=icon_color, size=12))
        icon_lbl.setFixedSize(14, 14)
        layout.addWidget(icon_lbl)

        self.link_btn = QPushButton(url)
        self.link_btn.setObjectName("TunnelLinkBtn" if is_tunnel else "UrlLinkBtn")
        self.link_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.link_btn.setToolTip(f"Buka {url}")
        self.link_btn.clicked.connect(lambda: self.open_clicked.emit(self._url))
        layout.addWidget(self.link_btn)

        self.copy_btn = QToolButton()
        self.copy_btn.setObjectName("CopyIconBtn")
        self.copy_btn.setIcon(svg_icon("copy", color="#7c7c88", size=12))
        self.copy_btn.setIconSize(QSize(12, 12))
        self.copy_btn.setFixedSize(22, 22)
        self.copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_btn.setToolTip(f"Copy {url}")
        self.copy_btn.clicked.connect(self._on_copy)
        layout.addWidget(self.copy_btn)

        self._reset_timer = QTimer(self)
        self._reset_timer.setSingleShot(True)
        self._reset_timer.timeout.connect(self._reset_copy_icon)

    def set_url(self, url: str) -> None:
        if url != self._url:
            self._url = url
            self.link_btn.setText(url)
            self.link_btn.setToolTip(f"Buka {url}")
            self.copy_btn.setToolTip(f"Copy {url}")

    def _on_copy(self) -> None:
        self.copy_clicked.emit(self._url, self._prefix)
        self.copy_btn.setIcon(svg_icon("check", color="#34d399", size=12))
        self._reset_timer.start(1400)

    def _reset_copy_icon(self) -> None:
        self.copy_btn.setIcon(svg_icon("copy", color="#7c7c88", size=12))


class ServiceRowCard(QFrame):
    """Minimalist grouped-list row representing a single registered service."""

    action_requested = pyqtSignal(str, str, object)  # service_id, action, mode_or_none
    install_apache_requested = pyqtSignal()
    view_logs_requested = pyqtSignal(str)
    open_url_requested = pyqtSignal(str)
    open_path_requested = pyqtSignal(str)
    open_terminal_requested = pyqtSignal(str)
    remove_requested = pyqtSignal(str)
    copy_requested = pyqtSignal(str, str)

    def __init__(self, config: ServiceConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.config = config
        self.status: ServiceStatus | None = None
        self._busy = False
        self._busy_label = ""
        self._last_active_mode: str | None = None
        self._selected_mode: str | None = config.default_mode if config.modes else None
        self._mode_combo_updating = False

        self.setObjectName("ServiceCard")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        row_vbox = QVBoxLayout(self)
        row_vbox.setContentsMargins(16, 12, 14, 12)
        row_vbox.setSpacing(5)

        # ---- Main row: Dot + Identity (left) + Controls (right) ----
        header_row = QHBoxLayout()
        header_row.setContentsMargins(0, 0, 0, 0)
        header_row.setSpacing(12)

        # Status dot aligned cleanly with top title line
        dot_wrap = QVBoxLayout()
        dot_wrap.setContentsMargins(0, 3, 0, 0)
        dot_wrap.setSpacing(0)
        self.dot = StatusDot("stopped", diameter=8, parent=self)
        dot_wrap.addWidget(self.dot)
        dot_wrap.addStretch(1)
        header_row.addLayout(dot_wrap)

        # Left identity column
        left_col = QVBoxLayout()
        left_col.setContentsMargins(0, 0, 0, 0)
        left_col.setSpacing(3)

        # Line 1: Name + muted port + subtle contextual state text (only when needed)
        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(8)

        self.name_lbl = QLabel(config.name)
        self.name_lbl.setObjectName("ServiceName")
        top_row.addWidget(self.name_lbl)

        if config.port_label:
            port_text = f":{config.port_label}" if config.port_label.isdigit() else config.port_label
            self.port_lbl = QLabel(port_text)
            self.port_lbl.setObjectName("ServicePort")
            top_row.addWidget(self.port_lbl)
        else:
            self.port_lbl = None

        self.state_inline_lbl = QLabel()
        self.state_inline_lbl.setVisible(False)
        top_row.addWidget(self.state_inline_lbl)

        if config.is_custom:
            custom_tag = QLabel("custom")
            custom_tag.setObjectName("ServiceTag")
            top_row.addWidget(custom_tag)

        top_row.addStretch(1)
        left_col.addLayout(top_row)

        # Line 2: Description (when stopped) OR live runtime stats + sub_statuses (when active)
        self.desc_lbl = QLabel(config.description or f"{config.driver} service")
        self.desc_lbl.setObjectName("ServiceDesc")
        self.desc_lbl.setWordWrap(True)
        left_col.addWidget(self.desc_lbl)

        self.runtime_row_widget = QWidget()
        self.runtime_row_layout = QHBoxLayout(self.runtime_row_widget)
        self.runtime_row_layout.setContentsMargins(0, 0, 0, 0)
        self.runtime_row_layout.setSpacing(10)

        self.pid_mem_lbl = QLabel()
        self.pid_mem_lbl.setObjectName("RuntimeMeta")
        self.runtime_row_layout.addWidget(self.pid_mem_lbl)

        self.sub_pills_container = QWidget()
        self.sub_pills_layout = QHBoxLayout(self.sub_pills_container)
        self.sub_pills_layout.setContentsMargins(0, 0, 0, 0)
        self.sub_pills_layout.setSpacing(10)
        self.runtime_row_layout.addWidget(self.sub_pills_container)

        self.extra_note_lbl = QLabel()
        self.extra_note_lbl.setObjectName("ExtraNote")
        self.runtime_row_layout.addWidget(self.extra_note_lbl)

        self.runtime_row_layout.addStretch(1)
        self.runtime_row_widget.setVisible(False)
        left_col.addWidget(self.runtime_row_widget)

        header_row.addLayout(left_col, 1)

        # ---- Right controls ----
        right_col = QHBoxLayout()
        right_col.setContentsMargins(0, 0, 0, 0)
        right_col.setSpacing(6)
        right_col.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)

        # Mode selector (multi-mode services like TeleCloud)
        self.mode_combo: QComboBox | None = None
        if len(config.modes) > 1:
            self.mode_combo = QComboBox()
            self.mode_combo.setMinimumWidth(142)
            for idx, m in enumerate(config.modes):
                self.mode_combo.addItem(m.label, m.id)
                if m.description:
                    self.mode_combo.setItemData(idx, m.description, Qt.ItemDataRole.ToolTipRole)
            default_idx = self.mode_combo.findData(config.default_mode)
            if default_idx >= 0:
                self.mode_combo.setCurrentIndex(default_idx)
            self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
            right_col.addWidget(self.mode_combo)

        self.start_btn = QPushButton("Start")
        self.start_btn.setObjectName("StartBtn")
        self.start_btn.setIcon(svg_icon("play", color="#34d399", size=11))
        self.start_btn.setIconSize(QSize(11, 11))
        self.start_btn.setMinimumWidth(74)
        self.start_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_btn.clicked.connect(self._on_start_clicked)
        right_col.addWidget(self.start_btn)

        self.restart_btn = QPushButton(" Restart")
        self.restart_btn.setIcon(svg_icon("rotate-cw", color="#a8a8b4", size=11))
        self.restart_btn.setIconSize(QSize(11, 11))
        self.restart_btn.setMinimumWidth(82)
        self.restart_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.restart_btn.clicked.connect(self._on_restart_clicked)
        self.restart_btn.setVisible(False)
        right_col.addWidget(self.restart_btn)

        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setObjectName("StopBtn")
        self.stop_btn.setIcon(svg_icon("square", color="#f87171", size=10))
        self.stop_btn.setIconSize(QSize(10, 10))
        self.stop_btn.setMinimumWidth(68)
        self.stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_btn.clicked.connect(lambda: self.action_requested.emit(self.config.id, "stop", None))
        self.stop_btn.setVisible(False)
        right_col.addWidget(self.stop_btn)

        self.install_btn = QPushButton(" Install")
        self.install_btn.setIcon(svg_icon("download", color="#d4d4dc", size=11))
        self.install_btn.setIconSize(QSize(11, 11))
        self.install_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.install_btn.clicked.connect(self.install_apache_requested.emit)
        self.install_btn.setVisible(False)
        right_col.addWidget(self.install_btn)

        self.more_btn = QToolButton()
        self.more_btn.setObjectName("MoreBtn")
        self.more_btn.setIcon(svg_icon("more", color="#8e8e98", size=15))
        self.more_btn.setIconSize(QSize(15, 15))
        self.more_btn.setToolTip("Opsi lainnya")
        self.more_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.more_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.more_menu = QMenu(self)
        self.more_btn.setMenu(self.more_menu)
        right_col.addWidget(self.more_btn)

        header_row.addLayout(right_col)
        row_vbox.addLayout(header_row)

        # ---- Inline Endpoints Strip (indented under Name, shown when URLs are active) ----
        self.urls_row_widget = QWidget()
        self.urls_row_layout = QHBoxLayout(self.urls_row_widget)
        self.urls_row_layout.setContentsMargins(26, 2, 0, 0)
        self.urls_row_layout.setSpacing(14)

        self.local_pill = EndpointLinkWidget("Local", config.url or "", is_tunnel=False)
        self.local_pill.open_clicked.connect(self.open_url_requested.emit)
        self.local_pill.copy_clicked.connect(self.copy_requested.emit)
        self.local_pill.setVisible(False)
        self.urls_row_layout.addWidget(self.local_pill)

        self.tunnel_pill = EndpointLinkWidget("Tunnel", "", is_tunnel=True)
        self.tunnel_pill.open_clicked.connect(self.open_url_requested.emit)
        self.tunnel_pill.copy_clicked.connect(self.copy_requested.emit)
        self.tunnel_pill.setVisible(False)
        self.urls_row_layout.addWidget(self.tunnel_pill)

        self.urls_row_layout.addStretch(1)
        self.urls_row_widget.setVisible(False)
        row_vbox.addWidget(self.urls_row_widget)

        self._rebuild_more_menu()

    def set_group_position(self, *, first: bool, last: bool) -> None:
        self.setProperty("single", first and last)
        self.setProperty("first", first and not last)
        self.setProperty("last", last and not first)
        self.style().unpolish(self)
        self.style().polish(self)

    def current_mode(self) -> str | None:
        if self.mode_combo is not None:
            val = self.mode_combo.currentData()
            return str(val) if val else self.config.default_mode
        return self.config.default_mode if self.config.modes else None

    def _on_mode_changed(self) -> None:
        if self._mode_combo_updating or self.mode_combo is None:
            return
        self._selected_mode = self.current_mode()
        self._refresh_mode_restart_hint()

    def _refresh_mode_restart_hint(self) -> None:
        if not self.status or not self.status.active or self.status.state == "external":
            self.restart_btn.setObjectName("")
            self.restart_btn.setText(" Restart")
            self.restart_btn.setIcon(svg_icon("rotate-cw", color="#a8a8b4", size=11))
            self.restart_btn.setToolTip("Restart service")
        else:
            sel = self.current_mode()
            if self.mode_combo is not None and self.status.active_mode and sel != self.status.active_mode:
                self.restart_btn.setObjectName("PrimaryBtn")
                self.restart_btn.setText(" Switch")
                self.restart_btn.setIcon(svg_icon("switch", color="#111113", size=11))
                self.restart_btn.setToolTip(f"Switch ke mode {self.mode_combo.currentText()}")
            else:
                self.restart_btn.setObjectName("")
                self.restart_btn.setText(" Restart")
                self.restart_btn.setIcon(svg_icon("rotate-cw", color="#a8a8b4", size=11))
                self.restart_btn.setToolTip("Restart service")
        self.restart_btn.style().unpolish(self.restart_btn)
        self.restart_btn.style().polish(self.restart_btn)

    def _on_start_clicked(self) -> None:
        self.action_requested.emit(self.config.id, "start", self.current_mode())

    def _on_restart_clicked(self) -> None:
        self.action_requested.emit(self.config.id, "restart", self.current_mode())

    def set_busy(self, busy: bool, label: str = "") -> None:
        self._busy = busy
        self._busy_label = label
        self._sync_buttons()

    def update_status(self, status: ServiceStatus) -> None:
        self.status = status
        self.dot.set_state(status.state)

        # Inline state hint only for states that need explicit text callout
        if status.state in ("starting", "degraded", "external", "not-installed"):
            label, fg, _bg, _border, _dot = STATE_STYLES.get(status.state, STATE_STYLES["stopped"])
            self.state_inline_lbl.setText(label)
            self.state_inline_lbl.setStyleSheet(f"color: {fg}; font-size: 11.5px; font-weight: 500;")
            self.state_inline_lbl.setVisible(True)
        else:
            self.state_inline_lbl.setVisible(False)

        # Dim service name slightly when not installed
        if status.state == "not-installed":
            self.name_lbl.setStyleSheet("color: #7c7c88;")
        else:
            self.name_lbl.setStyleSheet("")

        # Sync mode combo only when service newly reports an active mode
        if self.mode_combo is not None and status.active_mode:
            if status.active_mode != self._last_active_mode:
                idx = self.mode_combo.findData(status.active_mode)
                if idx >= 0:
                    self._mode_combo_updating = True
                    self.mode_combo.setCurrentIndex(idx)
                    self._selected_mode = status.active_mode
                    self._mode_combo_updating = False
        self._last_active_mode = status.active_mode

        # Build live runtime line (shown instead of static description when running/active)
        has_runtime_info = False

        if status.active and (status.pid != "-" or status.memory != "-"):
            parts = []
            if status.pid and status.pid != "-":
                parts.append(f"PID {status.pid}")
            if status.memory and status.memory != "-":
                parts.append(status.memory)
            self.pid_mem_lbl.setText("  ·  ".join(parts))
            self.pid_mem_lbl.setVisible(True)
            has_runtime_info = True
        else:
            self.pid_mem_lbl.setVisible(False)

        # Rebuild inline sub-status indicators (zero boxes!)
        while self.sub_pills_layout.count():
            item = self.sub_pills_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        if status.sub_statuses:
            for k, v in status.sub_statuses.items():
                self.sub_pills_layout.addWidget(SubStatusChip(k, v, self.sub_pills_container))
            self.sub_pills_container.setVisible(True)
            has_runtime_info = True
        else:
            self.sub_pills_container.setVisible(False)

        if status.extra_note and status.state != "not-installed":
            self.extra_note_lbl.setText(status.extra_note)
            self.extra_note_lbl.setVisible(True)
            has_runtime_info = True
        else:
            self.extra_note_lbl.setVisible(False)

        self.runtime_row_widget.setVisible(has_runtime_info)
        # Keep rows super crisp: show description when idle/not-installed, replace with live telemetry when active
        self.desc_lbl.setVisible(not has_runtime_info)
        if self.config.description:
            self.setToolTip(self.config.description if has_runtime_info else "")

        # Show inline URLs cleanly when active (or whenever a tunnel URL is live)
        show_local = status.installed and status.active and bool(status.local_url)
        if show_local and status.local_url:
            self.local_pill.set_url(status.local_url)
            self.local_pill.setVisible(True)
        else:
            self.local_pill.setVisible(False)

        show_tunnel = status.installed and bool(status.public_url)
        if show_tunnel and status.public_url:
            self.tunnel_pill.set_url(status.public_url)
            self.tunnel_pill.setVisible(True)
        else:
            self.tunnel_pill.setVisible(False)

        self.urls_row_widget.setVisible(show_local or show_tunnel)

        self._sync_buttons()
        self._rebuild_more_menu()

    def _sync_buttons(self) -> None:
        st = self.status
        state = st.state if st else "stopped"
        installed = st.installed if st else True
        active = st.active if st else False

        if not installed:
            self.start_btn.setVisible(False)
            self.stop_btn.setVisible(False)
            self.restart_btn.setVisible(False)
            is_apache = self.config.id == "httpd"
            self.install_btn.setVisible(is_apache)
            self.install_btn.setEnabled(not self._busy)
            self.install_btn.setText(self._busy_label if (self._busy and self._busy_label) else "Install")
            if self.mode_combo:
                self.mode_combo.setEnabled(False)
            return

        self.install_btn.setVisible(False)

        if state == "external":
            self.start_btn.setVisible(True)
            self.start_btn.setText("External")
            self.start_btn.setIcon(svg_icon("activity", color="#a78bfa", size=11))
            self.start_btn.setEnabled(False)
            self.start_btn.setToolTip("Berjalan di luar DevPanel. Hentikan dari terminal asal bila ingin dikelola di sini.")
            self.stop_btn.setVisible(False)
            self.restart_btn.setVisible(False)
            if self.mode_combo:
                self.mode_combo.setEnabled(False)
            return

        if active or state == "starting":
            self.start_btn.setVisible(False)
            self.stop_btn.setVisible(True)
            self.restart_btn.setVisible(True)
            self.stop_btn.setEnabled(not self._busy)
            self.restart_btn.setEnabled(not self._busy)
            self.stop_btn.setText(self._busy_label if (self._busy and self._busy_label) else "Stop")
            if self.mode_combo:
                self.mode_combo.setEnabled(not self._busy)
            self._refresh_mode_restart_hint()
        else:
            self.start_btn.setVisible(True)
            self.start_btn.setIcon(svg_icon("play", color="#34d399", size=11))
            self.start_btn.setText(self._busy_label if (self._busy and self._busy_label) else "Start")
            self.start_btn.setEnabled(not self._busy)
            self.start_btn.setToolTip(f"Nyalakan {self.config.name}")
            self.stop_btn.setVisible(False)
            self.restart_btn.setVisible(False)
            if self.mode_combo:
                self.mode_combo.setEnabled(not self._busy)

    def _rebuild_more_menu(self) -> None:
        self.more_menu.clear()
        has_any = False

        if self.config.log_sources or self.config.driver == "process":
            act_log = QAction("View Logs", self)
            act_log.triggered.connect(lambda: self.view_logs_requested.emit(self.config.id))
            self.more_menu.addAction(act_log)
            has_any = True

        if self.config.url and (not self.status or self.status.installed):
            act_url = QAction(f"Open {self.config.url}", self)
            act_url.triggered.connect(lambda: self.open_url_requested.emit(self.config.url or ""))
            self.more_menu.addAction(act_url)
            has_any = True

        if self.config.workdir:
            act_dir = QAction("Open Project Folder", self)
            act_dir.triggered.connect(lambda: self.open_path_requested.emit(self.config.workdir or ""))
            self.more_menu.addAction(act_dir)

            act_term = QAction("Open Terminal Here", self)
            act_term.triggered.connect(lambda: self.open_terminal_requested.emit(self.config.workdir or ""))
            self.more_menu.addAction(act_term)
            has_any = True

        if self.config.config_path and Path(self.config.config_path).expanduser().exists():
            act_cfg = QAction("Open Config File", self)
            act_cfg.triggered.connect(lambda: self.open_path_requested.emit(self.config.config_path or ""))
            self.more_menu.addAction(act_cfg)
            has_any = True

        if (
            self.config.driver == "systemd"
            and self.config.id != "mariadb"
            and self.status
            and self.status.active
        ):
            act_reload = QAction("Reload Config", self)
            act_reload.triggered.connect(
                lambda: self.action_requested.emit(self.config.id, "reload", None)
            )
            self.more_menu.addAction(act_reload)
            has_any = True

        if self.config.is_custom:
            if has_any:
                self.more_menu.addSeparator()
            act_del = QAction("Remove Service", self)
            act_del.triggered.connect(lambda: self.remove_requested.emit(self.config.id))
            self.more_menu.addAction(act_del)
            has_any = True

        self.more_btn.setVisible(has_any)


class AddServiceDialog(QDialog):
    """Modal dialog to register a new custom service (process/script or systemd)."""

    def __init__(
        self,
        submit_fn: Callable[[dict[str, Any]], ActionResult],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._submit_fn = submit_fn
        self._id_manually_edited = False
        self.created_result: ActionResult | None = None

        self.setWindowTitle("Add Service")
        self.setMinimumWidth(470)

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 18)
        root.setSpacing(14)

        hdr_col = QVBoxLayout()
        hdr_col.setSpacing(3)
        title = QLabel("Add Service")
        title.setObjectName("DialogTitle")
        hdr_col.addWidget(title)

        sub = QLabel("Daftarkan script project lokal atau systemd unit ke DevPanel.")
        sub.setObjectName("PageSubtitle")
        sub.setWordWrap(True)
        hdr_col.addWidget(sub)
        root.addLayout(hdr_col)

        self.error_lbl = QLabel()
        self.error_lbl.setObjectName("FormError")
        self.error_lbl.setWordWrap(True)
        self.error_lbl.setVisible(False)
        root.addWidget(self.error_lbl)

        form = QFormLayout()
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self.driver_combo = QComboBox()
        self.driver_combo.addItem("Process / Script Lokal", "process")
        self.driver_combo.addItem("Systemd Unit", "systemd")
        self.driver_combo.currentIndexChanged.connect(self._toggle_driver_fields)
        form.addRow("Driver", self.driver_combo)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("My API Server")
        self.name_edit.textChanged.connect(self._sync_id_from_name)
        form.addRow("Name", self.name_edit)

        self.id_edit = QLineEdit()
        self.id_edit.setPlaceholderText("my-api-server")
        self.id_edit.textEdited.connect(self._mark_id_edited)
        form.addRow("ID", self.id_edit)

        self.category_combo = QComboBox()
        self.category_combo.addItem("Apps", "apps")
        self.category_combo.addItem("Database", "database")
        self.category_combo.addItem("Web Stack", "web")
        self.category_combo.addItem("Custom", "custom")
        form.addRow("Category", self.category_combo)

        self.desc_edit = QLineEdit()
        self.desc_edit.setPlaceholderText("Deskripsi singkat (opsional)")
        form.addRow("Description", self.desc_edit)

        self.port_edit = QLineEdit()
        self.port_edit.setPlaceholderText("3000 (opsional)")
        form.addRow("Port", self.port_edit)

        # ---- Process-specific rows ----
        workdir_row = QHBoxLayout()
        workdir_row.setContentsMargins(0, 0, 0, 0)
        workdir_row.setSpacing(6)
        self.workdir_edit = QLineEdit()
        self.workdir_edit.setPlaceholderText("/home/adttsonaisse/Documents/Coding/...")
        browse_btn = QPushButton("Browse")
        browse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        browse_btn.clicked.connect(self._browse_workdir)
        workdir_row.addWidget(self.workdir_edit, 1)
        workdir_row.addWidget(browse_btn)
        self.workdir_wrap = QWidget()
        self.workdir_wrap.setLayout(workdir_row)
        self.workdir_label = QLabel("Directory")
        form.addRow(self.workdir_label, self.workdir_wrap)

        self.command_edit = QLineEdit()
        self.command_edit.setPlaceholderText("./start.sh atau npm run dev")
        self.command_label = QLabel("Command")
        form.addRow(self.command_label, self.command_edit)

        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText("http://127.0.0.1:3000 (opsional)")
        self.url_label = QLabel("Local URL")
        form.addRow(self.url_label, self.url_edit)

        self.health_edit = QLineEdit()
        self.health_edit.setPlaceholderText("http://127.0.0.1:3000/health (opsional)")
        self.health_label = QLabel("Health URL")
        form.addRow(self.health_label, self.health_edit)

        # ---- Systemd-specific rows ----
        self.unit_edit = QLineEdit()
        self.unit_edit.setPlaceholderText("redis atau postgresql")
        self.unit_label = QLabel("Unit")
        form.addRow(self.unit_label, self.unit_edit)

        self.user_unit_chk = QCheckBox("User systemd unit (--user)")
        self.user_unit_label = QLabel("")
        form.addRow(self.user_unit_label, self.user_unit_chk)

        # ---- Shared option ----
        self.start_all_chk = QCheckBox("Include in Start All")
        form.addRow("", self.start_all_chk)

        root.addLayout(form)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 4, 0, 0)
        btn_row.setSpacing(8)
        btn_row.addStretch(1)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        ok_btn = QPushButton("Add Service")
        ok_btn.setObjectName("PrimaryBtn")
        ok_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        ok_btn.setDefault(True)
        ok_btn.clicked.connect(self._handle_submit)
        btn_row.addWidget(ok_btn)
        root.addLayout(btn_row)

        self._toggle_driver_fields()

    def _mark_id_edited(self) -> None:
        self._id_manually_edited = bool(self.id_edit.text().strip())

    def _sync_id_from_name(self, text: str) -> None:
        if self._id_manually_edited:
            return
        slug = _SLUG_RE.sub("-", text.strip().lower()).strip("-_")[:32]
        self.id_edit.setText(slug)

    def _browse_workdir(self) -> None:
        start_dir = self.workdir_edit.text().strip() or str(Path.home() / "Documents" / "Coding")
        if not Path(start_dir).is_dir():
            start_dir = str(Path.home())
        chosen = QFileDialog.getExistingDirectory(self, "Pilih Folder Kerja Project", start_dir)
        if chosen:
            self.workdir_edit.setText(chosen)

    def _toggle_driver_fields(self) -> None:
        is_process = self.driver_combo.currentData() == "process"
        for widget in (
            self.workdir_label,
            self.workdir_wrap,
            self.command_label,
            self.command_edit,
            self.url_label,
            self.url_edit,
            self.health_label,
            self.health_edit,
        ):
            widget.setVisible(is_process)
        for widget in (
            self.unit_label,
            self.unit_edit,
            self.user_unit_label,
            self.user_unit_chk,
        ):
            widget.setVisible(not is_process)

    def _handle_submit(self) -> None:
        driver = str(self.driver_combo.currentData())
        payload: dict[str, Any] = {
            "name": self.name_edit.text().strip(),
            "id": self.id_edit.text().strip().lower(),
            "driver": driver,
            "category": str(self.category_combo.currentData()),
            "description": self.desc_edit.text().strip(),
            "port_label": self.port_edit.text().strip(),
            "include_in_start_all": self.start_all_chk.isChecked(),
        }
        if driver == "process":
            payload["workdir"] = self.workdir_edit.text().strip()
            payload["command"] = self.command_edit.text().strip()
            payload["url"] = self.url_edit.text().strip()
            payload["health_url"] = self.health_edit.text().strip()
        else:
            payload["unit"] = self.unit_edit.text().strip()
            payload["user_unit"] = self.user_unit_chk.isChecked()

        res = self._submit_fn(payload)
        if not res.ok:
            self.error_lbl.setText(res.error or "Gagal menyimpan service.")
            self.error_lbl.setVisible(True)
            return

        self.created_result = res
        self.accept()


class DbCredentialsDialog(QDialog):
    """Modal dialog to configure universal MariaDB connection settings."""

    def __init__(
        self,
        current_creds: dict[str, Any],
        save_fn: Callable[[str, str, str, int], ActionResult],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._save_fn = save_fn
        self.saved_result: ActionResult | None = None

        self.setWindowTitle("MariaDB Connection")
        self.setMinimumWidth(420)

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 18)
        root.setSpacing(14)

        hdr_col = QVBoxLayout()
        hdr_col.setSpacing(3)
        title = QLabel("MariaDB Connection")
        title.setObjectName("DialogTitle")
        hdr_col.addWidget(title)

        source_label = {
            "devpanel": "Saved in ~/.config/devpanel/config.json",
            "legacy": "Fallback from legacy wp-local config",
            "default": "Default (root@localhost)",
        }.get(str(current_creds.get("source", "default")), "Default")

        sub = QLabel(f"Source: {source_label}")
        sub.setObjectName("PageSubtitle")
        sub.setWordWrap(True)
        hdr_col.addWidget(sub)
        root.addLayout(hdr_col)

        self.error_lbl = QLabel()
        self.error_lbl.setObjectName("FormError")
        self.error_lbl.setWordWrap(True)
        self.error_lbl.setVisible(False)
        root.addWidget(self.error_lbl)

        form = QFormLayout()
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self.host_edit = QLineEdit(str(current_creds.get("host") or "localhost"))
        form.addRow("Host", self.host_edit)

        self.port_spin = QSpinBox()
        self.port_spin.setRange(1, 65535)
        self.port_spin.setValue(int(current_creds.get("port") or 3306))
        form.addRow("Port", self.port_spin)

        self.user_edit = QLineEdit(str(current_creds.get("user") or "root"))
        form.addRow("User", self.user_edit)

        pw_row = QHBoxLayout()
        pw_row.setContentsMargins(0, 0, 0, 0)
        pw_row.setSpacing(6)
        self.password_edit = QLineEdit(str(current_creds.get("password") or ""))
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.toggle_pw_btn = QPushButton("Show")
        self.toggle_pw_btn.setFixedWidth(60)
        self.toggle_pw_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle_pw_btn.clicked.connect(self._toggle_password)
        pw_row.addWidget(self.password_edit, 1)
        pw_row.addWidget(self.toggle_pw_btn)
        pw_wrap = QWidget()
        pw_wrap.setLayout(pw_row)
        form.addRow("Password", pw_wrap)

        root.addLayout(form)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 4, 0, 0)
        btn_row.setSpacing(8)
        btn_row.addStretch(1)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        save_btn = QPushButton("Save")
        save_btn.setObjectName("PrimaryBtn")
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.setDefault(True)
        save_btn.clicked.connect(self._handle_save)
        btn_row.addWidget(save_btn)
        root.addLayout(btn_row)

    def _toggle_password(self) -> None:
        hidden = self.password_edit.echoMode() == QLineEdit.EchoMode.Password
        self.password_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if hidden else QLineEdit.EchoMode.Password
        )
        self.toggle_pw_btn.setText("Hide" if hidden else "Show")

    def _handle_save(self) -> None:
        res = self._save_fn(
            self.host_edit.text().strip(),
            self.user_edit.text().strip(),
            self.password_edit.text(),
            int(self.port_spin.value()),
        )
        if not res.ok:
            self.error_lbl.setText(res.error or "Gagal menyimpan kredensial.")
            self.error_lbl.setVisible(True)
            return
        self.saved_result = res
        self.accept()
