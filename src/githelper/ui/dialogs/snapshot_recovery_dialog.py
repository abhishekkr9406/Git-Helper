"""Recovery Popup.

Surfaces on startup when an unexpected shutdown or crash is detected and uncommitted
work was preserved in a recovery snapshot (Doc 06 §5).
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

if TYPE_CHECKING:
    from githelper.domain.models import SnapshotMetadata


class SnapshotRecoveryDialog(QDialog):
    """Dialog allowing the user to inspect, restore, export, or discard a recovery snapshot."""

    restore_requested = Signal(object, object)  # (snapshot_id: str, repo_path: Path)
    export_requested = Signal(object, object)  # (snapshot_id: str, export_dir: Path)
    discard_requested = Signal(object)  # (snapshot_id: str)

    def __init__(self, metadata: SnapshotMetadata, parent: QWidget | None = None) -> None:
        """Initialize the recovery dialog."""
        super().__init__(parent)

        self.metadata = metadata
        self.setWindowTitle(f"GitHelper — Crash Recovery ({self.metadata.repo_path.name})")
        self.resize(600, 420)
        self._setup_ui()

    def _setup_ui(self) -> None:
        """Construct the dialog layout and file list."""
        layout = QVBoxLayout(self)

        # Alert header
        header_lbl = QLabel(f"⚠️ Unsaved work recovered for '{self.metadata.repo_path.name}'")
        h_font = header_lbl.font()
        h_font.setBold(True)
        h_font.setPointSize(12)
        header_lbl.setFont(h_font)
        header_lbl.setStyleSheet("color: #e65100;")
        layout.addWidget(header_lbl)

        # Description
        time_str = self.metadata.captured_at.strftime("%Y-%m-%d %H:%M:%S UTC") if self.metadata.captured_at else "Unknown"
        info_lbl = QLabel(
            f"GitHelper detected an unexpected shutdown or system restart.\n"
            f"A snapshot taken at {time_str} preserved {self.metadata.files_changed} uncommitted file(s)."
        )
        info_lbl.setWordWrap(True)
        layout.addWidget(info_lbl)

        # File list table
        self._table = QTableWidget(0, 3, self)
        self._table.setHorizontalHeaderLabels(["Change", "File Path", "Size (bytes)"])
        self._table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self._table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self._table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)

        for row, f in enumerate(self.metadata.files):
            self._table.insertRow(row)
            self._table.setItem(row, 0, QTableWidgetItem(f.change_type.value))
            self._table.setItem(row, 1, QTableWidgetItem(f.relative_path))
            self._table.setItem(row, 2, QTableWidgetItem(str(f.size_bytes)))

        layout.addWidget(self._table)

        # Buttons
        btn_layout = QHBoxLayout()

        restore_btn = QPushButton("🔄 Restore to Repository", self)
        restore_btn.setStyleSheet("font-weight: bold; background-color: #2e7d32; color: white; padding: 6px 12px;")
        restore_btn.clicked.connect(self._on_restore)
        btn_layout.addWidget(restore_btn)

        export_btn = QPushButton("📁 Export to Folder...", self)
        export_btn.clicked.connect(self._on_export)
        btn_layout.addWidget(export_btn)

        btn_layout.addStretch()

        discard_btn = QPushButton("🗑️ Discard Snapshot", self)
        discard_btn.clicked.connect(self._on_discard)
        btn_layout.addWidget(discard_btn)

        close_btn = QPushButton("Decide Later", self)
        close_btn.clicked.connect(self.reject)
        btn_layout.addWidget(close_btn)

        layout.addLayout(btn_layout)

    def _on_restore(self) -> None:
        """Confirm and request restoring files."""
        reply = QMessageBox.question(
            self,
            "Confirm Restore",
            f"Overwrite working tree files in '{self.metadata.repo_path.name}' with the snapshot contents?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.restore_requested.emit(self.metadata.snapshot_id, self.metadata.repo_path)
            self.accept()

    def _on_export(self) -> None:
        """Export snapshot contents to a directory."""
        dir_path = QFileDialog.getExistingDirectory(
            self,
            "Select Export Folder",
            str(Path.home()),
            QFileDialog.Option.ShowDirsOnly,
        )
        if dir_path:
            self.export_requested.emit(self.metadata.snapshot_id, Path(dir_path))
            QMessageBox.information(self, "Exported", f"Snapshot extracted to {dir_path}")
            self.accept()

    def _on_discard(self) -> None:
        """Confirm and discard snapshot."""
        reply = QMessageBox.question(
            self,
            "Confirm Discard",
            "Are you sure you want to permanently delete this recovery snapshot?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.discard_requested.emit(self.metadata.snapshot_id)
            self.accept()
