"""Guided dialog for selecting, discovering, or connecting a destination GitHub repository."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtGui import QCloseEvent, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from githelper.common.security import safe_open_external_url
from githelper.diagnostics.logger import get_logger
from githelper.git_integration import git_client
from githelper.git_integration.errors import GitError

if TYPE_CHECKING:
    from pathlib import Path

    from githelper.domain.models import GitHubRepositorySummary
    from githelper.git_integration.github_service import GitHubService

logger = get_logger(__name__)

GITHUB_NEW_REPO_URL = "https://github.com/new"


class RepoFetchWorker(QObject):
    """Background worker to fetch accessible repositories without blocking UI."""

    finished = Signal(bool, list, str)  # (success, repos, error_message)

    def __init__(self, github_service: GitHubService, force_refresh: bool = False) -> None:
        super().__init__()
        self.github_service = github_service
        self.force_refresh = force_refresh

    def run(self) -> None:
        """Fetch repositories from GitHub service."""
        try:
            ok, repos, err = self.github_service.list_accessible_repositories(
                force_refresh=self.force_refresh
            )
            self.finished.emit(ok, repos, err)
        except Exception as exc:
            self.finished.emit(False, [], str(exc))


class ConnectRepositoryDialog(QDialog):
    """Modal dialog for discovering, searching, or manually configuring a GitHub destination repository."""

    repository_connected = Signal(object, str)  # (repo_path: Path, remote_url: str)

    def __init__(
        self,
        repo_path: Path,
        github_service: GitHubService | None = None,
        initial_tab: int = 0,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.repo_path = repo_path
        self.github_service = github_service
        self._is_git = git_client.is_git_repository(repo_path)
        self._selected_url: str = ""
        self._all_repos: list[GitHubRepositorySummary] = []
        self._fetch_thread: QThread | None = None
        self._fetch_worker: RepoFetchWorker | None = None

        self.setWindowTitle(f"Select Destination Repository — {repo_path.name}")
        self.resize(620, 490)
        self.setMinimumSize(540, 420)

        self._setup_ui()
        self._load_account_status()
        self._start_fetch_repositories(force=False)

        # Set initial tab
        if 0 <= initial_tab < self.tabs.count():
            self.tabs.setCurrentIndex(initial_tab)
            if initial_tab == 1:
                # Check clipboard for convenience
                clip_text = QApplication.clipboard().text().strip()
                if "github.com" in clip_text:
                    self.manual_url_input.setText(clip_text)

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(18, 16, 18, 16)

        # Header Title
        title_row = QHBoxLayout()
        title_label = QLabel(f"Destination for: <b>{self.repo_path.name}</b>", self)
        title_font = QFont()
        title_font.setPointSize(12)
        title_font.setBold(True)
        title_label.setFont(title_font)
        title_row.addWidget(title_label, 1)

        self.account_pill = QLabel("Account: Detecting...", self)
        self.account_pill.setStyleSheet(
            "padding: 3px 8px; border-radius: 4px; font-size: 11px; font-weight: bold; background-color: #334155; color: #cbd5e1;"
        )
        title_row.addWidget(self.account_pill)
        layout.addLayout(title_row)

        # Tabs: Discovered Repositories | Paste Repo Link | Create New
        self.tabs = QTabWidget(self)

        # Tab 1: Available Discovered Repositories
        repos_tab = QWidget()
        repos_layout = QVBoxLayout(repos_tab)
        repos_layout.setSpacing(8)
        repos_layout.setContentsMargins(10, 12, 10, 10)

        # Search Bar + Refresh Row
        search_row = QHBoxLayout()
        search_row.setSpacing(6)

        self.search_input = QLineEdit(repos_tab)
        self.search_input.setPlaceholderText("🔍 Search repositories by name, owner, or description...")
        self.search_input.textChanged.connect(self._on_search_text_changed)
        search_row.addWidget(self.search_input, 1)

        self.refresh_btn = QPushButton("🔄 Refresh", repos_tab)
        self.refresh_btn.setFixedHeight(28)
        self.refresh_btn.clicked.connect(lambda: self._start_fetch_repositories(force=True))
        search_row.addWidget(self.refresh_btn)

        repos_layout.addLayout(search_row)

        # Progress bar during repo fetch
        self.fetch_progress = QProgressBar(repos_tab)
        self.fetch_progress.setRange(0, 0)
        self.fetch_progress.setFixedHeight(4)
        self.fetch_progress.setTextVisible(False)
        self.fetch_progress.setVisible(False)
        repos_layout.addWidget(self.fetch_progress)

        # Repo List
        self.repos_list = QListWidget(repos_tab)
        self.repos_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.repos_list.itemSelectionChanged.connect(self._on_repo_selection_changed)
        self.repos_list.itemDoubleClicked.connect(self._on_repo_double_clicked)
        repos_layout.addWidget(self.repos_list, 1)

        # Status note for empty/offline states
        self.repos_status_label = QLabel("", repos_tab)
        self.repos_status_label.setStyleSheet("color: #94a3b8; font-size: 11px;")
        self.repos_status_label.setVisible(False)
        repos_layout.addWidget(self.repos_status_label)

        self.tabs.addTab(repos_tab, "📁 Discovered Repositories")

        # Tab 2: Manual URL Entry (Paste Repo Link)
        manual_tab = QWidget()
        manual_layout = QVBoxLayout(manual_tab)
        manual_layout.setSpacing(10)
        manual_layout.setContentsMargins(12, 14, 12, 12)

        manual_desc = QLabel(
            "Paste the HTTPS or SSH repository link to change destination directly:",
            manual_tab,
        )
        manual_desc.setWordWrap(True)
        manual_layout.addWidget(manual_desc)

        url_input_row = QHBoxLayout()
        url_input_row.setSpacing(6)

        self.manual_url_input = QLineEdit(manual_tab)
        self.existing_url_input = self.manual_url_input
        self.manual_url_input.setPlaceholderText("https://github.com/username/repository.git")
        self.manual_url_input.textChanged.connect(self._validate_manual_url)
        url_input_row.addWidget(self.manual_url_input, 1)

        self.paste_clip_btn = QPushButton("📋 Paste", manual_tab)
        self.paste_clip_btn.setFixedHeight(28)
        self.paste_clip_btn.clicked.connect(self._on_paste_clipboard_clicked)
        url_input_row.addWidget(self.paste_clip_btn)

        manual_layout.addLayout(url_input_row)

        test_row = QHBoxLayout()
        self.test_conn_btn = QPushButton("Test URL Reachability", manual_tab)
        self.test_conn_btn.clicked.connect(self._on_test_manual_url_clicked)
        test_row.addWidget(self.test_conn_btn)
        test_row.addStretch()
        manual_layout.addLayout(test_row)

        self.manual_status_label = QLabel("", manual_tab)
        self.manual_status_label.setWordWrap(True)
        manual_layout.addWidget(self.manual_status_label)
        manual_layout.addStretch()

        self.tabs.addTab(manual_tab, "🔗 Paste Repo Link")

        # Tab 3: Create New Repository on GitHub (1-Click API or Browser fallback)
        create_tab = QWidget()
        create_layout = QVBoxLayout(create_tab)
        create_layout.setSpacing(10)
        create_layout.setContentsMargins(12, 14, 12, 12)

        create_desc = QLabel(
            "Create a new repository under your connected GitHub account and attach it immediately:",
            create_tab,
        )
        create_desc.setWordWrap(True)
        create_layout.addWidget(create_desc)

        name_row = QHBoxLayout()
        name_row.addWidget(QLabel("Repository Name:", create_tab))
        self.new_repo_name_input = QLineEdit(create_tab)
        default_repo_name = self.repo_path.name.strip().replace(" ", "-")
        self.new_repo_name_input.setText(default_repo_name)
        self.new_repo_name_input.setPlaceholderText("my-project")
        self.new_repo_name_input.textChanged.connect(self._on_create_name_changed)
        name_row.addWidget(self.new_repo_name_input, 1)
        create_layout.addLayout(name_row)

        desc_row = QHBoxLayout()
        desc_row.addWidget(QLabel("Description:", create_tab))
        self.new_repo_desc_input = QLineEdit(create_tab)
        self.new_repo_desc_input.setPlaceholderText("Optional description")
        desc_row.addWidget(self.new_repo_desc_input, 1)
        create_layout.addLayout(desc_row)

        vis_row = QHBoxLayout()
        vis_row.addWidget(QLabel("Visibility:", create_tab))
        self.new_repo_private_radio = QRadioButton("Private (recommended)", create_tab)
        self.new_repo_public_radio = QRadioButton("Public", create_tab)
        self.new_repo_private_radio.setChecked(True)
        vis_row.addWidget(self.new_repo_private_radio)
        vis_row.addWidget(self.new_repo_public_radio)
        vis_row.addStretch()
        create_layout.addLayout(vis_row)

        create_btn_row = QHBoxLayout()
        self.create_api_repo_btn = QPushButton("🚀 Create & Connect Repository", create_tab)
        self.create_api_repo_btn.setObjectName("primaryButton")
        self.create_api_repo_btn.setFixedHeight(32)
        self.create_api_repo_btn.clicked.connect(self._on_create_api_repo_clicked)
        create_btn_row.addWidget(self.create_api_repo_btn)

        open_gh_btn = QPushButton("🌐 Open GitHub in Browser", create_tab)
        open_gh_btn.setObjectName("secondaryButton")
        open_gh_btn.setFixedHeight(32)
        open_gh_btn.clicked.connect(lambda: safe_open_external_url(GITHUB_NEW_REPO_URL))
        create_btn_row.addWidget(open_gh_btn)
        create_btn_row.addStretch()
        create_layout.addLayout(create_btn_row)

        self.create_status_label = QLabel("", create_tab)
        self.create_status_label.setWordWrap(True)
        create_layout.addWidget(self.create_status_label)
        create_layout.addStretch()

        self.tabs.addTab(create_tab, "🌐 Create New on GitHub")

        layout.addWidget(self.tabs, 1)

        # Bottom Selection Info & Actions
        bottom_bar = QHBoxLayout()
        bottom_bar.setSpacing(8)

        self.dest_preview_label = QLabel("Destination: None selected", self)
        self.dest_preview_label.setStyleSheet("color: #38bdf8; font-weight: bold;")
        bottom_bar.addWidget(self.dest_preview_label, 1)

        self.cancel_btn = QPushButton("Cancel", self)
        self.cancel_btn.setObjectName("secondaryButton")
        self.cancel_btn.clicked.connect(self.reject)
        bottom_bar.addWidget(self.cancel_btn)

        self.connect_btn = QPushButton("Connect Destination", self)
        self.connect_btn.setObjectName("primaryButton")
        self.connect_btn.setEnabled(False)
        self.connect_btn.clicked.connect(self._on_connect_clicked)
        bottom_bar.addWidget(self.connect_btn)

        layout.addLayout(bottom_bar)
        self.tabs.currentChanged.connect(self._on_tab_changed)

    def _load_account_status(self) -> None:
        """Display live GitHub authentication status in dialog header."""
        if not self.github_service:
            self.account_pill.setText("Account: Offline")
            return

        status = self.github_service.get_connection_status()
        if status.is_connected:
            self.account_pill.setText(f"● Connected as @{status.username}")
            self.account_pill.setStyleSheet(
                "padding: 3px 8px; border-radius: 4px; font-size: 11px; font-weight: bold; background-color: #14532d; color: #22c55e;"
            )
        else:
            self.account_pill.setText("● Not Connected")
            self.account_pill.setStyleSheet(
                "padding: 3px 8px; border-radius: 4px; font-size: 11px; font-weight: bold; background-color: #334155; color: #94a3b8;"
            )

    def _start_fetch_repositories(self, force: bool = False) -> None:
        """Asynchronously load accessible GitHub repositories."""
        if not self.github_service:
            self._render_repo_list([])
            return

        if self._fetch_thread and self._fetch_thread.isRunning():
            return

        self.fetch_progress.setVisible(True)
        self.refresh_btn.setEnabled(False)
        self.repos_status_label.setVisible(False)

        self._fetch_thread = QThread(self)
        self._fetch_worker = RepoFetchWorker(self.github_service, force_refresh=force)
        self._fetch_worker.moveToThread(self._fetch_thread)

        self._fetch_thread.started.connect(self._fetch_worker.run)
        self._fetch_worker.finished.connect(self._handle_fetch_completed)

        self._fetch_thread.start()

    def _handle_fetch_completed(self, success: bool, repos: list[GitHubRepositorySummary], err_msg: str) -> None:
        """Handle repository fetch completion."""
        if self._fetch_thread:
            self._fetch_thread.quit()
            self._fetch_thread.wait()

        self.fetch_progress.setVisible(False)
        self.refresh_btn.setEnabled(True)

        if success and repos:
            self._all_repos = repos
            self._filter_repositories(self.search_input.text())
            self.repos_status_label.setVisible(False)
        elif success and not repos:
            self._all_repos = []
            self.repos_list.clear()
            self.repos_status_label.setText("No repositories found in your GitHub account.")
            self.repos_status_label.setVisible(True)
        else:
            self._all_repos = []
            self.repos_list.clear()
            self.repos_status_label.setText(
                f"{err_msg}\n\nTip: You can paste the repository URL manually in the 'Paste Repo Link' tab."
            )
            self.repos_status_label.setVisible(True)

    def _filter_repositories(self, query: str) -> None:
        """Filter local in-memory repositories by query string."""
        q = query.strip().lower()
        if not q:
            filtered = self._all_repos
        else:
            filtered = [
                r
                for r in self._all_repos
                if q in r.name.lower()
                or q in r.full_name.lower()
                or q in r.owner.lower()
                or q in r.description.lower()
            ]
        self._render_repo_list(filtered)

    def _render_repo_list(self, repos: list[GitHubRepositorySummary]) -> None:
        """Render list items in repos_list."""
        self.repos_list.clear()
        if not repos:
            if self._all_repos:
                item = QListWidgetItem("No matching repositories found.")
                item.setFlags(Qt.ItemFlag.NoItemFlags)
                self.repos_list.addItem(item)
            return

        for repo in repos:
            icon = "🔒" if repo.is_private else "🌐"
            desc = f" — {repo.description[:50]}..." if repo.description else ""
            date_str = f"Updated: {repo.updated_at[:10]}" if repo.updated_at else ""

            item = QListWidgetItem(f"{icon}  {repo.full_name} ({repo.default_branch}){desc}")
            item.setData(Qt.ItemDataRole.UserRole, repo.clone_url)
            item.setData(Qt.ItemDataRole.UserRole + 1, repo.full_name)
            item.setToolTip(f"URL: {repo.clone_url}\nOwner: {repo.owner}\nBranch: {repo.default_branch}\n{date_str}")
            self.repos_list.addItem(item)

    def _on_search_text_changed(self, text: str) -> None:
        """Trigger instant local filtering."""
        self._filter_repositories(text)

    def _on_repo_selection_changed(self) -> None:
        """Handle repository item selected in list."""
        items = self.repos_list.selectedItems()
        if not items:
            self._selected_url = ""
            self.dest_preview_label.setText("Destination: None selected")
            self.connect_btn.setEnabled(False)
            return

        item = items[0]
        url = item.data(Qt.ItemDataRole.UserRole)
        full_name = item.data(Qt.ItemDataRole.UserRole + 1)
        if url:
            self._selected_url = str(url)
            self.dest_preview_label.setText(f"Destination: <b>{full_name}</b>")
            self.connect_btn.setEnabled(True)

    def _on_repo_double_clicked(self, item: QListWidgetItem) -> None:
        """Handle double-click selection -> immediately connect."""
        self._on_repo_selection_changed()
        if self._selected_url:
            self._on_connect_clicked()

    def _on_tab_changed(self, index: int) -> None:
        """Update selected URL and button state on tab change."""
        if index == 1:
            self._validate_manual_url(self.manual_url_input.text())
        elif index == 0:
            self._on_repo_selection_changed()
        else:
            name = self.new_repo_name_input.text().strip()
            self.dest_preview_label.setText(
                f"Destination: Create <b>{name or '...'}</b> on GitHub"
            )
            self.connect_btn.setEnabled(False)

    def _on_create_name_changed(self, text: str) -> None:
        self.create_api_repo_btn.setEnabled(bool(text.strip()))
        if self.tabs.currentIndex() == 2:
            self.dest_preview_label.setText(f"Destination: Create <b>{text.strip() or '...'}</b> on GitHub")

    def _on_create_api_repo_clicked(self) -> None:
        """Create repository on GitHub immediately via API and connect it."""
        if not self.github_service:
            return
        name = self.new_repo_name_input.text().strip()
        if not name:
            QMessageBox.warning(self, "Name Required", "Please enter a repository name.")
            return

        self.create_api_repo_btn.setEnabled(False)
        self.create_status_label.setText(f"Creating '{name}' on GitHub...")
        self.create_status_label.setStyleSheet("color: #38bdf8;")
        QApplication.processEvents()

        ok, summary, err = self.github_service.create_repository(
            name=name,
            private=self.new_repo_private_radio.isChecked(),
            description=self.new_repo_desc_input.text().strip(),
        )
        self.create_api_repo_btn.setEnabled(True)
        if not ok or summary is None:
            self.create_status_label.setText(f"✗ {err}")
            self.create_status_label.setStyleSheet("color: #ef4444;")
            return

        self._selected_url = summary.clone_url
        self.create_status_label.setText(f"✓ Created {summary.full_name}!")
        self.create_status_label.setStyleSheet("color: #22c55e;")
        self._on_connect_clicked()

    def _on_paste_clipboard_clicked(self) -> None:
        """Paste text from system clipboard into manual URL input."""
        clip_text = QApplication.clipboard().text().strip()
        if clip_text:
            self.manual_url_input.setText(clip_text)

    def _validate_manual_url(self, text: str) -> None:
        """Validate manual URL entry in Tab 2."""
        raw = text.strip()
        if not raw:
            self.dest_preview_label.setText("Destination: None selected")
            self.connect_btn.setEnabled(False)
            self.manual_status_label.setText("")
            return

        ok, norm, owner, name = git_client.normalize_github_url(raw)
        if ok:
            self._selected_url = norm
            self.dest_preview_label.setText(f"Destination: <b>{owner}/{name}</b>")
            self.connect_btn.setEnabled(True)
            self.manual_status_label.setText("✓ Valid GitHub repository URL format.")
            self.manual_status_label.setStyleSheet("color: #22c55e;")
        else:
            self._selected_url = ""
            self.dest_preview_label.setText("Destination: Invalid URL")
            self.connect_btn.setEnabled(False)
            self.manual_status_label.setText("✗ Invalid URL. Expected: https://github.com/owner/repo(.git)")
            self.manual_status_label.setStyleSheet("color: #ef4444;")

    def _on_test_manual_url_clicked(self) -> None:
        """Run connectivity check against the manual URL."""
        url = self.manual_url_input.text().strip()
        if not url:
            QMessageBox.warning(self, "URL Required", "Please enter a repository URL to test.")
            return

        self.manual_status_label.setText("Testing connection to remote...")
        self.manual_status_label.setStyleSheet("color: #38bdf8;")

        if self.github_service:
            reachable, msg = self.github_service.test_repository_access(url)
            if reachable:
                self.manual_status_label.setText("✓ Remote repository is reachable and accessible.")
                self.manual_status_label.setStyleSheet("color: #22c55e;")
            else:
                self.manual_status_label.setText(f"✗ Remote connection failed: {msg}")
                self.manual_status_label.setStyleSheet("color: #f59e0b;")

    def _on_connect_clicked(self) -> None:
        """Validate destination, check existing remote, and configure destination safely."""
        target_url = self._selected_url.strip()
        if not target_url:
            QMessageBox.warning(
                self,
                "Destination Required",
                "Please select an available repository or enter a valid URL before connecting.",
            )
            return

        is_valid, norm_url, _owner, _repo_name = git_client.normalize_github_url(target_url)
        if not is_valid:
            QMessageBox.warning(
                self,
                "Invalid GitHub Destination",
                f"The destination URL is invalid:\n\n{target_url}",
            )
            return

        if self._is_git:
            try:
                git_client.set_or_add_remote(
                    self.repo_path,
                    norm_url,
                    remote_name="origin",
                    allow_overwrite=True,
                )
            except GitError as e:
                QMessageBox.critical(
                    self,
                    "Failed to Configure Remote",
                    f"Could not configure remote origin:\n\n{e}",
                )
                return

        # Emit successful connection
        self.repository_connected.emit(self.repo_path, norm_url)
        self.accept()

    def _stop_fetch_thread(self) -> None:
        """Stop background fetch thread cleanly if running."""
        if self._fetch_thread and self._fetch_thread.isRunning():
            self._fetch_thread.quit()
            self._fetch_thread.wait(1000)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._stop_fetch_thread()
        super().closeEvent(event)

    def reject(self) -> None:
        self._stop_fetch_thread()
        super().reject()

    def accept(self) -> None:
        self._stop_fetch_thread()
        super().accept()
