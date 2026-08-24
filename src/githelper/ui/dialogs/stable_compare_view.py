"""Stable Version Window and Compare Window.

Provides UI surfaces for selecting and marking stable commit versions (Doc 06 §7)
and inspecting diff metrics against the stable baseline (Doc 06 §8).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from githelper.domain.models import CommitRecord, FileChangeType
from githelper.git_integration import git_client

if TYPE_CHECKING:
    from pathlib import Path

    from githelper.stable_compare.compare_service import CompareService
    from githelper.stable_compare.stable_manager import StableManager


class StableVersionDialog(QDialog):
    """Dialog for inspecting Git commit history and setting the local Stable marker."""

    stable_marker_changed = Signal(object, str, str)  # (repo_path: Path, commit_hash: str, label: str)
    stable_marker_cleared = Signal(object)  # (repo_path: Path)

    def __init__(
        self,
        repo_path: Path,
        stable_manager: StableManager,
        parent: QWidget | None = None,
    ) -> None:
        """Initialize the Stable Version dialog."""
        super().__init__(parent)

        self.repo_path = repo_path
        self._stable_manager = stable_manager
        self.setWindowTitle(f"GitHelper — Mark Stable Version ({self.repo_path.name})")
        self.resize(750, 480)

        self._commits: list[CommitRecord] = []
        self._setup_ui()
        self._load_data()

    def _setup_ui(self) -> None:
        """Construct the dialog layout."""
        layout = QVBoxLayout(self)

        info_lbl = QLabel(
            "Select a known-good commit to mark as the 'Stable Version' baseline for comparison:"
        )
        layout.addWidget(info_lbl)

        # Commits table
        self._table = QTableWidget(0, 5, self)
        self._table.setHorizontalHeaderLabels(["Hash", "Date", "Author", "Message", "Marker"])
        self._table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self._table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self._table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self._table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self._table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self._table.itemSelectionChanged.connect(self._handle_selection_changed)
        layout.addWidget(self._table)

        # Label input
        label_layout = QHBoxLayout()
        label_layout.addWidget(QLabel("Version Label (optional):"))
        self._label_input = QLineEdit(self)
        self._label_input.setPlaceholderText("e.g. 'Sprint 3 Demo' or 'Release 1.0'")
        label_layout.addWidget(self._label_input)
        layout.addLayout(label_layout)

        # Action buttons
        btn_layout = QHBoxLayout()

        self._set_btn = QPushButton("⭐ Mark Selected as Stable", self)
        self._set_btn.setStyleSheet("font-weight: bold; background-color: #1976d2; color: white; padding: 6px 12px;")
        self._set_btn.setEnabled(False)
        self._set_btn.clicked.connect(self._on_set_stable)
        btn_layout.addWidget(self._set_btn)

        self._clear_btn = QPushButton("Clear Stable Marker", self)
        self._clear_btn.clicked.connect(self._on_clear_stable)
        btn_layout.addWidget(self._clear_btn)

        btn_layout.addStretch()

        close_btn = QPushButton("Close", self)
        close_btn.clicked.connect(self.accept)
        btn_layout.addWidget(close_btn)

        layout.addLayout(btn_layout)

    def _load_data(self) -> None:
        """Load commit log and existing stable marker."""
        try:
            self._commits = git_client.get_log(self.repo_path, max_count=50)
        except Exception as e:
            QMessageBox.warning(self, "Git Error", f"Failed to load git log: {e}")
            self._commits = []

        current_marker = self._stable_manager.get_marker(self.repo_path)
        self._clear_btn.setEnabled(current_marker is not None)

        self._table.setRowCount(0)
        for row, c in enumerate(self._commits):
            self._table.insertRow(row)

            # Hash
            h_item = QTableWidgetItem(c.short_hash)
            h_item.setData(Qt.ItemDataRole.UserRole, c.hash)
            font = h_item.font()
            font.setFamily("Consolas")
            h_item.setFont(font)
            self._table.setItem(row, 0, h_item)

            # Date
            d_str = c.timestamp.strftime("%Y-%m-%d %H:%M") if c.timestamp else ""
            self._table.setItem(row, 1, QTableWidgetItem(d_str))

            # Author
            self._table.setItem(row, 2, QTableWidgetItem(c.author))

            # Message
            self._table.setItem(row, 3, QTableWidgetItem(c.message))

            # Marker badge
            is_current = bool(current_marker and current_marker.commit_hash == c.hash)
            badge_text = f"★ {current_marker.label or 'STABLE'}" if (is_current and current_marker) else ""
            badge_item = QTableWidgetItem(badge_text)
            if is_current:
                badge_item.setForeground(QColor(245, 124, 0))
                badge_font = badge_item.font()
                badge_font.setBold(True)
                badge_item.setFont(badge_font)
            self._table.setItem(row, 4, badge_item)

    def _handle_selection_changed(self) -> None:
        """Enable set button when a commit row is selected."""
        selected = len(self._table.selectionModel().selectedRows()) > 0
        self._set_btn.setEnabled(selected)

    def _on_set_stable(self) -> None:
        """Save the chosen commit as the stable version."""
        rows = self._table.selectionModel().selectedRows()
        if not rows:
            return

        row = rows[0].row()
        item = self._table.item(row, 0)
        if not item:
            return

        commit_hash = str(item.data(Qt.ItemDataRole.UserRole))
        label = self._label_input.text().strip()

        self._stable_manager.set_marker(self.repo_path, commit_hash=commit_hash, label=label)
        self.stable_marker_changed.emit(self.repo_path, commit_hash, label)
        self._load_data()

    def _on_clear_stable(self) -> None:
        """Clear the stable marker for this repository."""
        self._stable_manager.clear_marker(self.repo_path)
        self.stable_marker_cleared.emit(self.repo_path)
        self._load_data()


class CompareViewDialog(QDialog):
    """Dialog displaying categorized file diffs against the repository's Stable baseline."""

    def __init__(
        self,
        repo_path: Path,
        compare_service: CompareService,
        parent: QWidget | None = None,
    ) -> None:
        """Initialize the Compare View dialog."""
        super().__init__(parent)

        self.repo_path = repo_path
        self._compare_service = compare_service
        self.setWindowTitle(f"GitHelper — Compare to Stable ({self.repo_path.name})")
        self.resize(800, 520)

        self._setup_ui()
        self.refresh_diff()

    def _setup_ui(self) -> None:
        """Construct the compare layout."""
        layout = QVBoxLayout(self)

        # Baseline header info
        self._header_lbl = QLabel(self)
        h_font = self._header_lbl.font()
        h_font.setBold(True)
        h_font.setPointSize(11)
        self._header_lbl.setFont(h_font)
        layout.addWidget(self._header_lbl)

        # Summary line
        self._metrics_lbl = QLabel(self)
        self._metrics_lbl.setStyleSheet("color: #666;")
        layout.addWidget(self._metrics_lbl)

        # Diff files table
        self._table = QTableWidget(0, 4, self)
        self._table.setHorizontalHeaderLabels(["Status", "File Path", "Added (+)", "Removed (-)"])
        self._table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self._table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self._table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self._table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        layout.addWidget(self._table)

        # Button bar
        btn_layout = QHBoxLayout()

        refresh_btn = QPushButton("🔄 Refresh", self)
        refresh_btn.clicked.connect(self.refresh_diff)
        btn_layout.addWidget(refresh_btn)

        btn_layout.addStretch()

        close_btn = QPushButton("Close", self)
        close_btn.clicked.connect(self.accept)
        btn_layout.addWidget(close_btn)

        layout.addLayout(btn_layout)

    def refresh_diff(self) -> None:
        """Fetch and populate the diff summary against the stable marker."""
        if not self._compare_service.has_stable_marker(self.repo_path):
            self._header_lbl.setText("No Stable Version set for this repository.")
            self._metrics_lbl.setText("Use 'Mark as Stable' to establish a baseline.")
            self._table.setRowCount(0)
            return

        result = self._compare_service.compare_to_stable(self.repo_path)
        if not result:
            self._header_lbl.setText("Failed to compute diff against Stable marker.")
            return

        lbl_text = f"Baseline: {result.baseline_commit[:7]}"
        if result.baseline_label:
            lbl_text += f" ({result.baseline_label})"
        self._header_lbl.setText(f"Comparing current state to Stable Version — {lbl_text}")

        total_added = sum(f.lines_added for f in result.files)
        total_removed = sum(f.lines_removed for f in result.files)
        self._metrics_lbl.setText(
            f"Total Changes: {result.total_files_changed} file(s) · "
            f"+{total_added} lines added · -{total_removed} lines removed"
        )

        self._table.setRowCount(0)
        for row, f in enumerate(result.files):
            self._table.insertRow(row)

            # Status with color badge
            status_item = QTableWidgetItem(f.change_type.value)
            status_font = status_item.font()
            status_font.setBold(True)
            status_item.setFont(status_font)
            if f.change_type == FileChangeType.ADDED:
                status_item.setForeground(QColor(46, 125, 50))
            elif f.change_type == FileChangeType.DELETED:
                status_item.setForeground(QColor(211, 47, 47))
            elif f.change_type == FileChangeType.MODIFIED:
                status_item.setForeground(QColor(25, 118, 210))
            self._table.setItem(row, 0, status_item)

            # Path
            self._table.setItem(row, 1, QTableWidgetItem(f.relative_path))

            # Added
            add_item = QTableWidgetItem(f"+{f.lines_added}")
            add_item.setForeground(QColor(46, 125, 50))
            self._table.setItem(row, 2, add_item)

            # Removed
            rem_item = QTableWidgetItem(f"-{f.lines_removed}")
            rem_item.setForeground(QColor(211, 47, 47))
            self._table.setItem(row, 3, rem_item)
