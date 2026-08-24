"""Main Window for GitHelper.

Provides the primary desktop user interface with dedicated, independent sections:
1. 📁 Repositories: Repository selection, metadata, changed files checkable list, commit & push
2. 🔔 Reminders: Smart reminders, sensitivity presets, quiet hours
3. 🛡️ Recovery: Crash recovery, automated temporary snapshots, snapshot management
4. ⚙️ Settings: General preferences and Global GitHub Account connectivity (DR-001 - DR-008).
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QCloseEvent, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from githelper.diagnostics.logger import get_logger
from githelper.domain.models import (
    AppSettings,
    ReminderSensitivity,
    RepositoryRecord,
)
from githelper.git_integration import git_client
from githelper.ui.dialogs.commit_push_dialog import CommitPushDialog
from githelper.ui.icon_generator import get_githelper_icon

if TYPE_CHECKING:
    from githelper.git_integration.github_service import GitHubService
    from githelper.persistence.state_store import StateStore
    from githelper.snapshot.snapshot_manager import SnapshotManager

logger = get_logger(__name__)


class MainWindow(QMainWindow):
    """Main GitHelper desktop application window."""

    settings_updated = Signal(AppSettings)
    add_repository_requested = Signal(Path)
    remove_repository_requested = Signal(Path)
    monitoring_pause_toggled = Signal(bool)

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

        self.setWindowTitle("GitHelper")
        self.setWindowIcon(get_githelper_icon(32))
        self.resize(840, 600)
        self.setMinimumSize(750, 520)

        self._setup_ui()
        self.reload_data()

    def _setup_ui(self) -> None:
        """Construct the sidebar navigation and content stack."""
        central_widget = QWidget(self)
        self.setCentralWidget(central_widget)

        root_layout = QHBoxLayout(central_widget)
        root_layout.setContentsMargins(12, 12, 12, 12)
        root_layout.setSpacing(12)

        # -----------------------------------------------------------------------
        # Left Sidebar Navigation
        # -----------------------------------------------------------------------
        sidebar_frame = QFrame(self)
        sidebar_frame.setObjectName("sidebarFrame")
        sidebar_frame.setFixedWidth(190)
        sidebar_layout = QVBoxLayout(sidebar_frame)
        sidebar_layout.setContentsMargins(8, 12, 8, 12)
        sidebar_layout.setSpacing(6)

        # Brand Header
        brand_label = QLabel("GitHelper", self)
        brand_font = QFont()
        brand_font.setPointSize(14)
        brand_font.setBold(True)
        brand_label.setFont(brand_font)
        brand_label.setStyleSheet("color: #38bdf8; padding: 4px 8px;")
        sidebar_layout.addWidget(brand_label)

        sub_label = QLabel("Safe Git Assistant", self)
        sub_label.setStyleSheet("color: #94a3b8; font-size: 11px; padding-left: 8px; margin-bottom: 8px;")
        sidebar_layout.addWidget(sub_label)

        # Nav List
        self.nav_list = QListWidget(self)
        self.nav_list.addItem("📁  Repositories")
        self.nav_list.addItem("🔔  Reminders")
        self.nav_list.addItem("🛡️  Recovery")
        self.nav_list.addItem("⚙️  Settings")
        self.nav_list.currentRowChanged.connect(self._on_nav_changed)
        sidebar_layout.addWidget(self.nav_list)

        # Status Footer
        self.global_status_label = QLabel("● Ready", self)
        self.global_status_label.setStyleSheet("color: #22c55e; font-size: 11px; padding: 6px 8px;")
        sidebar_layout.addWidget(self.global_status_label)

        root_layout.addWidget(sidebar_frame)

        # -----------------------------------------------------------------------
        # Right Stacked Content Views
        # -----------------------------------------------------------------------
        self.content_stack = QStackedWidget(self)

        # 1. Repositories View
        self.repo_view = self._build_repositories_view()
        self.content_stack.addWidget(self.repo_view)

        # 2. Reminders View
        self.reminders_view = self._build_reminders_view()
        self.content_stack.addWidget(self.reminders_view)

        # 3. Recovery View
        self.recovery_view = self._build_recovery_view()
        self.content_stack.addWidget(self.recovery_view)

        # 4. Settings View
        self.settings_view = self._build_settings_view()
        self.content_stack.addWidget(self.settings_view)

        root_layout.addWidget(self.content_stack, 1)

        # Select first nav item by default
        self.nav_list.setCurrentRow(0)

    # ---------------------------------------------------------------------------
    # Navigation & Section Switching
    # ---------------------------------------------------------------------------

    def _on_nav_changed(self, index: int) -> None:
        """Switch stacked content view."""
        self.content_stack.setCurrentIndex(index)
        if index == 0:
            self._refresh_selected_repo_details()
        elif index == 3:
            self._refresh_github_status()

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

    # ---------------------------------------------------------------------------
    # 1. Repositories View
    # ---------------------------------------------------------------------------

    def _build_repositories_view(self) -> QWidget:
        """Construct the primary Repositories management and Commit & Push view."""
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(8, 0, 0, 0)
        layout.setSpacing(10)

        # Top Bar: Repo Selector & Add/Remove actions
        top_bar = QHBoxLayout()
        top_bar.setSpacing(8)

        lbl = QLabel("Repository:", self)
        lbl.setStyleSheet("font-weight: bold;")
        top_bar.addWidget(lbl)

        self.repo_combo = QComboBox(self)
        self.repo_combo.setMinimumWidth(240)
        self.repo_combo.currentIndexChanged.connect(self._on_repo_selection_changed)
        top_bar.addWidget(self.repo_combo, 1)

        add_btn = QPushButton("+ Add Repository", self)
        add_btn.clicked.connect(self._on_add_repo_clicked)
        top_bar.addWidget(add_btn)

        remove_btn = QPushButton("Remove", self)
        remove_btn.clicked.connect(self._on_remove_repo_clicked)
        top_bar.addWidget(remove_btn)

        refresh_btn = QPushButton("Refresh", self)
        refresh_btn.clicked.connect(self._refresh_selected_repo_details)
        top_bar.addWidget(refresh_btn)

        layout.addLayout(top_bar)

        # Repository Details Card
        self.repo_card = QFrame(self)
        self.repo_card.setObjectName("cardFrame")
        card_layout = QVBoxLayout(self.repo_card)
        card_layout.setContentsMargins(12, 10, 12, 10)
        card_layout.setSpacing(4)

        self.repo_info_path = QLabel("Path: —", self)
        self.repo_info_branch = QLabel("Branch: —", self)
        self.repo_info_destination = QLabel("Destination: —", self)
        self.repo_info_unpushed = QLabel("Unpushed Commits: —", self)

        self.repo_info_path.setStyleSheet("color: #94a3b8;")
        self.repo_info_branch.setStyleSheet("font-weight: 600; color: #f8fafc;")
        self.repo_info_destination.setStyleSheet("color: #38bdf8;")
        self.repo_info_unpushed.setStyleSheet("color: #f59e0b;")

        card_layout.addWidget(self.repo_info_path)
        card_layout.addWidget(self.repo_info_branch)
        card_layout.addWidget(self.repo_info_destination)
        card_layout.addWidget(self.repo_info_unpushed)
        layout.addWidget(self.repo_card)

        # Changed Files Group with Checkable List
        files_group = QGroupBox("Changed Files", self)
        files_layout = QVBoxLayout(files_group)
        files_layout.setContentsMargins(10, 12, 10, 10)
        files_layout.setSpacing(6)

        files_top_bar = QHBoxLayout()
        self.changes_count_label = QLabel("0 files modified", self)
        self.changes_count_label.setStyleSheet("color: #94a3b8; font-size: 12px;")
        files_top_bar.addWidget(self.changes_count_label)
        files_top_bar.addStretch()

        select_all_btn = QPushButton("Select All", self)
        select_all_btn.setFixedHeight(24)
        select_all_btn.clicked.connect(lambda: self._set_all_files_checked(True))
        files_top_bar.addWidget(select_all_btn)

        deselect_all_btn = QPushButton("Deselect All", self)
        deselect_all_btn.setFixedHeight(24)
        deselect_all_btn.clicked.connect(lambda: self._set_all_files_checked(False))
        files_top_bar.addWidget(deselect_all_btn)

        files_layout.addLayout(files_top_bar)

        self.files_list = QListWidget(self)
        self.files_list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.files_list.itemChanged.connect(self._on_file_check_changed)
        files_layout.addWidget(self.files_list)

        layout.addWidget(files_group, 1)

        # Commit Message & Primary Commit & Push Button
        action_bar = QHBoxLayout()
        action_bar.setSpacing(8)

        self.commit_msg_input = QLineEdit(self)
        self.commit_msg_input.setPlaceholderText("Enter commit message describing your changes...")
        self.commit_msg_input.textChanged.connect(self._validate_commit_action)
        action_bar.addWidget(self.commit_msg_input, 1)

        self.commit_push_btn = QPushButton("🚀 Commit & Push", self)
        self.commit_push_btn.setObjectName("primaryButton")
        self.commit_push_btn.setFixedHeight(34)
        self.commit_push_btn.setEnabled(False)
        self.commit_push_btn.clicked.connect(self._on_commit_push_clicked)
        action_bar.addWidget(self.commit_push_btn)

        layout.addLayout(action_bar)
        return page

    def _on_repo_selection_changed(self, index: int) -> None:
        """Handle repository dropdown selection change."""
        if index < 0 or index >= len(self._repositories):
            self._current_repo_path = None
        else:
            self._current_repo_path = self._repositories[index].path
        self._refresh_selected_repo_details()

    def _refresh_selected_repo_details(self) -> None:
        """Refresh branch, remote, and changed files for the selected repository."""
        if not self._current_repo_path or not self._current_repo_path.exists():
            self.repo_info_path.setText("Path: —")
            self.repo_info_branch.setText("Branch: —")
            self.repo_info_destination.setText("Destination: —")
            self.repo_info_unpushed.setText("Unpushed Commits: —")
            self.files_list.clear()
            self.changes_count_label.setText("No repository selected")
            self.commit_push_btn.setEnabled(False)
            return

        repo_path = self._current_repo_path
        self.repo_info_path.setText(f"Path: {repo_path}")

        # Git metadata
        try:
            branch = git_client.get_current_branch(repo_path)
            self.repo_info_branch.setText(f"Branch: {branch}")

            remote_info = git_client.get_remote_info(repo_path)
            if remote_info.url:
                dest = f"{remote_info.provider} → {remote_info.display_name} ({branch})"
                self.repo_info_destination.setText(f"Destination: {dest}")
            else:
                self.repo_info_destination.setText("Destination: No remote configured")

            unpushed = git_client.get_unpushed_count(repo_path)
            if unpushed > 0:
                self.repo_info_unpushed.setText(f"Unpushed Commits: ● {unpushed} commit{'s' if unpushed != 1 else ''} pending push")
                self.repo_info_unpushed.setStyleSheet("color: #f59e0b; font-weight: bold;")
            else:
                self.repo_info_unpushed.setText("Unpushed Commits: ✓ Up to date")
                self.repo_info_unpushed.setStyleSheet("color: #22c55e;")

            # Changed files
            changes = git_client.get_changed_files(repo_path)
            self.files_list.clear()

            if not changes:
                self.changes_count_label.setText("✓ Working tree is clean")
                item = QListWidgetItem("Working tree is clean. No uncommitted changes.")
                item.setFlags(Qt.ItemFlag.NoItemFlags)
                self.files_list.addItem(item)
            else:
                self.changes_count_label.setText(f"{len(changes)} changed file{'s' if len(changes) != 1 else ''}")
                for status, filepath in changes:
                    item_text = f"[{status}]  {filepath}"
                    item = QListWidgetItem(item_text)
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    item.setCheckState(Qt.CheckState.Checked)
                    item.setData(Qt.ItemDataRole.UserRole, filepath)
                    self.files_list.addItem(item)

        except Exception as e:
            logger.error(f"Failed to inspect repo {repo_path}: {e}")
            self.changes_count_label.setText(f"Error inspecting repository: {e}")

        self._validate_commit_action()

    def _set_all_files_checked(self, checked: bool) -> None:
        """Check or uncheck all files in the changed files list."""
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for i in range(self.files_list.count()):
            item = self.files_list.item(i)
            if item and item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                item.setCheckState(state)
        self._validate_commit_action()

    def _on_file_check_changed(self, item: QListWidgetItem) -> None:
        """Re-validate commit action when file checkbox is toggled."""
        self._validate_commit_action()

    def _get_selected_files(self) -> list[str]:
        """Return list of relative filepaths checked in the file list."""
        selected: list[str] = []
        for i in range(self.files_list.count()):
            item = self.files_list.item(i)
            if item and item.checkState() == Qt.CheckState.Checked:
                fp = item.data(Qt.ItemDataRole.UserRole)
                if fp:
                    selected.append(str(fp))
        return selected

    def _validate_commit_action(self) -> None:
        """Enable commit button only when message and files are valid."""
        msg = self.commit_msg_input.text().strip()
        selected_files = self._get_selected_files()
        has_repo = self._current_repo_path is not None and self._current_repo_path.exists()
        self.commit_push_btn.setEnabled(bool(has_repo and msg and selected_files))

    def _on_add_repo_clicked(self) -> None:
        """Browse folder and add as monitored repository."""
        folder = QFileDialog.getExistingDirectory(self, "Select Git Repository Directory")
        if not folder:
            return

        path = Path(folder).resolve()
        if not git_client.is_git_repository(path):
            QMessageBox.warning(
                self,
                "Invalid Repository",
                f"The selected folder is not a valid Git repository:\n{path}\n\nPlease select a folder containing a .git directory.",
            )
            return

        self.add_repository_requested.emit(path)

    def _on_remove_repo_clicked(self) -> None:
        """Remove currently selected repository from monitoring."""
        if not self._current_repo_path:
            return

        reply = QMessageBox.question(
            self,
            "Remove Repository",
            f"Stop monitoring '{self._current_repo_path.name}'?\n\nThis will NOT delete any local files or git history.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.remove_repository_requested.emit(self._current_repo_path)

    def _on_commit_push_clicked(self) -> None:
        """Launch safety preflight and execute Commit & Push."""
        if not self._current_repo_path:
            return

        msg = self.commit_msg_input.text().strip()
        selected_files = self._get_selected_files()

        # Open Preflight Review Dialog
        dialog = CommitPushDialog(
            repo_path=self._current_repo_path,
            github_service=self.github_service,
            files=selected_files,
            parent=self,
        )
        if msg:
            dialog.message_input.setText(msg)

        result = dialog.exec()
        if result == CommitPushDialog.DialogCode.Accepted:
            # Clear commit message input on success
            self.commit_msg_input.clear()
            self._refresh_selected_repo_details()

    # ---------------------------------------------------------------------------
    # 2. Reminders View
    # ---------------------------------------------------------------------------

    def _build_reminders_view(self) -> QWidget:
        """Construct the Reminders configuration section."""
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(8, 0, 0, 0)
        layout.setSpacing(12)

        # Reminder Triggers
        triggers_group = QGroupBox("Reminder Triggers", self)
        trig_layout = QVBoxLayout(triggers_group)
        trig_layout.setSpacing(8)

        self.chk_smart_reminders = QCheckBox("Enable smart commit reminders (monitors uncommitted risk)", self)
        self.chk_shutdown_reminders = QCheckBox("Remind to preserve work before Windows shutdown or restart", self)
        self.chk_battery_reminders = QCheckBox("Remind to preserve work when laptop battery is low (< 20%)", self)
        self.chk_recovery_notifications = QCheckBox("Notify when automated crash recovery snapshots are created", self)

        trig_layout.addWidget(self.chk_smart_reminders)
        trig_layout.addWidget(self.chk_shutdown_reminders)
        trig_layout.addWidget(self.chk_battery_reminders)
        trig_layout.addWidget(self.chk_recovery_notifications)
        layout.addWidget(triggers_group)

        # Sensitivity Presets
        sens_group = QGroupBox("Reminder Sensitivity", self)
        sens_layout = QVBoxLayout(sens_group)
        sens_layout.setSpacing(6)

        self.rad_relaxed = QRadioButton("Relaxed — Fewer reminders, only for large changes (>150 lines or >3 hours)", self)
        self.rad_balanced = QRadioButton("Balanced (Recommended) — Standard cadence (~75 lines or >1.5 hours)", self)
        self.rad_frequent = QRadioButton("Frequent — Active reminders (~30 lines or >45 minutes)", self)

        sens_layout.addWidget(self.rad_relaxed)
        sens_layout.addWidget(self.rad_balanced)
        sens_layout.addWidget(self.rad_frequent)
        layout.addWidget(sens_group)

        # Quiet Hours Schedule
        quiet_group = QGroupBox("Quiet Hours Schedule", self)
        quiet_layout = QVBoxLayout(quiet_group)
        quiet_layout.setSpacing(8)

        self.chk_quiet_hours = QCheckBox("Enable quiet hours (suppress reminder popups during scheduled hours)", self)
        quiet_layout.addWidget(self.chk_quiet_hours)

        time_layout = QHBoxLayout()
        time_layout.addWidget(QLabel("Start Time:", self))
        self.time_quiet_start = QTimeEdit(self)
        time_layout.addWidget(self.time_quiet_start)

        time_layout.addWidget(QLabel("End Time:", self))
        self.time_quiet_end = QTimeEdit(self)
        time_layout.addWidget(self.time_quiet_end)
        time_layout.addStretch()

        quiet_layout.addLayout(time_layout)
        layout.addWidget(quiet_group)

        # Save Button
        save_btn = QPushButton("Save Reminder Preferences", self)
        save_btn.clicked.connect(self._save_reminder_settings)
        layout.addWidget(save_btn)
        layout.addStretch()

        return page

    def _save_reminder_settings(self) -> None:
        """Persist updated reminder settings."""
        self.settings.enable_smart_reminders = self.chk_smart_reminders.isChecked()
        self.settings.enable_shutdown_reminders = self.chk_shutdown_reminders.isChecked()
        self.settings.enable_battery_reminders = self.chk_battery_reminders.isChecked()
        self.settings.enable_recovery_notifications = self.chk_recovery_notifications.isChecked()

        if self.rad_relaxed.isChecked():
            self.settings.reminder_sensitivity = ReminderSensitivity.RELAXED
        elif self.rad_frequent.isChecked():
            self.settings.reminder_sensitivity = ReminderSensitivity.FREQUENT
        else:
            self.settings.reminder_sensitivity = ReminderSensitivity.BALANCED

        self.settings.quiet_hours_enabled = self.chk_quiet_hours.isChecked()
        self.settings.quiet_hours_start = self.time_quiet_start.time().toString("HH:mm")
        self.settings.quiet_hours_end = self.time_quiet_end.time().toString("HH:mm")

        self.state_store.save_settings(self.settings)
        self.settings_updated.emit(self.settings)
        QMessageBox.information(self, "Settings Saved", "Reminder preferences have been updated.")

    # ---------------------------------------------------------------------------
    # 3. Recovery View
    # ---------------------------------------------------------------------------

    def _build_recovery_view(self) -> QWidget:
        """Construct the Crash Recovery & Snapshots management section."""
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(8, 0, 0, 0)
        layout.setSpacing(12)

        # Config Group
        config_group = QGroupBox("Crash Recovery & Temporary Snapshots", self)
        cfg_layout = QVBoxLayout(config_group)
        cfg_layout.setSpacing(8)

        self.chk_crash_recovery = QCheckBox("Enable automated crash recovery detection on startup", self)
        self.chk_recovery_snapshots = QCheckBox("Capture lightweight temporary snapshots while working", self)

        retention_layout = QHBoxLayout()
        retention_layout.addWidget(QLabel("Keep temporary recovery snapshots for:", self))
        self.spin_retention_days = QSpinBox(self)
        self.spin_retention_days.setRange(1, 90)
        self.spin_retention_days.setSuffix(" days")
        retention_layout.addWidget(self.spin_retention_days)
        retention_layout.addStretch()

        cfg_layout.addWidget(self.chk_crash_recovery)
        cfg_layout.addWidget(self.chk_recovery_snapshots)
        cfg_layout.addLayout(retention_layout)
        layout.addWidget(config_group)

        # Snapshots Table
        table_group = QGroupBox("Available Snapshots", self)
        tbl_layout = QVBoxLayout(table_group)
        tbl_layout.setSpacing(8)

        self.snapshot_table = QTableWidget(self)
        self.snapshot_table.setColumnCount(3)
        self.snapshot_table.setHorizontalHeaderLabels(["Timestamp", "Repository", "Snapshot Type"])
        self.snapshot_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        tbl_layout.addWidget(self.snapshot_table)

        btn_layout = QHBoxLayout()
        save_rec_btn = QPushButton("Save Recovery Preferences", self)
        save_rec_btn.clicked.connect(self._save_recovery_settings)
        btn_layout.addWidget(save_rec_btn)

        clean_btn = QPushButton("Purge Expired Snapshots", self)
        clean_btn.clicked.connect(self._clean_expired_snapshots)
        btn_layout.addWidget(clean_btn)
        tbl_layout.addLayout(btn_layout)

        layout.addWidget(table_group, 1)
        return page

    def _save_recovery_settings(self) -> None:
        """Persist recovery settings."""
        self.settings.enable_crash_recovery = self.chk_crash_recovery.isChecked()
        self.settings.enable_recovery_snapshots = self.chk_recovery_snapshots.isChecked()
        self.settings.snapshot_retention_days = self.spin_retention_days.value()

        self.state_store.save_settings(self.settings)
        self.settings_updated.emit(self.settings)
        QMessageBox.information(self, "Settings Saved", "Recovery preferences have been updated.")

    def _clean_expired_snapshots(self) -> None:
        """Trigger cleanup of expired snapshots."""
        if self.snapshot_manager:
            cleaned = self.snapshot_manager.cleanup_expired_snapshots()
            QMessageBox.information(self, "Cleanup Complete", f"Removed {cleaned} expired snapshots.")
        else:
            QMessageBox.information(self, "Cleanup Complete", "No expired snapshots to remove.")

    # ---------------------------------------------------------------------------
    # 4. Settings View
    # ---------------------------------------------------------------------------

    def _build_settings_view(self) -> QWidget:
        """Construct General Preferences and Global GitHub Account section."""
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(8, 0, 0, 0)
        layout.setSpacing(12)

        # General Preferences
        gen_group = QGroupBox("General Preferences", self)
        gen_layout = QVBoxLayout(gen_group)
        gen_layout.setSpacing(8)

        self.chk_start_at_login = QCheckBox("Start GitHelper automatically on Windows login", self)
        self.chk_start_minimized = QCheckBox("Start minimized to Windows system tray", self)
        self.chk_show_notifications = QCheckBox("Show desktop notifications for status events", self)
        self.chk_confirm_push = QCheckBox("Confirm before executing Commit & Push", self)
        self.chk_warn_risky = QCheckBox("Warn before potentially risky Git operations", self)
        self.chk_show_tray_dot = QCheckBox("Show colored status dot on system tray icon", self)

        gen_layout.addWidget(self.chk_start_at_login)
        gen_layout.addWidget(self.chk_start_minimized)
        gen_layout.addWidget(self.chk_show_notifications)
        gen_layout.addWidget(self.chk_confirm_push)
        gen_layout.addWidget(self.chk_warn_risky)
        gen_layout.addWidget(self.chk_show_tray_dot)
        layout.addWidget(gen_group)

        # Global GitHub Account Section
        gh_group = QGroupBox("🐙 Global GitHub Account", self)
        gh_layout = QVBoxLayout(gh_group)
        gh_layout.setSpacing(8)

        self.gh_status_pill = QLabel("Status: Detecting...", self)
        self.gh_status_pill.setStyleSheet("font-weight: bold; padding: 4px 8px; border-radius: 4px;")
        gh_layout.addWidget(self.gh_status_pill)

        self.gh_account_label = QLabel("Account: Not connected", self)
        self.gh_account_label.setStyleSheet("color: #cbd5e1;")
        gh_layout.addWidget(self.gh_account_label)

        self.gh_method_label = QLabel("Auth Method: None", self)
        self.gh_method_label.setStyleSheet("color: #94a3b8; font-size: 11px;")
        gh_layout.addWidget(self.gh_method_label)

        gh_btn_row = QHBoxLayout()
        self.gh_connect_btn = QPushButton("Connect GitHub", self)
        self.gh_connect_btn.setObjectName("primaryButton")
        self.gh_connect_btn.clicked.connect(self._on_connect_github_clicked)
        gh_btn_row.addWidget(self.gh_connect_btn)

        self.gh_test_btn = QPushButton("Test Connection", self)
        self.gh_test_btn.clicked.connect(self._on_test_github_clicked)
        gh_btn_row.addWidget(self.gh_test_btn)

        self.gh_disconnect_btn = QPushButton("Disconnect", self)
        self.gh_disconnect_btn.setObjectName("dangerButton")
        self.gh_disconnect_btn.clicked.connect(self._on_disconnect_github_clicked)
        gh_btn_row.addWidget(self.gh_disconnect_btn)

        gh_layout.addLayout(gh_btn_row)
        layout.addWidget(gh_group)

        # Save Preferences Button
        save_gen_btn = QPushButton("Save General Settings", self)
        save_gen_btn.clicked.connect(self._save_general_settings)
        layout.addWidget(save_gen_btn)
        layout.addStretch()

        return page

    def _save_general_settings(self) -> None:
        """Persist general settings."""
        self.settings.start_at_login = self.chk_start_at_login.isChecked()
        self.settings.start_minimized = self.chk_start_minimized.isChecked()
        self.settings.show_notifications = self.chk_show_notifications.isChecked()
        self.settings.confirm_commit_push = self.chk_confirm_push.isChecked()
        self.settings.warn_risky_operations = self.chk_warn_risky.isChecked()
        self.settings.show_tray_status_dot = self.chk_show_tray_dot.isChecked()

        self.state_store.save_settings(self.settings)
        self.settings_updated.emit(self.settings)
        QMessageBox.information(self, "Settings Saved", "General preferences have been updated.")

    def _refresh_github_status(self) -> None:
        """Query and display live global GitHub status."""
        status = self.github_service.get_connection_status()
        if status.is_connected:
            self.gh_status_pill.setText("● Connected")
            self.gh_status_pill.setStyleSheet("color: #22c55e; font-weight: bold; background-color: #14532d; padding: 4px 8px; border-radius: 4px;")
            self.gh_account_label.setText(f"Account: <b>@{status.username}</b>")
            self.gh_method_label.setText(f"Authentication: {status.auth_method}")
            self.gh_connect_btn.setText("Reconnect GitHub")
            self.gh_disconnect_btn.setEnabled(True)
            self.gh_test_btn.setEnabled(True)
        else:
            self.gh_status_pill.setText("● Not Connected")
            self.gh_status_pill.setStyleSheet("color: #94a3b8; font-weight: bold; background-color: #334155; padding: 4px 8px; border-radius: 4px;")
            self.gh_account_label.setText("Account: Not connected")
            self.gh_method_label.setText("Authentication: None detected")
            self.gh_connect_btn.setText("Connect GitHub")
            self.gh_disconnect_btn.setEnabled(False)
            self.gh_test_btn.setEnabled(False)

    def _on_connect_github_clicked(self) -> None:
        """Launch browser token authorization flow."""
        self.github_service.open_browser_auth()
        from PySide6.QtWidgets import QInputDialog

        token, ok = QInputDialog.getText(
            self,
            "GitHub Authorization",
            "1. A browser window has opened to generate a personal token.\n"
            "2. Click 'Generate token' on GitHub and copy it.\n"
            "3. Paste your token here:",
            QLineEdit.EchoMode.Password,
        )

        if ok and token.strip():
            success, username, err = self.github_service.connect_with_token(token.strip())
            if success:
                QMessageBox.information(self, "GitHub Connected", f"Successfully connected to GitHub as @{username}!")
                self._refresh_github_status()
            else:
                QMessageBox.critical(self, "Connection Failed", f"Failed to connect to GitHub:\n{err}")

    def _on_test_github_clicked(self) -> None:
        """Run connectivity check against GitHub."""
        status = self.github_service.get_connection_status()
        if status.is_connected:
            QMessageBox.information(
                self,
                "Connection OK",
                f"GitHub connection is active and valid.\n\nAccount: @{status.username}\nMethod: {status.auth_method}",
            )
        else:
            QMessageBox.warning(self, "Not Connected", "GitHub is currently not connected.")

    def _on_disconnect_github_clicked(self) -> None:
        """Disconnect GitHub account."""
        reply = QMessageBox.question(
            self,
            "Disconnect GitHub",
            "Are you sure you want to disconnect your GitHub account?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.github_service.disconnect()
            self._refresh_github_status()
            QMessageBox.information(self, "Disconnected", "GitHub account disconnected.")

    # ---------------------------------------------------------------------------
    # Data Reload & Synchronization
    # ---------------------------------------------------------------------------

    def reload_data(self) -> None:
        """Reload all repositories and settings from the database store."""
        self.settings = self.state_store.load_settings()
        self._repositories = self.state_store.load_repositories()

        # Update UI Controls with persisted settings
        self.chk_start_at_login.setChecked(self.settings.start_at_login)
        self.chk_start_minimized.setChecked(self.settings.start_minimized)
        self.chk_show_notifications.setChecked(self.settings.show_notifications)
        self.chk_confirm_push.setChecked(self.settings.confirm_commit_push)
        self.chk_warn_risky.setChecked(self.settings.warn_risky_operations)
        self.chk_show_tray_dot.setChecked(self.settings.show_tray_status_dot)

        self.chk_smart_reminders.setChecked(self.settings.enable_smart_reminders)
        self.chk_shutdown_reminders.setChecked(self.settings.enable_shutdown_reminders)
        self.chk_battery_reminders.setChecked(self.settings.enable_battery_reminders)
        self.chk_recovery_notifications.setChecked(self.settings.enable_recovery_notifications)

        if self.settings.reminder_sensitivity == ReminderSensitivity.RELAXED:
            self.rad_relaxed.setChecked(True)
        elif self.settings.reminder_sensitivity == ReminderSensitivity.FREQUENT:
            self.rad_frequent.setChecked(True)
        else:
            self.rad_balanced.setChecked(True)

        self.chk_quiet_hours.setChecked(self.settings.quiet_hours_enabled)

        self.chk_crash_recovery.setChecked(self.settings.enable_crash_recovery)
        self.chk_recovery_snapshots.setChecked(self.settings.enable_recovery_snapshots)
        self.spin_retention_days.setValue(self.settings.snapshot_retention_days)

        # Repositories Dropdown
        self.repo_combo.blockSignals(True)
        self.repo_combo.clear()
        for repo in self._repositories:
            self.repo_combo.addItem(f"{repo.display_name} ({repo.path})", repo.path)
        self.repo_combo.blockSignals(False)

        if self._repositories:
            self._current_repo_path = self._repositories[0].path
            self.repo_combo.setCurrentIndex(0)
        else:
            self._current_repo_path = None

        self._refresh_selected_repo_details()
        self._refresh_github_status()

    def update_repositories(self, repos: list[RepositoryRecord]) -> None:
        """Update repository list and refresh active view."""
        self._repositories = repos
        prev_path = self._current_repo_path

        self.repo_combo.blockSignals(True)
        self.repo_combo.clear()
        selected_idx = 0
        for i, repo in enumerate(self._repositories):
            self.repo_combo.addItem(f"{repo.display_name} ({repo.path})", repo.path)
            if prev_path and repo.path == prev_path:
                selected_idx = i
        self.repo_combo.blockSignals(False)

        if self._repositories:
            self.repo_combo.setCurrentIndex(selected_idx)
            self._current_repo_path = self._repositories[selected_idx].path
        else:
            self._current_repo_path = None

        self._refresh_selected_repo_details()

    # ---------------------------------------------------------------------------
    # Window Lifecycle (Hide to tray on close)
    # ---------------------------------------------------------------------------

    def closeEvent(self, event: QCloseEvent) -> None:
        """Intercept window close: minimize/hide to system tray instead of terminating."""
        event.ignore()
        self.hide()
