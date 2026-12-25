"""Main Window for GitHelper.

Provides the primary desktop user interface with a standalone top-right Account badge
and dedicated, uncluttered sections:
1. Repositories: Folder selection, Git initialization, Files to Save, Versions / History, Commit && Push
2. Reminders: Aligned sensitivity slider, Quiet Hours with active indicator, Custom Triggers
3. Recovery: Crash recovery, temporary snapshots, and optional external Recuva add-on
4. Settings: 3 clean tabs — General (ToggleSwitches), Appearance (5 themes), Account (1-click PAT)
"""

from __future__ import annotations

import contextlib
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, Qt, QThread, QTime, Signal
from PySide6.QtGui import QCloseEvent, QColor, QFont, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from githelper.common.constants import APP_VERSION
from githelper.common.security import safe_open_external_url
from githelper.diagnostics.log_config import redact_secrets
from githelper.diagnostics.logger import get_logger
from githelper.domain import risk_engine, time_engine
from githelper.domain.models import (
    AppSettings,
    CommitRecord,
    CustomReminderTrigger,
    CustomTriggerType,
    GitHubRepoMetadata,
    RepositoryRecord,
    ThemeMode,
)
from githelper.git_integration import git_client, workspace_service
from githelper.git_integration.errors import GitError
from githelper.system_state.platform import recuva_helper, startup_manager
from githelper.ui.dialogs.commit_push_dialog import (
    CommitPushDialog,
    CommitPushWorker,
    ForkAndPushWorker,
    GitErrorRecoveryDialog,
    NonGitPushWorker,
    PublishRepoWorker,
    RetryPushWorker,
    SyncForkWorker,
    UpdatePullWorker,
    exclude_file_from_selection,
    exclude_subfolder_from_selection,
)
from githelper.ui.dialogs.connect_github_dialog import ConnectGitHubDialog
from githelper.ui.dialogs.connect_repository_dialog import ConnectRepositoryDialog
from githelper.ui.dialogs.update_dialog import UpdateAvailableDialog
from githelper.ui.dialogs.version_history_dialogs import (
    CustomTriggerDialog,
    VersionChangesDialog,
)
from githelper.ui.icon_generator import get_githelper_icon
from githelper.ui.theme_manager import (
    SELECTABLE_THEMES,
    THEME_PALETTES,
    apply_theme,
    get_current_tokens,
)
from githelper.ui.widgets.account_badge import AccountBadgeWidget
from githelper.ui.widgets.toggle_switch import ToggleSwitch

if TYPE_CHECKING:
    from PySide6.QtCore import QModelIndex, QPersistentModelIndex

    from githelper.core.updater import ReleaseInfo
    from githelper.git_integration.github_service import GitHubService
    from githelper.persistence.state_store import StateStore
    from githelper.snapshot.snapshot_manager import SnapshotManager

logger = get_logger(__name__)

GIT_DOWNLOAD_URL = "https://git-scm.com/download/win"


class _RepoMetaWorker(QObject):
    """Background worker to fetch fork and push-permission metadata without blocking UI."""

    finished = Signal(str, object)  # (repo_path_str, GitHubRepoMetadata | None)

    def __init__(
        self,
        github_service: GitHubService,
        repo_path: Path,
        owner: str,
        repo: str,
    ) -> None:
        super().__init__()
        self.github_service = github_service
        self.repo_path = repo_path
        self.owner = owner
        self.repo = repo

    def run(self) -> None:
        meta = self.github_service.get_repository_metadata(self.owner, self.repo)
        self.finished.emit(str(self.repo_path), meta)


class _NoFocusDelegate(QStyledItemDelegate):
    """Item delegate that suppresses Qt's dotted/solid focus rectangle."""

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        opt = QStyleOptionViewItem(option)
        opt.state &= ~QStyle.StateFlag.State_HasFocus
        super().paint(painter, opt, index)


def _elide_middle(text: str, max_len: int = 58) -> str:
    """Return middle-elided string if longer than max_len."""
    if len(text) <= max_len:
        return text
    half = (max_len - 3) // 2
    return f"{text[:half]}...{text[-half:]}"


