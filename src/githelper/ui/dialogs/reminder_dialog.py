"""Commit & Push Reminder Popup (Push Now Dialog).

Non-modal notification shown when meaningful uncommitted work or pending commits
exist (Doc 06 §4). Implements the 'Push Now' guided workflow.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from githelper.domain.models import ChangeStateSummary, PopupPosition, ReminderDecision
from githelper.ui.theme_manager import get_current_tokens

if TYPE_CHECKING:
    from pathlib import Path


class ReminderDialog(QDialog):
    """Corner popup reminding the user that work is ready to push with 'Push Now' action."""

    push_now_requested = Signal(object)  # (repo_path: Path)
    commit_requested = Signal(object, str, bool)  # (repo_path: Path, message: str, push_after: bool)
    snooze_requested = Signal(object)  # (repo_path: Path)
    dismiss_requested = Signal(object)  # (repo_path: Path)

    def __init__(
        self,
        repo_path: Path,
        decision: ReminderDecision,
        summary: ChangeStateSummary,
        position: PopupPosition = PopupPosition.BOTTOM_RIGHT,
        show_metrics: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        """Initialize the reminder dialog."""
        super().__init__(parent)

        self.repo_path = repo_path
        self.decision = decision
        self.summary = summary
        self.popup_position = position
        self.show_metrics = show_metrics

        self._setup_window_flags()
        self._setup_ui()
        self._position_window()

    def _setup_window_flags(self) -> None:
        """Configure non-modal popup properties."""
        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.FramelessWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, False)

    def _setup_ui(self) -> None:
        """Construct the popup visual layout."""
        t = get_current_tokens()
        self.setStyleSheet(f"""
            QDialog {{
                background-color: {t.bg_card};
                color: {t.text_primary};
                border: {max(1, t.border_width)}px solid {t.border_focus};
                border-radius: 8px;
            }}
            QLabel {{
                color: {t.text_primary};
                background: transparent;
            }}
            QPushButton#primaryBtn {{
                background-color: {t.accent};
                color: {t.accent_fg};
                border: {t.border_width}px solid {t.border_focus};
                font-weight: bold;
            }}
            QPushButton#closeBtn {{
                background-color: transparent;
                border: none;
                color: {t.text_muted};
                font-weight: bold;
                font-size: 14px;
            }}
            QPushButton#closeBtn:hover {{
                color: {t.text_primary};
            }}
        """)

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(14, 12, 14, 12)
        main_layout.setSpacing(8)

        # Header Row: Icon + Title + Close Button
        header_layout = QHBoxLayout()
        header_layout.setContentsMargins(0, 0, 0, 0)

        title_lbl = QLabel("🛡️ GitHelper")
        title_font = title_lbl.font()
        title_font.setBold(True)
        title_font.setPointSize(11)
        title_lbl.setFont(title_font)
        header_layout.addWidget(title_lbl)

        header_layout.addStretch()

        close_btn = QPushButton("✕", self)
        close_btn.setObjectName("closeBtn")
        close_btn.setFixedSize(20, 20)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self._on_dismiss)
        header_layout.addWidget(close_btn)

        main_layout.addLayout(header_layout)

        # Main Reminder Message
        msg_lbl = QLabel("This repository has work ready to push — Push Now")
        msg_lbl.setStyleSheet("color: #38bdf8; font-weight: bold; font-size: 12px;")
        msg_lbl.setWordWrap(True)
        main_layout.addWidget(msg_lbl)

        repo_lbl = QLabel(f"Repository: <b>{self.repo_path.name}</b>")
        repo_lbl.setStyleSheet("color: #cbd5e1; font-size: 12px;")
        main_layout.addWidget(repo_lbl)

        # Metrics Line
        if self.show_metrics and self.summary:
            metrics_str = f"📊 {self.summary.files_changed} file{'s' if self.summary.files_changed != 1 else ''} changed (+{self.summary.lines_added} / -{self.summary.lines_removed})"
            metrics_lbl = QLabel(metrics_str)
            metrics_lbl.setStyleSheet("color: #94a3b8; font-size: 11px;")
            main_layout.addWidget(metrics_lbl)

        # Action Buttons Row
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(6)

        self._push_now_btn = QPushButton("🚀 Push Now", self)
        self._push_now_btn.setObjectName("primaryBtn")
        self._push_now_btn.clicked.connect(self._on_push_now)
        btn_layout.addWidget(self._push_now_btn)

        btn_layout.addStretch()

        self._snooze_btn = QPushButton("Snooze (30m)", self)
        self._snooze_btn.clicked.connect(self._on_snooze)
        btn_layout.addWidget(self._snooze_btn)

        self._dismiss_btn = QPushButton("Dismiss", self)
        self._dismiss_btn.clicked.connect(self._on_dismiss)
        btn_layout.addWidget(self._dismiss_btn)

        main_layout.addLayout(btn_layout)

        # Optional hidden input for backward compatibility
        self._msg_input = QLineEdit(self)
        self._msg_input.setVisible(False)

        # Escape shortcut to dismiss
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self, self._on_dismiss)

    def _position_window(self) -> None:
        """Position window in the configured corner of the primary display."""
        screen = QApplication.primaryScreen()
        if not screen:
            return

        avail = screen.availableGeometry()
        self.adjustSize()
        w = max(self.width(), 380)
        h = max(self.height(), 150)
        self.resize(w, h)

        margin = 16
        if self.popup_position == PopupPosition.TOP_RIGHT:
            x = avail.right() - w - margin
            y = avail.top() + margin
        else:  # BOTTOM_RIGHT default
            x = avail.right() - w - margin
            y = avail.bottom() - h - margin

        self.move(x, y)

    def _on_push_now(self) -> None:
        """Activate GitHelper to review and confirm push."""
        self.push_now_requested.emit(self.repo_path)
        self.accept()

    def _on_commit(self, push_after: bool = False) -> None:
        """Trigger direct commit with optional push."""
        msg = self._msg_input.text().strip()
        self.commit_requested.emit(self.repo_path, msg, push_after)
        self.accept()

    def _on_snooze(self) -> None:
        """Snooze reminders for this repository."""
        self.snooze_requested.emit(self.repo_path)
        self.reject()

    def _on_dismiss(self) -> None:
        """Dismiss this reminder popup."""
        self.dismiss_requested.emit(self.repo_path)
        self.reject()
