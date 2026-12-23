"""Dialogs for viewing commit version changes and adding/editing custom reminder triggers."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from PySide6.QtCore import QTime
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from githelper.domain.models import (
    CommitRecord,
    CustomReminderTrigger,
    CustomTriggerType,
    FileChangeType,
)
from githelper.git_integration import git_client
from githelper.ui.theme_manager import get_current_tokens
from githelper.ui.widgets.toggle_switch import ToggleSwitch

if TYPE_CHECKING:
    from pathlib import Path


class VersionChangesDialog(QDialog):
    """Non-destructive viewer showing files changed inside a specific commit version."""

    def __init__(
        self,
        repo_path: Path,
        commit: CommitRecord,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._repo_path = repo_path
        self._commit = commit
        self.setWindowTitle(f"Version Changes — {commit.short_hash}")
        self.resize(680, 440)
        self._setup_ui()
        self._load_changes()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        tags_str = f"  [Tags: {', '.join(self._commit.tags)}]" if self._commit.tags else ""
        date_str = self._commit.timestamp.strftime("%Y-%m-%d %H:%M UTC") if self._commit.timestamp else ""
        status_str = "Pushed to remote" if self._commit.is_pushed else "Local commit (unpushed)"

        t = get_current_tokens()
        header = QLabel(
            f"<b>{self._commit.message}</b><br>"
            f"<span style='color:{t.text_muted};'>Commit <code>{self._commit.short_hash}</code> · "
            f"{self._commit.author} · {date_str} · {status_str}{tags_str}</span>",
            self,
        )
        header.setWordWrap(True)
        layout.addWidget(header)

        self.table = QTableWidget(0, 4, self)
        self.table.setHorizontalHeaderLabels(["Status", "File Path", "Added (+)", "Removed (-)"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self.table, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        close_btn = QPushButton("Close", self)
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

    def _load_changes(self) -> None:
        try:
            entries = git_client.get_commit_changes(self._repo_path, self._commit.hash)
        except Exception as e:
            QMessageBox.warning(self, "Error Loading Changes", f"Could not inspect commit:\n\n{e}")
            return

        self.table.setRowCount(0)
        for row, entry in enumerate(entries):
            self.table.insertRow(row)
            status_item = QTableWidgetItem(entry.change_type.value)
            if entry.change_type == FileChangeType.ADDED:
                status_item.setForeground(QColor("#22c55e"))
            elif entry.change_type == FileChangeType.DELETED:
                status_item.setForeground(QColor("#ef4444"))
            else:
                status_item.setForeground(QColor("#38bdf8"))
            self.table.setItem(row, 0, status_item)
            self.table.setItem(row, 1, QTableWidgetItem(entry.relative_path))
            self.table.setItem(row, 2, QTableWidgetItem(f"+{entry.lines_added}"))
            self.table.setItem(row, 3, QTableWidgetItem(f"-{entry.lines_removed}"))


class CustomTriggerDialog(QDialog):
    """Dialog to Add or Edit a simple custom reminder trigger."""

    def __init__(
        self,
        existing: CustomReminderTrigger | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._existing = existing
        self.setWindowTitle("Edit Custom Trigger" if existing else "Add Custom Trigger")
        self.resize(440, 280)
        self._setup_ui()
        if existing:
            self._load_trigger(existing)
        self._on_type_changed()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)

        form = QFormLayout()
        form.setSpacing(10)

        self.name_input = QLineEdit(self)
        self.name_input.setPlaceholderText("e.g., End of Day Backup")
        form.addRow("Trigger Name:", self.name_input)

        self.type_combo = QComboBox(self)
        self.type_combo.addItem(
            "Every X minutes with unsaved changes",
            CustomTriggerType.INTERVAL_UNSAVED,
        )
        self.type_combo.addItem(
            "When changed files >= N",
            CustomTriggerType.FILE_COUNT,
        )
        self.type_combo.addItem(
            "Daily time (HH:MM)",
            CustomTriggerType.DAILY_TIME,
        )
        self.type_combo.currentIndexChanged.connect(self._on_type_changed)
        form.addRow("Trigger Type:", self.type_combo)

        self.threshold_label = QLabel("Interval (minutes):", self)
        self.threshold_spin = QSpinBox(self)
        self.threshold_spin.setRange(1, 1440)
        self.threshold_spin.setValue(30)
        form.addRow(self.threshold_label, self.threshold_spin)

        self.time_label = QLabel("Daily Time:", self)
        self.time_edit = QTimeEdit(self)
        self.time_edit.setDisplayFormat("HH:mm")
        self.time_edit.setTime(QTime(18, 0))
        form.addRow(self.time_label, self.time_edit)

        self.message_input = QLineEdit(self)
        self.message_input.setPlaceholderText("Optional reminder message...")
        form.addRow("Message (optional):", self.message_input)

        self.enabled_chk = ToggleSwitch("Enabled", self)
        self.enabled_chk.setChecked(True)
        form.addRow("", self.enabled_chk)

        layout.addLayout(form)
        layout.addStretch()

        btn_row = QHBoxLayout()
        btn_row.addStretch()

        cancel_btn = QPushButton("Cancel", self)
        cancel_btn.setObjectName("secondaryButton")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        save_btn = QPushButton("Save Trigger", self)
        save_btn.setObjectName("primaryButton")
        save_btn.clicked.connect(self._on_accept)
        btn_row.addWidget(save_btn)

        layout.addLayout(btn_row)

    def _on_type_changed(self) -> None:
        trig_type = self.type_combo.currentData()
        is_daily = trig_type == CustomTriggerType.DAILY_TIME
        self.threshold_label.setVisible(not is_daily)
        self.threshold_spin.setVisible(not is_daily)
        self.time_label.setVisible(is_daily)
        self.time_edit.setVisible(is_daily)

        if trig_type == CustomTriggerType.INTERVAL_UNSAVED:
            self.threshold_label.setText("Interval (minutes):")
            self.threshold_spin.setSuffix(" min")
            self.threshold_spin.setRange(5, 1440)
        elif trig_type == CustomTriggerType.FILE_COUNT:
            self.threshold_label.setText("Changed files >=")
            self.threshold_spin.setSuffix(" files")
            self.threshold_spin.setRange(1, 500)

    def _load_trigger(self, trigger: CustomReminderTrigger) -> None:
        self.name_input.setText(trigger.name)
        idx = self.type_combo.findData(trigger.trigger_type)
        if idx >= 0:
            self.type_combo.setCurrentIndex(idx)
        self.threshold_spin.setValue(max(1, trigger.threshold_value))
        t = QTime.fromString(trigger.time_of_day, "HH:mm")
        if t.isValid():
            self.time_edit.setTime(t)
        self.message_input.setText(trigger.message)
        self.enabled_chk.setChecked(trigger.enabled)

    def _on_accept(self) -> None:
        if not self.name_input.text().strip():
            QMessageBox.warning(self, "Name Required", "Please enter a name for this reminder trigger.")
            return
        self.accept()

    def build_trigger(self) -> CustomReminderTrigger:
        """Build a CustomReminderTrigger dataclass from dialog inputs."""
        trig_type = self.type_combo.currentData()
        if not isinstance(trig_type, CustomTriggerType):
            trig_type = CustomTriggerType.INTERVAL_UNSAVED

        return CustomReminderTrigger(
            trigger_id=self._existing.trigger_id if self._existing else str(uuid.uuid4()),
            name=self.name_input.text().strip(),
            trigger_type=trig_type,
            threshold_value=self.threshold_spin.value(),
            time_of_day=self.time_edit.time().toString("HH:mm"),
            message=self.message_input.text().strip(),
            enabled=self.enabled_chk.isChecked(),
            last_triggered_at=self._existing.last_triggered_at if self._existing else None,
        )
