"""Commit Popup (Reminder dialog).

Non-modal screen-corner notification shown when meaningful uncommitted work is at risk
(Doc 06 §4). Provides quick-commit and snooze actions without stealing focus.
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

if TYPE_CHECKING:
    from pathlib import Path


class ReminderDialog(QDialog):
    """Corner popup reminding the user to commit uncommitted changes."""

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
        self.setStyleSheet("""
            QDialog {
                background-color: #2b2d30;
                color: #dfe1e5;
                border: 1px solid #4e5157;
                border-radius: 8px;
            }
            QLabel {
                color: #dfe1e5;
            }
            QLineEdit {
                background-color: #1e1f22;
                color: #ffffff;
                border: 1px solid #5c616c;
                border-radius: 4px;
                padding: 6px;
                font-size: 13px;
            }
            QLineEdit:focus {
                border: 1px solid #3574f0;
            }
            QPushButton {
                background-color: #3e434c;
                color: #ffffff;
                border: 1px solid #5c616c;
                border-radius: 4px;
                padding: 5px 12px;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: #4e535e;
            }
            QPushButton#primaryBtn {
                background-color: #3574f0;
                border: 1px solid #3574f0;
                font-weight: bold;
            }
            QPushButton#primaryBtn:hover {
                background-color: #3068d9;
            }
            QPushButton#closeBtn {
                background-color: transparent;
                border: none;
                color: #9aa0a6;
                font-weight: bold;
                font-size: 14px;
            }
            QPushButton#closeBtn:hover {
                color: #ffffff;
            }
        """)

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(14, 12, 14, 12)
        main_layout.setSpacing(8)

        # Header Row: Icon + Title + Close Button
        header_layout = QHBoxLayout()
        header_layout.setContentsMargins(0, 0, 0, 0)

        title_lbl = QLabel(f"🛡️ GitHelper — {self.repo_path.name}")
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

        # Reason Text
        reason_text = self.decision.reason_text or "Uncommitted changes detected."
        reason_lbl = QLabel(reason_text)
        reason_lbl.setStyleSheet("color: #f2c94c; font-weight: 500;")
        reason_lbl.setWordWrap(True)
        main_layout.addWidget(reason_lbl)

        # Metrics Line
        if self.show_metrics:
            metrics_str = f"📊 {self.summary.files_changed} files changed (+{self.summary.lines_added} / -{self.summary.lines_removed})"
            metrics_lbl = QLabel(metrics_str)
            metrics_lbl.setStyleSheet("color: #9aa0a6; font-size: 11px;")
            main_layout.addWidget(metrics_lbl)

        # Commit Message Input
        self._msg_input = QLineEdit(self)
        self._msg_input.setPlaceholderText("Commit message (e.g. WIP: update feature)")
        self._msg_input.returnPressed.connect(self._on_commit)
        main_layout.addWidget(self._msg_input)

        # Action Buttons Row
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(6)

        self._commit_btn = QPushButton("Commit", self)
        self._commit_btn.setObjectName("primaryBtn")
        self._commit_btn.clicked.connect(self._on_commit)
        btn_layout.addWidget(self._commit_btn)

        self._push_btn = QPushButton("Commit & Push", self)
        self._push_btn.clicked.connect(self._on_commit_and_push)
        btn_layout.addWidget(self._push_btn)

        btn_layout.addStretch()

        self._snooze_btn = QPushButton("Snooze (30m)", self)
        self._snooze_btn.clicked.connect(self._on_snooze)
        btn_layout.addWidget(self._snooze_btn)

        self._dismiss_btn = QPushButton("Dismiss", self)
        self._dismiss_btn.clicked.connect(self._on_dismiss)
        btn_layout.addWidget(self._dismiss_btn)

        main_layout.addLayout(btn_layout)

        # Escape shortcut to dismiss
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self, self._on_dismiss)

    def _position_window(self) -> None:
        """Position window in the configured corner of the primary display."""
        screen = QApplication.primaryScreen()
        if not screen:
            return

        avail = screen.availableGeometry()
        self.adjustSize()
        w = max(self.width(), 400)
        h = max(self.height(), 160)
        self.resize(w, h)

        margin = 16
        if self.popup_position == PopupPosition.TOP_RIGHT:
            x = avail.right() - w - margin
            y = avail.top() + margin
        else:  # BOTTOM_RIGHT default
            x = avail.right() - w - margin
            y = avail.bottom() - h - margin

        self.move(x, y)

    def _on_commit(self) -> None:
        """Commit changes without pushing."""
        msg = self._msg_input.text().strip() or f"Auto-save: {self.repo_path.name} updates"
        self.commit_requested.emit(self.repo_path, msg, False)
        self.accept()

    def _on_commit_and_push(self) -> None:
        """Commit changes and immediately push."""
        msg = self._msg_input.text().strip() or f"Auto-save: {self.repo_path.name} updates"
        self.commit_requested.emit(self.repo_path, msg, True)
        self.accept()

    def _on_snooze(self) -> None:
        """Snooze reminders for this repository."""
        self.snooze_requested.emit(self.repo_path)
        self.reject()

    def _on_dismiss(self) -> None:
        """Dismiss this reminder popup."""
        self.dismiss_requested.emit(self.repo_path)
        self.reject()