class MainWindow(QMainWindow):
    """Main GitHelper desktop application window."""

    settings_updated = Signal(AppSettings)
    add_repository_requested = Signal(Path)
    remove_repository_requested = Signal(Path)
    monitoring_pause_toggled = Signal(bool)
    check_updates_requested = Signal()
    install_update_requested = Signal(object)  # ReleaseInfo
    apply_verified_update_requested = Signal(object, object, str)  # (ReleaseInfo, Path, mode)
    operation_finished = Signal()

    def __init__(
        self,
        state_store: StateStore,
        github_service: GitHubService,
        snapshot_manager: SnapshotManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.state_store = state_store
        self.github_service = github_service
        self.snapshot_manager = snapshot_manager
        self.settings = state_store.load_settings()

        self._repositories: list[RepositoryRecord] = []
        self._current_repo_path: Path | None = None
        self._commit_history: list[CommitRecord] = []
        self._custom_triggers: list[CustomReminderTrigger] = []
        self._theme_cards: dict[ThemeMode, tuple[QFrame, QRadioButton]] = {}
        self._preset_buttons: dict[str, QPushButton] = {}
        self._is_operating = False
        self._active_modal_count = 0
        self._loading_ui = False
        self._files_expanded = True
        self._last_committed_sha = ""
        self._latest_release: ReleaseInfo | None = None
        self._op_thread: QThread | None = None
        self._op_worker: QObject | None = None
        self._meta_thread: QThread | None = None
        self._meta_worker: QObject | None = None
        self._current_repo_meta: GitHubRepoMetadata | None = None

        self.setWindowTitle("GitHelper")
        self.setWindowIcon(get_githelper_icon(32))
        self.resize(980, 720)
        self.setMinimumSize(880, 620)

        self._setup_ui()
        self.reload_data()

    def _setup_ui(self) -> None:
        """Construct sidebar navigation, page header + standalone top-right Account Badge, and views."""
        central_widget = QWidget(self)
        central_widget.setObjectName("centralWidget")
        self.setCentralWidget(central_widget)

        root_layout = QHBoxLayout(central_widget)
        root_layout.setContentsMargins(12, 12, 12, 12)
        root_layout.setSpacing(12)

        # -------------------------------------------------------------------
        # Left Sidebar Navigation
        # -------------------------------------------------------------------
        sidebar_frame = QFrame(self)
        sidebar_frame.setObjectName("sidebarFrame")
        sidebar_frame.setFixedWidth(185)
        sidebar_layout = QVBoxLayout(sidebar_frame)
        sidebar_layout.setContentsMargins(8, 12, 8, 12)
        sidebar_layout.setSpacing(6)

        self.brand_label = QLabel("GitHelper", self)
        brand_font = QFont()
        brand_font.setPointSize(14)
        brand_font.setBold(True)
        self.brand_label.setFont(brand_font)
        sidebar_layout.addWidget(self.brand_label)

        self.sub_label = QLabel("Safe GitHub Backup", self)
        sidebar_layout.addWidget(self.sub_label)

        self.nav_list = QListWidget(self)
        self.nav_list.setObjectName("navList")
        self.nav_list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.nav_list.setItemDelegate(_NoFocusDelegate(self.nav_list))
        self.nav_list.addItem("📁  Repositories")
        self.nav_list.addItem("🔔  Reminders")
        self.nav_list.addItem("🛡️  Recovery")
        self.nav_list.addItem("⚙️  Settings")
        self.nav_list.currentRowChanged.connect(self._on_nav_changed)
        sidebar_layout.addWidget(self.nav_list)

        self.global_status_label = QLabel("● Ready", self)
        sidebar_layout.addWidget(self.global_status_label)

        root_layout.addWidget(sidebar_frame)

        # -------------------------------------------------------------------
        # Right Column: Header Row (Title Card + Standalone Account Badge) + Stack
        # -------------------------------------------------------------------
        right_col = QVBoxLayout()
        right_col.setContentsMargins(0, 0, 0, 0)
        right_col.setSpacing(10)

        header_row = QHBoxLayout()
        header_row.setContentsMargins(0, 0, 0, 0)
        header_row.setSpacing(10)

        header_bar = QFrame(self)
        header_bar.setObjectName("cardFrame")
        header_layout = QVBoxLayout(header_bar)
        header_layout.setContentsMargins(14, 8, 14, 8)
        header_layout.setSpacing(1)

        self.header_title_label = QLabel("Repositories", self)
        h_font = QFont()
        h_font.setPointSize(13)
        h_font.setBold(True)
        self.header_title_label.setFont(h_font)
        header_layout.addWidget(self.header_title_label)

        self.header_subtitle_label = QLabel(
            "Select a local folder or repository to review changes, browse versions, and push safely.",
            self,
        )
        header_layout.addWidget(self.header_subtitle_label)

        header_row.addWidget(header_bar, 1)

        # Standalone top-right Account Badge container (outside the page title card)
        self.account_container = QFrame(self)
        self.account_container.setObjectName("accountContainer")
        ac_layout = QHBoxLayout(self.account_container)
        ac_layout.setContentsMargins(6, 4, 6, 4)
        ac_layout.setSpacing(0)

        self.account_badge = AccountBadgeWidget(self.account_container)
        self.account_badge.connect_requested.connect(self._on_connect_github_clicked)
        self.account_badge.disconnect_requested.connect(self._on_disconnect_github_clicked)
        self.account_badge.test_connection_requested.connect(
            lambda: self._on_test_github_clicked(force_refresh=True)
        )
        self.account_badge.manage_account_requested.connect(self.show_account_settings)
        ac_layout.addWidget(self.account_badge)

        header_row.addWidget(self.account_container, 0, Qt.AlignmentFlag.AlignVCenter)
        right_col.addLayout(header_row)

        # Subtle In-App Update Notification Banner (shown only when a newer release exists)
        self.update_banner = QFrame(self)
        self.update_banner.setObjectName("updateBanner")
        ub_layout = QHBoxLayout(self.update_banner)
        ub_layout.setContentsMargins(12, 8, 12, 8)
        ub_layout.setSpacing(8)
        self.update_banner_label = QLabel("", self.update_banner)
        ub_layout.addWidget(self.update_banner_label, 1)
        self.update_banner_now_btn = QPushButton("Update Now", self.update_banner)
        self.update_banner_now_btn.setObjectName("primaryButton")
        self.update_banner_now_btn.clicked.connect(self._on_update_now_clicked)
        ub_layout.addWidget(self.update_banner_now_btn)
        self.update_banner_details_btn = QPushButton("Release Notes", self.update_banner)
        self.update_banner_details_btn.setObjectName("secondaryButton")
        self.update_banner_details_btn.clicked.connect(self._on_update_details_clicked)
        ub_layout.addWidget(self.update_banner_details_btn)
        self.update_banner_dismiss_btn = QPushButton("Dismiss", self.update_banner)
        self.update_banner_dismiss_btn.setObjectName("secondaryButton")
        self.update_banner_dismiss_btn.clicked.connect(lambda: self.update_banner.setVisible(False))
        ub_layout.addWidget(self.update_banner_dismiss_btn)
        self.update_banner.setVisible(False)
        right_col.addWidget(self.update_banner)

        self.content_stack = QStackedWidget(self)
        self.repo_view = self._build_repositories_view()
        self.content_stack.addWidget(self.repo_view)

        self.reminders_view = self._build_reminders_view()
        self.content_stack.addWidget(self.reminders_view)

        self.recovery_view = self._build_recovery_view()
        self.content_stack.addWidget(self.recovery_view)

        self.settings_view = self._build_settings_view()
        self.content_stack.addWidget(self.settings_view)

        right_col.addWidget(self.content_stack, 1)
        root_layout.addLayout(right_col, 1)

        self.nav_list.setCurrentRow(0)
        self._apply_theme_colors()

    # -----------------------------------------------------------------------
    # Navigation & Section Switching
    # -----------------------------------------------------------------------

    def _on_nav_changed(self, index: int) -> None:
        """Switch stacked content view and update persistent header title."""
        self.content_stack.setCurrentIndex(index)
        headers = {
            0: (
                "Repositories",
                "Select a local folder or repository to review changes, browse versions, and push safely.",
            ),
            1: (
                "Reminders",
                "Tune sensitivity, quiet hours, and custom triggers without interruptions.",
            ),
            2: (
                "Recovery",
                "Crash recovery snapshots and optional external deep file recovery.",
            ),
            3: (
                "Settings",
                "General startup preferences, appearance themes, and global GitHub account.",
            ),
        }
        title, subtitle = headers.get(index, ("GitHelper", ""))
        self.header_title_label.setText(title)
        self.header_subtitle_label.setText(subtitle)

        if index == 0:
            self._refresh_selected_repo_details()
        elif index == 1:
            self._refresh_quiet_hours_indicator()
        elif index == 2:
            self._refresh_snapshots_table()
            self._refresh_recuva_status()
        elif index == 3:
            self._sync_autostart_checkbox()
            self._refresh_github_status(force_refresh=False)

    def show_section(self, section_name: str) -> None:
        """Switch to a named section ('repositories', 'reminders', 'recovery', 'settings')."""
        name_map = {
            "repositories": 0,
            "reminders": 1,
            "recovery": 2,
            "settings": 3,
        }
        idx = name_map.get(section_name.lower(), 0)
        self.nav_list.setCurrentRow(idx)
        self.show()
        self.raise_()
        self.activateWindow()

    def show_account_settings(self) -> None:
        """Jump directly to Settings -> Account tab."""
        self.show_section("settings")
        self.settings_tabs.setCurrentIndex(2)
        self._refresh_github_status(force_refresh=False)

    def select_repository_by_path(self, repo_path: Path) -> None:
        """Activate Repositories section, select the repo, expand Files to Save, and focus message."""
        self.show_section("repositories")
        resolved = repo_path.resolve()
        for i, repo in enumerate(self._repositories):
            if repo.path.resolve() == resolved:
                self.repo_combo.setCurrentIndex(i)
                self._current_repo_path = repo.path
                self.repo_work_tabs.setCurrentIndex(0)
                self._set_files_expanded(True)
                self._refresh_selected_repo_details()
                self.commit_msg_input.setFocus()
                break

    # -----------------------------------------------------------------------
    # 1. Repositories View
    # -----------------------------------------------------------------------

    def _build_repositories_view(self) -> QWidget:
        """Construct Repositories overview, Files to Save, Versions / History, and Commit && Push."""
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(2, 0, 0, 0)
        layout.setSpacing(10)

        # Missing Git Setup Banner
        self.git_missing_banner = QFrame(self)
        gm_layout = QHBoxLayout(self.git_missing_banner)
        gm_layout.setContentsMargins(12, 8, 12, 8)
        self.git_missing_lbl = QLabel(
            "<b>Git is not installed on this PC.</b> Install Git for Windows to commit and push repositories.",
            self,
        )
        self.git_missing_lbl.setWordWrap(True)
        gm_layout.addWidget(self.git_missing_lbl, 1)

        dl_git_btn = QPushButton("Download Git", self)
        dl_git_btn.setObjectName("primaryButton")
        dl_git_btn.clicked.connect(lambda: safe_open_external_url(GIT_DOWNLOAD_URL))
        gm_layout.addWidget(dl_git_btn)

        recheck_git_btn = QPushButton("Re-check", self)
        recheck_git_btn.clicked.connect(self._check_git_installation)
        gm_layout.addWidget(recheck_git_btn)

        self.git_missing_banner.setVisible(False)
        layout.addWidget(self.git_missing_banner)

        # Top Bar: Project / Repo selector + non-overlapping action buttons
        top_bar = QHBoxLayout()
        top_bar.setSpacing(6)

        lbl = QLabel("Project / Repo:", self)
        lbl.setStyleSheet("font-weight: 600;")
        lbl.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        top_bar.addWidget(lbl)

        self.repo_combo = QComboBox(self)
        self.repo_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.repo_combo.setMinimumContentsLength(14)
        self.repo_combo.setMinimumWidth(140)
        self.repo_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.repo_combo.currentIndexChanged.connect(self._on_repo_selection_changed)
        top_bar.addWidget(self.repo_combo, 1)

        self.add_folder_btn = QPushButton("+ Add Folder", self)
        self.add_folder_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.add_folder_btn.clicked.connect(self._on_add_repo_clicked)
        top_bar.addWidget(self.add_folder_btn)

        self.add_files_btn = QPushButton("+ Add Files", self)
        self.add_files_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.add_files_btn.clicked.connect(self._on_add_files_clicked)
        top_bar.addWidget(self.add_files_btn)

        self.remove_repo_btn = QPushButton("Remove", self)
        self.remove_repo_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.remove_repo_btn.clicked.connect(self._on_remove_repo_clicked)
        top_bar.addWidget(self.remove_repo_btn)

        self.refresh_repo_btn = QPushButton("Refresh", self)
        self.refresh_repo_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.refresh_repo_btn.clicked.connect(self._refresh_selected_repo_details)
        top_bar.addWidget(self.refresh_repo_btn)

        layout.addLayout(top_bar)

        # First-run Welcome / Empty State Card
        self.welcome_card = QFrame(self)
        self.welcome_card.setObjectName("cardFrame")
        w_layout = QVBoxLayout(self.welcome_card)
        w_layout.setContentsMargins(20, 18, 20, 18)
        w_layout.setSpacing(10)

        self.welcome_title = QLabel("Welcome to GitHelper", self)
        w_font = QFont()
        w_font.setPointSize(14)
        w_font.setBold(True)
        self.welcome_title.setFont(w_font)
        w_layout.addWidget(self.welcome_title)

        self.welcome_desc = QLabel(
            "No projects or repositories are added yet.<br><br>"
            "<b>Get started in 3 quick steps:</b><br>"
            "1. Connect your GitHub account using the profile icon in the top-right corner.<br>"
            "2. Click <b>+ Add Folder</b> to choose any local project folder or Git repository.<br>"
            "3. Review changed files or version history, write a message, and click <b>Commit &amp; Push</b>.",
            self,
        )
        self.welcome_desc.setWordWrap(True)
        w_layout.addWidget(self.welcome_desc)

        w_btn_row = QHBoxLayout()
        w_add_btn = QPushButton("+ Add Folder", self)
        w_add_btn.setObjectName("primaryButton")
        w_add_btn.clicked.connect(self._on_add_repo_clicked)
        w_btn_row.addWidget(w_add_btn)

        w_gh_btn = QPushButton("Connect GitHub Account", self)
        w_gh_btn.setObjectName("secondaryButton")
        w_gh_btn.clicked.connect(self.show_account_settings)
        w_btn_row.addWidget(w_gh_btn)
        w_btn_row.addStretch()
        w_layout.addLayout(w_btn_row)

        layout.addWidget(self.welcome_card)

        # Missing / Moved Folder Card (shown when saved repo path no longer exists on disk)
        self.missing_folder_card = QFrame(self)
        self.missing_folder_card.setObjectName("cardFrame")
        mf_layout = QVBoxLayout(self.missing_folder_card)
        mf_layout.setContentsMargins(20, 16, 20, 16)
        mf_layout.setSpacing(10)

        self.missing_folder_title = QLabel("Folder Not Found on Disk", self.missing_folder_card)
        mf_font = QFont()
        mf_font.setPointSize(13)
        mf_font.setBold(True)
        self.missing_folder_title.setFont(mf_font)
        mf_layout.addWidget(self.missing_folder_title)

        self.missing_folder_desc = QLabel(
            "Folder not found on disk — it may have been moved or deleted.",
            self.missing_folder_card,
        )
        self.missing_folder_desc.setWordWrap(True)
        mf_layout.addWidget(self.missing_folder_desc)

        mf_btn_row = QHBoxLayout()
        self.missing_trust_btn = QPushButton("Trust This Folder && Retry", self.missing_folder_card)
        self.missing_trust_btn.setObjectName("primaryButton")
        self.missing_trust_btn.setVisible(False)
        self.missing_trust_btn.clicked.connect(self._on_trust_current_folder_clicked)
        mf_btn_row.addWidget(self.missing_trust_btn)

        self.missing_remove_btn = QPushButton("Remove from List", self.missing_folder_card)
        self.missing_remove_btn.setObjectName("dangerButton")
        self.missing_remove_btn.clicked.connect(self._on_remove_missing_repo_clicked)
        mf_btn_row.addWidget(self.missing_remove_btn)
        mf_btn_row.addStretch()
        mf_layout.addLayout(mf_btn_row)

        self.missing_folder_card.setVisible(False)
        layout.addWidget(self.missing_folder_card)

        # Repository Details Card
        self.repo_card = QFrame(self)
        self.repo_card.setObjectName("cardFrame")
        card_layout = QVBoxLayout(self.repo_card)
        card_layout.setContentsMargins(14, 10, 14, 10)
        card_layout.setSpacing(6)

        dest_row = QHBoxLayout()
        self.repo_info_destination = QLabel("Destination: —", self)
        dest_row.addWidget(self.repo_info_destination, 1)

        self.change_dest_btn = QPushButton("Change Repository", self)
        self.change_dest_btn.setFixedHeight(26)
        self.change_dest_btn.setObjectName("secondaryButton")
        self.change_dest_btn.clicked.connect(self._on_connect_repo_clicked)
        dest_row.addWidget(self.change_dest_btn)

        self.change_link_btn = QPushButton("🔗 Paste Repo Link", self)
        self.change_link_btn.setFixedHeight(26)
        self.change_link_btn.setObjectName("secondaryButton")
        self.change_link_btn.clicked.connect(self._on_change_repo_link_clicked)
        dest_row.addWidget(self.change_link_btn)

        card_layout.addLayout(dest_row)

        meta_row = QHBoxLayout()
        meta_row.setSpacing(12)

        self.repo_info_path = QLabel("Path: —", self)
        meta_row.addWidget(self.repo_info_path, 1)

        self.fork_badge_label = QLabel("⑂ Forked", self)
        self.fork_badge_label.setVisible(False)
        meta_row.addWidget(self.fork_badge_label)

        self.repo_info_remote = QLabel("Remote: —", self)
        meta_row.addWidget(self.repo_info_remote)

        self.repo_info_branch = QLabel("Branch: —", self)
        meta_row.addWidget(self.repo_info_branch)
        card_layout.addLayout(meta_row)

        status_actions_row = QHBoxLayout()
        status_actions_row.setSpacing(8)
        self.repo_info_unpushed = QLabel("Status: —", self)
        status_actions_row.addWidget(self.repo_info_unpushed, 1)

        self.publish_gh_btn = QPushButton("🚀 Publish to GitHub", self)
        self.publish_gh_btn.setFixedHeight(26)
        self.publish_gh_btn.setObjectName("primaryButton")
        self.publish_gh_btn.setVisible(False)
        self.publish_gh_btn.clicked.connect(self._on_publish_to_github_clicked)
        status_actions_row.addWidget(self.publish_gh_btn)

        self.update_pull_btn = QPushButton("⬇ Update / Pull", self)
        self.update_pull_btn.setFixedHeight(26)
        self.update_pull_btn.setObjectName("secondaryButton")
        self.update_pull_btn.setVisible(False)
        self.update_pull_btn.setToolTip("Fetch and pull remote changes safely (--rebase --autostash)")
        self.update_pull_btn.clicked.connect(self._on_update_pull_clicked)
        status_actions_row.addWidget(self.update_pull_btn)

        self.sync_fork_btn = QPushButton("⑂ Sync Fork", self)
        self.sync_fork_btn.setFixedHeight(26)
        self.sync_fork_btn.setObjectName("secondaryButton")
        self.sync_fork_btn.setVisible(False)
        self.sync_fork_btn.setToolTip("Sync this fork with its upstream parent repository")
        self.sync_fork_btn.clicked.connect(self._on_sync_fork_clicked)
        status_actions_row.addWidget(self.sync_fork_btn)

        self.switch_https_btn = QPushButton("Switch to HTTPS", self)
        self.switch_https_btn.setFixedHeight(26)
        self.switch_https_btn.setObjectName("secondaryButton")
        self.switch_https_btn.setVisible(False)
        self.switch_https_btn.setToolTip("Convert SSH remote to HTTPS for seamless token push")
        self.switch_https_btn.clicked.connect(self._on_switch_remote_https_clicked)
        status_actions_row.addWidget(self.switch_https_btn)

        card_layout.addLayout(status_actions_row)

        # Guided non-Git folder banner
        self.non_git_guide_row = QFrame(self)
        self.non_git_guide_row.setObjectName("cardFrame")
        ng_layout = QHBoxLayout(self.non_git_guide_row)
        ng_layout.setContentsMargins(10, 6, 10, 6)
        self.non_git_lbl = QLabel(
            "This folder is not a Git repository yet. Initialize Git (creates a default .gitignore) or push via safe staging.",
            self,
        )
        self.non_git_lbl.setWordWrap(True)
        ng_layout.addWidget(self.non_git_lbl, 1)

        self.init_git_btn = QPushButton("Initialize Git", self)
        self.init_git_btn.setObjectName("primaryButton")
        self.init_git_btn.clicked.connect(self._on_initialize_git_clicked)
        ng_layout.addWidget(self.init_git_btn)

        self.non_git_guide_row.setVisible(False)
        card_layout.addWidget(self.non_git_guide_row)

        layout.addWidget(self.repo_card)

        # Tabbed Work Surface: Files to Save | Versions / History
        self.repo_work_tabs = QTabWidget(self)

        files_tab = QWidget(self)
        files_layout = QVBoxLayout(files_tab)
        files_layout.setContentsMargins(10, 10, 10, 10)
        files_layout.setSpacing(6)

        files_top_bar = QHBoxLayout()
        self.files_toggle_btn = QPushButton("▾ Files to Save", self)
        self.files_toggle_btn.setObjectName("secondaryButton")
        self.files_toggle_btn.setFixedHeight(26)
        self.files_toggle_btn.clicked.connect(self._toggle_files_expanded)
        files_top_bar.addWidget(self.files_toggle_btn)

        self.changes_count_label = QLabel("0 files available", self)
        files_top_bar.addWidget(self.changes_count_label)
        files_top_bar.addStretch()

        self.select_all_btn = QPushButton("Select All", self)
        self.select_all_btn.setFixedHeight(24)
        self.select_all_btn.clicked.connect(lambda: self._set_all_files_checked(True))
        files_top_bar.addWidget(self.select_all_btn)

        self.deselect_all_btn = QPushButton("Deselect All", self)
        self.deselect_all_btn.setFixedHeight(24)
        self.deselect_all_btn.clicked.connect(lambda: self._set_all_files_checked(False))
        files_top_bar.addWidget(self.deselect_all_btn)

        files_layout.addLayout(files_top_bar)

        self.files_empty_label = QLabel(
            "Select a project folder to inspect uncommitted changes.",
            self,
        )
        self.files_empty_label.setWordWrap(True)
        files_layout.addWidget(self.files_empty_label)

        self.files_list = QListWidget(self)
        self.files_list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.files_list.itemChanged.connect(self._on_file_check_changed)
        files_layout.addWidget(self.files_list, 1)

        self.repo_work_tabs.addTab(files_tab, "Files to Save")

        # Tab 1: Versions / History
        versions_tab = QWidget(self)
        v_layout = QVBoxLayout(versions_tab)
        v_layout.setContentsMargins(10, 10, 10, 10)
        v_layout.setSpacing(8)

        v_toolbar = QHBoxLayout()
        self.versions_info_label = QLabel("Recent saved commits and version tags", self)
        v_toolbar.addWidget(self.versions_info_label, 1)

        v_refresh_btn = QPushButton("Refresh", self)
        v_refresh_btn.setFixedHeight(26)
        v_refresh_btn.clicked.connect(self._refresh_versions_history)
        v_toolbar.addWidget(v_refresh_btn)

        self.view_version_btn = QPushButton("View Changes", self)
        self.view_version_btn.setFixedHeight(26)
        self.view_version_btn.setEnabled(False)
        self.view_version_btn.clicked.connect(self._on_view_version_changes)
        v_toolbar.addWidget(self.view_version_btn)

        self.create_tag_btn = QPushButton("🏷 Create Tag", self)
        self.create_tag_btn.setFixedHeight(26)
        self.create_tag_btn.setEnabled(False)
        self.create_tag_btn.clicked.connect(self._on_create_version_tag)
        v_toolbar.addWidget(self.create_tag_btn)

        self.export_version_btn = QPushButton("Export Copy to Folder...", self)
        self.export_version_btn.setFixedHeight(26)
        self.export_version_btn.setEnabled(False)
        self.export_version_btn.clicked.connect(self._on_export_version_clicked)
        v_toolbar.addWidget(self.export_version_btn)

        v_layout.addLayout(v_toolbar)

        self.versions_table = QTableWidget(0, 5, self)
        self.versions_table.setHorizontalHeaderLabels(["SHA", "Message", "Date", "Status", "Tags"])
        self.versions_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.versions_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.versions_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.versions_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.versions_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.versions_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.versions_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.versions_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.versions_table.itemSelectionChanged.connect(self._on_version_selection_changed)
        v_layout.addWidget(self.versions_table, 1)

        self.repo_work_tabs.addTab(versions_tab, "Versions / History")

        layout.addWidget(self.repo_work_tabs, 1)

        # Progress Bar & Inline Status Banner
        self.repo_progress_bar = QProgressBar(self)
        self.repo_progress_bar.setRange(0, 0)
        self.repo_progress_bar.setVisible(False)
        layout.addWidget(self.repo_progress_bar)

        banner_row = QHBoxLayout()
        banner_row.setSpacing(6)
        self.repo_status_banner = QLabel("", self)
        self.repo_status_banner.setWordWrap(True)
        self.repo_status_banner.setVisible(False)
        banner_row.addWidget(self.repo_status_banner, 1)

        self.retry_push_btn = QPushButton("Retry Push", self)
        self.retry_push_btn.setObjectName("primaryButton")
        self.retry_push_btn.setVisible(False)
        self.retry_push_btn.clicked.connect(self._on_retry_push_inline)
        banner_row.addWidget(self.retry_push_btn)

        self.pull_retry_btn = QPushButton("⬇ Update / Pull && Retry", self)
        self.pull_retry_btn.setObjectName("primaryButton")
        self.pull_retry_btn.setVisible(False)
        self.pull_retry_btn.clicked.connect(self._on_pull_and_retry_inline)
        banner_row.addWidget(self.pull_retry_btn)

        self.fork_push_inline_btn = QPushButton("⑂ Fork && Push", self)
        self.fork_push_inline_btn.setObjectName("primaryButton")
        self.fork_push_inline_btn.setVisible(False)
        self.fork_push_inline_btn.clicked.connect(self._on_fork_and_push_inline)
        banner_row.addWidget(self.fork_push_inline_btn)

        self.reconnect_gh_inline_btn = QPushButton("Reconnect GitHub", self)
        self.reconnect_gh_inline_btn.setObjectName("secondaryButton")
        self.reconnect_gh_inline_btn.setVisible(False)
        self.reconnect_gh_inline_btn.clicked.connect(self.show_account_settings)
        banner_row.addWidget(self.reconnect_gh_inline_btn)

        layout.addLayout(banner_row)

        # Commit Message + Optional Version Tag + Primary Commit && Push Button
        self.action_bar_widget = QWidget(self)
        action_bar = QHBoxLayout(self.action_bar_widget)
        action_bar.setContentsMargins(0, 0, 0, 0)
        action_bar.setSpacing(8)

        self.commit_msg_input = QLineEdit(self)
        self.commit_msg_input.setPlaceholderText("Enter commit message describing your changes...")
        self.commit_msg_input.textChanged.connect(self._validate_action_state)
        action_bar.addWidget(self.commit_msg_input, 1)

        self.tag_input = QLineEdit(self)
        self.tag_input.setFixedWidth(150)
        self.tag_input.setPlaceholderText("Tag (e.g. v1.1.2)")
        self.tag_input.setToolTip("Optional Git version tag created on commit & push")
        action_bar.addWidget(self.tag_input)

        self.commit_push_btn = QPushButton("🚀 Commit && Push", self)
        self.commit_push_btn.setObjectName("primaryButton")
        self.commit_push_btn.setFixedHeight(36)
        self.commit_push_btn.setEnabled(False)
        self.commit_push_btn.clicked.connect(self._on_primary_action_clicked)
        action_bar.addWidget(self.commit_push_btn)

        self.open_gh_btn = QPushButton("Open on GitHub", self)
        self.open_gh_btn.setFixedHeight(36)
        self.open_gh_btn.setObjectName("secondaryButton")
        self.open_gh_btn.setVisible(False)
        self.open_gh_btn.clicked.connect(self._on_open_github_clicked)
        action_bar.addWidget(self.open_gh_btn)

        layout.addWidget(self.action_bar_widget)
        return page

    def _check_git_installation(self) -> bool:
        ok, _ = git_client.is_git_installed()
        self.git_missing_banner.setVisible(not ok)
        return ok

    def _toggle_files_expanded(self) -> None:
        self._set_files_expanded(not self._files_expanded)

    def _set_files_expanded(self, expanded: bool) -> None:
        self._files_expanded = expanded
        self.files_toggle_btn.setText("▾ Files to Save" if expanded else "▸ Files to Save")
        has_items = self.files_list.count() > 0
        self.files_list.setVisible(expanded and has_items)
        self.select_all_btn.setVisible(expanded and has_items)
        self.deselect_all_btn.setVisible(expanded and has_items)
        self.files_empty_label.setVisible((not has_items) or (not expanded))
        if not expanded and has_items:
            self.files_empty_label.setText("Files list collapsed. Click '▸ Files to Save' above to expand.")

    def _get_current_record(self) -> RepositoryRecord | None:
        if not self._current_repo_path:
            return None
        for r in self._repositories:
            if r.path == self._current_repo_path:
                return r
        return None

    def _on_repo_selection_changed(self, index: int) -> None:
        if index < 0 or index >= len(self._repositories):
            self._current_repo_path = None
        else:
            self._current_repo_path = self._repositories[index].path
        self.retry_push_btn.setVisible(False)
        self.pull_retry_btn.setVisible(False)
        self.fork_push_inline_btn.setVisible(False)
        self.reconnect_gh_inline_btn.setVisible(False)
        self._current_repo_meta = None
        self._refresh_selected_repo_details()

    def _resolve_repo_health(
        self, repo_path: Path, record: RepositoryRecord | None
    ) -> tuple[bool, bool, bool, str]:
        """Inspect folder existence, valid Git state, and corrupt `.git` state without raising."""
        _ = record
        exists_dir, is_valid_git, has_corrupt_git, msg = git_client.diagnose_repository_directory(repo_path)
        return exists_dir, is_valid_git, has_corrupt_git, msg

    def _on_remove_missing_repo_clicked(self) -> None:
        if self._current_repo_path is not None:
            self.remove_repository_requested.emit(self._current_repo_path)

    def _on_trust_current_folder_clicked(self) -> None:
        if self._current_repo_path is None:
            return
        try:
            git_client.add_safe_directory(self._current_repo_path)
        except Exception as exc:
            QMessageBox.warning(self, "Trust Folder Failed", redact_secrets(str(exc)))
            return
        self._refresh_selected_repo_details()

    def _refresh_selected_repo_details(self) -> None:
        """Refresh selected repository overview, Files to Save, and Versions / History safely."""
        t = get_current_tokens()
        self._check_git_installation()

        if self._current_repo_path is None:
            self.welcome_card.setVisible(True)
            self.missing_folder_card.setVisible(False)
            self.repo_card.setVisible(False)
            self.repo_work_tabs.setVisible(False)
            self.action_bar_widget.setVisible(False)
            self.remove_repo_btn.setEnabled(False)
            self.repo_info_path.setText("Path: —")
            self.repo_info_remote.setText("Remote: —")
            self.repo_info_branch.setText("Branch: —")
            self.repo_info_destination.setText("Destination: —")
            self.repo_info_unpushed.setText("Status: —")
            self.fork_badge_label.setVisible(False)
            self.publish_gh_btn.setVisible(False)
            self.update_pull_btn.setVisible(False)
            self.sync_fork_btn.setVisible(False)
            self.switch_https_btn.setVisible(False)
            self.files_list.clear()
            self.changes_count_label.setText("No project selected")
            self.files_empty_label.setText("Select a project folder to inspect changed files.")
            self._set_files_expanded(False)
            self.commit_push_btn.setEnabled(False)
            self.commit_push_btn.setText("🚀 Commit && Push")
            self.open_gh_btn.setVisible(False)
            return

        record = self._get_current_record()
        repo_path = self._current_repo_path
        exists_dir, is_git, has_corrupt_git, diag_msg = self._resolve_repo_health(repo_path, record)

        if not exists_dir:
            self.welcome_card.setVisible(False)
            self.missing_folder_card.setVisible(True)
            self.missing_folder_title.setText("Folder Not Found on Disk")
            self.missing_folder_desc.setText(
                f"{diag_msg}\n\nMissing path: {repo_path}"
            )
            self.missing_trust_btn.setVisible(False)
            self.repo_card.setVisible(False)
            self.repo_work_tabs.setVisible(False)
            self.action_bar_widget.setVisible(False)
            self.remove_repo_btn.setEnabled(True)
            self.files_list.clear()
            self.commit_push_btn.setEnabled(False)
            self.commit_msg_input.setEnabled(False)
            self.tag_input.setEnabled(False)
            self.open_gh_btn.setVisible(False)
            return

        if not is_git and not has_corrupt_git and "dubious ownership" in diag_msg.lower():
            self.welcome_card.setVisible(False)
            self.missing_folder_card.setVisible(True)
            self.missing_folder_title.setText("Folder Ownership Verification Required")
            self.missing_folder_desc.setText(
                f"{diag_msg}\n\nFolder: {repo_path}"
            )
            self.missing_trust_btn.setVisible(True)
            self.repo_card.setVisible(False)
            self.repo_work_tabs.setVisible(False)
            self.action_bar_widget.setVisible(False)
            self.remove_repo_btn.setEnabled(True)
            self.files_list.clear()
            self.commit_push_btn.setEnabled(False)
            self.open_gh_btn.setVisible(False)
            return

        self.welcome_card.setVisible(False)
        self.missing_folder_card.setVisible(False)
        self.missing_trust_btn.setVisible(False)
        self.repo_card.setVisible(True)
        self.repo_work_tabs.setVisible(True)
        self.action_bar_widget.setVisible(True)
        self.remove_repo_btn.setEnabled(True)

        self.repo_info_path.setText(f"Path: {_elide_middle(str(repo_path), 46)}")
        self.repo_info_path.setToolTip(str(repo_path))

        # Heal stale SQLite is_git_repo metadata cleanly when on-disk directory is non-git
        if record is not None and not has_corrupt_git and record.is_git_repo != is_git:
            record.is_git_repo = is_git
            with contextlib.suppress(Exception):
                self.state_store.save_repository(record)

        self.non_git_guide_row.setVisible(not is_git)

        if is_git:
            self.init_git_btn.setVisible(False)
            try:
                branch = git_client.get_current_branch(repo_path)
                self.repo_info_branch.setText(f"Branch: {branch}")

                remote_exists = git_client.has_remote(repo_path, "origin")
                remote_info = git_client.get_remote_info(repo_path)
                self.repo_info_remote.setText("Remote: origin" if remote_exists else "Remote: None")

                if remote_info.url:
                    dest = f"{remote_info.provider} → {remote_info.display_name} ({branch})"
                    self.repo_info_destination.setText(f"Destination: <b>{dest}</b>")
                    self.change_dest_btn.setText("Change Repository")
                else:
                    self.repo_info_destination.setText("Destination: <i>No GitHub repository connected</i>")
                    self.change_dest_btn.setText("Connect Destination")

                self.publish_gh_btn.setVisible(not remote_exists)
                self.update_pull_btn.setVisible(remote_exists)

                is_ssh_remote = bool(
                    remote_info.url.startswith("git@") or remote_info.url.startswith("ssh://")
                )
                has_pat = bool(self.github_service.get_active_token())
                self.switch_https_btn.setVisible(remote_exists and is_ssh_remote and has_pat)

                # Local & cached fork status immediately, then async API metadata refresh
                self._update_fork_badge_ui(repo_path, remote_info.owner, remote_info.repository)
                if remote_info.is_github and remote_info.owner and remote_info.repository:
                    self._start_repo_metadata_lookup(repo_path, remote_info.owner, remote_info.repository)

                unpushed = git_client.get_unpushed_count(repo_path)
                if unpushed > 0:
                    self.repo_info_unpushed.setText(
                        f"Unpushed Commits: ● {unpushed} commit{'s' if unpushed != 1 else ''} pending push"
                    )
                    self.repo_info_unpushed.setStyleSheet(f"color: {t.warning}; font-weight: bold;")
                else:
                    self.repo_info_unpushed.setText("Status: ✓ Up to date with remote")
                    self.repo_info_unpushed.setStyleSheet(f"color: {t.success}; font-weight: 500;")

                changes = git_client.get_changed_files(repo_path)
                self.files_list.blockSignals(True)
                self.files_list.clear()

                if not changes:
                    if unpushed > 0:
                        self.changes_count_label.setText("✓ Working tree clean (unpushed commits ready)")
                        self.files_empty_label.setText(
                            "Working tree is clean. Unpushed commit(s) are ready to push."
                        )
                    else:
                        self.changes_count_label.setText("✓ Working tree is clean")
                        self.files_empty_label.setText(
                            "Working tree is clean — no uncommitted changes to stage."
                        )
                    self._set_files_expanded(False)
                else:
                    self.changes_count_label.setText(
                        f"{len(changes)} changed file{'s' if len(changes) != 1 else ''}"
                    )
                    for status, filepath in changes:
                        item = QListWidgetItem(f"[{status}]  {filepath}")
                        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                        item.setCheckState(Qt.CheckState.Checked)
                        item.setData(Qt.ItemDataRole.UserRole, filepath)
                        self.files_list.addItem(item)
                    self._set_files_expanded(True)

                self.files_list.blockSignals(False)

            except Exception as e:
                self.files_list.blockSignals(False)
                safe_err = redact_secrets(str(e))
                logger.error(f"Failed to inspect repo {repo_path}: {safe_err}")
                self.repo_info_unpushed.setText(f"Status: ⚠ Could not inspect repository: {safe_err}")
                self.repo_info_unpushed.setStyleSheet(f"color: {t.danger}; font-weight: 500;")
                self.changes_count_label.setText(f"Repository error: {safe_err}")
                self.files_list.clear()
                self._set_files_expanded(False)

        elif has_corrupt_git:
            self.non_git_lbl.setText(diag_msg)
            self.init_git_btn.setVisible(False)
            self.repo_info_remote.setText("Remote: —")
            self.repo_info_branch.setText("Branch: Invalid .git")
            self.repo_info_destination.setText("Destination: <i>Corrupted Git directory</i>")
            self.change_dest_btn.setText("Change Repository")
            self.fork_badge_label.setVisible(False)
            self.sync_fork_btn.setVisible(False)
            self.update_pull_btn.setVisible(False)
            self.switch_https_btn.setVisible(False)
            self.publish_gh_btn.setVisible(False)
            self.repo_info_unpushed.setText("Status: ⚠ .git metadata corrupted or unreadable")
            self.repo_info_unpushed.setStyleSheet(f"color: {t.danger}; font-weight: 500;")
            self.files_list.clear()
            self.changes_count_label.setText("Corrupted .git directory")
            self.files_empty_label.setText(diag_msg)
            self._set_files_expanded(False)

        else:
            self.non_git_lbl.setText(
                "Not a Git repository yet — initialize Git (creates a default .gitignore) or Publish to GitHub."
            )
            self.init_git_btn.setVisible(True)
            self.repo_info_remote.setText("Remote: staging")
            self.repo_info_branch.setText("Branch: main (staging workspace)")

            remote_url = record.remote_url if record else ""
            if remote_url:
                ok, _norm, owner, rname = git_client.normalize_github_url(remote_url)
                dest = f"GitHub → {owner}/{rname} (main)" if ok else remote_url
                self.repo_info_destination.setText(f"Destination: <b>{dest}</b>")
                self.change_dest_btn.setText("Change Repository")
            else:
                self.repo_info_destination.setText("Destination: <i>No GitHub repository connected</i>")
                self.change_dest_btn.setText("Connect Destination")

            self.fork_badge_label.setVisible(False)
            self.sync_fork_btn.setVisible(False)
            self.update_pull_btn.setVisible(False)
            self.switch_https_btn.setVisible(False)
            self.publish_gh_btn.setVisible(not bool(remote_url))

            self.repo_info_unpushed.setText("Status: Non-Git Folder (Initialize Git, Publish to GitHub, or Safe Staging)")
            self.repo_info_unpushed.setStyleSheet(f"color: {t.accent_text}; font-weight: 500;")

            try:
                source_files = workspace_service.get_source_files(repo_path)
            except OSError as exc:
                logger.warning(f"Failed reading non-git folder {repo_path}: {exc}")
                source_files = []
            self.files_list.blockSignals(True)
            self.files_list.clear()

            if not source_files:
                self.changes_count_label.setText("No files found in folder")
                self.files_empty_label.setText("No files found in selected project folder.")
                self._set_files_expanded(False)
            else:
                self.changes_count_label.setText(
                    f"{len(source_files)} source file{'s' if len(source_files) != 1 else ''} available"
                )
                for rel_path, _abs_path, _size in source_files:
                    item = QListWidgetItem(f"[+]  {rel_path}")
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    item.setCheckState(Qt.CheckState.Checked)
                    item.setData(Qt.ItemDataRole.UserRole, rel_path)
                    self.files_list.addItem(item)
                self._set_files_expanded(True)

            self.files_list.blockSignals(False)

        self._refresh_versions_history()
        self._validate_action_state()

    def _update_fork_badge_ui(self, repo_path: Path, owner: str = "", repo_name: str = "") -> None:
        """Update visible `Forked` pill badge and Sync Fork button from API cache or local `upstream`."""
        t = get_current_tokens()
        try:
            has_local_upstream = git_client.has_remote(repo_path, "upstream")
            upstream_info = git_client.get_remote_info(repo_path, "upstream") if has_local_upstream else None
        except (GitError, OSError):
            has_local_upstream = False
            upstream_info = None

        meta = self._current_repo_meta
        if meta is None and owner and repo_name:
            meta = self.github_service._repo_meta_cache.get((owner.lower(), repo_name.lower()))
            if meta is not None:
                self._current_repo_meta = meta

        is_forked = bool((meta and meta.is_fork) or has_local_upstream)
        if is_forked:
            parent_name = ""
            if meta and meta.parent_full_name:
                parent_name = meta.parent_full_name
            elif upstream_info and upstream_info.owner and upstream_info.repository:
                parent_name = f"{upstream_info.owner}/{upstream_info.repository}"
            label_text = f"⑂ Forked from {parent_name}" if parent_name else "⑂ Forked"
            self.fork_badge_label.setText(label_text)
            self.fork_badge_label.setToolTip(
                "Forked repository — pushes target your 'origin' fork"
                + (f" (parent: {parent_name})" if parent_name else "")
            )
            self.fork_badge_label.setStyleSheet(
                f"color: {t.accent_text}; background-color: {t.info_bg}; "
                f"border: {t.border_width}px solid {t.border_focus}; "
                "padding: 2px 8px; border-radius: 10px; font-weight: 600; font-size: 11px;"
            )
            self.fork_badge_label.setVisible(True)
            self.sync_fork_btn.setVisible(True)
        else:
            self.fork_badge_label.setVisible(False)
            self.sync_fork_btn.setVisible(False)

    def _start_repo_metadata_lookup(self, repo_path: Path, owner: str, repo_name: str) -> None:
        """Fetch repository fork & write-permission metadata asynchronously."""
        if self._meta_thread and self._meta_thread.isRunning():
            return
        self._meta_thread = QThread(self)
        self._meta_worker = _RepoMetaWorker(self.github_service, repo_path, owner, repo_name)
        self._meta_worker.moveToThread(self._meta_thread)
        self._meta_thread.started.connect(self._meta_worker.run)
        self._meta_worker.finished.connect(self._on_repo_meta_loaded)
        self._meta_thread.start()

    def _on_repo_meta_loaded(self, repo_path_str: str, meta_obj: object) -> None:
        if self._meta_thread:
            self._meta_thread.quit()
            self._meta_thread.wait(1000)
        if self._current_repo_path is None or str(self._current_repo_path) != repo_path_str:
            return
        if isinstance(meta_obj, GitHubRepoMetadata):
            self._current_repo_meta = meta_obj
            self._update_fork_badge_ui(self._current_repo_path, meta_obj.owner, meta_obj.name)

    def _refresh_versions_history(self) -> None:
        """Populate Versions / History table for the active repository."""
        t = get_current_tokens()
        self.versions_table.setRowCount(0)
        self._commit_history = []
        self.view_version_btn.setEnabled(False)
        self.create_tag_btn.setEnabled(False)
        self.export_version_btn.setEnabled(False)

        if not self._current_repo_path:
            return

        exists_dir, is_git, has_corrupt_git, diag_msg = self._resolve_repo_health(
            self._current_repo_path, self._get_current_record()
        )
        if not exists_dir:
            return
        if not is_git:
            self.versions_info_label.setText(
                diag_msg
                if has_corrupt_git
                else "Initialize Git in this folder to view commit history, create tags, and export copies."
            )
            return

        try:
            commits = git_client.get_commit_history(self._current_repo_path, max_count=50)
        except Exception as e:
            self.versions_info_label.setText(f"Could not read history: {e}")
            return

        self._commit_history = commits
        if not commits:
            self.versions_info_label.setText("No commits yet — create your first commit to track versions.")
            return

        self.versions_info_label.setText(
            f"Showing {len(commits)} recent saved version{'s' if len(commits) != 1 else ''}"
        )

        for row, c in enumerate(commits):
            self.versions_table.insertRow(row)

            sha_item = QTableWidgetItem(c.short_hash)
            sha_item.setData(Qt.ItemDataRole.UserRole, c.hash)
            self.versions_table.setItem(row, 0, sha_item)

            self.versions_table.setItem(row, 1, QTableWidgetItem(c.message))

            date_str = c.timestamp.astimezone().strftime("%Y-%m-%d %H:%M") if c.timestamp else "—"
            self.versions_table.setItem(row, 2, QTableWidgetItem(date_str))

            status_txt = "Pushed" if c.is_pushed else "Local only"
            status_item = QTableWidgetItem(status_txt)
            status_item.setForeground(QColor(t.success if c.is_pushed else t.warning))
            self.versions_table.setItem(row, 3, status_item)

            tags_txt = ", ".join(c.tags) if c.tags else "—"
            tags_item = QTableWidgetItem(tags_txt)
            if c.tags:
                tags_item.setForeground(QColor(t.accent_text))
            self.versions_table.setItem(row, 4, tags_item)

    def _get_selected_version_commit(self) -> CommitRecord | None:
        rows = self.versions_table.selectionModel().selectedRows()
        if not rows:
            return None
        row = rows[0].row()
        if 0 <= row < len(self._commit_history):
            return self._commit_history[row]
        return None

    def _on_version_selection_changed(self) -> None:
        has_sel = self._get_selected_version_commit() is not None
        self.view_version_btn.setEnabled(has_sel)
        self.create_tag_btn.setEnabled(has_sel)
        self.export_version_btn.setEnabled(has_sel)

    def _on_view_version_changes(self) -> None:
        commit = self._get_selected_version_commit()
        if not commit or not self._current_repo_path:
            return
        dlg = VersionChangesDialog(self._current_repo_path, commit, parent=self)
        dlg.exec()

    def _on_create_version_tag(self) -> None:
        commit = self._get_selected_version_commit()
        if not commit or not self._current_repo_path:
            return

        suggested = f"backup-{datetime.now().strftime('%Y-%m-%d')}"
        tag_name, ok = QInputDialog.getText(
            self,
            "Create Version Tag",
            f"Create a version tag on commit {commit.short_hash} ({commit.message}):",
            text=suggested,
        )
        if not ok or not tag_name.strip():
            return

        try:
            has_remote = git_client.has_remote(self._current_repo_path, "origin")
        except (GitError, OSError):
            has_remote = False
        push_tag = False
        if has_remote:
            ans = QMessageBox.question(
                self,
                "Push Tag to GitHub?",
                f"Also push tag '{tag_name.strip()}' to origin now?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            push_tag = ans == QMessageBox.StandardButton.Yes

        try:
            git_client.create_tag(
                self._current_repo_path,
                tag_name=tag_name.strip(),
                commit_hash=commit.hash,
                push_tag=push_tag,
            )
            self._refresh_versions_history()
            QMessageBox.information(
                self,
                "Tag Created",
                f"Version tag '{tag_name.strip()}' created on {commit.short_hash}.",
            )
        except GitError as e:
            QMessageBox.warning(self, "Tag Failed", f"Could not create tag:\n\n{e}")

    def _on_export_version_clicked(self) -> None:
        commit = self._get_selected_version_commit()
        if not commit or not self._current_repo_path:
            return

        dest_dir = QFileDialog.getExistingDirectory(
            self,
            "Select Folder to Export Copy",
            str(Path.home()),
        )
        if not dest_dir:
            return

        try:
            exported_path = git_client.export_commit_to_folder(
                self._current_repo_path,
                commit.hash,
                Path(dest_dir),
            )
            QMessageBox.information(
                self,
                "Version Exported",
                f"Safely exported a non-destructive copy of {commit.short_hash} to:\n{exported_path}",
            )
        except Exception as e:
            QMessageBox.critical(self, "Export Failed", f"Could not export version:\n\n{e}")

    def _on_initialize_git_clicked(self) -> None:
        if not self._current_repo_path:
            return
        if not self._check_git_installation():
            QMessageBox.warning(
                self,
                "Git Not Installed",
                "Git for Windows must be installed first. Click 'Download Git' to install it.",
            )
            return

        try:
            created_gitignore = git_client.initialize_repository(
                self._current_repo_path,
                default_branch="main",
                create_gitignore=True,
            )
        except Exception as e:
            QMessageBox.critical(self, "Initialize Failed", f"Failed to initialize Git:\n\n{e}")
            return

        record = self._get_current_record()
        if record:
            record.is_git_repo = True
            if record.remote_url:
                try:
                    git_client.set_or_add_remote(
                        self._current_repo_path,
                        record.remote_url,
                        "origin",
                        allow_overwrite=True,
                    )
                except GitError as e:
                    logger.warning(f"Could not attach saved remote URL: {e}")
            self.state_store.save_repository(record)

        t = get_current_tokens()
        msg = "✓ Initialized Git repository (branch: main)."
        if created_gitignore:
            msg += " Created default <code>.gitignore</code>."
        self.repo_status_banner.setText(msg)
        self.repo_status_banner.setStyleSheet(
            f"color: {t.success}; background-color: {t.success_bg}; padding: 6px 10px; border-radius: 4px;"
        )
        self.repo_status_banner.setVisible(True)
        self._refresh_selected_repo_details()

        if not git_client.has_remote(self._current_repo_path, "origin"):
            reply = QMessageBox.question(
                self,
                "Connect GitHub Repository",
                "Git is initialized! Would you like to connect a GitHub repository destination now?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply == QMessageBox.StandardButton.Yes:
                self._on_connect_repo_clicked()

    def _set_all_files_checked(self, checked: bool) -> None:
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for i in range(self.files_list.count()):
            item = self.files_list.item(i)
            if item and item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                item.setCheckState(state)
        self._validate_action_state()

    def _on_file_check_changed(self, item: QListWidgetItem) -> None:
        _ = item
        self._validate_action_state()

    def _get_selected_files(self) -> list[str]:
        selected: list[str] = []
        for i in range(self.files_list.count()):
            item = self.files_list.item(i)
            if item and item.checkState() == Qt.CheckState.Checked:
                fp = item.data(Qt.ItemDataRole.UserRole)
                if fp:
                    selected.append(str(fp))
        return selected

    def _validate_action_state(self) -> None:
        if not self._current_repo_path:
            self.commit_push_btn.setEnabled(False)
            self.commit_push_btn.setText("🚀 Commit && Push")
            self.commit_msg_input.setEnabled(False)
            self.tag_input.setEnabled(False)
            return

        if self._is_operating:
            self.commit_push_btn.setEnabled(False)
            return

        record = self._get_current_record()
        repo_path = self._current_repo_path
        exists_dir, is_git, has_corrupt_git, _diag_msg = self._resolve_repo_health(repo_path, record)
        if not exists_dir or has_corrupt_git:
            self.commit_push_btn.setText("⚠ Invalid Repository" if has_corrupt_git else "🚀 Commit && Push")
            self.commit_msg_input.setEnabled(False)
            self.tag_input.setEnabled(False)
            self.commit_push_btn.setEnabled(False)
            return

        msg = self.commit_msg_input.text().strip()
        selected_files = self._get_selected_files()

        if is_git:
            try:
                changes = git_client.get_changed_files(repo_path)
                unpushed = git_client.get_unpushed_count(repo_path)
            except (GitError, OSError):
                self.commit_push_btn.setText("⚠ Repository Error")
                self.commit_msg_input.setEnabled(False)
                self.tag_input.setEnabled(False)
                self.commit_push_btn.setEnabled(False)
                return
            has_changes = len(changes) > 0
            has_unpushed = unpushed > 0

            if has_changes:
                self.commit_push_btn.setText("🚀 Commit && Push")
                self.commit_msg_input.setEnabled(True)
                self.tag_input.setEnabled(True)
                self.commit_msg_input.setPlaceholderText("Enter commit message describing your changes...")
                self.commit_push_btn.setEnabled(bool(msg and selected_files))
            elif has_unpushed:
                self.commit_push_btn.setText(
                    f"⬆ Push ({unpushed} commit{'s' if unpushed != 1 else ''})"
                )
                self.commit_msg_input.setEnabled(False)
                self.tag_input.setEnabled(False)
                self.commit_msg_input.setPlaceholderText("No commit needed — click Push to upload pending commits")
                self.commit_push_btn.setEnabled(True)
            else:
                self.commit_push_btn.setText("✓ Up to date")
                self.commit_msg_input.setEnabled(False)
                self.tag_input.setEnabled(False)
                self.commit_msg_input.setPlaceholderText("Working tree is clean")
                self.commit_push_btn.setEnabled(False)
        else:
            self.commit_push_btn.setText("🚀 Push to GitHub")
            self.commit_msg_input.setEnabled(True)
            self.tag_input.setEnabled(False)
            self.commit_msg_input.setPlaceholderText("Enter commit message describing your work...")
            self.commit_push_btn.setEnabled(bool(msg and selected_files))

    def _on_add_repo_clicked(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Project Folder or Git Repository")
        if folder:
            self.add_repository_requested.emit(Path(folder).resolve())

    def _on_add_files_clicked(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "Select Files to Save to GitHub")
        if files:
            self.add_repository_requested.emit(Path(files[0]).resolve().parent)

    def _on_remove_repo_clicked(self) -> None:
        if not self._current_repo_path:
            return
        reply = QMessageBox.question(
            self,
            "Remove Project",
            f"Stop managing '{self._current_repo_path.name}'?\n\nThis will NOT delete any local files or git history.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.remove_repository_requested.emit(self._current_repo_path)

    def _on_change_repo_link_clicked(self) -> None:
        if self._current_repo_path:
            self._open_connect_dialog(initial_tab=1)

    def _on_connect_repo_clicked(self) -> None:
        if self._current_repo_path:
            self._open_connect_dialog(initial_tab=0)

    def _open_connect_dialog(self, initial_tab: int = 0) -> None:
        if not self._current_repo_path:
            return

        if self._is_operating:
            if self.isVisible():
                QMessageBox.warning(
                    self,
                    "Push in Progress",
                    "Cannot change destination repository while a commit or push operation is currently running.",
                )
            return

        record = self._get_current_record()
        repo_path = self._current_repo_path
        exists_dir, is_git, has_corrupt_git, diag_msg = self._resolve_repo_health(repo_path, record)
        if not exists_dir or has_corrupt_git:
            QMessageBox.warning(self, "Repository Unavailable", diag_msg)
            return
        if is_git:
            try:
                changes = git_client.get_changed_files(repo_path)
                unpushed = git_client.get_unpushed_count(repo_path)
                has_pending = len(changes) > 0 or unpushed > 0
            except (GitError, OSError):
                has_pending = False
        else:
            try:
                has_pending = len(workspace_service.get_source_files(repo_path)) > 0
            except OSError:
                has_pending = False

        current_dest = record.remote_url if (record and record.remote_url) else ""
        if is_git and not current_dest:
            with contextlib.suppress(GitError, OSError):
                current_dest = git_client.get_remote_url(repo_path, "origin")

        if has_pending and current_dest and self.isVisible():
            reply = QMessageBox.question(
                self,
                "Change Destination Repository",
                f"You have pending work associated with the current destination:\n{current_dest}\n\n"
                "Changing the destination will direct future pushes to the new repository.\n\n"
                "Do you want to continue?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        dlg = ConnectRepositoryDialog(
            self._current_repo_path,
            self.github_service,
            initial_tab=initial_tab,
            parent=self,
        )
        dlg.repository_connected.connect(self._handle_repository_connected)
        dlg.exec()

    def _handle_repository_connected(self, repo_path: Path, remote_url: str) -> None:
        _ = repo_path
        record = self._get_current_record()
        if record:
            record.remote_url = remote_url
            if record.is_git_repo:
                try:
                    git_client.set_or_add_remote(record.path, remote_url, "origin", allow_overwrite=True)
                except GitError as e:
                    logger.error(f"Failed setting remote on {record.path}: {e}")
            self.state_store.save_repository(record)

        self._refresh_selected_repo_details()
        ok, _, owner, repo_name = git_client.normalize_github_url(remote_url)
        dest_display = f"{owner}/{repo_name}" if ok else remote_url
        t = get_current_tokens()
        self.repo_status_banner.setText(f"✓ Destination updated to <b>{dest_display}</b>")
        self.repo_status_banner.setStyleSheet(
            f"color: {t.success}; background-color: {t.success_bg}; padding: 6px 10px; border-radius: 4px;"
        )
        self.repo_status_banner.setVisible(True)

    def _resolve_github_identity(self) -> tuple[str, str, int | None]:
        """Return `(username, noreply_email, user_id)` from connected GitHub account when available."""
        gh_status = self.github_service.get_connection_status()
        if gh_status.is_connected and gh_status.username:
            email = (
                f"{gh_status.user_id}+{gh_status.username}@users.noreply.github.com"
                if gh_status.user_id
                else f"{gh_status.username}@users.noreply.github.com"
            )
            return gh_status.username, email, gh_status.user_id
        return "", "", None

    def _resolve_github_author(self) -> tuple[str, str]:
        """Return `(username, noreply_email)` from connected GitHub account when available."""
        name, email, _uid = self._resolve_github_identity()
        return name, email

    def _ensure_git_identity(self, repo_path: Path) -> bool:
        name, email = git_client.get_git_user_identity(repo_path)
        if name and email:
            return True

        gh_name, gh_email = self._resolve_github_author()
        if gh_name and gh_email:
            # Automatically satisfy git identity during commit via `-c user.name=... -c user.email=...`
            return True

        # Even if disconnected, git_client.resolve_commit_identity_args falls back safely,
        # so let the user commit seamlessly without blocking terminals or prompts.
        return True

    def _maybe_fork_external_repo_before_push(
        self,
        repo_path: Path,
        commit_message: str = "",
        selected_files: list[str] | None = None,
        version_tag: str = "",
    ) -> bool:
        """If `origin` is a GitHub repo we lack push permission on, offer to fork & push.

        Returns True if the push was handled/aborted here (caller should stop normal push).
        """
        remote_info = git_client.get_remote_info(repo_path)
        if not (remote_info.is_github and remote_info.owner and remote_info.repository):
            return False

        gh_status = self.github_service.get_connection_status()
        if not (gh_status.is_connected and gh_status.username):
            return False

        meta = self._current_repo_meta
        if (
            meta is None
            or meta.owner.lower() != remote_info.owner.lower()
            or meta.name.lower() != remote_info.repository.lower()
        ):
            meta = self.github_service.get_repository_metadata(
                remote_info.owner, remote_info.repository
            )
            if meta is not None:
                self._current_repo_meta = meta

        if meta is not None and not meta.can_push and meta.owner.lower() != gh_status.username.lower():
            reply = QMessageBox.question(
                self,
                "Fork Repository to Push?",
                f"You don't have push access to {remote_info.owner}/{remote_info.repository}.\n\n"
                f"Fork it to your GitHub account (@{gh_status.username}) and push your changes there?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply == QMessageBox.StandardButton.Yes:
                self._start_fork_and_push(
                    repo_path,
                    remote_info.owner,
                    remote_info.repository,
                    commit_message=commit_message,
                    selected_files=selected_files,
                    version_tag=version_tag,
                )
            return True
        return False

    def _on_primary_action_clicked(self) -> None:
        if not self._current_repo_path or self._is_operating:
            return

        if not self._check_git_installation():
            QMessageBox.warning(
                self,
                "Git Not Installed",
                "Git is required to commit and push. Please install Git for Windows first.",
            )
            return

        record = self._get_current_record()
        repo_path = self._current_repo_path
        exists_dir, is_git, has_corrupt_git, diag_msg = self._resolve_repo_health(repo_path, record)
        if not exists_dir or has_corrupt_git:
            QMessageBox.warning(self, "Repository Unavailable", diag_msg)
            return

        if is_git:
            try:
                changes = git_client.get_changed_files(repo_path)
                unpushed = git_client.get_unpushed_count(repo_path)
                remote_info = git_client.get_remote_info(repo_path)
            except (GitError, OSError) as exc:
                QMessageBox.warning(self, "Repository Inspection Failed", str(exc))
                return

            if not remote_info.url:
                QMessageBox.information(
                    self,
                    "GitHub Destination Required",
                    "No GitHub repository destination is connected to this project.\n\nPlease select, publish, or connect a destination repository.",
                )
                self._on_connect_repo_clicked()
                return

            if len(changes) > 0:
                msg = self.commit_msg_input.text().strip()
                selected_files = self._get_selected_files()
                tag_name = self.tag_input.text().strip()

                if not msg:
                    QMessageBox.warning(self, "Message Required", "Please enter a commit message.")
                    return
                if not selected_files:
                    QMessageBox.warning(self, "Files Required", "Please select at least one file to commit.")
                    return
                if not self._ensure_git_identity(repo_path):
                    return
                if self._maybe_fork_external_repo_before_push(
                    repo_path, commit_message=msg, selected_files=selected_files, version_tag=tag_name
                ):
                    return

                if self.settings.confirm_commit_push:
                    dialog = CommitPushDialog(
                        repo_path=repo_path,
                        github_service=self.github_service,
                        files=selected_files,
                        version_tag=tag_name,
                        parent=self,
                    )
                    dialog.message_input.setText(msg)
                    dialog.reconnect_github_requested.connect(self.show_account_settings)
                    self._active_modal_count += 1
                    try:
                        res = dialog.exec()
                    finally:
                        self._active_modal_count = max(0, self._active_modal_count - 1)
                        self.operation_finished.emit()
                    if res == CommitPushDialog.DialogCode.Accepted:
                        self.commit_msg_input.clear()
                        self.tag_input.clear()
                        self._refresh_selected_repo_details()
                    return

                self._start_direct_commit_and_push(repo_path, msg, selected_files, tag_name)

            elif unpushed > 0:
                if self._maybe_fork_external_repo_before_push(repo_path):
                    return
                self._start_direct_push(repo_path)

        else:
            remote_url = record.remote_url if record else ""
            if not remote_url:
                QMessageBox.information(
                    self,
                    "GitHub Destination Required",
                    "No GitHub repository destination is connected for this project.\n\nPlease connect or publish to a GitHub repository.",
                )
                self._on_connect_repo_clicked()
                return

            msg = self.commit_msg_input.text().strip()
            selected_files = self._get_selected_files()

            if not msg:
                QMessageBox.warning(self, "Message Required", "Please enter a commit message.")
                return
            if not selected_files:
                QMessageBox.warning(self, "Files Required", "Please select at least one file to push.")
                return

            self._start_non_git_push(repo_path, msg, selected_files, remote_url)

    def _start_direct_commit_and_push(
        self,
        repo_path: Path,
        message: str,
        selected_files: list[str],
        version_tag: str = "",
    ) -> None:
        preflight = git_client.perform_preflight(repo_path)
        if not preflight.is_ready:
            QMessageBox.warning(
                self,
                "Preflight Check Blocked",
                f"Cannot proceed with Commit & Push:\n\n{preflight.blocker_reason}",
            )
            return

        if (preflight.sensitive_warnings or preflight.large_file_warnings) and self.settings.warn_risky_operations:
            warnings_parts: list[str] = []
            if preflight.sensitive_warnings:
                warnings_parts.append("Sensitive file(s):\n• " + "\n• ".join(preflight.sensitive_warnings))
            if preflight.large_file_warnings:
                warnings_parts.append("Large file(s) > 50 MB:\n• " + "\n• ".join(preflight.large_file_warnings))
            reply = QMessageBox.question(
                self,
                "Safety Warning",
                "\n\n".join(warnings_parts) + "\n\nDo you want to proceed?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        t = get_current_tokens()
        self._last_direct_commit_args = (message, list(selected_files), version_tag)
        self._is_operating = True
        self.retry_push_btn.setVisible(False)
        self.pull_retry_btn.setVisible(False)
        self.fork_push_inline_btn.setVisible(False)
        self.reconnect_gh_inline_btn.setVisible(False)
        self.commit_push_btn.setEnabled(False)
        self.commit_push_btn.setText("⏳ Committing && Pushing...")
        self.repo_progress_bar.setVisible(True)
        self.repo_status_banner.setVisible(True)
        self.repo_status_banner.setText("Creating local commit...")
        self.repo_status_banner.setStyleSheet(
            f"color: {t.accent_text}; background-color: {t.info_bg}; padding: 6px 10px; border-radius: 4px;"
        )

        author_name, author_email, github_user_id = self._resolve_github_identity()
        self._op_thread = QThread(self)
        self._op_worker = CommitPushWorker(
            repo_path,
            message,
            files=selected_files,
            version_tag=version_tag,
            author_name=author_name,
            author_email=author_email,
            github_user_id=github_user_id,
        )
        self._op_worker.moveToThread(self._thread if hasattr(self, "_thread") and False else self._op_thread)

        self._op_thread.started.connect(self._op_worker.run)
        self._op_worker.progress_status.connect(self.repo_status_banner.setText)
        self._op_worker.finished.connect(
            lambda ok, sha, err: self._handle_direct_commit_push_finished(repo_path, ok, sha, err)
        )

        self._op_thread.start()

    def _handle_direct_commit_push_finished(
        self,
        repo_path: Path,
        success: bool,
        commit_hash: str,
        error_msg: str,
    ) -> None:
        err_type = getattr(self._op_worker, "last_error_type", "") if self._op_worker else ""
        last_exc = getattr(self._op_worker, "last_exception", None) if self._op_worker else None
        if self._op_thread:
            self._op_thread.quit()
            self._op_thread.wait()

        self._end_operation()
        self._last_committed_sha = commit_hash
        t = get_current_tokens()

        if success:
            short_sha = commit_hash[:7] if commit_hash else "HEAD"
            self.commit_msg_input.clear()
            self.tag_input.clear()
            self.retry_push_btn.setVisible(False)
            self.pull_retry_btn.setVisible(False)
            self.fork_push_inline_btn.setVisible(False)
            self.reconnect_gh_inline_btn.setVisible(False)
            self.repo_status_banner.setText(f"✓ Pushed commit <code>{short_sha}</code> to GitHub successfully.")
            self.repo_status_banner.setStyleSheet(
                f"color: {t.success}; background-color: {t.success_bg}; padding: 6px 10px; border-radius: 4px;"
            )
            self.open_gh_btn.setVisible(True)
            self._refresh_selected_repo_details()
        elif commit_hash:
            safe_err = redact_secrets(error_msg)
            short_sha = commit_hash[:7]
            self.commit_msg_input.clear()
            self.tag_input.clear()
            self.repo_status_banner.setText(
                f"✓ Commit <code>{short_sha}</code> saved locally, but push failed: {safe_err}"
            )
            self.repo_status_banner.setStyleSheet(
                f"color: {t.warning}; background-color: {t.warning_bg}; padding: 6px 10px; border-radius: 4px;"
            )
            is_nff = err_type == "non_fast_forward" or "newer commits" in safe_err.lower() or "non-fast-forward" in safe_err.lower()
            is_perm = err_type == "permission_denied" or "do not have write permission" in safe_err.lower()
            self.retry_push_btn.setVisible(True)
            self.pull_retry_btn.setVisible(is_nff)
            self.fork_push_inline_btn.setVisible(is_perm)
            self.reconnect_gh_inline_btn.setVisible(True)
            self._refresh_selected_repo_details()
            if is_nff:
                ans = QMessageBox.question(
                    self,
                    "Remote Has Newer Commits",
                    f"Your work was committed locally ({short_sha}), but GitHub has newer commits.\n\n"
                    "Update / Pull remote changes safely (--rebase --autostash) and retry push now?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                )
                if ans == QMessageBox.StandardButton.Yes:
                    self._on_pull_and_retry_inline()
            elif is_perm:
                self._offer_fork_after_permission_error(repo_path)
            else:
                diag = git_client.diagnose_git_failure(last_exc or safe_err, repo_path=repo_path)
                if diag.kind in ("workflow_scope", "auth", "dubious_ownership"):
                    dlg = GitErrorRecoveryDialog("Push Failed (Local Commit Safe)", diag, repo_path, parent=self)
                    if dlg.exec() == QDialog.DialogCode.Accepted:
                        if dlg.chosen_action == "reconnect":
                            self.show_account_settings()
                        elif dlg.chosen_action == "retry":
                            self._start_direct_push(repo_path)
                        elif dlg.chosen_action == "pull_retry":
                            self._on_pull_and_retry_inline()
                else:
                    QMessageBox.warning(
                        self,
                        "Push Failed (Commit Safe)",
                        f"Your work was committed locally (commit {short_sha}), but could not be pushed to GitHub.\n\n"
                        f"Reason: {safe_err}\n\n"
                        "Click 'Retry Push' to push without creating a duplicate commit, or 'Reconnect GitHub' to fix auth.",
                    )
        else:
            last_msg, last_files, last_tag = getattr(
                self, "_last_direct_commit_args", ("", [], "")
            )
            diag = git_client.diagnose_git_failure(
                last_exc or error_msg,
                repo_path=repo_path,
                selected_files=last_files,
            )
            safe_err = redact_secrets(diag.headline)
            self.repo_status_banner.setText(f"✗ Commit failed: {safe_err}")
            self.repo_status_banner.setStyleSheet(
                f"color: {t.danger}; background-color: {t.bg_card}; padding: 6px 10px; border-radius: 4px;"
            )
            dlg = GitErrorRecoveryDialog("Commit Failed", diag, repo_path, parent=self)
            res = dlg.exec()
            self._refresh_selected_repo_details()
            if res == QDialog.DialogCode.Accepted and last_msg:
                if dlg.chosen_action == "trust_folder":
                    git_client.add_safe_directory(repo_path)
                    self._refresh_selected_repo_details()
                    self._start_direct_commit_and_push(repo_path, last_msg, last_files, last_tag)
                elif dlg.chosen_action == "clear_lock":
                    git_client.clear_stale_index_lock(repo_path)
                    self._start_direct_commit_and_push(repo_path, last_msg, last_files, last_tag)
                elif dlg.chosen_action == "skip_locked":
                    all_fps = [fp for _st, fp in git_client.get_changed_files(repo_path)]
                    updated = exclude_file_from_selection(last_files, all_fps, diag.target_path)
                    if updated:
                        self._start_direct_commit_and_push(repo_path, last_msg, updated, last_tag)
                elif dlg.chosen_action == "exclude_subfolder":
                    all_fps = [fp for _st, fp in git_client.get_changed_files(repo_path)]
                    updated = exclude_subfolder_from_selection(last_files, all_fps, diag.target_path)
                    if updated:
                        self._start_direct_commit_and_push(repo_path, last_msg, updated, last_tag)
                elif dlg.chosen_action == "reconnect":
                    self.show_account_settings()
                elif dlg.chosen_action == "retry":
                    self._start_direct_commit_and_push(repo_path, last_msg, last_files, last_tag)

    def _on_retry_push_inline(self) -> None:
        if self._current_repo_path and not self._is_operating:
            self._start_direct_push(self._current_repo_path)

    def _start_direct_push(self, repo_path: Path) -> None:
        t = get_current_tokens()
        self._is_operating = True
        self.retry_push_btn.setVisible(False)
        self.pull_retry_btn.setVisible(False)
        self.fork_push_inline_btn.setVisible(False)
        self.reconnect_gh_inline_btn.setVisible(False)
        self.commit_push_btn.setEnabled(False)
        self.commit_push_btn.setText("⏳ Pushing to GitHub...")
        self.repo_progress_bar.setVisible(True)
        self.repo_status_banner.setVisible(True)
        self.repo_status_banner.setText("Pushing pending commits to GitHub...")
        self.repo_status_banner.setStyleSheet(
            f"color: {t.accent_text}; background-color: {t.info_bg}; padding: 6px 10px; border-radius: 4px;"
        )

        self._op_thread = QThread(self)
        self._op_worker = RetryPushWorker(repo_path)
        self._op_worker.moveToThread(self._op_thread)

        self._op_thread.started.connect(self._op_worker.run)
        self._op_worker.finished.connect(
            lambda ok, err: self._handle_direct_push_finished(repo_path, ok, err)
        )

        self._op_thread.start()

    def _handle_direct_push_finished(self, repo_path: Path, success: bool, error_msg: str) -> None:
        err_type = getattr(self._op_worker, "last_error_type", "") if self._op_worker else ""
        if self._op_thread:
            self._op_thread.quit()
            self._op_thread.wait()

        self._end_operation()
        t = get_current_tokens()

        if success:
            self.retry_push_btn.setVisible(False)
            self.pull_retry_btn.setVisible(False)
            self.fork_push_inline_btn.setVisible(False)
            self.reconnect_gh_inline_btn.setVisible(False)
            self.repo_status_banner.setText("✓ Commits pushed to GitHub successfully.")
            self.repo_status_banner.setStyleSheet(
                f"color: {t.success}; background-color: {t.success_bg}; padding: 6px 10px; border-radius: 4px;"
            )
            self.open_gh_btn.setVisible(True)
            self._refresh_selected_repo_details()
        else:
            self.repo_status_banner.setText(f"✗ Push failed: {error_msg}")
            self.repo_status_banner.setStyleSheet(
                f"color: {t.danger}; background-color: {t.bg_card}; padding: 6px 10px; border-radius: 4px;"
            )
            is_nff = err_type == "non_fast_forward" or "newer commits" in error_msg.lower() or "non-fast-forward" in error_msg.lower()
            is_perm = err_type == "permission_denied" or "do not have write permission" in error_msg.lower()
            self.retry_push_btn.setVisible(True)
            self.pull_retry_btn.setVisible(is_nff)
            self.fork_push_inline_btn.setVisible(is_perm)
            self.reconnect_gh_inline_btn.setVisible(True)
            self._refresh_selected_repo_details()
            if is_nff:
                ans = QMessageBox.question(
                    self,
                    "Remote Has Newer Commits",
                    "The remote repository has newer commits not present locally.\n\n"
                    "Update / Pull remote changes safely (--rebase --autostash) and retry push now?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                )
                if ans == QMessageBox.StandardButton.Yes:
                    self._on_pull_and_retry_inline()
            elif is_perm:
                self._offer_fork_after_permission_error(repo_path)
            else:
                QMessageBox.critical(self, "Push Failed", f"Failed to push commits to GitHub:\n\n{error_msg}")

    def _offer_fork_after_permission_error(self, repo_path: Path) -> None:
        remote_info = git_client.get_remote_info(repo_path)
        gh_status = self.github_service.get_connection_status()
        if remote_info.is_github and remote_info.owner and remote_info.repository and gh_status.is_connected:
            ans = QMessageBox.question(
                self,
                "Fork Repository to Push?",
                f"You don't have push access to {remote_info.owner}/{remote_info.repository}.\n\n"
                f"Fork it to your GitHub account (@{gh_status.username}) and push your changes there?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if ans == QMessageBox.StandardButton.Yes:
                self._start_fork_and_push(repo_path, remote_info.owner, remote_info.repository)
                return
        QMessageBox.warning(
            self,
            "Push Access Denied",
            "You do not have write permission on the remote repository.",
        )

    def _on_fork_and_push_inline(self) -> None:
        if not self._current_repo_path or self._is_operating:
            return
        remote_info = git_client.get_remote_info(self._current_repo_path)
        if remote_info.owner and remote_info.repository:
            self._start_fork_and_push(self._current_repo_path, remote_info.owner, remote_info.repository)

    def _start_fork_and_push(
        self,
        repo_path: Path,
        owner: str,
        repo_name: str,
        commit_message: str = "",
        selected_files: list[str] | None = None,
        version_tag: str = "",
    ) -> None:
        t = get_current_tokens()
        self._is_operating = True
        self.retry_push_btn.setVisible(False)
        self.pull_retry_btn.setVisible(False)
        self.fork_push_inline_btn.setVisible(False)
        self.commit_push_btn.setEnabled(False)
        self.repo_progress_bar.setVisible(True)
        self.repo_status_banner.setVisible(True)
        self.repo_status_banner.setText(f"Forking {owner}/{repo_name} to your GitHub account...")
        self.repo_status_banner.setStyleSheet(
            f"color: {t.accent_text}; background-color: {t.info_bg}; padding: 6px 10px; border-radius: 4px;"
        )

        author_name, author_email, github_user_id = self._resolve_github_identity()
        self._op_thread = QThread(self)
        self._op_worker = ForkAndPushWorker(
            repo_path=repo_path,
            github_service=self.github_service,
            owner=owner,
            repo_name=repo_name,
            commit_message=commit_message,
            selected_files=selected_files,
            version_tag=version_tag,
            author_name=author_name,
            author_email=author_email,
            github_user_id=github_user_id,
        )
        self._op_worker.moveToThread(self._op_thread)
        self._op_thread.started.connect(self._op_worker.run)
        self._op_worker.progress_status.connect(self.repo_status_banner.setText)
        self._op_worker.finished.connect(
            lambda ok, url, sha, msg: self._handle_fork_and_push_finished(repo_path, ok, url, sha, msg)
        )
        self._op_thread.start()

    def _handle_fork_and_push_finished(
        self,
        repo_path: Path,
        success: bool,
        fork_url: str,
        commit_sha: str,
        message: str,
    ) -> None:
        if self._op_thread:
            self._op_thread.quit()
            self._op_thread.wait()
        self._end_operation()
        t = get_current_tokens()
        if commit_sha:
            self._last_committed_sha = commit_sha

        if success:
            record = self._get_current_record()
            if record and fork_url:
                record.remote_url = fork_url
                self.state_store.save_repository(record)
            self._current_repo_meta = None
            self.commit_msg_input.clear()
            self.tag_input.clear()
            self.repo_status_banner.setText(f"✓ {message}")
            self.repo_status_banner.setStyleSheet(
                f"color: {t.success}; background-color: {t.success_bg}; padding: 6px 10px; border-radius: 4px;"
            )
            self.open_gh_btn.setVisible(True)
            self._refresh_selected_repo_details()
        else:
            self.repo_status_banner.setText(f"✗ Fork & Push failed: {message}")
            self.repo_status_banner.setStyleSheet(
                f"color: {t.danger}; background-color: {t.bg_card}; padding: 6px 10px; border-radius: 4px;"
            )
            self._refresh_selected_repo_details()
            QMessageBox.warning(self, "Fork & Push Failed", message)

    def _on_update_pull_clicked(self) -> None:
        if self._current_repo_path and not self._is_operating:
            self._start_update_pull(self._current_repo_path, push_after=False)

    def _on_pull_and_retry_inline(self) -> None:
        if self._current_repo_path and not self._is_operating:
            self._start_update_pull(self._current_repo_path, push_after=True)

    def _start_update_pull(self, repo_path: Path, push_after: bool = False) -> None:
        t = get_current_tokens()
        self._is_operating = True
        self.retry_push_btn.setVisible(False)
        self.pull_retry_btn.setVisible(False)
        self.update_pull_btn.setEnabled(False)
        self.commit_push_btn.setEnabled(False)
        self.repo_progress_bar.setVisible(True)
        self.repo_status_banner.setVisible(True)
        self.repo_status_banner.setText(
            "Pulling remote changes safely (--rebase --autostash)..."
            if not push_after
            else "Pulling remote changes and retrying push..."
        )
        self.repo_status_banner.setStyleSheet(
            f"color: {t.accent_text}; background-color: {t.info_bg}; padding: 6px 10px; border-radius: 4px;"
        )

        self._op_thread = QThread(self)
        self._op_worker = UpdatePullWorker(repo_path, remote="origin", push_after=push_after)
        self._op_worker.moveToThread(self._op_thread)
        self._op_thread.started.connect(self._op_worker.run)
        self._op_worker.finished.connect(
            lambda ok, msg: self._handle_update_pull_finished(ok, msg, push_after)
        )
        self._op_thread.start()

    def _handle_update_pull_finished(self, success: bool, message: str, push_after: bool) -> None:
        if self._op_thread:
            self._op_thread.quit()
            self._op_thread.wait()
        self._end_operation()
        self.update_pull_btn.setEnabled(True)
        t = get_current_tokens()

        if success:
            self.repo_status_banner.setText(f"✓ {message}")
            self.repo_status_banner.setStyleSheet(
                f"color: {t.success}; background-color: {t.success_bg}; padding: 6px 10px; border-radius: 4px;"
            )
            if push_after:
                self.open_gh_btn.setVisible(True)
            self._refresh_selected_repo_details()
        else:
            self.repo_status_banner.setText(f"✗ Update failed: {message}")
            self.repo_status_banner.setStyleSheet(
                f"color: {t.danger}; background-color: {t.bg_card}; padding: 6px 10px; border-radius: 4px;"
            )
            self._refresh_selected_repo_details()
            QMessageBox.warning(self, "Update / Pull Failed", message)

    def _on_sync_fork_clicked(self) -> None:
        if not self._current_repo_path or self._is_operating:
            return
        repo_path = self._current_repo_path
        remote_info = git_client.get_remote_info(repo_path)
        branch = git_client.get_current_branch(repo_path)
        t = get_current_tokens()

        self._is_operating = True
        self.sync_fork_btn.setEnabled(False)
        self.commit_push_btn.setEnabled(False)
        self.repo_progress_bar.setVisible(True)
        self.repo_status_banner.setVisible(True)
        self.repo_status_banner.setText(f"Syncing fork '{branch}' with upstream repository...")
        self.repo_status_banner.setStyleSheet(
            f"color: {t.accent_text}; background-color: {t.info_bg}; padding: 6px 10px; border-radius: 4px;"
        )

        self._op_thread = QThread(self)
        self._op_worker = SyncForkWorker(
            repo_path=repo_path,
            github_service=self.github_service,
            owner=remote_info.owner,
            repo_name=remote_info.repository,
            branch=branch,
        )
        self._op_worker.moveToThread(self._op_thread)
        self._op_thread.started.connect(self._op_worker.run)
        self._op_worker.finished.connect(self._handle_sync_fork_finished)
        self._op_thread.start()

    def _handle_sync_fork_finished(self, success: bool, message: str) -> None:
        if self._op_thread:
            self._op_thread.quit()
            self._op_thread.wait()
        self._end_operation()
        self.sync_fork_btn.setEnabled(True)
        t = get_current_tokens()

        if success:
            self.repo_status_banner.setText(f"✓ {message}")
            self.repo_status_banner.setStyleSheet(
                f"color: {t.success}; background-color: {t.success_bg}; padding: 6px 10px; border-radius: 4px;"
            )
            self._refresh_selected_repo_details()
        else:
            self.repo_status_banner.setText(f"✗ Sync Fork failed: {message}")
            self.repo_status_banner.setStyleSheet(
                f"color: {t.warning}; background-color: {t.warning_bg}; padding: 6px 10px; border-radius: 4px;"
            )
            self._refresh_selected_repo_details()
            QMessageBox.warning(self, "Sync Fork", message)

    def _on_switch_remote_https_clicked(self) -> None:
        if not self._current_repo_path:
            return
        cur_url = git_client.get_remote_url(self._current_repo_path, "origin")
        https_url = git_client.convert_ssh_to_https_url(cur_url)
        if not https_url or https_url == cur_url:
            return
        try:
            git_client.set_or_add_remote(
                self._current_repo_path, https_url, remote_name="origin", allow_overwrite=True
            )
            record = self._get_current_record()
            if record:
                record.remote_url = https_url
                self.state_store.save_repository(record)
            t = get_current_tokens()
            self.repo_status_banner.setText(f"✓ Switched remote 'origin' to HTTPS: <code>{https_url}</code>")
            self.repo_status_banner.setStyleSheet(
                f"color: {t.success}; background-color: {t.success_bg}; padding: 6px 10px; border-radius: 4px;"
            )
            self.repo_status_banner.setVisible(True)
            self._refresh_selected_repo_details()
        except GitError as e:
            QMessageBox.warning(self, "Switch Remote Failed", str(e))

    def _on_publish_to_github_clicked(self) -> None:
        if not self._current_repo_path or self._is_operating:
            return
        gh_status = self.github_service.get_connection_status()
        if not gh_status.is_connected:
            QMessageBox.information(
                self,
                "Connect GitHub First",
                "Please connect your GitHub account first before publishing this folder.",
            )
            self._on_connect_github_clicked()
            return

        repo_path = self._current_repo_path
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Publish '{repo_path.name}' to GitHub")
        dlg.resize(440, 250)
        d_layout = QVBoxLayout(dlg)
        d_layout.setSpacing(10)
        d_layout.setContentsMargins(16, 16, 16, 14)

        d_layout.addWidget(QLabel(f"Publish to GitHub account <b>@{gh_status.username}</b>:", dlg))

        name_edit = QLineEdit(repo_path.name.strip().replace(" ", "-"), dlg)
        name_edit.setPlaceholderText("Repository name")
        d_layout.addWidget(QLabel("Repository Name:", dlg))
        d_layout.addWidget(name_edit)

        msg_edit = QLineEdit(self.commit_msg_input.text().strip() or "Initial commit", dlg)
        msg_edit.setPlaceholderText("Initial commit message")
        d_layout.addWidget(QLabel("Commit Message:", dlg))
        d_layout.addWidget(msg_edit)

        vis_row = QHBoxLayout()
        rad_priv = QRadioButton("Private", dlg)
        rad_pub = QRadioButton("Public", dlg)
        rad_priv.setChecked(True)
        vis_row.addWidget(rad_priv)
        vis_row.addWidget(rad_pub)
        vis_row.addStretch()
        d_layout.addLayout(vis_row)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_b = QPushButton("Cancel", dlg)
        cancel_b.setObjectName("secondaryButton")
        cancel_b.clicked.connect(dlg.reject)
        btn_row.addWidget(cancel_b)

        pub_b = QPushButton("🚀 Publish to GitHub", dlg)
        pub_b.setObjectName("primaryButton")
        pub_b.clicked.connect(dlg.accept)
        btn_row.addWidget(pub_b)
        d_layout.addLayout(btn_row)

        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        repo_name = name_edit.text().strip()
        if not repo_name:
            return

        t = get_current_tokens()
        self._is_operating = True
        self.publish_gh_btn.setEnabled(False)
        self.commit_push_btn.setEnabled(False)
        self.repo_progress_bar.setVisible(True)
        self.repo_status_banner.setVisible(True)
        self.repo_status_banner.setText(f"Publishing '{repo_name}' to GitHub...")
        self.repo_status_banner.setStyleSheet(
            f"color: {t.accent_text}; background-color: {t.info_bg}; padding: 6px 10px; border-radius: 4px;"
        )

        author_name, author_email, github_user_id = self._resolve_github_identity()
        self._op_thread = QThread(self)
        self._op_worker = PublishRepoWorker(
            repo_path=repo_path,
            github_service=self.github_service,
            repo_name=repo_name,
            private=rad_priv.isChecked(),
            description="",
            commit_message=msg_edit.text().strip() or "Initial commit",
            selected_files=self._get_selected_files(),
            author_name=author_name,
            author_email=author_email,
            github_user_id=github_user_id,
        )
        self._op_worker.moveToThread(self._op_thread)
        self._op_thread.started.connect(self._op_worker.run)
        self._op_worker.progress_status.connect(self.repo_status_banner.setText)
        self._op_worker.finished.connect(
            lambda ok, url, sha, msg: self._handle_publish_finished(repo_path, ok, url, sha, msg)
        )
        self._op_thread.start()

    def _handle_publish_finished(
        self,
        repo_path: Path,
        success: bool,
        remote_url: str,
        commit_sha: str,
        message: str,
    ) -> None:
        if self._op_thread:
            self._op_thread.quit()
            self._op_thread.wait()
        self._end_operation()
        self.publish_gh_btn.setEnabled(True)
        t = get_current_tokens()
        if commit_sha:
            self._last_committed_sha = commit_sha

        if success:
            record = self._get_current_record()
            if record:
                record.is_git_repo = True
                if remote_url:
                    record.remote_url = remote_url
                self.state_store.save_repository(record)
            self.commit_msg_input.clear()
            self.repo_status_banner.setText(f"✓ {message}")
            self.repo_status_banner.setStyleSheet(
                f"color: {t.success}; background-color: {t.success_bg}; padding: 6px 10px; border-radius: 4px;"
            )
            self.open_gh_btn.setVisible(True)
            self._refresh_selected_repo_details()
        else:
            self.repo_status_banner.setText(f"✗ Publish failed: {message}")
            self.repo_status_banner.setStyleSheet(
                f"color: {t.danger}; background-color: {t.bg_card}; padding: 6px 10px; border-radius: 4px;"
            )
            self._refresh_selected_repo_details()
            QMessageBox.warning(self, "Publish Failed", message)

    def _start_non_git_push(
        self,
        source_path: Path,
        message: str,
        selected_files: list[str],
        remote_url: str,
    ) -> None:
        t = get_current_tokens()
        self._is_operating = True
        self.commit_push_btn.setEnabled(False)
        self.commit_push_btn.setText("⏳ Staging && Pushing to GitHub...")
        self.repo_progress_bar.setVisible(True)
        self.repo_status_banner.setVisible(True)
        self.repo_status_banner.setText("Preparing staging workspace...")
        self.repo_status_banner.setStyleSheet(
            f"color: {t.accent_text}; background-color: {t.info_bg}; padding: 6px 10px; border-radius: 4px;"
        )

        record = self._get_current_record()
        ws_id = record.workspace_id if record else ""
        author_name, author_email = self._resolve_github_author()

        self._op_thread = QThread(self)
        self._op_worker = NonGitPushWorker(
            source_path=source_path,
            selected_files=selected_files,
            remote_url=remote_url,
            message=message,
            workspace_id=ws_id,
            author_name=author_name,
            author_email=author_email,
        )
        self._op_worker.moveToThread(self._op_thread)

        self._op_thread.started.connect(self._op_worker.run)
        self._op_worker.progress_status.connect(self.repo_status_banner.setText)
        self._op_worker.finished.connect(
            lambda ok, sha, err: self._handle_non_git_push_finished(source_path, ok, sha, err)
        )

        self._op_thread.start()

    def _handle_non_git_push_finished(
        self,
        source_path: Path,
        success: bool,
        commit_hash: str,
        error_msg: str,
    ) -> None:
        _ = source_path
        if self._op_thread:
            self._op_thread.quit()
            self._op_thread.wait()

        self._end_operation()
        self._last_committed_sha = commit_hash
        t = get_current_tokens()

        if success:
            short_sha = commit_hash[:7] if commit_hash else "HEAD"
            self.commit_msg_input.clear()
            self.repo_status_banner.setText(f"✓ Pushed commit <code>{short_sha}</code> to GitHub successfully.")
            self.repo_status_banner.setStyleSheet(
                f"color: {t.success}; background-color: {t.success_bg}; padding: 6px 10px; border-radius: 4px;"
            )
            self.open_gh_btn.setVisible(True)
            self._refresh_selected_repo_details()
        else:
            self.repo_status_banner.setText(f"✗ Push failed: {error_msg}")
            self.repo_status_banner.setStyleSheet(
                f"color: {t.danger}; background-color: {t.bg_card}; padding: 6px 10px; border-radius: 4px;"
            )
            self._refresh_selected_repo_details()
            QMessageBox.critical(self, "Push Failed", f"Failed to push work to GitHub:\n\n{error_msg}")

    def _on_open_github_clicked(self) -> None:
        if not self._current_repo_path:
            return

        record = self._get_current_record()
        exists_dir, is_git, has_corrupt_git, _diag = self._resolve_repo_health(
            self._current_repo_path, record
        )
        if not exists_dir or has_corrupt_git:
            return

        if is_git:
            try:
                remote_info = git_client.get_remote_info(self._current_repo_path)
                owner, repo = remote_info.owner, remote_info.repository
            except (GitError, OSError):
                owner, repo = "", ""
        else:
            remote_url = record.remote_url if record else ""
            ok, _, owner, repo = git_client.normalize_github_url(remote_url)
            if not ok:
                owner, repo = "", ""

        if owner and repo:
            if self._last_committed_sha:
                url = f"https://github.com/{owner}/{repo}/commit/{self._last_committed_sha}"
            else:
                url = f"https://github.com/{owner}/{repo}"
            safe_open_external_url(url)

    # -----------------------------------------------------------------------
    # 2. Reminders View (ToggleSwitches + Aligned Sensitivity Slider)
    # -----------------------------------------------------------------------

    def _build_reminders_view(self) -> QWidget:
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        container = QWidget(self)
        container.setObjectName("scrollContents")
        layout = QVBoxLayout(container)
        layout.setContentsMargins(2, 0, 6, 8)
        layout.setSpacing(8)

        # Built-in Triggers (ToggleSwitch)
        triggers_group = QGroupBox("Built-in Reminder Triggers", container)
        trig_layout = QVBoxLayout(triggers_group)
        trig_layout.setSpacing(7)

        self.chk_smart_reminders = ToggleSwitch(
            "Enable smart commit reminders (monitors uncommitted risk)", container
        )
        self.chk_shutdown_reminders = ToggleSwitch(
            "Remind to preserve work before Windows shutdown or restart", container
        )
        self.chk_battery_reminders = ToggleSwitch(
            "Remind to preserve work when laptop battery is low (< 20%)", container
        )
        self.chk_recovery_notifications = ToggleSwitch(
            "Notify when automated crash recovery snapshots are created", container
        )

        trig_layout.addWidget(self.chk_smart_reminders)
        trig_layout.addWidget(self.chk_shutdown_reminders)
        trig_layout.addWidget(self.chk_battery_reminders)
        trig_layout.addWidget(self.chk_recovery_notifications)
        layout.addWidget(triggers_group)

        # Sensitivity Slider (Clean header row above, full-width slider, aligned presets below)
        sens_group = QGroupBox("Reminder Sensitivity", container)
        sens_layout = QVBoxLayout(sens_group)
        sens_layout.setSpacing(10)

        sens_header = QHBoxLayout()
        sens_left = QLabel("Reminder Cadence", container)
        sens_left.setStyleSheet("font-weight: 600;")
        sens_header.addWidget(sens_left)
        sens_header.addStretch()

        self.sens_value_label = QLabel("Balanced — ~75 lines or 45 min", container)
        sens_header.addWidget(self.sens_value_label)
        sens_layout.addLayout(sens_header)

        self.sens_slider = QSlider(Qt.Orientation.Horizontal, container)
        self.sens_slider.setRange(0, 100)
        self.sens_slider.setSingleStep(5)
        self.sens_slider.setPageStep(25)
        self.sens_slider.setTickPosition(QSlider.TickPosition.TicksBelow)
        self.sens_slider.setTickInterval(50)
        self.sens_slider.valueChanged.connect(self._on_sensitivity_slider_changed)
        sens_layout.addWidget(self.sens_slider)

        # Aligned preset row directly beneath slider: Relaxed (0%) | Balanced (50%) | Frequent (100%)
        scale_row = QHBoxLayout()
        scale_row.setContentsMargins(0, 0, 0, 0)
        scale_row.setSpacing(0)

        self._preset_buttons.clear()
        for key, txt, val in (("relaxed", "Relaxed", 0), ("balanced", "Balanced", 50), ("frequent", "Frequent", 100)):
            lbl_btn = QPushButton(txt, container)
            lbl_btn.setFixedWidth(92)
            lbl_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            lbl_btn.clicked.connect(lambda _=False, v=val: self.sens_slider.setValue(v))
            self._preset_buttons[key] = lbl_btn
            scale_row.addWidget(lbl_btn)
            if key != "frequent":
                scale_row.addStretch(1)

        sens_layout.addLayout(scale_row)
        layout.addWidget(sens_group)

        # Quiet Hours Schedule (ToggleSwitch)
        quiet_group = QGroupBox("Quiet Hours Schedule", container)
        quiet_layout = QVBoxLayout(quiet_group)
        quiet_layout.setSpacing(10)

        quiet_top = QHBoxLayout()
        self.chk_quiet_hours = ToggleSwitch(
            "Enable quiet hours (suppress reminder popups during scheduled hours)", container
        )
        self.chk_quiet_hours.toggled.connect(self._refresh_quiet_hours_indicator)
        quiet_top.addWidget(self.chk_quiet_hours, 1)

        self.quiet_status_label = QLabel("Disabled", container)
        quiet_top.addWidget(self.quiet_status_label)
        quiet_layout.addLayout(quiet_top)

        time_layout = QHBoxLayout()
        time_layout.addWidget(QLabel("Start Time:", container))
        self.time_quiet_start = QTimeEdit(container)
        self.time_quiet_start.setDisplayFormat("HH:mm")
        self.time_quiet_start.timeChanged.connect(self._refresh_quiet_hours_indicator)
        time_layout.addWidget(self.time_quiet_start)

        time_layout.addWidget(QLabel("End Time:", container))
        self.time_quiet_end = QTimeEdit(container)
        self.time_quiet_end.setDisplayFormat("HH:mm")
        self.time_quiet_end.timeChanged.connect(self._refresh_quiet_hours_indicator)
        time_layout.addWidget(self.time_quiet_end)
        time_layout.addStretch()

        quiet_layout.addLayout(time_layout)
        layout.addWidget(quiet_group)

        # Custom Triggers List (ToggleSwitch in On column)
        custom_group = QGroupBox("Custom Triggers", container)
        custom_layout = QVBoxLayout(custom_group)
        custom_layout.setSpacing(8)

        custom_btn_row = QHBoxLayout()
        add_trig_btn = QPushButton("+ Add Trigger", container)
        add_trig_btn.setObjectName("primaryButton")
        add_trig_btn.clicked.connect(self._on_add_custom_trigger)
        custom_btn_row.addWidget(add_trig_btn)

        self.edit_trig_btn = QPushButton("Edit", container)
        self.edit_trig_btn.setEnabled(False)
        self.edit_trig_btn.clicked.connect(self._on_edit_custom_trigger)
        custom_btn_row.addWidget(self.edit_trig_btn)

        self.del_trig_btn = QPushButton("Delete", container)
        self.del_trig_btn.setObjectName("dangerButton")
        self.del_trig_btn.setEnabled(False)
        self.del_trig_btn.clicked.connect(self._on_delete_custom_trigger)
        custom_btn_row.addWidget(self.del_trig_btn)
        custom_btn_row.addStretch()
        custom_layout.addLayout(custom_btn_row)

        self.custom_triggers_table = QTableWidget(0, 4, container)
        self.custom_triggers_table.setHorizontalHeaderLabels(["On", "Name", "Condition", "Message"])
        self.custom_triggers_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.custom_triggers_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.custom_triggers_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.custom_triggers_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.custom_triggers_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.custom_triggers_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.custom_triggers_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.custom_triggers_table.setMinimumHeight(140)
        self.custom_triggers_table.itemSelectionChanged.connect(self._on_custom_trigger_selection_changed)
        custom_layout.addWidget(self.custom_triggers_table)

        layout.addWidget(custom_group)

        save_btn = QPushButton("Save Reminder Preferences", container)
        save_btn.setObjectName("primaryButton")
        save_btn.clicked.connect(self._save_reminder_settings)
        layout.addWidget(save_btn)
        layout.addStretch()

        scroll.setWidget(container)
        return scroll

    def _on_sensitivity_slider_changed(self, value: int) -> None:
        label, approx_lines, time_mins = risk_engine.describe_sensitivity_level(value)
        self.sens_value_label.setText(f"{label} — ~{approx_lines} lines or {time_mins} min")
        self._update_sensitivity_preset_highlights(value)

    def _update_sensitivity_preset_highlights(self, value: int) -> None:
        t = get_current_tokens()
        active_key = "relaxed" if value <= 33 else ("balanced" if value <= 66 else "frequent")
        for key, btn in self._preset_buttons.items():
            if key == active_key:
                btn.setStyleSheet(
                    f"QPushButton {{ background-color: {t.accent}; color: {t.accent_fg}; "
                    f"border: {t.border_width}px solid {t.border_focus}; border-radius: 5px; "
                    "padding: 4px 8px; font-weight: 700; font-size: 11px; }"
                )
            else:
                btn.setStyleSheet(
                    f"QPushButton {{ background-color: {t.bg_surface}; color: {t.text_muted}; "
                    f"border: {t.border_width}px solid {t.border}; border-radius: 5px; "
                    "padding: 4px 8px; font-weight: 500; font-size: 11px; }"
                )

    def _refresh_quiet_hours_indicator(self) -> None:
        t = get_current_tokens()
        enabled = self.chk_quiet_hours.isChecked()
        start_str = self.time_quiet_start.time().toString("HH:mm")
        end_str = self.time_quiet_end.time().toString("HH:mm")

        if not enabled:
            self.quiet_status_label.setText("○ Quiet hours disabled")
            self.quiet_status_label.setStyleSheet(
                f"color: {t.text_muted}; background-color: {t.bg_surface}; "
                f"border: {t.border_width}px solid {t.border}; padding: 3px 8px; border-radius: 4px; font-size: 11px; font-weight: 600;"
            )
            return

        if start_str == end_str:
            self.quiet_status_label.setText("⚠ Start & End are equal (no window)")
            self.quiet_status_label.setStyleSheet(
                f"color: {t.warning}; background-color: {t.warning_bg}; "
                f"border: {t.border_width}px solid {t.warning}; padding: 3px 8px; border-radius: 4px; font-size: 11px; font-weight: 600;"
            )
            return

        now_local = datetime.now().astimezone()
        active = time_engine.is_in_quiet_hours(now_local, start_str, end_str)
        if active:
            self.quiet_status_label.setText(f"🌙 Quiet Hours active now (until {end_str})")
            self.quiet_status_label.setStyleSheet(
                f"color: {t.accent_text}; background-color: {t.info_bg}; "
                f"border: {t.border_width}px solid {t.border_focus}; padding: 3px 8px; border-radius: 4px; font-size: 11px; font-weight: 600;"
            )
        else:
            self.quiet_status_label.setText(f"○ Scheduled ({start_str}–{end_str}, inactive)")
            self.quiet_status_label.setStyleSheet(
                f"color: {t.success}; background-color: {t.success_bg}; "
                f"border: {t.border_width}px solid {t.success}; padding: 3px 8px; border-radius: 4px; font-size: 11px; font-weight: 600;"
            )

    def _reload_custom_triggers_table(self) -> None:
        self._custom_triggers = self.state_store.load_custom_triggers()
        self.custom_triggers_table.setRowCount(0)

        for row, trig in enumerate(self._custom_triggers):
            self.custom_triggers_table.insertRow(row)
            self.custom_triggers_table.setRowHeight(row, 34)

            cell_host = QWidget(self.custom_triggers_table)
            cell_layout = QHBoxLayout(cell_host)
            cell_layout.setContentsMargins(6, 2, 6, 2)
            cell_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
            sw = ToggleSwitch("", cell_host)
            sw.setChecked(trig.enabled)
            sw.toggled.connect(
                lambda checked, tid=trig.trigger_id: self._on_custom_trigger_toggled(tid, checked)
            )
            cell_layout.addWidget(sw)
            self.custom_triggers_table.setCellWidget(row, 0, cell_host)

            self.custom_triggers_table.setItem(row, 1, QTableWidgetItem(trig.name))

            if trig.trigger_type == CustomTriggerType.INTERVAL_UNSAVED:
                cond = f"Every {trig.threshold_value} min (unsaved changes)"
            elif trig.trigger_type == CustomTriggerType.FILE_COUNT:
                cond = f"Changed files >= {trig.threshold_value}"
            else:
                cond = f"Daily at {trig.time_of_day}"
            self.custom_triggers_table.setItem(row, 2, QTableWidgetItem(cond))
            self.custom_triggers_table.setItem(row, 3, QTableWidgetItem(trig.message or "—"))

        self._on_custom_trigger_selection_changed()

    def _on_custom_trigger_toggled(self, trigger_id: str, enabled: bool) -> None:
        for trig in self._custom_triggers:
            if trig.trigger_id == trigger_id:
                trig.enabled = enabled
                self.state_store.save_custom_trigger(trig)
                break

    def _on_custom_trigger_selection_changed(self) -> None:
        has_sel = len(self.custom_triggers_table.selectionModel().selectedRows()) > 0
        self.edit_trig_btn.setEnabled(has_sel)
        self.del_trig_btn.setEnabled(has_sel)

    def _on_add_custom_trigger(self) -> None:
        dlg = CustomTriggerDialog(parent=self)
        if dlg.exec() == CustomTriggerDialog.DialogCode.Accepted:
            trig = dlg.build_trigger()
            self.state_store.save_custom_trigger(trig)
            self._reload_custom_triggers_table()

    def _on_edit_custom_trigger(self) -> None:
        rows = self.custom_triggers_table.selectionModel().selectedRows()
        if not rows:
            return
        row = rows[0].row()
        if not (0 <= row < len(self._custom_triggers)):
            return
        dlg = CustomTriggerDialog(existing=self._custom_triggers[row], parent=self)
        if dlg.exec() == CustomTriggerDialog.DialogCode.Accepted:
            updated = dlg.build_trigger()
            self.state_store.save_custom_trigger(updated)
            self._reload_custom_triggers_table()

    def _on_delete_custom_trigger(self) -> None:
        rows = self.custom_triggers_table.selectionModel().selectedRows()
        if not rows:
            return
        row = rows[0].row()
        if not (0 <= row < len(self._custom_triggers)):
            return
        trig = self._custom_triggers[row]
        reply = QMessageBox.question(
            self,
            "Delete Trigger",
            f"Delete custom trigger '{trig.name}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.state_store.delete_custom_trigger(trig.trigger_id)
            self._reload_custom_triggers_table()

    def _save_reminder_settings(self) -> None:
        start_str = self.time_quiet_start.time().toString("HH:mm")
        end_str = self.time_quiet_end.time().toString("HH:mm")
        if self.chk_quiet_hours.isChecked() and start_str == end_str:
            QMessageBox.warning(
                self,
                "Invalid Quiet Hours",
                "Quiet Hours start and end times cannot be identical.\n"
                "Please choose distinct start and end times (e.g., 22:00 to 08:00).",
            )
            return

        self.settings.enable_smart_reminders = self.chk_smart_reminders.isChecked()
        self.settings.enable_shutdown_reminders = self.chk_shutdown_reminders.isChecked()
        self.settings.enable_battery_reminders = self.chk_battery_reminders.isChecked()
        self.settings.enable_recovery_notifications = self.chk_recovery_notifications.isChecked()

        slider_val = self.sens_slider.value()
        self.settings.reminder_sensitivity_level = slider_val
        self.settings.reminder_sensitivity = risk_engine.sensitivity_from_slider(slider_val)

        self.settings.quiet_hours_enabled = self.chk_quiet_hours.isChecked()
        self.settings.quiet_hours_start = start_str
        self.settings.quiet_hours_end = end_str

        self.state_store.save_settings(self.settings)
        self.settings_updated.emit(self.settings)
        self._refresh_quiet_hours_indicator()
        QMessageBox.information(self, "Settings Saved", "Reminder preferences have been updated.")

    # -----------------------------------------------------------------------
    # 3. Recovery View (ToggleSwitches + Recuva Add-on)
    # -----------------------------------------------------------------------

    def _build_recovery_view(self) -> QWidget:
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        container = QWidget(self)
        container.setObjectName("scrollContents")
        layout = QVBoxLayout(container)
        layout.setContentsMargins(2, 0, 6, 8)
        layout.setSpacing(12)

        config_group = QGroupBox("Crash Recovery && Temporary Snapshots", container)
        cfg_layout = QVBoxLayout(config_group)
        cfg_layout.setSpacing(10)

        self.chk_crash_recovery = ToggleSwitch("Enable automated crash recovery detection on startup", container)
        self.chk_recovery_snapshots = ToggleSwitch("Capture lightweight temporary snapshots while working", container)

        retention_layout = QHBoxLayout()
        retention_layout.addWidget(QLabel("Keep temporary recovery snapshots for:", container))
        self.spin_retention_days = QSpinBox(container)
        self.spin_retention_days.setRange(1, 90)
        self.spin_retention_days.setSuffix(" days")
        retention_layout.addWidget(self.spin_retention_days)
        retention_layout.addStretch()

        cfg_layout.addWidget(self.chk_crash_recovery)
        cfg_layout.addWidget(self.chk_recovery_snapshots)
        cfg_layout.addLayout(retention_layout)
        layout.addWidget(config_group)

        table_group = QGroupBox("Available Snapshots", container)
        tbl_layout = QVBoxLayout(table_group)
        tbl_layout.setSpacing(8)

        self.snapshot_table = QTableWidget(0, 3, container)
        self.snapshot_table.setHorizontalHeaderLabels(["Timestamp", "Repository", "Changed Files"])
        self.snapshot_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.snapshot_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.snapshot_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.snapshot_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.snapshot_table.setMinimumHeight(130)
        tbl_layout.addWidget(self.snapshot_table)

        btn_layout = QHBoxLayout()
        save_rec_btn = QPushButton("Save Recovery Preferences", container)
        save_rec_btn.setObjectName("primaryButton")
        save_rec_btn.clicked.connect(self._save_recovery_settings)
        btn_layout.addWidget(save_rec_btn)

        clean_btn = QPushButton("Purge Expired Snapshots", container)
        clean_btn.clicked.connect(self._clean_expired_snapshots)
        btn_layout.addWidget(clean_btn)
        btn_layout.addStretch()
        tbl_layout.addLayout(btn_layout)

        layout.addWidget(table_group)

        # Optional External Deep Recovery (Recuva Add-on — NO Bundling)
        recuva_group = QGroupBox("Deep File Recovery (Recuva Add-on)", container)
        rv_layout = QVBoxLayout(recuva_group)
        rv_layout.setSpacing(8)

        self.recuva_note_label = QLabel(
            "Optional external tool for recovering permanently deleted files from disk "
            "(not bundled with GitHelper; Recuva is proprietary software by Piriform / Gen Digital "
            "and requires Windows admin elevation to scan drives).",
            container,
        )
        self.recuva_note_label.setWordWrap(True)
        rv_layout.addWidget(self.recuva_note_label)

        self.recuva_status_label = QLabel("Checking Recuva installation...", container)
        self.recuva_status_label.setWordWrap(True)
        rv_layout.addWidget(self.recuva_status_label)

        rv_btn_row = QHBoxLayout()
        self.recuva_launch_btn = QPushButton("Launch Recuva", container)
        self.recuva_launch_btn.setObjectName("primaryButton")
        self.recuva_launch_btn.clicked.connect(self._on_launch_recuva_clicked)
        rv_btn_row.addWidget(self.recuva_launch_btn)

        self.recuva_get_btn = QPushButton("Get Official Recuva", container)
        self.recuva_get_btn.setObjectName("primaryButton")
        self.recuva_get_btn.clicked.connect(lambda: safe_open_external_url(recuva_helper.RECUVA_DOWNLOAD_URL))
        rv_btn_row.addWidget(self.recuva_get_btn)

        self.recuva_locate_btn = QPushButton("Locate Recuva.exe...", container)
        self.recuva_locate_btn.setObjectName("secondaryButton")
        self.recuva_locate_btn.clicked.connect(self._on_locate_recuva_clicked)
        rv_btn_row.addWidget(self.recuva_locate_btn)

        rv_btn_row.addStretch()
        rv_layout.addLayout(rv_btn_row)
        layout.addWidget(recuva_group)

        layout.addStretch()
        scroll.setWidget(container)
        return scroll

    def _refresh_snapshots_table(self) -> None:
        snapshots = self.state_store.load_all_snapshot_metadata()
        self.snapshot_table.setRowCount(0)
        for row, snap in enumerate(snapshots):
            self.snapshot_table.insertRow(row)
            ts = snap.captured_at.astimezone().strftime("%Y-%m-%d %H:%M") if snap.captured_at else "—"
            self.snapshot_table.setItem(row, 0, QTableWidgetItem(ts))
            self.snapshot_table.setItem(row, 1, QTableWidgetItem(str(snap.repo_path)))
            self.snapshot_table.setItem(row, 2, QTableWidgetItem(f"{snap.files_changed} file(s)"))

    def _refresh_recuva_status(self) -> None:
        t = get_current_tokens()
        exe_path = recuva_helper.detect_recuva_executable(self.settings.recuva_exe_path)
        if exe_path is not None:
            self.recuva_status_label.setText(f"Status: <b>Installed ✓</b> — <code>{exe_path}</code>")
            self.recuva_status_label.setStyleSheet(f"color: {t.success};")
            self.recuva_launch_btn.setVisible(True)
            self.recuva_get_btn.setVisible(False)
        else:
            self.recuva_status_label.setText(
                "Status: <b>Not installed</b> — Download from Piriform/CCleaner or locate your existing Recuva.exe."
            )
            self.recuva_status_label.setStyleSheet(f"color: {t.text_muted};")
            self.recuva_launch_btn.setVisible(False)
            self.recuva_get_btn.setVisible(True)

    def _on_launch_recuva_clicked(self) -> None:
        exe_path = recuva_helper.detect_recuva_executable(self.settings.recuva_exe_path)
        if exe_path is None:
            self._refresh_recuva_status()
            QMessageBox.warning(self, "Recuva Not Found", "Could not find Recuva.exe on this system.")
            return

        ok, err = recuva_helper.launch_recuva(exe_path)
        if not ok:
            QMessageBox.warning(self, "Could Not Launch Recuva", err)

    def _on_locate_recuva_clicked(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Locate Recuva Executable",
            str(Path("C:/Program Files") if Path("C:/Program Files").exists() else Path.home()),
            "Recuva Executable (recuva*.exe);;Windows Executables (*.exe)",
        )
        if not file_path:
            return
        self.settings.recuva_exe_path = str(Path(file_path).resolve())
        self.state_store.save_settings(self.settings)
        self._refresh_recuva_status()

    def _save_recovery_settings(self) -> None:
        self.settings.enable_crash_recovery = self.chk_crash_recovery.isChecked()
        self.settings.enable_recovery_snapshots = self.chk_recovery_snapshots.isChecked()
        self.settings.snapshot_retention_days = self.spin_retention_days.value()

        self.state_store.save_settings(self.settings)
        self.settings_updated.emit(self.settings)
        QMessageBox.information(self, "Settings Saved", "Recovery preferences have been updated.")

    def _clean_expired_snapshots(self) -> None:
        if self.snapshot_manager:
            cleaned = self.snapshot_manager.cleanup_expired_snapshots(
                max_age_days=self.settings.snapshot_retention_days
            )
            self._refresh_snapshots_table()
            QMessageBox.information(
                self,
                "Cleanup Complete",
                f"Removed {cleaned} expired snapshot(s) older than {self.settings.snapshot_retention_days} day(s).",
            )
        else:
            QMessageBox.information(self, "Cleanup Complete", "No expired snapshots to remove.")

    # -----------------------------------------------------------------------
    # 4. Settings View (3 Clean Tabs: General, Appearance, Account)
    # -----------------------------------------------------------------------

    def _build_settings_view(self) -> QWidget:
        """Construct clean 3-tab Settings surface (General, Appearance, Account)."""
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(2, 0, 0, 0)
        layout.setSpacing(10)

        self.settings_tabs = QTabWidget(self)

        # Tab 0: General (Scrollable container housing General Preferences & Software Updates)
        gen_tab = QWidget(self)
        gen_scroll = QScrollArea(gen_tab)
        gen_scroll.setWidgetResizable(True)
        gen_container = QWidget(gen_tab)
        gen_container.setObjectName("scrollContents")
        gen_tab_layout = QVBoxLayout(gen_container)
        gen_tab_layout.setContentsMargins(14, 14, 14, 14)
        gen_tab_layout.setSpacing(12)

        gen_group = QGroupBox("General Preferences", gen_container)
        gen_layout = QVBoxLayout(gen_group)
        gen_layout.setSpacing(10)

        self.chk_start_at_login = ToggleSwitch("Start GitHelper automatically on Windows login", gen_container)
        self.chk_start_at_login.toggled.connect(self._on_autostart_toggled)

        self.chk_start_minimized = ToggleSwitch("Start minimized to tray", gen_container)
        self.chk_show_notifications = ToggleSwitch("Desktop notifications for status and reminders", gen_container)
        self.chk_confirm_push = ToggleSwitch("Confirm before executing Commit & Push", gen_container)
        self.chk_warn_risky = ToggleSwitch("Warn before risky Git operations (secrets / files > 50 MB)", gen_container)
        self.chk_show_tray_dot = ToggleSwitch("Show colored status dot on tray icon", gen_container)

        gen_layout.addWidget(self.chk_start_at_login)
        gen_layout.addWidget(self.chk_start_minimized)
        gen_layout.addWidget(self.chk_show_notifications)
        gen_layout.addWidget(self.chk_confirm_push)
        gen_layout.addWidget(self.chk_warn_risky)
        gen_layout.addWidget(self.chk_show_tray_dot)
        gen_tab_layout.addWidget(gen_group)

        self.autostart_note_label = QLabel("", gen_container)
        self.autostart_note_label.setWordWrap(True)
        gen_tab_layout.addWidget(self.autostart_note_label)

        # Software Updates Card
        updates_group = QGroupBox("Software Updates", gen_container)
        up_layout = QVBoxLayout(updates_group)
        up_layout.setSpacing(10)

        up_row = QHBoxLayout()
        up_row.setSpacing(10)
        self.update_version_label = QLabel(f"Current Version: v{APP_VERSION}", updates_group)
        up_row.addWidget(self.update_version_label)

        self.update_status_label = QLabel("✓ Up to date", updates_group)
        up_row.addWidget(self.update_status_label, 1)

        self.check_updates_btn = QPushButton("Check for Updates", updates_group)
        self.check_updates_btn.setObjectName("secondaryButton")
        self.check_updates_btn.clicked.connect(self._on_check_updates_clicked)
        up_row.addWidget(self.check_updates_btn)

        self.update_now_btn = QPushButton("Update Now", updates_group)
        self.update_now_btn.setObjectName("primaryButton")
        self.update_now_btn.setVisible(False)
        self.update_now_btn.clicked.connect(self._on_update_now_clicked)
        up_row.addWidget(self.update_now_btn)
        up_layout.addLayout(up_row)

        self.chk_notify_updates = ToggleSwitch("Notify when a new update is available", updates_group)
        self.chk_notify_updates.toggled.connect(self._on_notify_updates_toggled)
        up_layout.addWidget(self.chk_notify_updates)

        self.chk_auto_update = ToggleSwitch(
            "Auto-update silently in the background when available",
            updates_group,
        )
        self.chk_auto_update.toggled.connect(self._on_auto_update_toggled)
        up_layout.addWidget(self.chk_auto_update)

        self.updates_note_label = QLabel(
            "Updates verify SHA-256 checksums against SHA256SUMS.txt and defer automatically if a commit or push is active.",
            updates_group,
        )
        self.updates_note_label.setWordWrap(True)
        up_layout.addWidget(self.updates_note_label)

        gen_tab_layout.addWidget(updates_group)

        save_gen_btn = QPushButton("Save General Settings", gen_container)
        save_gen_btn.setObjectName("primaryButton")
        save_gen_btn.clicked.connect(self._save_general_settings)
        gen_tab_layout.addWidget(save_gen_btn)
        gen_tab_layout.addStretch()

        gen_scroll.setWidget(gen_container)
        gen_outer = QVBoxLayout(gen_tab)
        gen_outer.setContentsMargins(0, 0, 0, 0)
        gen_outer.addWidget(gen_scroll)
        self.settings_tabs.addTab(gen_tab, "General")

        # Tab 1: Appearance (5 themes with live preview swatches & instant switching)
        app_tab = QWidget(self)
        app_scroll = QScrollArea(app_tab)
        app_scroll.setWidgetResizable(True)
        app_container = QWidget(app_tab)
        app_container.setObjectName("scrollContents")
        app_layout = QVBoxLayout(app_container)
        app_layout.setContentsMargins(14, 14, 14, 14)
        app_layout.setSpacing(10)

        theme_group = QGroupBox("Color Theme", app_container)
        tg_layout = QVBoxLayout(theme_group)
        tg_layout.setSpacing(8)

        self.theme_intro_label = QLabel(
            "Choose a theme. Changes apply immediately across all windows, cards, controls, and dialogs.",
            app_container,
        )
        self.theme_intro_label.setWordWrap(True)
        tg_layout.addWidget(self.theme_intro_label)

        self.theme_btn_group = QButtonGroup(self)
        self._theme_cards.clear()

        for mode in SELECTABLE_THEMES:
            tok = THEME_PALETTES[mode]
            card = QFrame(app_container)
            card.setObjectName("themeCard")
            card.setCursor(Qt.CursorShape.PointingHandCursor)
            c_layout = QHBoxLayout(card)
            c_layout.setContentsMargins(12, 10, 12, 10)
            c_layout.setSpacing(12)

            rad = QRadioButton(tok.name, card)
            rad.setStyleSheet("font-weight: 600;")
            self.theme_btn_group.addButton(rad)
            rad.toggled.connect(lambda checked, m=mode: self._on_theme_selected(m, checked))
            c_layout.addWidget(rad)

            desc_lbl = QLabel(tok.description, card)
            desc_lbl.setWordWrap(True)
            c_layout.addWidget(desc_lbl, 1)

            # Mini visual color swatches (window, card, accent, text)
            swatch_row = QHBoxLayout()
            swatch_row.setSpacing(4)
            for hex_col in (tok.bg_window, tok.bg_card, tok.accent, tok.text_primary):
                sw_box = QLabel("", card)
                sw_box.setFixedSize(16, 16)
                sw_box.setStyleSheet(
                    f"background-color: {hex_col}; border: 1px solid #64748b; border-radius: 3px;"
                )
                swatch_row.addWidget(sw_box)
            c_layout.addLayout(swatch_row)

            self._theme_cards[mode] = (card, rad)
            tg_layout.addWidget(card)

        app_layout.addWidget(theme_group)
        app_layout.addStretch()
        app_scroll.setWidget(app_container)

        app_outer = QVBoxLayout(app_tab)
        app_outer.setContentsMargins(0, 0, 0, 0)
        app_outer.addWidget(app_scroll)
        self.settings_tabs.addTab(app_tab, "Appearance")

        # Tab 2: Account (Global GitHub connection & 1-click PAT connect / clean disconnect)
        acc_tab = QWidget(self)
        acc_layout = QVBoxLayout(acc_tab)
        acc_layout.setContentsMargins(14, 14, 14, 14)
        acc_layout.setSpacing(12)

        gh_group = QGroupBox("Global GitHub Account", acc_tab)
        gh_layout = QVBoxLayout(gh_group)
        gh_layout.setSpacing(10)

        self.gh_status_pill = QLabel("● Detecting...", acc_tab)
        gh_layout.addWidget(self.gh_status_pill)

        self.gh_account_label = QLabel("Account: Not connected", acc_tab)
        gh_layout.addWidget(self.gh_account_label)

        self.gh_method_label = QLabel("Auth Method: None", acc_tab)
        gh_layout.addWidget(self.gh_method_label)

        self.gh_note_label = QLabel(
            "Your global GitHub account stays independent when switching repositories. "
            "Tokens are stored securely in Windows Credential Manager (never plaintext SQLite).",
            acc_tab,
        )
        self.gh_note_label.setWordWrap(True)
        gh_layout.addWidget(self.gh_note_label)

        gh_btn_row = QHBoxLayout()
        gh_btn_row.setSpacing(8)
        self.gh_connect_btn = QPushButton("Connect GitHub", acc_tab)
        self.gh_connect_btn.setObjectName("primaryButton")
        self.gh_connect_btn.clicked.connect(self._on_connect_github_clicked)
        gh_btn_row.addWidget(self.gh_connect_btn)

        self.gh_test_btn = QPushButton("Test Connection", acc_tab)
        self.gh_test_btn.clicked.connect(lambda: self._on_test_github_clicked(force_refresh=True))
        gh_btn_row.addWidget(self.gh_test_btn)

        self.gh_disconnect_btn = QPushButton("Disconnect", acc_tab)
        self.gh_disconnect_btn.setObjectName("dangerButton")
        self.gh_disconnect_btn.clicked.connect(self._on_disconnect_github_clicked)
        gh_btn_row.addWidget(self.gh_disconnect_btn)
        gh_btn_row.addStretch()

        gh_layout.addLayout(gh_btn_row)
        acc_layout.addWidget(gh_group)
        acc_layout.addStretch()

        self.settings_tabs.addTab(acc_tab, "Account")

        layout.addWidget(self.settings_tabs, 1)
        return page

    def _on_theme_selected(self, mode: ThemeMode, checked: bool) -> None:
        if not checked or self._loading_ui:
            return
        self.settings.theme_mode = mode
        self.state_store.save_settings(self.settings)
        apply_theme(QApplication.instance(), mode)
        self._apply_theme_colors()
        self.settings_updated.emit(self.settings)

    def _apply_theme_colors(self) -> None:
        """Apply current ThemeTokens to all dynamic inline widgets and semantic badges."""
        t = get_current_tokens()
        self.brand_label.setStyleSheet(f"color: {t.accent_text}; padding: 4px 8px;")
        self.sub_label.setStyleSheet(f"color: {t.text_muted}; font-size: 11px; padding-left: 8px; margin-bottom: 8px;")
        self.global_status_label.setStyleSheet(f"color: {t.success}; font-size: 11px; padding: 6px 8px;")
        self.header_title_label.setStyleSheet(f"color: {t.text_primary};")
        self.header_subtitle_label.setStyleSheet(f"color: {t.text_muted}; font-size: 11px;")

        self.git_missing_banner.setStyleSheet(
            f"QFrame {{ background-color: {t.warning_bg}; border: {t.border_width}px solid {t.warning}; border-radius: 6px; }}"
        )
        self.git_missing_lbl.setStyleSheet(f"color: {t.text_primary};")
        self.welcome_title.setStyleSheet(f"color: {t.accent_text};")
        self.welcome_desc.setStyleSheet(f"color: {t.text_secondary}; line-height: 1.5;")
        self.missing_folder_title.setStyleSheet(f"color: {t.warning};")
        self.missing_folder_desc.setStyleSheet(f"color: {t.text_secondary}; line-height: 1.5;")

        self.repo_info_destination.setStyleSheet(f"color: {t.accent_text}; font-weight: bold; font-size: 13px;")
        self.repo_info_path.setStyleSheet(f"color: {t.text_secondary}; font-size: 12px;")
        self.repo_info_remote.setStyleSheet(f"color: {t.text_secondary}; font-size: 12px;")
        self.repo_info_branch.setStyleSheet(f"color: {t.text_primary}; font-weight: 600; font-size: 12px;")
        self.non_git_lbl.setStyleSheet(f"color: {t.text_secondary}; font-size: 12px;")
        self.changes_count_label.setStyleSheet(f"color: {t.text_muted}; font-size: 12px;")
        self.files_empty_label.setStyleSheet(f"color: {t.text_muted}; padding: 12px 6px;")
        self.versions_info_label.setStyleSheet(f"color: {t.text_muted}; font-size: 12px;")

        self.sens_value_label.setStyleSheet(
            f"color: {t.accent_text}; background-color: {t.info_bg}; border: {t.border_width}px solid {t.border_focus}; "
            "padding: 3px 10px; border-radius: 4px; font-weight: 600;"
        )
        self._update_sensitivity_preset_highlights(self.sens_slider.value())
        self._refresh_quiet_hours_indicator()

        self.recuva_note_label.setStyleSheet(f"color: {t.text_muted}; font-size: 12px;")
        self.autostart_note_label.setStyleSheet(f"color: {t.text_muted}; font-size: 11px;")
        self.update_version_label.setStyleSheet(f"color: {t.text_primary}; font-weight: 600;")
        self.updates_note_label.setStyleSheet(f"color: {t.text_muted}; font-size: 11px;")
        self.update_banner.setStyleSheet(
            f"QFrame#updateBanner {{ background-color: {t.info_bg}; "
            f"border: {t.border_width}px solid {t.border_focus}; border-radius: 6px; }}"
        )
        self.update_banner_label.setStyleSheet(f"color: {t.text_primary}; font-weight: 600;")
        self.theme_intro_label.setStyleSheet(f"color: {t.text_muted}; font-size: 12px;")
        self.gh_account_label.setStyleSheet(f"color: {t.text_primary}; font-size: 13px;")
        self.gh_method_label.setStyleSheet(f"color: {t.text_muted}; font-size: 12px;")
        self.gh_note_label.setStyleSheet(f"color: {t.text_muted}; font-size: 11px;")

        active_mode = self.settings.theme_mode
        if active_mode == ThemeMode.SYSTEM:
            active_mode = t.mode
        for mode, (card, _rad) in self._theme_cards.items():
            if mode == active_mode:
                card.setStyleSheet(
                    f"QFrame#themeCard {{ background-color: {t.bg_card}; border: 2px solid {t.border_focus}; border-radius: 8px; }}"
                )
            else:
                card.setStyleSheet(
                    f"QFrame#themeCard {{ background-color: {t.bg_card}; border: {t.border_width}px solid {t.border}; border-radius: 8px; }}"
                )

        self._refresh_recuva_status()
        self._refresh_github_status(force_refresh=False)
        if self._current_repo_path and git_client.is_git_repository(self._current_repo_path):
            self._update_fork_badge_ui(self._current_repo_path)

    def _sync_autostart_checkbox(self) -> None:
        actual = startup_manager.is_autostart_enabled()
        self._loading_ui = True
        self.chk_start_at_login.setChecked(actual)
        self.settings.start_at_login = actual
        self._loading_ui = False

        cmd = startup_manager.get_autostart_command()
        if actual and cmd:
            self.autostart_note_label.setText(f"Startup entry active: {cmd}")
        else:
            self.autostart_note_label.setText(
                "When enabled, GitHelper.exe registers in HKCU\\...\\Run with --autostart (no scripts or console windows)."
            )

    def _on_autostart_toggled(self, checked: bool) -> None:
        if self._loading_ui:
            return

        ok = startup_manager.set_autostart_enabled(checked)
        if not ok and checked:
            self._loading_ui = True
            self.chk_start_at_login.setChecked(False)
            self._loading_ui = False
            self.settings.start_at_login = False
            self.state_store.save_settings(self.settings)
            QMessageBox.warning(
                self,
                "Executable Required for Auto-Startup",
                "Windows startup registration only registers the compiled GitHelper.exe (never Python scripts).\n\n"
                "Install or launch GitHelper.exe to enable automatic startup on Windows login.",
            )
            return

        self.settings.start_at_login = checked
        self.state_store.save_settings(self.settings)
        self._sync_autostart_checkbox()

    def is_busy(self) -> bool:
        """Return True while any Git operation thread or Commit & Push dialog is active."""
        thread_running = self._op_thread is not None and self._op_thread.isRunning()
        return bool(self._is_operating or self._active_modal_count > 0 or thread_running)

    def _end_operation(self) -> None:
        self._is_operating = False
        self.repo_progress_bar.setVisible(False)
        self.operation_finished.emit()

    def _on_notify_updates_toggled(self, checked: bool) -> None:
        if self._loading_ui:
            return
        self.settings.notify_on_updates = checked
        self.state_store.save_settings(self.settings)
        self.settings_updated.emit(self.settings)

    def _on_auto_update_toggled(self, checked: bool) -> None:
        if self._loading_ui:
            return
        self.settings.auto_update_enabled = checked
        self.state_store.save_settings(self.settings)
        self.settings_updated.emit(self.settings)

    def _on_check_updates_clicked(self) -> None:
        self.set_update_checking()
        self.check_updates_requested.emit()

    def _on_update_now_clicked(self) -> None:
        if self._latest_release is not None:
            self.open_update_dialog(self._latest_release)
        else:
            self.check_updates_requested.emit()

    def _on_update_details_clicked(self) -> None:
        if self._latest_release is not None:
            self.open_update_dialog(self._latest_release)

    def set_update_checking(self) -> None:
        """Show non-blocking Checking status in Settings -> General."""
        t = get_current_tokens()
        self.check_updates_btn.setEnabled(False)
        self.update_status_label.setText("Checking for updates...")
        self.update_status_label.setStyleSheet(f"color: {t.accent_text};")

    def set_update_status(
        self,
        release: ReleaseInfo | None,
        is_available: bool,
        status_text: str,
        is_error: bool = False,
        show_banner: bool = True,
    ) -> None:
        """Update Software Updates status badge and optional in-app banner."""
        t = get_current_tokens()
        self.check_updates_btn.setEnabled(True)
        self._latest_release = release if is_available else None
        self.update_now_btn.setVisible(is_available and release is not None)

        if is_error:
            self.update_status_label.setText(status_text)
            self.update_status_label.setStyleSheet(f"color: {t.warning};")
            self.update_banner.setVisible(False)
            return

        if is_available and release is not None:
            self.update_status_label.setText(f"Update available: v{release.version}")
            self.update_status_label.setStyleSheet(f"color: {t.accent_text}; font-weight: 600;")
            if show_banner and release.version != self.settings.skipped_update_version:
                self.update_banner_label.setText(
                    f"⬇ GitHelper v{release.version} is available (current: v{APP_VERSION})"
                )
                self.update_banner.setVisible(True)
            else:
                self.update_banner.setVisible(False)
        else:
            self.update_status_label.setText(status_text or "✓ Up to date")
            self.update_status_label.setStyleSheet(f"color: {t.success}; font-weight: 600;")
            self.update_banner.setVisible(False)

    def open_update_dialog(self, release: ReleaseInfo) -> None:
        """Open UpdateAvailableDialog modal and wire Skip / Verified Apply signals."""
        dlg = UpdateAvailableDialog(release=release, parent=self)
        dlg.skip_version_requested.connect(self._on_skip_update_version)
        dlg.apply_verified_update_requested.connect(self.apply_verified_update_requested.emit)
        dlg.exec()

    def _on_skip_update_version(self, version: str) -> None:
        self.settings.skipped_update_version = version
        self.state_store.save_settings(self.settings)
        self.update_banner.setVisible(False)
        self.settings_updated.emit(self.settings)

    def _save_general_settings(self) -> None:
        self.settings.start_at_login = self.chk_start_at_login.isChecked()
        self.settings.start_minimized = self.chk_start_minimized.isChecked()
        self.settings.show_notifications = self.chk_show_notifications.isChecked()
        self.settings.confirm_commit_push = self.chk_confirm_push.isChecked()
        self.settings.warn_risky_operations = self.chk_warn_risky.isChecked()
        self.settings.show_tray_status_dot = self.chk_show_tray_dot.isChecked()
        self.settings.notify_on_updates = self.chk_notify_updates.isChecked()
        self.settings.auto_update_enabled = self.chk_auto_update.isChecked()

        self.state_store.save_settings(self.settings)
        self.settings_updated.emit(self.settings)
        QMessageBox.information(self, "Settings Saved", "General preferences have been updated.")

    def _refresh_github_status(self, force_refresh: bool = False) -> None:
        """Update global GitHub status across Settings -> Account and top-right badge."""
        t = get_current_tokens()
        status = self.github_service.get_connection_status(force_refresh=force_refresh)
        self.account_badge.update_status(status)

        if status.is_connected and not status.has_auth_issue:
            self.gh_status_pill.setText("● Connected")
            self.gh_status_pill.setStyleSheet(
                f"color: {t.success}; font-weight: bold; background-color: {t.success_bg}; "
                f"border: {t.border_width}px solid {t.success}; padding: 4px 10px; border-radius: 4px;"
            )
            self.gh_account_label.setText(f"Account: <b>@{status.username}</b>")
            self.gh_method_label.setText(f"Auth Method: {status.auth_method}")
            self.gh_method_label.setVisible(True)
            self.gh_connect_btn.setText("Reconnect GitHub")
            self.gh_connect_btn.setVisible(True)
            self.gh_test_btn.setVisible(True)
            self.gh_test_btn.setEnabled(True)
            self.gh_disconnect_btn.setVisible(True)
            self.gh_disconnect_btn.setEnabled(True)
        elif status.has_auth_issue:
            self.gh_status_pill.setText("● Auth Issue")
            self.gh_status_pill.setStyleSheet(
                f"color: {t.warning}; font-weight: bold; background-color: {t.warning_bg}; "
                f"border: {t.border_width}px solid {t.warning}; padding: 4px 10px; border-radius: 4px;"
            )
            user_disp = f"@{status.username}" if status.username else "Unknown"
            self.gh_account_label.setText(f"Account: <b>{user_disp}</b> — {status.message}")
            self.gh_method_label.setText(f"Auth Method: {status.auth_method}")
            self.gh_method_label.setVisible(True)
            self.gh_connect_btn.setText("Reconnect GitHub")
            self.gh_connect_btn.setVisible(True)
            self.gh_test_btn.setVisible(True)
            self.gh_test_btn.setEnabled(True)
            self.gh_disconnect_btn.setVisible(True)
            self.gh_disconnect_btn.setEnabled(True)
        else:
            self.gh_status_pill.setText("● Disconnected")
            self.gh_status_pill.setStyleSheet(
                f"color: {t.text_muted}; font-weight: bold; background-color: {t.bg_surface}; "
                f"border: {t.border_width}px solid {t.border}; padding: 4px 10px; border-radius: 4px;"
            )
            self.gh_account_label.setText("Account: Not connected")
            self.gh_method_label.setText("")
            self.gh_method_label.setVisible(False)
            self.gh_connect_btn.setText("Connect GitHub")
            self.gh_connect_btn.setVisible(True)
            self.gh_test_btn.setVisible(False)
            self.gh_disconnect_btn.setVisible(False)

    def _on_connect_github_clicked(self) -> None:
        """Open GitHub PAT creation page and 1-click ConnectGitHubDialog simultaneously."""
        dlg = ConnectGitHubDialog(self.github_service, open_browser=True, parent=self)
        if dlg.exec() == ConnectGitHubDialog.DialogCode.Accepted:
            self.settings = self.state_store.load_settings()
            self._refresh_github_status(force_refresh=True)

    def _on_test_github_clicked(self, force_refresh: bool = True) -> None:
        self._refresh_github_status(force_refresh=force_refresh)
        status = self.github_service.get_connection_status(force_refresh=False)
        if status.is_connected and not status.has_auth_issue:
            QMessageBox.information(
                self,
                "Connection OK",
                f"GitHub connection is active and valid.\n\nAccount: @{status.username}\nMethod: {status.auth_method}",
            )
        elif status.has_auth_issue:
            QMessageBox.warning(
                self,
                "Authentication Issue",
                f"GitHub authentication needs attention:\n\n{status.message}",
            )
        else:
            QMessageBox.warning(
                self,
                "Not Connected",
                "GitHub is currently disconnected. Click 'Connect GitHub' to sign in.",
            )

    def _on_disconnect_github_clicked(self) -> None:
        """Disconnect GitHub account, clear cached credentials, and immediately update all UI."""
        reply = QMessageBox.question(
            self,
            "Disconnect GitHub",
            "Are you sure you want to disconnect your GitHub account?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.github_service.disconnect()
            self.settings = self.state_store.load_settings()
            self._refresh_github_status(force_refresh=True)
            self._refresh_selected_repo_details()

    # -----------------------------------------------------------------------
    # Data Reload & Synchronization
    # -----------------------------------------------------------------------

    def reload_data(self) -> None:
        """Reload all repositories, custom triggers, snapshots, and settings from database."""
        self.settings = self.state_store.load_settings()
        self._repositories = self.state_store.load_repositories()

        self._loading_ui = True
        actual_autostart = (
            startup_manager.is_autostart_enabled()
            if startup_manager.get_autostart_command()
            else self.settings.start_at_login
        )
        self.chk_start_at_login.setChecked(actual_autostart)
        self.chk_start_minimized.setChecked(self.settings.start_minimized)
        self.chk_show_notifications.setChecked(self.settings.show_notifications)
        self.chk_confirm_push.setChecked(self.settings.confirm_commit_push)
        self.chk_warn_risky.setChecked(self.settings.warn_risky_operations)
        self.chk_show_tray_dot.setChecked(self.settings.show_tray_status_dot)
        self.chk_notify_updates.setChecked(self.settings.notify_on_updates)
        self.chk_auto_update.setChecked(self.settings.auto_update_enabled)

        # Sync Appearance theme radio selection
        resolved_mode = (
            get_current_tokens().mode
            if self.settings.theme_mode == ThemeMode.SYSTEM
            else self.settings.theme_mode
        )
        if resolved_mode in self._theme_cards:
            self._theme_cards[resolved_mode][1].setChecked(True)
        else:
            self._theme_cards[ThemeMode.DARK][1].setChecked(True)

        self.chk_smart_reminders.setChecked(self.settings.enable_smart_reminders)
        self.chk_shutdown_reminders.setChecked(self.settings.enable_shutdown_reminders)
        self.chk_battery_reminders.setChecked(self.settings.enable_battery_reminders)
        self.chk_recovery_notifications.setChecked(self.settings.enable_recovery_notifications)

        self.sens_slider.setValue(self.settings.reminder_sensitivity_level)
        self._on_sensitivity_slider_changed(self.settings.reminder_sensitivity_level)

        self.chk_quiet_hours.setChecked(self.settings.quiet_hours_enabled)
        qt_start = QTime.fromString(self.settings.quiet_hours_start, "HH:mm")
        qt_end = QTime.fromString(self.settings.quiet_hours_end, "HH:mm")
        self.time_quiet_start.setTime(qt_start if qt_start.isValid() else QTime(22, 0))
        self.time_quiet_end.setTime(qt_end if qt_end.isValid() else QTime(8, 0))
        self._refresh_quiet_hours_indicator()

        self.chk_crash_recovery.setChecked(self.settings.enable_crash_recovery)
        self.chk_recovery_snapshots.setChecked(self.settings.enable_recovery_snapshots)
        self.spin_retention_days.setValue(self.settings.snapshot_retention_days)
        self._loading_ui = False

        self.repo_combo.blockSignals(True)
        self.repo_combo.clear()
        for i, repo in enumerate(self._repositories):
            self.repo_combo.addItem(f"{repo.display_name} ({_elide_middle(str(repo.path), 36)})", repo.path)
            self.repo_combo.setItemData(i, str(repo.path), Qt.ItemDataRole.ToolTipRole)
        self.repo_combo.blockSignals(False)

        if self._repositories:
            self._current_repo_path = self._repositories[0].path
            self.repo_combo.setCurrentIndex(0)
        else:
            self._current_repo_path = None

        self._reload_custom_triggers_table()
        self._refresh_snapshots_table()
        self._refresh_recuva_status()
        self._refresh_selected_repo_details()
        self._apply_theme_colors()

    def update_repositories(self, repos: list[RepositoryRecord]) -> None:
        self._repositories = repos
        prev_path = self._current_repo_path

        self.repo_combo.blockSignals(True)
        self.repo_combo.clear()
        selected_idx = 0
        for i, repo in enumerate(self._repositories):
            self.repo_combo.addItem(f"{repo.display_name} ({_elide_middle(str(repo.path), 36)})", repo.path)
            self.repo_combo.setItemData(i, str(repo.path), Qt.ItemDataRole.ToolTipRole)
            if prev_path and repo.path == prev_path:
                selected_idx = i
        self.repo_combo.blockSignals(False)

        if self._repositories:
            self.repo_combo.setCurrentIndex(selected_idx)
            self._current_repo_path = self._repositories[selected_idx].path
        else:
            self._current_repo_path = None

        self._refresh_selected_repo_details()

    def closeEvent(self, event: QCloseEvent) -> None:
        event.ignore()
        self.hide()
