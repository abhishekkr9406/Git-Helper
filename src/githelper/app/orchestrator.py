"""Application Layer orchestrator.

Owns the QApplication lifecycle, creates and wires all services, mediates
between UI and backend modules, and handles system signals (Doc 07 §2).
"""

from __future__ import annotations

import contextlib
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QThread, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from githelper.app.events import EventBus
from githelper.app.single_instance import SingleInstanceManager
from githelper.common.constants import APP_VERSION
from githelper.core import updater
from githelper.diagnostics.logger import get_logger
from githelper.domain import reminder_scheduler, risk_engine, time_engine
from githelper.domain.models import (
    AppSettings,
    ChangeStateSummary,
    ReminderDecision,
    RepositoryRecord,
    RepoStatus,
    RiskLevel,
    SnapshotMetadata,
)
from githelper.git_integration import git_client
from githelper.git_integration.errors import GitError
from githelper.git_integration.github_service import GitHubService
from githelper.monitor.repository_monitor import RepositoryMonitor
from githelper.persistence.state_store import StateStore
from githelper.snapshot.snapshot_manager import SnapshotManager
from githelper.stable_compare.compare_service import CompareService
from githelper.stable_compare.stable_manager import StableManager
from githelper.system_state import power_listener
from githelper.system_state.platform import startup_manager
from githelper.system_state.session_listener import SessionListener
from githelper.ui.dialogs.commit_push_dialog import CommitPushDialog
from githelper.ui.dialogs.reminder_dialog import ReminderDialog
from githelper.ui.dialogs.snapshot_recovery_dialog import SnapshotRecoveryDialog
from githelper.ui.dialogs.stable_compare_view import CompareViewDialog, StableVersionDialog
from githelper.ui.main_window import MainWindow
from githelper.ui.theme_manager import apply_theme
from githelper.ui.tray_icon import GitHelperTrayIcon

if TYPE_CHECKING:
    from collections.abc import Sequence

    from githelper.core.updater import ReleaseInfo

logger = get_logger(__name__)

_UPDATE_CHECK_INITIAL_MS = 8_000
_UPDATE_CHECK_INTERVAL_MS = 6 * 3600 * 1000  # 6 hours


class _UpdateCheckWorker(QObject):
    """Background worker querying GitHub Releases without blocking UI."""

    finished = Signal(bool, object, str, bool)  # (ok, ReleaseInfo | None, message, manual)

    def __init__(self, manual: bool = False) -> None:
        super().__init__()
        self.manual = manual

    def run(self) -> None:
        ok, release, msg = updater.fetch_latest_release()
        self.finished.emit(ok, release, msg, self.manual)


class _SilentAutoUpdateWorker(QObject):
    """Background worker downloading and SHA-256 verifying an update package."""

    finished = Signal(bool, object, object, str, str)  # (ok, release, verified_path, mode, msg)

    def __init__(self, release: ReleaseInfo) -> None:
        super().__init__()
        self.release = release

    def run(self) -> None:
        ok, verified_path, mode, msg = updater.download_and_verify_release(self.release)
        self.finished.emit(ok, self.release, verified_path, mode, msg)


def get_default_data_dir() -> Path:
    """Return standard application data directory."""
    local_app_data = os.environ.get("LOCALAPPDATA")
    base = Path(local_app_data) if local_app_data else Path.home() / "AppData" / "Local"
    app_dir = base / "GitHelper"
    app_dir.mkdir(parents=True, exist_ok=True)
    return app_dir


