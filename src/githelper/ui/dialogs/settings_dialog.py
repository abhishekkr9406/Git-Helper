"""Settings Window.

Tabbed configuration surface for application preferences, GitHub authentication,
repository management, reminder tuning, recovery, and appearance (Doc 06 §6).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QTime, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QTabWidget,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from githelper.domain.models import (
    AppSettings,
    PopupPosition,
    ReminderSensitivity,
    RepositoryRecord,
    ThemeMode,
)
from githelper.git_integration.github_service import GitHubService
from githelper.ui.widgets.repository_list_widget import RepositoryListWidget

if TYPE_CHECKING:
    from githelper.persistence.state_store import StateStore


class SettingsDialog(QDialog):
    """Configuration window providing complete user settings management."""

    settings_updated = Signal(object)  # (settings: AppSettings)
    repository_added = Signal(object)  # (path: Path)
    repository_removed = Signal(object)  # (path: Path)

    def __init__(
        self,
        state_store: StateStore,
        initial_settings: AppSettings,
        repositories: list[RepositoryRecord],
        github_service: GitHubService | None = None,
        parent: QWidget | None = None,
    ) -> None:
        """Initialize the settings dialog."""
        super().__init__(parent)

        self._state_store = state_store
        self._settings = initial_settings
        self._repositories = list(repositories)
        self._github_service = github_service or GitHubService(state_store)

        self.setWindowTitle("GitHelper — Preferences")
        self.resize(680, 520)

        self._setup_ui()
        self._load_values()
        self._refresh_github_status()

    def _setup_ui(self) -> None:
        """Construct tabbed layout."""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        self._tabs = QTabWidget(self)
        layout.addWidget(self._tabs)

        # Tab 1: Repositories
        self._repo_widget = RepositoryListWidget(self)
        self._repo_widget.repository_added.connect(self.repository_added.emit)
        self._repo_widget.repository_removed.connect(self.repository_removed.emit)
        self._tabs.addTab(self._repo_widget, "📁 Repositories")

        # Tab 2: GitHub
        self._github_tab = QWidget()
        self._setup_github_tab()
        self._tabs.addTab(self._github_tab, "🐙 GitHub")

        # Tab 3: General
        self._general_tab = QWidget()
        self._setup_general_tab()
        self._tabs.addTab(self._general_tab, "⚙️ General")

        # Tab 4: Reminders
        self._reminders_tab = QWidget()
        self._setup_reminders_tab()
        self._tabs.addTab(self._reminders_tab, "🔔 Reminders")

        # Tab 5: Recovery
        self._recovery_tab = QWidget()
        self._setup_recovery_tab()
        self._tabs.addTab(self._recovery_tab, "🛡️ Recovery")

        # Tab 6: Appearance
        self._appearance_tab = QWidget()
        self._setup_appearance_tab()
        self._tabs.addTab(self._appearance_tab, "🎨 Appearance")

        # Bottom Action Buttons
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()

        self._save_btn = QPushButton("Save Preferences", self)
        self._save_btn.clicked.connect(self._on_save)
        btn_layout.addWidget(self._save_btn)

        self._cancel_btn = QPushButton("Close", self)
        self._cancel_btn.setObjectName("secondaryButton")
        self._cancel_btn.clicked.connect(self.reject)
        btn_layout.addWidget(self._cancel_btn)

        layout.addLayout(btn_layout)

    # ---------------------------------------------------------------------------
    # Tab 2: GitHub Tab
    # ---------------------------------------------------------------------------

    def _setup_github_tab(self) -> None:
        """Configure GitHub integration tab."""
        layout = QVBoxLayout(self._github_tab)
        layout.setSpacing(14)

        status_group = QGroupBox("GitHub Connection", self._github_tab)
        s_layout = QFormLayout(status_group)
        s_layout.setSpacing(10)

        self._gh_status_pill = QLabel("● Checking...", status_group)
        self._gh_status_pill.setStyleSheet("font-weight: bold; font-size: 14px;")
        s_layout.addRow("Status:", self._gh_status_pill)

        self._gh_account_label = QLabel("None", status_group)
        s_layout.addRow("Account:", self._gh_account_label)

        self._gh_auth_method_label = QLabel("None", status_group)
        s_layout.addRow("Authentication:", self._gh_auth_method_label)

        self._gh_repo_label = QLabel("Auto-detected per repository", status_group)
        s_layout.addRow("Repository:", self._gh_repo_label)

        self._gh_details_label = QLabel("", status_group)
        self._gh_details_label.setWordWrap(True)
        s_layout.addRow("Details:", self._gh_details_label)

        layout.addWidget(status_group)

        # GitHub Action Buttons
        act_group = QGroupBox("Authentication Actions", self._github_tab)
        a_layout = QHBoxLayout(act_group)
        a_layout.setSpacing(10)

        self._gh_connect_btn = QPushButton("Connect GitHub", act_group)
        self._gh_connect_btn.clicked.connect(self._on_connect_github)
        a_layout.addWidget(self._gh_connect_btn)

        self._gh_test_btn = QPushButton("Test Connection", act_group)
        self._gh_test_btn.setObjectName("secondaryButton")
        self._gh_test_btn.clicked.connect(self._on_test_github_connection)
        a_layout.addWidget(self._gh_test_btn)

        self._gh_disconnect_btn = QPushButton("Disconnect", act_group)
        self._gh_disconnect_btn.setObjectName("dangerButton")
        self._gh_disconnect_btn.clicked.connect(self._on_disconnect_github)
        a_layout.addWidget(self._gh_disconnect_btn)

        layout.addWidget(act_group)
        layout.addStretch()

    def _refresh_github_status(self) -> None:
        """Query GitHubService and update GitHub UI elements."""
        repo_path = self._repositories[0].path if self._repositories else None
        status = self._github_service.get_connection_status(repo_path)

        if status.is_connected:
            self._gh_status_pill.setText("● Connected")
            self._gh_status_pill.setStyleSheet("color: #22c55e; font-weight: bold; font-size: 14px;")
            self._gh_account_label.setText(f"@{status.username}" if status.username else "Authenticated")
            self._gh_auth_method_label.setText(status.auth_method)
            self._gh_details_label.setText(status.message)
            self._gh_disconnect_btn.setEnabled(True)
            self._gh_connect_btn.setText("Reconnect GitHub")
        else:
            self._gh_status_pill.setText("● Not Connected")
            self._gh_status_pill.setStyleSheet("color: #94a3b8; font-weight: bold; font-size: 14px;")
            self._gh_account_label.setText("None")
            self._gh_auth_method_label.setText("None")
            self._gh_details_label.setText(status.message)
            self._gh_disconnect_btn.setEnabled(False)
            self._gh_connect_btn.setText("Connect GitHub")

    def _on_connect_github(self) -> None:
        """Trigger browser-based GitHub authorization flow."""
        self._github_service.open_browser_auth()

        token, ok = QInputDialog.getText(
            self,
            "GitHub Authorization",
            "A GitHub authorization page has been opened in your browser.\n\n"
            "Generate your personal token (pre-configured with 'repo' permissions)\n"
            "and paste it below:",
            QLineEdit.EchoMode.Password,
        )
        if ok and token.strip():
            valid, user, msg = self._github_service.connect_with_token(token.strip())
            if valid:
                QMessageBox.information(
                    self,
                    "GitHub Connected",
                    f"Successfully connected to GitHub as @{user}!",
                )
                self._refresh_github_status()
            else:
                QMessageBox.warning(
                    self,
                    "Connection Failed",
                    f"Could not connect to GitHub:\n{msg}",
                )

    def _on_test_github_connection(self) -> None:
        """Test current connection state."""
        repo_path = self._repositories[0].path if self._repositories else None
        status = self._github_service.get_connection_status(repo_path)
        if status.is_connected:
            QMessageBox.information(
                self,
                "GitHub Connection Test",
                f"Connection Successful!\n\n"
                f"Account: @{status.username}\n"
                f"Auth Method: {status.auth_method}\n"
                f"Status: {status.message}",
            )
        else:
            QMessageBox.warning(
                self,
                "GitHub Connection Test",
                f"Not connected:\n{status.message}\n\nClick 'Connect GitHub' to set up authentication.",
            )
        self._refresh_github_status()

    def _on_disconnect_github(self) -> None:
        """Disconnect GitHub credentials."""
        reply = QMessageBox.question(
            self,
            "Disconnect GitHub",
            "Are you sure you want to disconnect GitHub credentials from GitHelper?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._github_service.disconnect()
            self._refresh_github_status()

    # ---------------------------------------------------------------------------
    # Tab 3: General Tab
    # ---------------------------------------------------------------------------

    def _setup_general_tab(self) -> None:
        """Configure General preferences tab."""
        layout = QVBoxLayout(self._general_tab)
        layout.setSpacing(12)

        gen_group = QGroupBox("Application Startup & Behavior", self._general_tab)
        g_layout = QVBoxLayout(gen_group)
        g_layout.setSpacing(8)

        self._start_at_login_chk = QCheckBox("Start GitHelper with Windows")
        self._start_minimized_chk = QCheckBox("Start minimized to system tray")
        self._show_notifications_chk = QCheckBox("Show desktop notifications")
        self._confirm_commit_push_chk = QCheckBox("Confirm before Commit & Push operations")
        self._warn_risky_chk = QCheckBox("Warn before potentially risky Git operations")
        self._show_tray_dot_chk = QCheckBox("Show color-coded status dot on system tray icon")

        g_layout.addWidget(self._start_at_login_chk)
        g_layout.addWidget(self._start_minimized_chk)
        g_layout.addWidget(self._show_notifications_chk)
        g_layout.addWidget(self._confirm_commit_push_chk)
        g_layout.addWidget(self._warn_risky_chk)
        g_layout.addWidget(self._show_tray_dot_chk)

        layout.addWidget(gen_group)

        pos_group = QGroupBox("Popup Notifications Location", self._general_tab)
        p_layout = QFormLayout(pos_group)
        self._popup_pos_combo = QComboBox()
        self._popup_pos_combo.addItem("Bottom Right Corner (Near System Tray)", PopupPosition.BOTTOM_RIGHT)
        self._popup_pos_combo.addItem("Top Right Corner", PopupPosition.TOP_RIGHT)
        p_layout.addRow("Position:", self._popup_pos_combo)

        self._show_metrics_chk = QCheckBox("Display changed file count and line statistics in popup")
        p_layout.addRow("Metrics:", self._show_metrics_chk)

        layout.addWidget(pos_group)
        layout.addStretch()

    # ---------------------------------------------------------------------------
    # Tab 4: Reminders Tab
    # ---------------------------------------------------------------------------

    def _setup_reminders_tab(self) -> None:
        """Configure Reminders preferences tab."""
        layout = QVBoxLayout(self._reminders_tab)
        layout.setSpacing(12)

        triggers_group = QGroupBox("Reminder Triggers", self._reminders_tab)
        t_layout = QVBoxLayout(triggers_group)
        t_layout.setSpacing(8)

        self._enable_smart_reminders_chk = QCheckBox("Enable smart commit reminders")
        self._enable_shutdown_reminders_chk = QCheckBox("Enable shutdown/restart reminders")
        self._enable_battery_reminders_chk = QCheckBox("Enable low-battery reminders")
        self._enable_recovery_notifications_chk = QCheckBox("Enable recovery notifications")

        t_layout.addWidget(self._enable_smart_reminders_chk)
        t_layout.addWidget(self._enable_shutdown_reminders_chk)
        t_layout.addWidget(self._enable_battery_reminders_chk)
        t_layout.addWidget(self._enable_recovery_notifications_chk)

        layout.addWidget(triggers_group)

        # Sensitivity Presets Group
        group = QGroupBox("Reminder Sensitivity Preset", self._reminders_tab)
        g_layout = QVBoxLayout(group)
        g_layout.setSpacing(6)

        self._sens_group = QButtonGroup(self)
        self._sens_relaxed = QRadioButton("Relaxed (High threshold, infrequent interruptions)")
        self._sens_balanced = QRadioButton("Balanced (Recommended: optimal balance between safety and focus)")
        self._sens_frequent = QRadioButton("Frequent (Low threshold, early nudges for strict commit hygiene)")

        self._sens_group.addButton(self._sens_relaxed, 0)
        self._sens_group.addButton(self._sens_balanced, 1)
        self._sens_group.addButton(self._sens_frequent, 2)

        g_layout.addWidget(self._sens_relaxed)
        g_layout.addWidget(self._sens_balanced)
        g_layout.addWidget(self._sens_frequent)
        layout.addWidget(group)

        # Quiet Hours Group
        q_group = QGroupBox("Quiet Hours Suppression", self._reminders_tab)
        q_layout = QFormLayout(q_group)
        self._quiet_hours_chk = QCheckBox("Suppress routine reminders during quiet hours")
        q_layout.addRow("Enable:", self._quiet_hours_chk)

        time_h_layout = QHBoxLayout()
        self._quiet_start_edit = QTimeEdit()
        self._quiet_start_edit.setDisplayFormat("HH:mm")
        self._quiet_end_edit = QTimeEdit()
        self._quiet_end_edit.setDisplayFormat("HH:mm")

        time_h_layout.addWidget(QLabel("From:"))
        time_h_layout.addWidget(self._quiet_start_edit)
        time_h_layout.addWidget(QLabel("To:"))
        time_h_layout.addWidget(self._quiet_end_edit)
        time_h_layout.addStretch()

        q_layout.addRow("Schedule:", time_h_layout)
        layout.addWidget(q_group)
        layout.addStretch()

    # ---------------------------------------------------------------------------
    # Tab 5: Recovery Tab
    # ---------------------------------------------------------------------------

    def _setup_recovery_tab(self) -> None:
        """Configure Recovery preferences tab."""
        layout = QVBoxLayout(self._recovery_tab)
        layout.setSpacing(12)

        rec_group = QGroupBox("Crash Recovery & Temporary Snapshots", self._recovery_tab)
        r_layout = QVBoxLayout(rec_group)
        r_layout.setSpacing(8)

        self._enable_crash_recovery_chk = QCheckBox("Enable crash recovery detection on startup")
        self._enable_recovery_snapshots_chk = QCheckBox("Enable automated temporary recovery snapshots")

        r_layout.addWidget(self._enable_crash_recovery_chk)
        r_layout.addWidget(self._enable_recovery_snapshots_chk)
        layout.addWidget(rec_group)

        ret_group = QGroupBox("Snapshot Retention", self._recovery_tab)
        ret_layout = QFormLayout(ret_group)

        self._retention_spin = QSpinBox()
        self._retention_spin.setRange(1, 90)
        self._retention_spin.setSuffix(" days")
        ret_layout.addRow("Keep snapshots for:", self._retention_spin)

        layout.addWidget(ret_group)
        layout.addStretch()

    # ---------------------------------------------------------------------------
    # Tab 6: Appearance Tab
    # ---------------------------------------------------------------------------

    def _setup_appearance_tab(self) -> None:
        """Configure Theme appearance tab."""
        layout = QVBoxLayout(self._appearance_tab)
        layout.setSpacing(12)

        theme_group = QGroupBox("Theme Selection", self._appearance_tab)
        t_layout = QVBoxLayout(theme_group)
        t_layout.setSpacing(8)

        self._theme_group = QButtonGroup(self)
        self._theme_system = QRadioButton("System Default (Follows Windows light/dark appearance)")
        self._theme_light = QRadioButton("Light Mode (Crisp light desktop theme)")
        self._theme_dark = QRadioButton("Dark Mode (Professional dark desktop theme)")

        self._theme_group.addButton(self._theme_system, 0)
        self._theme_group.addButton(self._theme_light, 1)
        self._theme_group.addButton(self._theme_dark, 2)

        t_layout.addWidget(self._theme_system)
        t_layout.addWidget(self._theme_light)
        t_layout.addWidget(self._theme_dark)

        layout.addWidget(theme_group)
        layout.addStretch()

    # ---------------------------------------------------------------------------
    # Load & Save
    # ---------------------------------------------------------------------------

    def _load_values(self) -> None:
        """Populate controls from AppSettings."""
        # General
        self._start_at_login_chk.setChecked(self._settings.start_at_login)
        self._start_minimized_chk.setChecked(self._settings.start_minimized)
        self._show_notifications_chk.setChecked(self._settings.show_notifications)
        self._confirm_commit_push_chk.setChecked(self._settings.confirm_commit_push)
        self._warn_risky_chk.setChecked(self._settings.warn_risky_operations)
        self._show_tray_dot_chk.setChecked(self._settings.show_tray_status_dot)

        idx = self._popup_pos_combo.findData(self._settings.popup_position)
        if idx >= 0:
            self._popup_pos_combo.setCurrentIndex(idx)
        self._show_metrics_chk.setChecked(self._settings.show_metrics_in_popup)

        # Reminders
        self._enable_smart_reminders_chk.setChecked(self._settings.enable_smart_reminders)
        self._enable_shutdown_reminders_chk.setChecked(self._settings.enable_shutdown_reminders)
        self._enable_battery_reminders_chk.setChecked(self._settings.enable_battery_reminders)
        self._enable_recovery_notifications_chk.setChecked(self._settings.enable_recovery_notifications)

        if self._settings.reminder_sensitivity == ReminderSensitivity.RELAXED:
            self._sens_relaxed.setChecked(True)
        elif self._settings.reminder_sensitivity == ReminderSensitivity.FREQUENT:
            self._sens_frequent.setChecked(True)
        else:
            self._sens_balanced.setChecked(True)

        self._quiet_hours_chk.setChecked(self._settings.quiet_hours_enabled)
        try:
            sh, sm = map(int, self._settings.quiet_hours_start.split(":"))
            self._quiet_start_edit.setTime(QTime(sh, sm))
        except Exception:
            self._quiet_start_edit.setTime(QTime(20, 0))

        try:
            eh, em = map(int, self._settings.quiet_hours_end.split(":"))
            self._quiet_end_edit.setTime(QTime(eh, em))
        except Exception:
            self._quiet_end_edit.setTime(QTime(8, 0))

        # Recovery
        self._enable_crash_recovery_chk.setChecked(self._settings.enable_crash_recovery)
        self._enable_recovery_snapshots_chk.setChecked(self._settings.enable_recovery_snapshots)
        self._retention_spin.setValue(self._settings.snapshot_retention_days)

        # Appearance
        if self._settings.theme_mode == ThemeMode.LIGHT:
            self._theme_light.setChecked(True)
        elif self._settings.theme_mode == ThemeMode.DARK:
            self._theme_dark.setChecked(True)
        else:
            self._theme_system.setChecked(True)

    def _on_save(self) -> None:
        """Collect form values and emit updated settings."""
        # General
        self._settings.start_at_login = self._start_at_login_chk.isChecked()
        self._settings.start_minimized = self._start_minimized_chk.isChecked()
        self._settings.show_notifications = self._show_notifications_chk.isChecked()
        self._settings.confirm_commit_push = self._confirm_commit_push_chk.isChecked()
        self._settings.warn_risky_operations = self._warn_risky_chk.isChecked()
        self._settings.show_tray_status_dot = self._show_tray_dot_chk.isChecked()
        self._settings.popup_position = self._popup_pos_combo.currentData()
        self._settings.show_metrics_in_popup = self._show_metrics_chk.isChecked()

        # Reminders
        self._settings.enable_smart_reminders = self._enable_smart_reminders_chk.isChecked()
        self._settings.enable_shutdown_reminders = self._enable_shutdown_reminders_chk.isChecked()
        self._settings.enable_battery_reminders = self._enable_battery_reminders_chk.isChecked()
        self._settings.enable_recovery_notifications = self._enable_recovery_notifications_chk.isChecked()

        if self._sens_relaxed.isChecked():
            self._settings.reminder_sensitivity = ReminderSensitivity.RELAXED
        elif self._sens_frequent.isChecked():
            self._settings.reminder_sensitivity = ReminderSensitivity.FREQUENT
        else:
            self._settings.reminder_sensitivity = ReminderSensitivity.BALANCED

        self._settings.quiet_hours_enabled = self._quiet_hours_chk.isChecked()
        self._settings.quiet_hours_start = self._quiet_start_edit.time().toString("HH:mm")
        self._settings.quiet_hours_end = self._quiet_end_edit.time().toString("HH:mm")

        # Recovery
        self._settings.enable_crash_recovery = self._enable_crash_recovery_chk.isChecked()
        self._settings.enable_recovery_snapshots = self._enable_recovery_snapshots_chk.isChecked()
        self._settings.snapshot_retention_days = self._retention_spin.value()

        # Appearance
        if self._theme_light.isChecked():
            self._settings.theme_mode = ThemeMode.LIGHT
        elif self._theme_dark.isChecked():
            self._settings.theme_mode = ThemeMode.DARK
        else:
            self._settings.theme_mode = ThemeMode.SYSTEM

        # Persist
        self._state_store.save_settings(self._settings)
        self.settings_updated.emit(self._settings)
        self.accept()

    def set_repositories(self, repos: list[RepositoryRecord]) -> None:
        """Update repository list."""
        self._repositories = list(repos)
        self._repo_widget.set_repositories(self._repositories)
        self._refresh_github_status()
