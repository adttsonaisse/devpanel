"""Reusable PyQt6 widgets, syntax highlighters, and dialogs for DevPanel."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable

from PyQt6.QtCore import QRegularExpression, QSize, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QAction,
    QColor,
    QFont,
    QPainter,
    QPaintEvent,
    QSyntaxHighlighter,
    QTextCharFormat,
    QTextDocument,
)
from PyQt6.QtWidgets import (
    QApplication,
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
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from devpanel.models import ActionResult, ServiceConfig, ServiceStatus
from devpanel.ui.icons import svg_icon, svg_pixmap
from devpanel.ui.theme import COLORS, STATE_STYLES, SUB_STATUS_STYLES

_SLUG_RE = re.compile(r"[^a-z0-9_-]+")

_CHARSET_COLLATIONS: dict[str, list[str]] = {
    "utf8mb4": [
        "utf8mb4_unicode_ci",
        "utf8mb4_general_ci",
        "utf8mb4_bin",
        "utf8mb4_uca1400_ai_ci",
    ],
    "utf8mb3": [
        "utf8mb3_unicode_ci",
        "utf8mb3_general_ci",
        "utf8mb3_bin",
    ],
    "latin1": [
        "latin1_swedish_ci",
        "latin1_general_ci",
        "latin1_bin",
    ],
    "ascii": [
        "ascii_general_ci",
        "ascii_bin",
    ],
}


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


# ---------------------------------------------------------------------------
# Syntax Highlighters (Logs & SQL)
# ---------------------------------------------------------------------------


class LogSyntaxHighlighter(QSyntaxHighlighter):
    """Subtle semantic highlighting for log lines (levels, timestamps, URLs)."""

    def __init__(self, document: QTextDocument) -> None:
        super().__init__(document)
        self._rules: list[tuple[QRegularExpression, QTextCharFormat]] = []

        ts_fmt = QTextCharFormat()
        ts_fmt.setForeground(QColor("#788196"))
        self._rules.append(
            (
                QRegularExpression(r"\b\d{4}[-/]\d{2}[-/]\d{2}[ T]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?\b"),
                ts_fmt,
            )
        )
        self._rules.append((QRegularExpression(r"\b\d{2}:\d{2}:\d{2}\b"), ts_fmt))

        err_fmt = QTextCharFormat()
        err_fmt.setForeground(QColor("#fca5a5"))
        err_fmt.setFontWeight(QFont.Weight.DemiBold)
        self._rules.append(
            (
                QRegularExpression(
                    r"\b(ERROR|ERR|FATAL|CRITICAL|EXCEPTION|TRACEBACK|FAILED)\b",
                    QRegularExpression.PatternOption.CaseInsensitiveOption,
                ),
                err_fmt,
            )
        )

        warn_fmt = QTextCharFormat()
        warn_fmt.setForeground(QColor("#fcd34d"))
        warn_fmt.setFontWeight(QFont.Weight.DemiBold)
        self._rules.append(
            (
                QRegularExpression(
                    r"\b(WARN|WARNING|DEPRECATED)\b",
                    QRegularExpression.PatternOption.CaseInsensitiveOption,
                ),
                warn_fmt,
            )
        )

        info_fmt = QTextCharFormat()
        info_fmt.setForeground(QColor("#7ea6ff"))
        info_fmt.setFontWeight(QFont.Weight.DemiBold)
        self._rules.append(
            (
                QRegularExpression(
                    r"\b(INFO|OK|READY|STARTED|LISTENING|CONNECTED)\b",
                    QRegularExpression.PatternOption.CaseInsensitiveOption,
                ),
                info_fmt,
            )
        )

        url_fmt = QTextCharFormat()
        url_fmt.setForeground(QColor("#6ee7b7"))
        url_fmt.setFontUnderline(True)
        self._rules.append((QRegularExpression(r"https?://[^\s'\"<>]+"), url_fmt))

    def highlightBlock(self, text: str) -> None:  # noqa: N802
        for pattern, fmt in self._rules:
            it = pattern.globalMatch(text)
            while it.hasNext():
                match = it.next()
                self.setFormat(match.capturedStart(), match.capturedLength(), fmt)


class SqlSyntaxHighlighter(QSyntaxHighlighter):
    """Clean SQL syntax highlighter for the SQL Console and DDL viewer."""

    _KEYWORDS = (
        "SELECT", "FROM", "WHERE", "INSERT", "INTO", "VALUES", "UPDATE", "SET",
        "DELETE", "CREATE", "ALTER", "DROP", "TRUNCATE", "TABLE", "DATABASE",
        "SCHEMA", "INDEX", "VIEW", "TRIGGER", "PROCEDURE", "FUNCTION", "SHOW",
        "DESCRIBE", "DESC", "EXPLAIN", "USE", "JOIN", "INNER", "LEFT", "RIGHT",
        "OUTER", "CROSS", "ON", "AS", "AND", "OR", "NOT", "IN", "IS", "NULL",
        "LIKE", "BETWEEN", "ORDER", "BY", "GROUP", "HAVING", "LIMIT", "OFFSET",
        "ASC", "DISTINCT", "UNION", "ALL", "CASE", "WHEN", "THEN", "ELSE", "END",
        "PRIMARY", "KEY", "FOREIGN", "REFERENCES", "UNIQUE", "DEFAULT", "AUTO_INCREMENT",
        "ENGINE", "CHARSET", "CHARACTER", "COLLATE", "COMMENT", "CONSTRAINT", "IF",
        "EXISTS", "COUNT", "SUM", "AVG", "MIN", "MAX", "COALESCE", "CAST",
    )

    def __init__(self, document: QTextDocument) -> None:
        super().__init__(document)
        self._rules: list[tuple[QRegularExpression, QTextCharFormat]] = []

        kw_fmt = QTextCharFormat()
        kw_fmt.setForeground(QColor("#7ea6ff"))
        kw_fmt.setFontWeight(QFont.Weight.DemiBold)
        kw_pattern = r"\b(" + "|".join(self._KEYWORDS) + r")\b"
        self._rules.append(
            (
                QRegularExpression(kw_pattern, QRegularExpression.PatternOption.CaseInsensitiveOption),
                kw_fmt,
            )
        )

        type_fmt = QTextCharFormat()
        type_fmt.setForeground(QColor("#c4b5fd"))
        self._rules.append(
            (
                QRegularExpression(
                    r"\b(INT|BIGINT|SMALLINT|TINYINT|MEDIUMINT|VARCHAR|CHAR|TEXT|LONGTEXT|"
                    r"MEDIUMTEXT|DECIMAL|FLOAT|DOUBLE|BOOLEAN|BOOL|DATE|DATETIME|TIMESTAMP|"
                    r"TIME|JSON|BLOB|ENUM|UNSIGNED)\b",
                    QRegularExpression.PatternOption.CaseInsensitiveOption,
                ),
                type_fmt,
            )
        )

        num_fmt = QTextCharFormat()
        num_fmt.setForeground(QColor("#fcd34d"))
        self._rules.append((QRegularExpression(r"\b\d+(?:\.\d+)?\b"), num_fmt))

        ident_fmt = QTextCharFormat()
        ident_fmt.setForeground(QColor("#93c5fd"))
        self._rules.append((QRegularExpression(r"`[^`]*`"), ident_fmt))

        str_fmt = QTextCharFormat()
        str_fmt.setForeground(QColor("#6ee7b7"))
        self._rules.append((QRegularExpression(r"'(?:\\.|[^'\\])*'"), str_fmt))
        self._rules.append((QRegularExpression(r'"(?:\\.|[^"\\])*"'), str_fmt))

        comment_fmt = QTextCharFormat()
        comment_fmt.setForeground(QColor("#737b8f"))
        comment_fmt.setFontItalic(True)
        self._rules.append((QRegularExpression(r"--[^\n]*"), comment_fmt))
        self._rules.append((QRegularExpression(r"#[^\n]*"), comment_fmt))
        self._rules.append((QRegularExpression(r"/\*.*?\*/"), comment_fmt))

    def highlightBlock(self, text: str) -> None:  # noqa: N802
        for pattern, fmt in self._rules:
            it = pattern.globalMatch(text)
            while it.hasNext():
                match = it.next()
                self.setFormat(match.capturedStart(), match.capturedLength(), fmt)


# ---------------------------------------------------------------------------
# Status & Endpoint Micro-Widgets
# ---------------------------------------------------------------------------


class StatusDot(QWidget):
    """Antialiased crisp status dot marking a real service or server state."""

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

        if self._state in ("running", "starting", "degraded", "external"):
            halo = QColor(color)
            halo.setAlpha(45)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(halo)
            painter.drawEllipse(
                int(cx - r - 2.5),
                int(cy - r - 2.5),
                int((r + 2.5) * 2),
                int((r + 2.5) * 2),
            )

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawEllipse(int(cx - r), int(cy - r), int(r * 2), int(r * 2))
        painter.end()


class StatusBadge(QWidget):
    """Minimal inline status indicator (dot + label, no bulky box)."""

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

    def set_state(self, state: str, custom_label: str | None = None) -> None:
        label, fg, _bg, _border, _dot = STATE_STYLES.get(state, STATE_STYLES["stopped"])
        self._dot.set_state(state)
        self._label.setText(custom_label or label)
        self._label.setStyleSheet(f"color: {fg}; font-size: 12px; font-weight: 600;")


class SubStatusChip(QWidget):
    """Compact inline sub-component health indicator."""

    def __init__(self, key: str, value: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        fg, _bg, _border = SUB_STATUS_STYLES.get(value, ("#8c93a6", "", ""))

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)

        dot = QLabel()
        dot.setFixedSize(6, 6)
        dot.setStyleSheet(f"background-color: {fg}; border-radius: 3px; border: none;")
        layout.addWidget(dot)

        text = key if value in ("up", "connected") else f"{key}: {value}"
        lbl = QLabel(text)
        text_color = "#b8bfcf" if value in ("up", "connected") else fg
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
        icon_color = COLORS["emerald"] if is_tunnel else COLORS["accent_text"]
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
        self.copy_btn.setIcon(svg_icon("copy", color="#8c93a6", size=12))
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
        self.copy_btn.setIcon(svg_icon("copy", color="#8c93a6", size=12))


# ---------------------------------------------------------------------------
# Service Row Card
# ---------------------------------------------------------------------------


class ServiceRowCard(QFrame):
    """Refined grouped-list row representing a single registered service."""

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
        row_vbox.setContentsMargins(16, 13, 14, 13)
        row_vbox.setSpacing(6)

        header_row = QHBoxLayout()
        header_row.setContentsMargins(0, 0, 0, 0)
        header_row.setSpacing(12)

        dot_wrap = QVBoxLayout()
        dot_wrap.setContentsMargins(0, 3, 0, 0)
        dot_wrap.setSpacing(0)
        self.dot = StatusDot("stopped", diameter=8, parent=self)
        dot_wrap.addWidget(self.dot)
        dot_wrap.addStretch(1)
        header_row.addLayout(dot_wrap)

        left_col = QVBoxLayout()
        left_col.setContentsMargins(0, 0, 0, 0)
        left_col.setSpacing(4)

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

        right_col = QHBoxLayout()
        right_col.setContentsMargins(0, 0, 0, 0)
        right_col.setSpacing(6)
        right_col.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)

        self.mode_combo: QComboBox | None = None
        if len(config.modes) > 1:
            self.mode_combo = QComboBox()
            self.mode_combo.setMinimumWidth(148)
            self.mode_combo.setCursor(Qt.CursorShape.PointingHandCursor)
            for idx, m in enumerate(config.modes):
                self.mode_combo.addItem(m.label, m.id)
                if m.description:
                    self.mode_combo.setItemData(idx, m.description, Qt.ItemDataRole.ToolTipRole)
            default_idx = self.mode_combo.findData(config.default_mode)
            if default_idx >= 0:
                self.mode_combo.setCurrentIndex(default_idx)
            self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
            right_col.addWidget(self.mode_combo)

        self.start_btn = QPushButton(" Start")
        self.start_btn.setObjectName("StartBtn")
        self.start_btn.setIcon(svg_icon("play", color="#34d399", size=11))
        self.start_btn.setIconSize(QSize(11, 11))
        self.start_btn.setMinimumWidth(78)
        self.start_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_btn.clicked.connect(self._on_start_clicked)
        right_col.addWidget(self.start_btn)

        self.restart_btn = QPushButton(" Restart")
        self.restart_btn.setIcon(svg_icon("rotate-cw", color="#a6adbe", size=11))
        self.restart_btn.setIconSize(QSize(11, 11))
        self.restart_btn.setMinimumWidth(86)
        self.restart_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.restart_btn.clicked.connect(self._on_restart_clicked)
        self.restart_btn.setVisible(False)
        right_col.addWidget(self.restart_btn)

        self.stop_btn = QPushButton(" Stop")
        self.stop_btn.setObjectName("StopBtn")
        self.stop_btn.setIcon(svg_icon("square", color="#f87171", size=10))
        self.stop_btn.setIconSize(QSize(10, 10))
        self.stop_btn.setMinimumWidth(72)
        self.stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_btn.clicked.connect(lambda: self.action_requested.emit(self.config.id, "stop", None))
        self.stop_btn.setVisible(False)
        right_col.addWidget(self.stop_btn)

        self.install_btn = QPushButton(" Install")
        self.install_btn.setIcon(svg_icon("download", color="#e2e6f0", size=11))
        self.install_btn.setIconSize(QSize(11, 11))
        self.install_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.install_btn.clicked.connect(self.install_apache_requested.emit)
        self.install_btn.setVisible(False)
        right_col.addWidget(self.install_btn)

        self.more_btn = QToolButton()
        self.more_btn.setObjectName("MoreBtn")
        self.more_btn.setIcon(svg_icon("more", color="#8c93a6", size=15))
        self.more_btn.setIconSize(QSize(15, 15))
        self.more_btn.setToolTip("Opsi lainnya")
        self.more_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.more_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.more_menu = QMenu(self)
        self.more_btn.setMenu(self.more_menu)
        right_col.addWidget(self.more_btn)

        header_row.addLayout(right_col)
        row_vbox.addLayout(header_row)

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

    def matches_filter(self, query: str) -> bool:
        q = query.strip().lower()
        if not q:
            return True
        haystack = " ".join(
            [
                self.config.id,
                self.config.name,
                self.config.category,
                self.config.description,
                self.config.port_label,
                self.config.driver,
                self.status.state if self.status else "",
            ]
        ).lower()
        return q in haystack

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
            self.restart_btn.setIcon(svg_icon("rotate-cw", color="#a6adbe", size=11))
            self.restart_btn.setToolTip("Restart service")
        else:
            sel = self.current_mode()
            if self.mode_combo is not None and self.status.active_mode and sel != self.status.active_mode:
                self.restart_btn.setObjectName("PrimaryBtn")
                self.restart_btn.setText(" Switch")
                self.restart_btn.setIcon(svg_icon("switch", color="#ffffff", size=11))
                self.restart_btn.setToolTip(f"Switch ke mode {self.mode_combo.currentText()}")
            else:
                self.restart_btn.setObjectName("")
                self.restart_btn.setText(" Restart")
                self.restart_btn.setIcon(svg_icon("rotate-cw", color="#a6adbe", size=11))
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

        if status.state in ("starting", "degraded", "external", "not-installed"):
            label, fg, _bg, _border, _dot = STATE_STYLES.get(status.state, STATE_STYLES["stopped"])
            self.state_inline_lbl.setText(label)
            self.state_inline_lbl.setStyleSheet(f"color: {fg}; font-size: 11.5px; font-weight: 600;")
            self.state_inline_lbl.setVisible(True)
        else:
            self.state_inline_lbl.setVisible(False)

        if status.state == "not-installed":
            self.name_lbl.setStyleSheet("color: #848b9e;")
        else:
            self.name_lbl.setStyleSheet("")

        if self.mode_combo is not None and status.active_mode:
            if status.active_mode != self._last_active_mode:
                idx = self.mode_combo.findData(status.active_mode)
                if idx >= 0:
                    self._mode_combo_updating = True
                    self.mode_combo.setCurrentIndex(idx)
                    self._selected_mode = status.active_mode
                    self._mode_combo_updating = False
        self._last_active_mode = status.active_mode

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
        self.desc_lbl.setVisible(not has_runtime_info)
        if self.config.description:
            self.setToolTip(self.config.description if has_runtime_info else "")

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
            self.install_btn.setText(self._busy_label if (self._busy and self._busy_label) else " Install")
            if self.mode_combo:
                self.mode_combo.setEnabled(False)
            return

        self.install_btn.setVisible(False)

        if state == "external":
            self.start_btn.setVisible(True)
            self.start_btn.setText(" External")
            self.start_btn.setIcon(svg_icon("activity", color="#a78bfa", size=11))
            self.start_btn.setEnabled(False)
            self.start_btn.setToolTip(
                "Berjalan di luar DevPanel. Hentikan dari terminal asal bila ingin dikelola di sini."
            )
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
            self.stop_btn.setText(self._busy_label if (self._busy and self._busy_label) else " Stop")
            if self.mode_combo:
                self.mode_combo.setEnabled(not self._busy)
            self._refresh_mode_restart_hint()
        else:
            self.start_btn.setVisible(True)
            self.start_btn.setIcon(svg_icon("play", color="#34d399", size=11))
            self.start_btn.setText(self._busy_label if (self._busy and self._busy_label) else " Start")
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


# ---------------------------------------------------------------------------
# Dialogs
# ---------------------------------------------------------------------------


class ConfirmDangerDialog(QDialog):
    """Styled dark confirmation modal for destructive or privileged actions."""

    def __init__(
        self,
        title: str,
        message: str,
        confirm_label: str = "Confirm",
        *,
        is_danger: bool = True,
        require_text: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._require_text = require_text.strip()
        self.setWindowTitle(title)
        self.setMinimumWidth(420)

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 18)
        root.setSpacing(14)

        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        icon_lbl = QLabel()
        icon_name = "alert" if is_danger else "download"
        icon_col = COLORS["danger_text"] if is_danger else COLORS["accent_text"]
        icon_lbl.setPixmap(svg_pixmap(icon_name, color=icon_col, size=20))
        icon_lbl.setFixedSize(22, 22)
        hdr.addWidget(icon_lbl)

        title_lbl = QLabel(title)
        title_lbl.setObjectName("DialogTitle")
        hdr.addWidget(title_lbl, 1)
        root.addLayout(hdr)

        msg_lbl = QLabel(message)
        msg_lbl.setObjectName("PageSubtitle")
        msg_lbl.setWordWrap(True)
        root.addWidget(msg_lbl)

        self.confirm_input: QLineEdit | None = None
        if self._require_text:
            prompt_lbl = QLabel(f"Ketik '{self._require_text}' untuk melanjutkan:")
            prompt_lbl.setStyleSheet("color: #cfd5e4; font-size: 12px; font-weight: 500;")
            root.addWidget(prompt_lbl)

            self.confirm_input = QLineEdit()
            self.confirm_input.setPlaceholderText(self._require_text)
            self.confirm_input.textChanged.connect(self._sync_confirm_btn)
            root.addWidget(self.confirm_input)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 4, 0, 0)
        btn_row.setSpacing(8)
        btn_row.addStretch(1)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        self.confirm_btn = QPushButton(confirm_label)
        self.confirm_btn.setObjectName("DangerBtn" if is_danger else "PrimaryBtn")
        self.confirm_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.confirm_btn.setDefault(True)
        self.confirm_btn.clicked.connect(self.accept)
        btn_row.addWidget(self.confirm_btn)

        root.addLayout(btn_row)
        self._sync_confirm_btn()

    def _sync_confirm_btn(self) -> None:
        if self.confirm_input is None:
            self.confirm_btn.setEnabled(True)
        else:
            self.confirm_btn.setEnabled(self.confirm_input.text().strip() == self._require_text)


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
        self.setMinimumWidth(480)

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

        self.unit_edit = QLineEdit()
        self.unit_edit.setPlaceholderText("redis atau postgresql")
        self.unit_label = QLabel("Unit")
        form.addRow(self.unit_label, self.unit_edit)

        self.user_unit_chk = QCheckBox("User systemd unit (--user)")
        self.user_unit_label = QLabel("")
        form.addRow(self.user_unit_label, self.user_unit_chk)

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
    """Modal dialog to configure and live-test universal MariaDB connection settings."""

    def __init__(
        self,
        current_creds: dict[str, Any],
        save_fn: Callable[[str, str, str, int], ActionResult],
        test_fn: Callable[[str, int, str, str], ActionResult] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._save_fn = save_fn
        self._test_fn = test_fn
        self._test_worker: TaskWorker | None = None
        self.saved_result: ActionResult | None = None

        self.setWindowTitle("MariaDB Connection")
        self.setMinimumWidth(450)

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

        self.feedback_lbl = QLabel()
        self.feedback_lbl.setObjectName("FormError")
        self.feedback_lbl.setWordWrap(True)
        self.feedback_lbl.setVisible(False)
        root.addWidget(self.feedback_lbl)

        form = QFormLayout()
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self.host_edit = QLineEdit(str(current_creds.get("host") or "localhost"))
        self.host_edit.setPlaceholderText("localhost")
        form.addRow("Host", self.host_edit)

        self.port_spin = QSpinBox()
        self.port_spin.setRange(1, 65535)
        self.port_spin.setValue(int(current_creds.get("port") or 3306))
        form.addRow("Port", self.port_spin)

        self.user_edit = QLineEdit(str(current_creds.get("user") or "root"))
        self.user_edit.setPlaceholderText("root")
        form.addRow("User", self.user_edit)

        pw_row = QHBoxLayout()
        pw_row.setContentsMargins(0, 0, 0, 0)
        pw_row.setSpacing(6)
        self.password_edit = QLineEdit(str(current_creds.get("password") or ""))
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_edit.setPlaceholderText("Kosongkan jika tanpa password")
        self.toggle_pw_btn = QPushButton()
        self.toggle_pw_btn.setObjectName("IconBtn")
        self.toggle_pw_btn.setIcon(svg_icon("eye", color="#949caf", size=14))
        self.toggle_pw_btn.setIconSize(QSize(14, 14))
        self.toggle_pw_btn.setToolTip("Show / hide password")
        self.toggle_pw_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle_pw_btn.clicked.connect(self._toggle_password)
        pw_row.addWidget(self.password_edit, 1)
        pw_row.addWidget(self.toggle_pw_btn)
        pw_wrap = QWidget()
        pw_wrap.setLayout(pw_row)
        form.addRow("Password", pw_wrap)

        root.addLayout(form)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 6, 0, 0)
        btn_row.setSpacing(8)

        self.test_btn = QPushButton(" Test Connection")
        self.test_btn.setIcon(svg_icon("plug", color="#7ea6ff", size=12))
        self.test_btn.setIconSize(QSize(12, 12))
        self.test_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.test_btn.setVisible(self._test_fn is not None)
        self.test_btn.clicked.connect(self._handle_test)
        btn_row.addWidget(self.test_btn)

        btn_row.addStretch(1)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        self.save_btn = QPushButton("Save Connection")
        self.save_btn.setObjectName("PrimaryBtn")
        self.save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_btn.setDefault(True)
        self.save_btn.clicked.connect(self._handle_save)
        btn_row.addWidget(self.save_btn)
        root.addLayout(btn_row)

    def _show_feedback(self, message: str, *, ok: bool) -> None:
        self.feedback_lbl.setObjectName("FormSuccess" if ok else "FormError")
        self.feedback_lbl.setText(message)
        self.feedback_lbl.style().unpolish(self.feedback_lbl)
        self.feedback_lbl.style().polish(self.feedback_lbl)
        self.feedback_lbl.setVisible(True)

    def _toggle_password(self) -> None:
        hidden = self.password_edit.echoMode() == QLineEdit.EchoMode.Password
        self.password_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if hidden else QLineEdit.EchoMode.Password
        )
        self.toggle_pw_btn.setIcon(svg_icon("eye-off" if hidden else "eye", color="#949caf", size=14))

    def _handle_test(self) -> None:
        if self._test_fn is None:
            return
        host = self.host_edit.text().strip() or "localhost"
        port = int(self.port_spin.value())
        user = self.user_edit.text().strip()
        password = self.password_edit.text()

        self.test_btn.setEnabled(False)
        self.test_btn.setText(" Testing...")
        self.feedback_lbl.setVisible(False)

        fn = self._test_fn
        worker = TaskWorker(lambda: fn(host, port, user, password), self)
        self._test_worker = worker

        def _done(res: Any) -> None:
            self.test_btn.setEnabled(True)
            self.test_btn.setText(" Test Connection")
            self._test_worker = None
            worker.deleteLater()
            if isinstance(res, ActionResult):
                if res.ok:
                    d = res.data or {}
                    ver = d.get("version") or "MariaDB"
                    ms = float(d.get("latency_ms", 0.0))
                    curr = d.get("current_user") or user
                    self._show_feedback(f"Connected: {ver} as {curr} ({ms:.1f} ms)", ok=True)
                else:
                    self._show_feedback(res.error or "Koneksi gagal.", ok=False)

        def _err(err: str) -> None:
            self.test_btn.setEnabled(True)
            self.test_btn.setText(" Test Connection")
            self._test_worker = None
            worker.deleteLater()
            self._show_feedback(err, ok=False)

        worker.finished_ok.connect(_done)
        worker.finished_err.connect(_err)
        worker.start()

    def _handle_save(self) -> None:
        res = self._save_fn(
            self.host_edit.text().strip(),
            self.user_edit.text().strip(),
            self.password_edit.text(),
            int(self.port_spin.value()),
        )
        if not res.ok:
            self._show_feedback(res.error or "Gagal menyimpan kredensial.", ok=False)
            return
        self.saved_result = res
        self.accept()


class CreateDatabaseDialog(QDialog):
    """Modal dialog to create a new MariaDB database with charset & collation."""

    def __init__(
        self,
        create_fn: Callable[[str, str, str], ActionResult],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._create_fn = create_fn
        self._worker: TaskWorker | None = None
        self.created_result: ActionResult | None = None

        self.setWindowTitle("New Database")
        self.setMinimumWidth(430)

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 18)
        root.setSpacing(14)

        hdr = QVBoxLayout()
        hdr.setSpacing(3)
        title = QLabel("Create Database")
        title.setObjectName("DialogTitle")
        hdr.addWidget(title)

        sub = QLabel("Buat schema baru di server MariaDB aktif.")
        sub.setObjectName("PageSubtitle")
        hdr.addWidget(sub)
        root.addLayout(hdr)

        self.error_lbl = QLabel()
        self.error_lbl.setObjectName("FormError")
        self.error_lbl.setWordWrap(True)
        self.error_lbl.setVisible(False)
        root.addWidget(self.error_lbl)

        form = QFormLayout()
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("my_app_db")
        form.addRow("Name", self.name_edit)

        self.charset_combo = QComboBox()
        for cs in _CHARSET_COLLATIONS:
            self.charset_combo.addItem(cs, cs)
        self.charset_combo.currentTextChanged.connect(self._sync_collations)
        form.addRow("Charset", self.charset_combo)

        self.collation_combo = QComboBox()
        form.addRow("Collation", self.collation_combo)

        root.addLayout(form)
        self._sync_collations("utf8mb4")

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 4, 0, 0)
        btn_row.setSpacing(8)
        btn_row.addStretch(1)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        self.create_btn = QPushButton("Create Database")
        self.create_btn.setObjectName("PrimaryBtn")
        self.create_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.create_btn.setDefault(True)
        self.create_btn.clicked.connect(self._handle_create)
        btn_row.addWidget(self.create_btn)
        root.addLayout(btn_row)

    def _sync_collations(self, charset: str) -> None:
        self.collation_combo.clear()
        for col in _CHARSET_COLLATIONS.get(charset, ["utf8mb4_unicode_ci"]):
            self.collation_combo.addItem(col, col)

    def _handle_create(self) -> None:
        name = self.name_edit.text().strip()
        charset = self.charset_combo.currentText().strip()
        collation = self.collation_combo.currentText().strip()
        if not name:
            self.error_lbl.setText("Nama database wajib diisi.")
            self.error_lbl.setVisible(True)
            return

        self.error_lbl.setVisible(False)
        self.create_btn.setEnabled(False)
        self.create_btn.setText("Creating...")

        worker = TaskWorker(lambda: self._create_fn(name, charset, collation), self)
        self._worker = worker

        def _done(res: Any) -> None:
            self.create_btn.setEnabled(True)
            self.create_btn.setText("Create Database")
            self._worker = None
            worker.deleteLater()
            if isinstance(res, ActionResult):
                if not res.ok:
                    self.error_lbl.setText(res.error or "Gagal membuat database.")
                    self.error_lbl.setVisible(True)
                    return
                self.created_result = res
                self.accept()

        def _err(err: str) -> None:
            self.create_btn.setEnabled(True)
            self.create_btn.setText("Create Database")
            self._worker = None
            worker.deleteLater()
            self.error_lbl.setText(err)
            self.error_lbl.setVisible(True)

        worker.finished_ok.connect(_done)
        worker.finished_err.connect(_err)
        worker.start()


class SaveSnippetDialog(QDialog):
    """Modal dialog to save an SQL query snippet."""

    def __init__(
        self,
        sql: str,
        db_name: str,
        save_fn: Callable[[str, str, str], ActionResult],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._save_fn = save_fn
        self._sql = sql.strip()
        self._db_name = db_name.strip()
        self.saved_result: ActionResult | None = None

        self.setWindowTitle("Save SQL Snippet")
        self.setMinimumWidth(440)

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 18)
        root.setSpacing(12)

        title = QLabel("Save SQL Snippet")
        title.setObjectName("DialogTitle")
        root.addWidget(title)

        self.error_lbl = QLabel()
        self.error_lbl.setObjectName("FormError")
        self.error_lbl.setWordWrap(True)
        self.error_lbl.setVisible(False)
        root.addWidget(self.error_lbl)

        form = QFormLayout()
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Active users last 7 days")
        form.addRow("Name", self.name_edit)

        self.db_edit = QLineEdit(self._db_name)
        self.db_edit.setPlaceholderText("Opsional (schema target)")
        form.addRow("Database", self.db_edit)
        root.addLayout(form)

        preview = QPlainTextEdit()
        preview.setObjectName("CodeViewer")
        preview.setPlainText(self._sql)
        preview.setReadOnly(True)
        preview.setMaximumHeight(120)
        self._sql_highlighter = SqlSyntaxHighlighter(preview.document())
        root.addWidget(preview)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        save_btn = QPushButton("Save Snippet")
        save_btn.setObjectName("PrimaryBtn")
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.setDefault(True)
        save_btn.clicked.connect(self._handle_save)
        btn_row.addWidget(save_btn)
        root.addLayout(btn_row)

    def _handle_save(self) -> None:
        res = self._save_fn(self.name_edit.text().strip(), self._sql, self.db_edit.text().strip())
        if not res.ok:
            self.error_lbl.setText(res.error or "Gagal menyimpan snippet.")
            self.error_lbl.setVisible(True)
            return
        self.saved_result = res
        self.accept()


class CellInspectorDialog(QDialog):
    """Inspect and copy full cell values (including multiline text or pretty JSON)."""

    def __init__(
        self,
        column_name: str,
        value: Any,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._raw_text = "" if value is None else str(value)
        self.setWindowTitle(f"Cell: {column_name}")
        self.resize(540, 340)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(12)

        hdr = QHBoxLayout()
        title = QLabel(column_name)
        title.setObjectName("DialogTitle")
        hdr.addWidget(title)

        if value is None:
            meta_txt = "NULL"
        else:
            meta_txt = f"{len(self._raw_text):,} chars"
        meta = QLabel(meta_txt)
        meta.setObjectName("MetaBadge")
        hdr.addWidget(meta)
        hdr.addStretch(1)
        root.addLayout(hdr)

        display_text = "NULL" if value is None else self._raw_text
        if value is not None:
            stripped = self._raw_text.strip()
            if (stripped.startswith("{") and stripped.endswith("}")) or (
                stripped.startswith("[") and stripped.endswith("]")
            ):
                try:
                    display_text = json.dumps(json.loads(stripped), indent=2, ensure_ascii=False)
                except (ValueError, TypeError):
                    pass

        panel = QFrame()
        panel.setObjectName("SurfacePanel")
        p_lay = QVBoxLayout(panel)
        p_lay.setContentsMargins(0, 0, 0, 0)
        self.viewer = QPlainTextEdit()
        self.viewer.setObjectName("CodeViewer")
        self.viewer.setReadOnly(True)
        self.viewer.setPlainText(display_text)
        p_lay.addWidget(self.viewer)
        root.addWidget(panel, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)

        copy_btn = QPushButton(" Copy Value")
        copy_btn.setIcon(svg_icon("copy", color="#e2e6f0", size=12))
        copy_btn.setIconSize(QSize(12, 12))
        copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        copy_btn.clicked.connect(self._copy)
        btn_row.addWidget(copy_btn)

        close_btn = QPushButton("Close")
        close_btn.setObjectName("PrimaryBtn")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)
        root.addLayout(btn_row)

    def _copy(self) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(self.viewer.toPlainText())
