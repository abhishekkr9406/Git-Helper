"""Repository list widget.

Reusable component displaying watched repositories with status indicators,
stable version markers, and controls to add/remove repositories (Doc 06 §6.3).
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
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

from githelper.git_integration import git_client
from githelper.ui.tray_icon import get_status_color

if TYPE_CHECKING:
    from githelper.domain.models import RepositoryRecord


class RepositoryListWidget(QWidget):
    """List management table and controls for watched Git repositories."""

    repository_added = Signal(object)  # (path: Path)
    repository_removed = Signal(object)  # (path: Path)
    repository_selected = Signal(object)  # (path: Path)

    def __init__(self, parent: QWidget | None = None) -> None:
        """Initialize the table and control buttons."""
        super().__init__(parent)

        self._repositories: list[RepositoryRecord] = []
        self._setup_ui()

    def _setup_ui(self) -> None:
        """Construct the widget layout."""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        # Header description
        desc = QLabel("Watched repositories are monitored in the background for uncommitted changes:")
        desc.setWordWrap(True)
        layout.addWidget(desc)

        # Repositories Table
        self._table = QTableWidget(0, 4, self)
        self._table.setHorizontalHeaderLabels(["Name", "Status", "Stable Version", "Path"])
        self._table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self._table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self._table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self._table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self._table.itemSelectionChanged.connect(self._handle_selection_changed)
        layout.addWidget(self._table)

        # Button toolbar
        btn_layout = QHBoxLayout()

        self._add_btn = QPushButton("➕ Add Repository...", self)
        self._add_btn.clicked.connect(self._on_add_clicked)
        btn_layout.addWidget(self._add_btn)

        self._remove_btn = QPushButton("➖ Remove", self)
        self._remove_btn.setEnabled(False)
        self._remove_btn.clicked.connect(self._on_remove_clicked)
        btn_layout.addWidget(self._remove_btn)

        btn_layout.addStretch()
        layout.addLayout(btn_layout)

    def set_repositories(self, repos: list[RepositoryRecord]) -> None:
        """Populate the table with repository records."""
        self._repositories = list(repos)
        self._table.setRowCount(0)

        for row, repo in enumerate(self._repositories):
            self._table.insertRow(row)

            # Name
            name_item = QTableWidgetItem(repo.display_name)
            font = name_item.font()
            font.setBold(True)
            name_item.setFont(font)
            name_item.setData(Qt.ItemDataRole.UserRole, repo.path)
            self._table.setItem(row, 0, name_item)

            # Status
            status_item = QTableWidgetItem(f"● {repo.status.value.title()}")
            status_color = get_status_color(repo.status)
            status_item.setForeground(status_color)
            self._table.setItem(row, 1, status_item)

            # Stable Marker
            stable_text = "—"
            if repo.stable_marker:
                stable_text = repo.stable_marker.label or repo.stable_marker.commit_hash[:7]
            stable_item = QTableWidgetItem(stable_text)
            self._table.setItem(row, 2, stable_item)

            # Path
            path_item = QTableWidgetItem(str(repo.path))
            path_item.setForeground(QColor(120, 120, 120))
            self._table.setItem(row, 3, path_item)

        self._update_button_states()

    def get_selected_repository_path(self) -> Path | None:
        """Return the currently selected repository path, if any."""
        selected_rows = self._table.selectionModel().selectedRows()
        if not selected_rows:
            return None
        row = selected_rows[0].row()
        item = self._table.item(row, 0)
        if item:
            path_val = item.data(Qt.ItemDataRole.UserRole)
            if isinstance(path_val, Path):
                return path_val
        return None

    def _handle_selection_changed(self) -> None:
        """Update button enabled states and emit selection signal."""
        self._update_button_states()
        path = self.get_selected_repository_path()
        if path:
            self.repository_selected.emit(path)

    def _update_button_states(self) -> None:
        """Enable or disable remove button depending on selection."""
        has_selection = len(self._table.selectionModel().selectedRows()) > 0
        self._remove_btn.setEnabled(has_selection)

    def _on_add_clicked(self) -> None:
        """Open directory picker to select a Git repository folder."""
        dir_path_str = QFileDialog.getExistingDirectory(
            self,
            "Select Git Repository Directory",
            str(Path.home()),
            QFileDialog.Option.ShowDirsOnly,
        )

        if not dir_path_str:
            return

        repo_path = Path(dir_path_str)

        # Validate git repository
        if not git_client.is_git_repository(repo_path):
            QMessageBox.warning(
                self,
                "Invalid Repository",
                f"The directory '{repo_path.name}' is not a valid Git repository (no .git directory found).",
            )
            return

        # Check if already added
        if any(r.path.resolve() == repo_path.resolve() for r in self._repositories):
            QMessageBox.information(
                self,
                "Already Watched",
                f"Repository '{repo_path.name}' is already in your watched list.",
            )
            return

        self.repository_added.emit(repo_path)

    def _on_remove_clicked(self) -> None:
        """Remove the selected repository from the list."""
        path = self.get_selected_repository_path()
        if not path:
            return

        reply = QMessageBox.question(
            self,
            "Remove Repository",
            f"Are you sure you want to stop watching '{path.name}'?\n\n(This will not delete any files on disk)",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )

        if reply == QMessageBox.StandardButton.Yes:
            self.repository_removed.emit(path)