class Orchestrator(QObject):
    """Application coordinator wiring all services and GUI windows."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        """Initialize all services and persistent state."""
        super().__init__()

        self.app_dir = get_default_data_dir()
        self.db_path = Path(db_path) if db_path else self.app_dir / "githelper.db"

        # 1. State Store & Settings
        self.state_store = StateStore(self.db_path)
        self.settings = self.state_store.load_settings()
        self._repositories_map: dict[str, RepositoryRecord] = {
            str(r.path.resolve()): r for r in self.state_store.load_repositories()
        }

        # 2. Event Bus
        self.event_bus = EventBus()

        # 3. Stable & Compare
        self.stable_manager = StableManager(self.state_store)
        self.compare_service = CompareService(self.stable_manager)

        # 4. GitHub Service
        self.github_service = GitHubService(self.state_store)

        # 5. Snapshot Subsystem
        self.snapshot_manager = SnapshotManager(
            state_store=self.state_store,
            get_repo_state=self._get_repo_state,
            on_recovery_needed=self._handle_recovery_detected,
        )

        # 6. Monitor
        self.repository_monitor = RepositoryMonitor(on_state_changed=self._on_repo_state_changed)

        # 7. Session Listener
        self.session_listener: SessionListener | None = None

        # 8. Single Instance Manager
        self.single_instance: SingleInstanceManager | None = None

        # UI elements
        self._tray_icon: GitHelperTrayIcon | None = None
        self._main_window: MainWindow | None = None
        self._active_reminder_dialogs: dict[str, ReminderDialog] = {}
        self._latest_summaries: dict[Path, ChangeStateSummary] = {}
        self._background_tick_timer: QTimer | None = None
        self._startup_update_timer: QTimer | None = None
        self._update_check_timer: QTimer | None = None
        self._defer_update_timer: QTimer | None = None
        self._update_thread: QThread | None = None
        self._update_worker: QObject | None = None
        self._latest_release: ReleaseInfo | None = None
        self._deferred_update: tuple[ReleaseInfo, Path, str, bool] | None = None
        self._is_git_busy = False
        self._started_silent = False
        self._low_battery_notified = False
        self._is_shutting_down = False

        self._wire_events()

    def _wire_events(self) -> None:
        """Wire event bus signals to orchestrator slots."""
        self.event_bus.repo_state_changed.connect(self._process_repo_state_change)
        self.event_bus.reminder_triggered.connect(self._show_reminder_dialog)
        self.event_bus.recovery_detected.connect(self._show_recovery_dialog)
        self.event_bus.settings_changed.connect(self._apply_settings_update)
        self.event_bus.system_shutdown_detected.connect(self._handle_shutdown_signal)

    def _get_repo_state(self, repo_path: Path) -> ChangeStateSummary | None:
        """Helper for snapshot manager to query current repository status."""
        try:
            return git_client.get_status(repo_path)
        except Exception as e:
            logger.debug(f"Could not get repo state for {repo_path}: {e}")
            return None

    def _get_active_repo_paths(self) -> list[Path]:
        """Return paths of repositories currently being monitored."""
        if self.settings.monitoring_paused:
            return []
        return [r.path for r in self._repositories_map.values()]


    def run(self, argv: Sequence[str] | None = None) -> int:
        """Launch the application event loop."""
        args_list = list(argv or sys.argv)
        if "--quit" in args_list[1:]:
            SingleInstanceManager().request_quit_running_instance()
            return 0

        launched_silent = any(arg in ("--autostart", "--minimized") for arg in args_list[1:])
        self._started_silent = launched_silent

        app = QApplication.instance()
        if not isinstance(app, QApplication):
            app = QApplication(args_list)

        app.setQuitOnLastWindowClosed(False)
        app.setApplicationName("GitHelper")
        app.setApplicationDisplayName("GitHelper")
        app.setApplicationVersion(APP_VERSION)
        app.setOrganizationName("GitHelper")

        # Single Instance Check
        self.single_instance = SingleInstanceManager()
        if not self.single_instance.is_primary_instance(activate_if_running=not launched_silent):
            logger.info("Secondary instance launched. Handled single-instance check and exiting.")
            return 0

        self.single_instance.activation_requested.connect(self.show_main_window)
        self.single_instance.quit_requested.connect(self.shutdown)

        # Sync start_at_login state with actual Windows Registry entry on startup
        if os.name == "nt":
            actual_autostart = startup_manager.is_autostart_enabled()
            if self.settings.start_at_login != actual_autostart:
                self.settings.start_at_login = actual_autostart
                self.state_store.save_settings(self.settings)

        # Apply Unified Theme
        apply_theme(app, self.settings.theme_mode)

        res_dir = Path(__file__).resolve().parent.parent.parent.parent / "resources"
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            res_dir = Path(meipass) / "resources"

        ico_file = res_dir / "icons" / "githelper.ico"
        if ico_file.exists():
            app.setWindowIcon(QIcon(str(ico_file)))

        # Create Main Window
        self._main_window = MainWindow(
            state_store=self.state_store,
            github_service=self.github_service,
            snapshot_manager=self.snapshot_manager,
        )
        self._main_window.settings_updated.connect(self._apply_settings_update)
        self._main_window.add_repository_requested.connect(self.add_repository)
        self._main_window.remove_repository_requested.connect(self.remove_repository)
        self._main_window.monitoring_pause_toggled.connect(self.set_monitoring_paused)
        self._main_window.check_updates_requested.connect(lambda: self.check_for_updates(manual=True))
        self._main_window.apply_verified_update_requested.connect(
            lambda rel, path, mode: self.request_apply_update(rel, path, mode, silent=False)
        )
        self._main_window.operation_finished.connect(self._try_apply_deferred_update)

        # Create Tray Icon
        self._tray_icon = GitHelperTrayIcon()
        self._tray_icon.set_monitoring_paused(self.settings.monitoring_paused)
        self._tray_icon.set_show_status_dot(self.settings.show_tray_status_dot)
        self._tray_icon.set_repositories(list(self._repositories_map.values()))

        # Connect Tray signals
        self._tray_icon.open_main_requested.connect(self.show_main_window)
        self._tray_icon.open_section_requested.connect(self.show_section)
        self._tray_icon.open_settings_requested.connect(lambda: self.show_section("settings"))
        self._tray_icon.open_stable_requested.connect(self.show_stable_dialog)
        self._tray_icon.open_compare_requested.connect(self.show_compare_dialog)
        self._tray_icon.trigger_commit_requested.connect(self.show_commit_push_dialog)
        self._tray_icon.push_requested.connect(self.perform_push)
        self._tray_icon.check_recovery_requested.connect(self.check_recovery)
        self._tray_icon.update_available_clicked.connect(self._on_tray_update_clicked)
        self._tray_icon.pause_toggled.connect(self.set_monitoring_paused)
        self._tray_icon.exit_requested.connect(self.shutdown)

        self._tray_icon.show()

        # One-time post-update confirmation toast when launching after a verified upgrade
        if self.settings.pending_update_version:
            pending_ver = self.settings.pending_update_version
            self.settings.pending_update_version = ""
            self.state_store.save_settings(self.settings)
            if updater.normalize_version_string(pending_ver) == updater.normalize_version_string(APP_VERSION):
                self._tray_icon.show_toast_notification(
                    "GitHelper Updated",
                    f"GitHelper updated to v{APP_VERSION} — your repositories and settings are intact.",
                    GitHelperTrayIcon.MessageIcon.Information,
                    6000,
                )

        # Silent tray startup when launched with --autostart / --minimized
        if not launched_silent and not self.settings.start_minimized:
            self._main_window.show()

        if not launched_silent and self.settings.show_notifications and self.settings.start_minimized:
            self._tray_icon.showMessage(
                "GitHelper",
                "GitHelper is running in the system tray.",
                GitHelperTrayIcon.MessageIcon.Information,
                4000,
            )

        # Start background services
        self.session_listener = SessionListener(app)
        self.session_listener.register_shutdown_handler(self._on_system_shutdown)
        self.session_listener.register_sleep_handler(self._on_system_sleep)
        self.session_listener.start()

        self.snapshot_manager.perform_startup_check()
        self.repository_monitor.start()
        self.repository_monitor.update_repositories(self._get_active_repo_paths())
        self.snapshot_manager.start()
        self.snapshot_manager.update_repositories(self._get_active_repo_paths())

        # Periodic 60s timer for custom triggers and battery health reminders
        self._background_tick_timer = QTimer(self)
        self._background_tick_timer.setInterval(60_000)
        self._background_tick_timer.timeout.connect(self._on_background_tick)
        self._background_tick_timer.start()

        # Non-blocking update check 8s after launch and periodically every 6 hours
        self._startup_update_timer = QTimer(self)
        self._startup_update_timer.setSingleShot(True)
        self._startup_update_timer.setInterval(_UPDATE_CHECK_INITIAL_MS)
        self._startup_update_timer.timeout.connect(lambda: self.check_for_updates(manual=False))
        self._startup_update_timer.start()

        self._update_check_timer = QTimer(self)
        self._update_check_timer.setInterval(_UPDATE_CHECK_INTERVAL_MS)
        self._update_check_timer.timeout.connect(lambda: self.check_for_updates(manual=False))
        self._update_check_timer.start()

        logger.info("GitHelper started successfully.")
        return app.exec()

    # ---------------------------------------------------------------------------
    # Main Window & View Navigation
    # ---------------------------------------------------------------------------

    def show_main_window(self) -> None:
        """Raise and activate the Main Window."""
        if self._main_window:
            self._main_window.show()
            self._main_window.raise_()
            self._main_window.activateWindow()

    def show_section(self, section_name: str) -> None:
        """Show a specific section in the Main Window."""
        if self._main_window:
            self._main_window.show_section(section_name)

    # ---------------------------------------------------------------------------
    # Monitor & Engine Evaluation
    # ---------------------------------------------------------------------------

    def _on_repo_state_changed(self, repo_path: Path, summary: ChangeStateSummary) -> None:
        """Callback from RepositoryMonitor (on worker/watcher thread)."""
        self.event_bus.repo_state_changed.emit(repo_path, summary)

    def _process_repo_state_change(self, repo_path: Path, summary: ChangeStateSummary) -> None:
        """Process repo change summary on the Qt main GUI thread."""
        key = str(repo_path.resolve())
        repo = self._repositories_map.get(key)
        if not repo:
            return

        if self.settings.monitoring_paused:
            return

        self._latest_summaries[repo_path] = summary
        now = datetime.now(UTC)
        risk_assessment = risk_engine.evaluate(
            change_state=summary,
            sensitivity=self.settings.reminder_sensitivity,
            sensitivity_level=self.settings.reminder_sensitivity_level,
        )

        unpushed_count = 0
        with contextlib.suppress(Exception):
            unpushed_count = git_client.get_unpushed_count(repo_path)

        push_pending = unpushed_count > 0
        repo.push_pending = push_pending

        time_decision = time_engine.evaluate(
            now=now,
            last_commit_time=repo.last_commit_time,
            last_reminder_time=repo.last_reminder_time,
            snooze_until=repo.snooze_until,
            sensitivity=self.settings.reminder_sensitivity,
            quiet_hours_enabled=self.settings.quiet_hours_enabled,
            quiet_hours_start=self.settings.quiet_hours_start,
            quiet_hours_end=self.settings.quiet_hours_end,
            sensitivity_level=self.settings.reminder_sensitivity_level,
        )

        reminder_decision = reminder_scheduler.evaluate(
            risk=risk_assessment,
            time_dec=time_decision,
        )

        old_status = repo.status
        if summary.is_clean:
            repo.status = RepoStatus.IDLE
        else:
            if reminder_decision.should_show and self.settings.enable_smart_reminders:
                repo.status = RepoStatus.REMINDER
            elif risk_assessment.level == RiskLevel.HIGH:
                repo.status = RepoStatus.RISK_DETECTED
            else:
                repo.status = RepoStatus.MONITORING

        if old_status != repo.status or repo.push_pending != push_pending:
            self.state_store.save_repository(repo)
            if self._tray_icon:
                self._tray_icon.set_repositories(list(self._repositories_map.values()))

        if (
            self.settings.enable_smart_reminders
            and reminder_decision.should_show
            and old_status != RepoStatus.REMINDER
        ):
            self.event_bus.reminder_triggered.emit(repo_path, reminder_decision, summary)

    def _on_background_tick(self) -> None:
        """Periodic check for custom reminder triggers and low-battery warnings."""
        if self.settings.monitoring_paused:
            return

        now = datetime.now(UTC)

        # 1. Custom triggers (gated by quiet hours and per-trigger cooldowns)
        triggers = self.state_store.load_custom_triggers()
        if triggers:
            fired = reminder_scheduler.evaluate_custom_triggers(
                triggers=triggers,
                now=now,
                repo_summaries=self._latest_summaries,
                settings=self.settings,
            )
            for trig, target_path, message in fired:
                trig.last_triggered_at = now
                self.state_store.save_custom_trigger(trig)
                if self.settings.show_notifications and self._tray_icon:
                    self._tray_icon.show_toast_notification(
                        f"GitHelper — {trig.name}",
                        message,
                    )
                if target_path is not None:
                    summary = self._latest_summaries.get(target_path, ChangeStateSummary(is_clean=False))
                    decision = ReminderDecision(should_show=True, reason_text=message)
                    self.event_bus.reminder_triggered.emit(target_path, decision, summary)

        # 2. Low battery (< 20%) warning
        if self.settings.enable_battery_reminders:
            bat = power_listener.get_battery_state()
            if bat is not None and bat.is_critical:
                if not self._low_battery_notified:
                    self._low_battery_notified = True
                    in_quiet = (
                        self.settings.quiet_hours_enabled
                        and time_engine.is_in_quiet_hours(
                            now, self.settings.quiet_hours_start, self.settings.quiet_hours_end
                        )
                    )
                    dirty_count = sum(1 for s in self._latest_summaries.values() if not s.is_clean)
                    if dirty_count > 0 and not in_quiet and self.settings.show_notifications and self._tray_icon:
                        self._tray_icon.show_toast_notification(
                            "GitHelper — Low Battery",
                            f"Battery is at {int(bat.percent)}% and {dirty_count} repository(s) have unsaved changes. Consider committing & pushing now.",
                        )
            else:
                self._low_battery_notified = False

    # ---------------------------------------------------------------------------
    # Reminders & Dialogs
    # ---------------------------------------------------------------------------

    def snooze_repo(self, repo_path: Path, minutes: int = 15) -> None:
        """Snooze reminders for a repository."""
        self._handle_snooze(repo_path, minutes)

    def dismiss_repo(self, repo_path: Path) -> None:
        """Dismiss reminders for a repository."""
        self._handle_dismiss(repo_path)

    def dismiss_reminder(self, repo_path: Path) -> None:
        """Dismiss reminder for a repository."""
        self._handle_dismiss(repo_path)

    def _show_reminder_dialog(
        self,
        repo_path: Path,
        decision: ReminderDecision,
        summary: ChangeStateSummary,
    ) -> None:
        """Display the non-blocking commit reminder popup with Push Now action."""
        key = str(repo_path.resolve())
        if key in self._active_reminder_dialogs:
            dlg = self._active_reminder_dialogs[key]
            dlg.raise_()
            dlg.activateWindow()
            return

        # Show desktop toast notification if enabled
        if self.settings.show_notifications and self._tray_icon:
            repo_rec = self._repositories_map.get(key, None)
            display = repo_rec.display_name if repo_rec else repo_path.name
            self._tray_icon.show_toast_notification(
                "GitHelper",
                f"This repository has work ready to push — Push Now\nRepository: {display}",
            )

        dialog = ReminderDialog(
            repo_path=repo_path,
            decision=decision,
            summary=summary,
            position=self.settings.popup_position,
            show_metrics=self.settings.show_metrics_in_popup,
        )

        dialog.push_now_requested.connect(self.handle_push_now)
        dialog.commit_requested.connect(lambda p, m, push: self.show_commit_push_dialog(p))
        dialog.snooze_requested.connect(lambda p: self._handle_snooze(p, 15))
        dialog.dismiss_requested.connect(self._handle_dismiss)

        self._active_reminder_dialogs[key] = dialog
        dialog.show()

    def handle_push_now(self, repo_path: Path) -> None:
        """Execute Push Now workflow: activate window, switch repo context, show pending work."""
        key = str(repo_path.resolve())
        if key in self._active_reminder_dialogs:
            self._active_reminder_dialogs[key].close()
            self._active_reminder_dialogs.pop(key, None)

        if self._main_window:
            self._main_window.select_repository_by_path(repo_path)
            self._main_window.show()
            self._main_window.raise_()
            self._main_window.activateWindow()

    def _handle_snooze(self, repo_path: Path, minutes: int) -> None:
        """Apply snooze cooldown."""
        key = str(repo_path.resolve())
        repo = self._repositories_map.get(key)
        if repo:
            repo.snooze_until = datetime.now(UTC) + timedelta(minutes=minutes)
            repo.status = RepoStatus.MONITORING
            self.state_store.save_repository(repo)
            if self._tray_icon:
                self._tray_icon.set_repositories(list(self._repositories_map.values()))

    def _handle_dismiss(self, repo_path: Path) -> None:
        """Apply dismiss cooldown and update timestamp."""
        key = str(repo_path.resolve())
        repo = self._repositories_map.get(key)
        if repo:
            repo.last_reminder_time = datetime.now(UTC)
            repo.status = RepoStatus.MONITORING
            self.state_store.save_repository(repo)
            if self._tray_icon:
                self._tray_icon.set_repositories(list(self._repositories_map.values()))


    def _handle_reminder_closed(self, repo_path: Path) -> None:
        """Clean up closed reminder dialog reference."""
        key = str(repo_path.resolve())
        self._active_reminder_dialogs.pop(key, None)

    # ---------------------------------------------------------------------------
    # Recovery Subsystem
    # ---------------------------------------------------------------------------

    def _handle_recovery_detected(self, metadata: SnapshotMetadata) -> None:
        """Slot for SnapshotManager detecting recovery is needed."""
        self.event_bus.recovery_detected.emit(metadata)

    def _show_recovery_dialog(self, metadata: SnapshotMetadata) -> None:
        """Display recovery dialog."""
        parent = (
            self._main_window
            if self._main_window is not None and self._main_window.isVisible()
            else None
        )
        dialog = SnapshotRecoveryDialog(metadata=metadata, parent=parent)
        dialog.restore_requested.connect(lambda sid, _rp: self.snapshot_manager.restore_snapshot(sid))
        dialog.export_requested.connect(self.snapshot_manager.export_snapshot)
        dialog.discard_requested.connect(lambda sid: self.snapshot_manager.discard_snapshot(sid))
        dialog.exec()
        if self._main_window:
            self._main_window.reload_data()

    def check_recovery(self) -> None:
        """Manually trigger recovery check."""
        self.snapshot_manager.perform_startup_check()
        self.show_section("recovery")

    # ---------------------------------------------------------------------------
    # Git & GitHub Operations
    # ---------------------------------------------------------------------------

    def show_commit_push_dialog(self, repo_path: Path) -> None:
        """Open Commit & Push preflight dialog."""
        key = str(repo_path.resolve())
        if key in self._active_reminder_dialogs:
            self._active_reminder_dialogs[key].close()

        dlg = CommitPushDialog(
            repo_path=repo_path,
            github_service=self.github_service,
        )
        self._is_git_busy = True
        try:
            dlg.exec()
        finally:
            self._is_git_busy = False
            self._try_apply_deferred_update()

        self.repository_monitor.force_check(repo_path)
        if self._tray_icon:
            self._tray_icon.set_repositories(list(self._repositories_map.values()))
        if self._main_window:
            self._main_window.reload_data()

    def perform_push(self, repo_path: Path) -> None:
        """Push commits to remote."""
        self._is_git_busy = True
        try:
            git_client.push(repo_path)
            if self._tray_icon:
                self._tray_icon.show_toast_notification(
                    "GitHelper — Push Successful",
                    f"Pushed commits for {repo_path.name} to GitHub.",
                )
        except (GitError, OSError) as e:
            QMessageBox.critical(
                None,
                "Push Failed",
                f"Failed to push {repo_path.name} to GitHub:\n\n{e}",
            )
        finally:
            self._is_git_busy = False
            self._try_apply_deferred_update()

        key = str(repo_path.resolve())
        repo = self._repositories_map.get(key)
        if repo:
            repo.push_pending = False
            self.state_store.save_repository(repo)

        self.repository_monitor.force_check(repo_path)
        if self._tray_icon:
            self._tray_icon.set_repositories(list(self._repositories_map.values()))

    def show_stable_dialog(self, repo_path: Path) -> None:
        """Open Stable Version selector for repository."""
        dlg = StableVersionDialog(repo_path=repo_path, stable_manager=self.stable_manager)
        dlg.stable_marker_changed.connect(self._on_stable_marker_updated)
        dlg.stable_marker_cleared.connect(self._on_stable_marker_cleared)
        dlg.exec()

    def show_compare_dialog(self, repo_path: Path) -> None:
        """Open Compare-to-Stable view for repository."""
        dlg = CompareViewDialog(repo_path=repo_path, compare_service=self.compare_service)
        dlg.exec()

    def _on_stable_marker_updated(self, repo_path: Path, commit_hash: str, label: str) -> None:
        """Update local repo marker cache."""
        key = str(repo_path.resolve())
        repo = self._repositories_map.get(key)
        if repo:
            repo.stable_marker = self.stable_manager.get_marker(repo_path)
            if self._tray_icon:
                self._tray_icon.set_repositories(list(self._repositories_map.values()))

    def _on_stable_marker_cleared(self, repo_path: Path) -> None:
        """Clear marker from cache."""
        key = str(repo_path.resolve())
        repo = self._repositories_map.get(key)
        if repo:
            repo.stable_marker = None
            if self._tray_icon:
                self._tray_icon.set_repositories(list(self._repositories_map.values()))

    def add_repository(self, repo_path: Path) -> None:
        """Add a repository to the watch list."""
        key = str(repo_path.resolve())
        if key in self._repositories_map:
            return

        is_git = git_client.is_git_repository(repo_path)
        marker = None
        if is_git:
            with contextlib.suppress(Exception):
                marker = self.stable_manager.get_marker(repo_path)
        record = RepositoryRecord(
            path=repo_path,
            display_name=repo_path.name,
            status=RepoStatus.IDLE,
            stable_marker=marker,
            is_git_repo=is_git,
        )


        self.state_store.save_repository(record)
        self._repositories_map[key] = record

        self.repository_monitor.update_repositories(self._get_active_repo_paths())
        self.snapshot_manager.update_repositories(self._get_active_repo_paths())
        if self._tray_icon:
            self._tray_icon.set_repositories(list(self._repositories_map.values()))
        if self._main_window:
            self._main_window.update_repositories(list(self._repositories_map.values()))

        logger.info(f"Added watched repository: {repo_path}")

    def remove_repository(self, repo_path: Path) -> None:
        """Remove a repository from the watch list."""
        key = str(repo_path.resolve())
        if key not in self._repositories_map:
            return

        del self._repositories_map[key]
        self.state_store.delete_repository(repo_path)

        self.repository_monitor.update_repositories(self._get_active_repo_paths())
        self.snapshot_manager.update_repositories(self._get_active_repo_paths())
        if self._tray_icon:
            self._tray_icon.set_repositories(list(self._repositories_map.values()))
        if self._main_window:
            self._main_window.update_repositories(list(self._repositories_map.values()))

        logger.info(f"Removed watched repository: {repo_path}")

    def set_monitoring_paused(self, paused: bool) -> None:
        """Pause or resume monitoring."""
        self.settings.monitoring_paused = paused
        self.state_store.save_settings(self.settings)

        if self._tray_icon:
            self._tray_icon.set_monitoring_paused(paused)

        if paused:
            self.repository_monitor.stop()
            self.snapshot_manager.stop()
            logger.info("Monitoring paused by user.")
        else:
            self.repository_monitor.start()
            self.repository_monitor.update_repositories(self._get_active_repo_paths())
            self.snapshot_manager.start()
            self.snapshot_manager.update_repositories(self._get_active_repo_paths())
            logger.info("Monitoring resumed.")

    def _apply_settings_update(self, settings: AppSettings) -> None:
        """Apply newly saved settings."""
        self.settings = settings
        startup_manager.set_autostart_enabled(self.settings.start_at_login)
        if self._tray_icon:
            self._tray_icon.set_show_status_dot(self.settings.show_tray_status_dot)
            self._tray_icon.update_tray_state()

    # ---------------------------------------------------------------------------
    # Self-Update Orchestration & Busy-Work Deferral
    # ---------------------------------------------------------------------------

    def is_busy(self) -> bool:
        """Return True when any Git operation or Commit & Push dialog is active."""
        return bool(
            self._is_git_busy
            or (self._main_window is not None and self._main_window.is_busy())
        )

    def check_for_updates(self, manual: bool = False) -> None:
        """Start asynchronous GitHub Releases check without blocking UI."""
        if self._is_shutting_down:
            return
        if self._update_thread and self._update_thread.isRunning():
            return

        if manual and self._main_window:
            self._main_window.set_update_checking()

        from PySide6.QtCore import QThread

        self._update_thread = QThread(self)
        self._update_worker = _UpdateCheckWorker(manual=manual)
        self._update_worker.moveToThread(self._update_thread)
        self._update_thread.started.connect(self._update_worker.run)
        self._update_worker.finished.connect(self._on_update_check_finished)
        self._update_thread.start()

    def _stop_update_thread(self) -> None:
        if self._update_thread and self._update_thread.isRunning():
            self._update_thread.quit()
            self._update_thread.wait(2000)

    def _on_update_check_finished(
        self,
        ok: bool,
        release_obj: object,
        message: str,
        manual: bool,
    ) -> None:
        self._stop_update_thread()
        if self._is_shutting_down:
            return

        release: ReleaseInfo | None = release_obj  # type: ignore[assignment]
        if not ok or release is None:
            if self._main_window and manual:
                self._main_window.set_update_status(None, False, message or "Update check failed.", is_error=True)
            return

        if updater.is_newer_version(release.version, APP_VERSION):
            self._latest_release = release
            if self._tray_icon:
                self._tray_icon.set_available_update(release.version)
            if self._main_window:
                self._main_window.set_update_status(
                    release,
                    True,
                    f"Update available: v{release.version}",
                    show_banner=True,
                )

            if self.settings.auto_update_enabled:
                self._start_silent_auto_update(release)
            elif manual and self._main_window:
                self.show_main_window()
                self._main_window.open_update_dialog(release)
            elif (
                self.settings.notify_on_updates
                and self._tray_icon
                and release.version != self.settings.skipped_update_version
            ):
                self._tray_icon.show_update_notification(release.version)
        else:
            self._latest_release = None
            if self._tray_icon:
                self._tray_icon.set_available_update(None)
            if self._main_window:
                self._main_window.set_update_status(None, False, f"✓ Up to date (v{APP_VERSION})")
                if manual:
                    QMessageBox.information(
                        self._main_window,
                        "GitHelper Is Up to Date",
                        f"You are running the latest version of GitHelper (v{APP_VERSION}).",
                    )

    def _on_tray_update_clicked(self) -> None:
        self.show_main_window()
        if self._latest_release is not None and self._main_window:
            self._main_window.open_update_dialog(self._latest_release)
        else:
            self.check_for_updates(manual=True)

    def _start_silent_auto_update(self, release: ReleaseInfo) -> None:
        if self._update_thread and self._update_thread.isRunning():
            return

        from PySide6.QtCore import QThread

        self._update_thread = QThread(self)
        self._update_worker = _SilentAutoUpdateWorker(release)
        self._update_worker.moveToThread(self._update_thread)
        self._update_thread.started.connect(self._update_worker.run)
        self._update_worker.finished.connect(self._on_silent_download_finished)
        self._update_thread.start()

    def _on_silent_download_finished(
        self,
        ok: bool,
        release_obj: object,
        verified_path_obj: object,
        mode: str,
        message: str,
    ) -> None:
        self._stop_update_thread()
        if self._is_shutting_down or not ok or verified_path_obj is None:
            if not ok and message:
                logger.warning(f"Silent background update skipped safely: {message}")
            return

        release: ReleaseInfo = release_obj  # type: ignore[assignment]
        verified_path: Path = verified_path_obj  # type: ignore[assignment]
        self.request_apply_update(release, verified_path, mode, silent=True)

    def request_apply_update(
        self,
        release: ReleaseInfo,
        verified_path: Path,
        mode: str,
        silent: bool = False,
    ) -> bool:
        """Apply a SHA-256 verified update immediately if idle, or defer until active Git work ends.

        Returns True if applied immediately, False if deferred.
        """
        if self.is_busy():
            logger.info(
                f"Deferring update to v{release.version} until active Git operation/modal finishes."
            )
            self._deferred_update = (release, verified_path, mode, silent)
            if self._defer_update_timer is None:
                self._defer_update_timer = QTimer(self)
                self._defer_update_timer.setInterval(2000)
                self._defer_update_timer.timeout.connect(self._try_apply_deferred_update)
            if not self._defer_update_timer.isActive():
                self._defer_update_timer.start()
            return False

        self._execute_update_and_exit(release, verified_path, mode, silent)
        return True

    def _try_apply_deferred_update(self) -> None:
        if self._deferred_update is None or self.is_busy():
            return
        release, verified_path, mode, silent = self._deferred_update
        self._deferred_update = None
        if self._defer_update_timer:
            self._defer_update_timer.stop()
        self._execute_update_and_exit(release, verified_path, mode, silent)

    def _execute_update_and_exit(
        self,
        release: ReleaseInfo,
        verified_path: Path,
        mode: str,
        silent: bool = False,
    ) -> None:
        """Flush state, shut down cleanly, and spawn verified installer or atomic standalone updater."""
        _ = silent
        self.settings.pending_update_version = release.version
        self.state_store.save_settings(self.settings)

        was_hidden = bool(
            self._started_silent
            or (self._main_window is not None and not self._main_window.isVisible())
        )
        relaunch_args = ["--autostart"] if was_hidden else []

        _, target = updater.detect_install_mode()
        self.shutdown()

        if mode == "installed":
            updater.launch_installed_updater(verified_path, target)
        else:
            updater.launch_standalone_updater(
                verified_path,
                target,
                parent_pid=os.getpid(),
                relaunch_args=relaunch_args,
            )

    # ---------------------------------------------------------------------------
    # System Signals & Shutdown
    # ---------------------------------------------------------------------------

    def _on_system_shutdown(self) -> None:
        """Signal from SessionListener on OS shutdown."""
        if self.settings.enable_shutdown_reminders:
            dirty = [p for p, s in self._latest_summaries.items() if not s.is_clean]
            if dirty and self._tray_icon and self.settings.show_notifications:
                with contextlib.suppress(Exception):
                    self._tray_icon.show_toast_notification(
                        "GitHelper — Unsaved Work Warning",
                        f"{len(dirty)} repository(s) still have uncommitted changes before shutdown.",
                    )
        self.event_bus.system_shutdown_detected.emit("OS Shutdown")

    def _on_system_sleep(self) -> None:
        """Signal from SessionListener on OS sleep."""
        logger.info("System entering sleep state.")

    def _on_power_state_changed(self, is_battery: bool, percent: int) -> None:
        """Signal from PowerListener."""
        logger.debug(f"Power state changed: battery={is_battery}, percent={percent}%")

    def _handle_shutdown_signal(self, reason: str) -> None:
        """Handle shutdown signal on GUI thread."""
        logger.info(f"Handling shutdown signal: {reason}")
        self.shutdown()

    def shutdown(self) -> None:
        """Gracefully shut down all services and exit."""
        if self._is_shutting_down:
            return
        self._is_shutting_down = True

        logger.info("GitHelper shutting down...")

        if self._background_tick_timer:
            self._background_tick_timer.stop()
        if self._startup_update_timer:
            self._startup_update_timer.stop()
        if self._update_check_timer:
            self._update_check_timer.stop()
        if self._defer_update_timer:
            self._defer_update_timer.stop()
        self._stop_update_thread()

        # 1. Close single-instance socket
        if self.single_instance:
            self.single_instance.close()

        # 2. Stop monitoring & background services
        self.repository_monitor.stop()
        self.snapshot_manager.stop()
        if self.session_listener:
            self.session_listener.stop()

        # 3. Mark clean shutdown flag
        self.snapshot_manager.mark_clean_shutdown()

        # 4. Close UI & exit
        if self._tray_icon:
            self._tray_icon.hide()

        if self._main_window:
            self._main_window.hide()

        app = QApplication.instance()
        if app:
            app.quit()
