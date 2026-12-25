"""Comprehensive production regression tests for GitHelper final release."""

from __future__ import annotations

import logging
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtWidgets import QApplication

from githelper.app.orchestrator import Orchestrator
from githelper.diagnostics.log_config import SecretRedactionFilter, redact_secrets
from githelper.domain import reminder_scheduler, risk_engine, time_engine
from githelper.domain.models import (
    AppSettings,
    ChangeStateSummary,
    CustomReminderTrigger,
    CustomTriggerType,
    ReminderSensitivity,
    RepositoryRecord,
)
from githelper.git_integration import git_client
from githelper.git_integration.github_service import GitHubConnectionStatus, GitHubService
from githelper.persistence.state_store import StateStore
from githelper.system_state.platform import recuva_helper
from githelper.ui.main_window import MainWindow
from githelper.ui.theme_manager import get_stylesheet


def _init_repo_with_remote(tmp_path: Path, name: str = "proj") -> tuple[Path, Path]:
    bare = tmp_path / f"{name}_remote.git"
    subprocess.run(["git", "init", "--bare", str(bare)], check=True, capture_output=True)

    repo = tmp_path / name
    subprocess.run(["git", "clone", str(bare), str(repo)], check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=str(repo), check=True)
    subprocess.run(["git", "config", "user.email", "tester@example.com"], cwd=str(repo), check=True)

    (repo / "README.md").write_text("# Hello\n")
    git_client.commit(repo, "Initial commit", push_after=True)
    return repo, bare


# ---------------------------------------------------------------------------
# 1. Startup, Silent Autostart & Initial View Behavior
# ---------------------------------------------------------------------------


def test_autostart_flag_starts_silently_without_main_window(tmp_path: Path) -> None:
    """Launching with --autostart or --minimized keeps MainWindow hidden."""
    app = QApplication.instance() or QApplication([])
    db_path = tmp_path / "clean.db"

    with patch("githelper.app.orchestrator.get_default_data_dir", return_value=tmp_path), \
         patch("githelper.app.orchestrator.startup_manager.is_autostart_enabled", return_value=False), \
         patch("githelper.app.orchestrator.SingleInstanceManager.is_primary_instance", return_value=True), \
         patch("githelper.ui.tray_icon.GitHelperTrayIcon.show"), \
         patch("githelper.ui.tray_icon.GitHelperTrayIcon.showMessage") as mock_msg, \
         patch.object(app, "exec", return_value=0):
        orch = Orchestrator(db_path=db_path)
        rc = orch.run(["GitHelper.exe", "--autostart"])
        assert rc == 0
        assert orch._main_window is not None
        assert orch._main_window.isVisible() is False
        mock_msg.assert_not_called()
        orch.shutdown()


def test_clean_user_initial_view_hides_files_to_save_and_shows_welcome(tmp_path: Path) -> None:
    """On a clean DB with no repos, MainWindow shows welcome state and hides Files to Save."""
    _ = QApplication.instance() or QApplication([])
    store = StateStore(tmp_path / "fresh.db")
    gh = GitHubService(store)

    with patch.object(gh, "get_connection_status", return_value=GitHubConnectionStatus()):
        win = MainWindow(state_store=store, github_service=gh)
        win.show()
        QApplication.processEvents()

        assert win.welcome_card.isVisible() is True
        assert win.repo_work_tabs.isVisible() is False
        assert win.files_list.isVisible() is False
        assert win.repo_combo.count() == 0
        win.close()


def test_clean_repo_collapses_files_list_with_empty_state(tmp_path: Path) -> None:
    """Selected repo with no changes displays clean empty state instead of forcing Files list."""
    _ = QApplication.instance() or QApplication([])
    repo, _ = _init_repo_with_remote(tmp_path, "clean_repo")
    store = StateStore(tmp_path / "db.db")
    store.save_repository(RepositoryRecord(path=repo, display_name=repo.name))
    gh = GitHubService(store)

    with patch.object(gh, "get_connection_status", return_value=GitHubConnectionStatus()):
        win = MainWindow(state_store=store, github_service=gh)
        win.show()
        QApplication.processEvents()

        assert win.welcome_card.isVisible() is False
        assert win.files_list.isVisible() is False
        assert "clean" in win.files_empty_label.text().lower()
        assert "Remote: origin" in win.repo_info_remote.text()
        win.close()


# ---------------------------------------------------------------------------
# 2. Reminders: Sensitivity Slider, Quiet Hours Wrap-Around & Custom Triggers
# ---------------------------------------------------------------------------


def test_sensitivity_slider_mapping_and_live_thresholds() -> None:
    """Slider values 0..100 map cleanly to presets and numeric thresholds."""
    assert risk_engine.sensitivity_from_slider(10) == ReminderSensitivity.RELAXED
    assert risk_engine.sensitivity_from_slider(50) == ReminderSensitivity.BALANCED
    assert risk_engine.sensitivity_from_slider(90) == ReminderSensitivity.FREQUENT

    label_low, lines_low, mins_low = risk_engine.describe_sensitivity_level(25)
    label_bal, lines_bal, mins_bal = risk_engine.describe_sensitivity_level(50)
    label_hi, lines_hi, mins_hi = risk_engine.describe_sensitivity_level(100)

    assert "Relaxed" in label_low
    assert "Balanced" in label_bal
    assert "Frequent" in label_hi
    assert lines_low > lines_bal > lines_hi
    assert mins_low > mins_bal > mins_hi

    t_low = time_engine.get_thresholds_for_level(25)
    t_hi = time_engine.get_thresholds_for_level(100)
    assert t_low.min_time_before_first_reminder > t_hi.min_time_before_first_reminder


def test_quiet_hours_overnight_wrap_around_and_equal_bounds() -> None:
    """22:00-08:00 blocks overnight; equal start/end (00:00-00:00) NEVER blocks all day."""
    # 22:00 to 08:00 overnight checks
    assert time_engine.is_in_quiet_hours(datetime(2026, 12, 22, 22, 0), "22:00", "08:00") is True
    assert time_engine.is_in_quiet_hours(datetime(2026, 12, 22, 23, 45), "22:00", "08:00") is True
    assert time_engine.is_in_quiet_hours(datetime(2026, 12, 23, 7, 59), "22:00", "08:00") is True
    assert time_engine.is_in_quiet_hours(datetime(2026, 12, 23, 8, 0), "22:00", "08:00") is False
    assert time_engine.is_in_quiet_hours(datetime(2026, 12, 22, 14, 30), "22:00", "08:00") is False

    # Equal start and end MUST NEVER silently block reminders all day
    for hour in (0, 8, 12, 18, 23):
        assert time_engine.is_in_quiet_hours(datetime(2026, 12, 22, hour, 0), "00:00", "00:00") is False
        assert time_engine.is_in_quiet_hours(datetime(2026, 12, 22, hour, 0), "09:00", "09:00") is False


def test_legacy_zero_quiet_hours_healed_on_load(tmp_path: Path) -> None:
    """Saved 00:00-00:00 quiet hours from older builds heal to 22:00-08:00."""
    store = StateStore(tmp_path / "legacy.db")
    s = AppSettings(quiet_hours_start="00:00", quiet_hours_end="00:00")
    store.save_settings(s)
    loaded = store.load_settings()
    assert loaded.quiet_hours_start == "22:00"
    assert loaded.quiet_hours_end == "08:00"


def test_custom_reminder_triggers_persistence_and_gate(tmp_path: Path) -> None:
    """Custom triggers persist in SQLite and respect quiet hours and cooldowns."""
    store = StateStore(tmp_path / "triggers.db")
    trig_interval = CustomReminderTrigger(
        trigger_id="t1",
        name="30-min check",
        trigger_type=CustomTriggerType.INTERVAL_UNSAVED,
        threshold_value=30,
        message="Save your work!",
        enabled=True,
    )
    trig_files = CustomReminderTrigger(
        trigger_id="t2",
        name="Many files",
        trigger_type=CustomTriggerType.FILE_COUNT,
        threshold_value=5,
        enabled=True,
    )
    trig_daily = CustomReminderTrigger(
        trigger_id="t3",
        name="Daily backup",
        trigger_type=CustomTriggerType.DAILY_TIME,
        time_of_day="18:00",
        enabled=True,
    )
    for t in (trig_interval, trig_files, trig_daily):
        store.save_custom_trigger(t)

    loaded = store.load_custom_triggers()
    assert len(loaded) == 3

    repo_path = tmp_path / "repo"
    summaries = {repo_path: ChangeStateSummary(files_changed=6, is_clean=False)}
    settings = AppSettings(quiet_hours_enabled=True, quiet_hours_start="22:00", quiet_hours_end="08:00")

    # Suppressed during quiet hours (23:00 local)
    now_quiet = datetime(2026, 12, 22, 23, 0, tzinfo=UTC).astimezone().replace(hour=23, minute=0)
    fired_quiet = reminder_scheduler.evaluate_custom_triggers(loaded, now_quiet, summaries, settings)
    assert fired_quiet == []

    # Active outside quiet hours at 18:01 local
    now_active = now_quiet.replace(hour=18, minute=1)
    fired = reminder_scheduler.evaluate_custom_triggers(loaded, now_active, summaries, settings)
    fired_ids = {t.trigger_id for t, _, _ in fired}
    assert fired_ids == {"t1", "t2", "t3"}

    # Anti-spam cooldown: immediately re-evaluating after stamping last_triggered_at fires nothing
    for t in loaded:
        t.last_triggered_at = now_active
    assert reminder_scheduler.evaluate_custom_triggers(loaded, now_active + timedelta(minutes=2), summaries, settings) == []

    # Delete trigger
    store.delete_custom_trigger("t2")
    assert len(store.load_custom_triggers()) == 2


# ---------------------------------------------------------------------------
# 3. Recuva Path Detection (Optional External Add-on, Zero Bundling)
# ---------------------------------------------------------------------------


def test_recuva_path_detection_and_ui_toggle(tmp_path: Path) -> None:
    """Detect Recuva from custom/standard path and toggle Launch vs Download button."""
    _ = QApplication.instance() or QApplication([])

    fake_recuva = tmp_path / "Recuva" / "recuva64.exe"
    fake_recuva.parent.mkdir(parents=True)
    fake_recuva.write_bytes(b"MZ")

    assert recuva_helper.RECUVA_DOWNLOAD_URL == "https://www.ccleaner.com/recuva/download"
    assert recuva_helper.detect_recuva_executable(str(fake_recuva)) == fake_recuva

    with patch("githelper.system_state.platform.recuva_helper.get_standard_recuva_paths", return_value=[]), \
         patch("shutil.which", return_value=None):
        assert recuva_helper.detect_recuva_executable("") is None

    store = StateStore(tmp_path / "rec.db")
    gh = GitHubService(store)
    with patch.object(gh, "get_connection_status", return_value=GitHubConnectionStatus()):
        win = MainWindow(state_store=store, github_service=gh)
        with patch("githelper.system_state.platform.recuva_helper.detect_recuva_executable", return_value=None):
            win._refresh_recuva_status()
            assert "Not installed" in win.recuva_status_label.text()
            assert win.recuva_get_btn.isHidden() is False
            assert win.recuva_launch_btn.isHidden() is True

        with patch("githelper.system_state.platform.recuva_helper.detect_recuva_executable", return_value=fake_recuva):
            win._refresh_recuva_status()
            assert "Installed" in win.recuva_status_label.text()
            assert win.recuva_launch_btn.isHidden() is False
            assert win.recuva_get_btn.isHidden() is True


# ---------------------------------------------------------------------------
# 4. Chrome-Style Account Icon, Settings Tabs, Real Username & Isolation
# ---------------------------------------------------------------------------


def test_top_right_account_badge_and_settings_tabs(tmp_path: Path) -> None:
    """Account badge updates status and Manage Account jumps to Settings -> Account."""
    _ = QApplication.instance() or QApplication([])
    store = StateStore(tmp_path / "acc.db")
    gh = GitHubService(store)

    connected_status = GitHubConnectionStatus(
        is_connected=True,
        username="realdev",
        auth_method="Browser / Personal Token",
        message="OK",
    )
    with patch.object(gh, "get_connection_status", return_value=connected_status):
        win = MainWindow(state_store=store, github_service=gh)
        assert win.settings_tabs.count() == 3
        assert win.settings_tabs.tabText(0) == "General"
        assert win.settings_tabs.tabText(1) == "Appearance"
        assert win.settings_tabs.tabText(2) == "Account"
        assert win.account_badge.avatar_btn._initial == "R"
        assert "@realdev" in win.gh_account_label.text()

        win.show_section("reminders")
        assert win.content_stack.currentIndex() == 1

        win.account_badge.manage_account_requested.emit()
        assert win.content_stack.currentIndex() == 3
        assert win.settings_tabs.currentIndex() == 2
        win.close()


def test_ssh_auth_never_returns_placeholder_ssh_user(tmp_path: Path) -> None:
    """Failed SSH authentication must NEVER return synthetic '@SSH User'."""
    store = StateStore(tmp_path / "ssh.db")
    gh = GitHubService(store)

    fake_res = MagicMock(returncode=255, stdout="", stderr="Permission denied (publickey).")
    with patch("pathlib.Path.exists", return_value=True), \
         patch("shutil.which", return_value="ssh"), \
         patch("subprocess.run", return_value=fake_res):
        assert gh._detect_ssh_auth() == ""


def test_switching_repositories_never_changes_global_github_account(tmp_path: Path) -> None:
    """Switching repositories with different remotes keeps global GitHub account intact."""
    _ = QApplication.instance() or QApplication([])
    repo_a, _ = _init_repo_with_remote(tmp_path, "repo_a")
    repo_b, _ = _init_repo_with_remote(tmp_path, "repo_b")
    git_client.set_or_add_remote(repo_a, "https://github.com/otheruser/repo_a.git", "origin", allow_overwrite=True)
    git_client.set_or_add_remote(repo_b, "https://github.com/another/repo_b.git", "origin", allow_overwrite=True)

    store = StateStore(tmp_path / "iso.db")
    s = store.load_settings()
    s.github_token = "ghp_valid_test_token"
    s.github_username = "GlobalOwner"
    store.save_settings(s)
    store.save_repository(RepositoryRecord(path=repo_a, display_name="repo_a"))
    store.save_repository(RepositoryRecord(path=repo_b, display_name="repo_b"))

    gh = GitHubService(store)
    vault: dict[str, str] = {}
    with (
        patch.object(gh, "_set_keyring_token", side_effect=lambda t: vault.__setitem__("tok", t) or True),
        patch.object(gh, "_get_keyring_token", side_effect=lambda: vault.get("tok", "")),
        patch.object(gh, "_delete_keyring_token", side_effect=lambda: vault.pop("tok", None)),
        patch.object(gh, "verify_token", return_value=(True, "GlobalOwner", "")),
    ):
        win = MainWindow(state_store=store, github_service=gh)
        assert gh.get_connection_status(repo_path=repo_a).username == "GlobalOwner"
        assert gh.get_connection_status(repo_path=repo_b).username == "GlobalOwner"
        win.repo_combo.setCurrentIndex(1)
        assert "@GlobalOwner" in win.gh_account_label.text()
        win.close()


# ---------------------------------------------------------------------------
# 5. Non-Git Folder Init, Version History, Tags & Safe Export
# ---------------------------------------------------------------------------


def test_non_git_folder_initialization_and_version_export(tmp_path: Path) -> None:
    """Initializing non-Git folder creates .gitignore; Versions allow tagging and safe copy export."""
    folder = tmp_path / "NotesProject"
    folder.mkdir()
    (folder / "notes.txt").write_text("important notes\n")
    (folder / "secret.env").write_text("API=123\n")

    assert git_client.is_git_repository(folder) is False
    gitignore = git_client.initialize_repository(folder, default_branch="main", create_gitignore=True)
    assert gitignore is not None and gitignore.exists()
    assert git_client.is_git_repository(folder) is True

    subprocess.run(["git", "config", "user.name", "Tester"], cwd=str(folder), check=True)
    subprocess.run(["git", "config", "user.email", "tester@example.com"], cwd=str(folder), check=True)

    sha = git_client.selective_stage_and_commit(folder, "First notes backup", ["notes.txt"])
    git_client.create_tag(folder, "v1.1.0", commit_hash=sha, push_tag=False)

    history = git_client.get_commit_history(folder)
    assert len(history) == 1
    assert history[0].short_hash == sha[:7]
    assert "v1.1.0" in history[0].tags

    # Modify working tree; export v1.1.0 copy non-destructively without touching working tree
    (folder / "notes.txt").write_text("newer local draft\n")
    export_dest = tmp_path / "Exports"
    export_dest.mkdir()
    exported_root = git_client.export_commit_to_folder(folder, sha, export_dest)

    assert (exported_root / "notes.txt").read_text() == "important notes\n"
    assert (folder / "notes.txt").read_text() == "newer local draft\n"


# ---------------------------------------------------------------------------
# 6. Safety, UI Bug Fixes (Overlap, QSS, Ampersands), Logs & Push Failure Retry
# ---------------------------------------------------------------------------


def test_large_file_50mb_warning_and_log_secret_redaction(tmp_path: Path) -> None:
    """Preflight warns for files > 50 MB and secret filter strips tokens from logs."""
    repo, _ = _init_repo_with_remote(tmp_path, "safety_repo")
    big_file = repo / "big.bin"
    with open(big_file, "wb") as f:
        f.seek(51 * 1024 * 1024)
        f.write(b"\0")

    (repo / ".env").write_text("TOKEN=secret")
    sens, large = git_client.scan_sensitive_and_large_files(repo)
    assert ".env" in sens
    assert any("big.bin" in w for w in large)

    raw_log = "Auth failed for ghp_1234567890abcdef and https://user:secretpass@github.com/a/b"
    cleaned = redact_secrets(raw_log)
    assert "ghp_1234567890abcdef" not in cleaned
    assert "secretpass" not in cleaned

    rec = logging.LogRecord("test", logging.INFO, __file__, 1, "Bearer ghp_AbCdEfGhIjKlMnOpQr", (), None)
    assert SecretRedactionFilter().filter(rec) is True
    assert "ghp_AbCdEfGhIjKlMnOpQr" not in str(rec.msg)


def test_ui_theme_qss_and_no_topbar_overlap(tmp_path: Path) -> None:
    """Verify QSS bundles check/radio icons, transparent labels, and top bar never overlaps."""
    qss = get_stylesheet()
    assert "check.svg" in qss
    assert "radio_dot.svg" in qss
    assert "QLabel, QCheckBox, QRadioButton {\n    background-color: transparent;" in qss
    assert "outline: none;" in qss

    _ = QApplication.instance() or QApplication([])
    long_repo = tmp_path / ("VeryLongProjectDirectoryName_" * 3)
    long_repo.mkdir()
    subprocess.run(["git", "init"], cwd=str(long_repo), check=True, capture_output=True)

    store = StateStore(tmp_path / "ui.db")
    store.save_repository(RepositoryRecord(path=long_repo, display_name=long_repo.name))
    gh = GitHubService(store)

    with patch.object(gh, "get_connection_status", return_value=GitHubConnectionStatus()):
        win = MainWindow(state_store=store, github_service=gh)
        win.resize(880, 600)
        win.show()
        QApplication.processEvents()

        # Project / Repo dropdown must NEVER overlap + Add Folder button
        assert win.repo_combo.geometry().right() < win.add_folder_btn.geometry().left()
        assert "Commit & Push" in win.chk_confirm_push.text()
        assert win.account_badge.avatar_btn.height() == 44
        win.close()


def test_push_failure_preserves_local_commit_and_enables_retry(tmp_path: Path) -> None:
    """Direct push failure preserves local commit and reveals Retry Push / Reconnect GitHub."""
    _ = QApplication.instance() or QApplication([])
    repo, _ = _init_repo_with_remote(tmp_path, "retry_repo")
    (repo / "work.py").write_text("x = 42\n")
    sha = git_client.commit(repo, "Work saved locally", push_after=False)

    store = StateStore(tmp_path / "retry.db")
    store.save_repository(RepositoryRecord(path=repo, display_name=repo.name))
    gh = GitHubService(store)

    with patch.object(gh, "get_connection_status", return_value=GitHubConnectionStatus()), \
         patch("githelper.ui.main_window.QMessageBox.warning"):
        win = MainWindow(state_store=store, github_service=gh)
        win.show()
        QApplication.processEvents()

        win._handle_direct_commit_push_finished(repo, False, sha, "Network timeout")
        assert win.retry_push_btn.isVisible() is True
        assert win.reconnect_gh_inline_btn.isVisible() is True
        assert sha[:7] in win.repo_status_banner.text()
        assert git_client.get_unpushed_count(repo) == 1
        win.close()


# ---------------------------------------------------------------------------
# 7. Persistent Disconnect, 1-Click PAT Connect, ToggleSwitch, Alignment & 5 Themes
# ---------------------------------------------------------------------------


def test_disconnect_persists_across_restart_and_never_auto_reconnects(tmp_path: Path) -> None:
    """Clicking Disconnect persists flag, clears keyring, and never auto-detects GCM/SSH/gh."""
    _ = QApplication.instance() or QApplication([])
    db_path = tmp_path / "disconnect.db"
    store = StateStore(db_path)
    gh = GitHubService(store)

    with patch.object(gh, "verify_token", return_value=(True, "abhishekkr9406", "")):
        ok, user, _ = gh.connect_with_token("ghp_initial_secret_token")
        assert ok is True and user == "abhishekkr9406"
        assert gh.get_active_token() == "ghp_initial_secret_token"

        win = MainWindow(state_store=store, github_service=gh)
        assert win.account_badge.avatar_btn._connected is True
        assert win.account_badge.avatar_btn._initial == "A"
        assert "@abhishekkr9406" in win.gh_account_label.text()

        from PySide6.QtWidgets import QMessageBox

        with (
            patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes),
            patch.object(gh, "_detect_gh_cli_auth", return_value="abhishekkr9406") as mock_gh,
            patch.object(gh, "_detect_ssh_auth", return_value="abhishekkr9406") as mock_ssh,
            patch.object(gh, "_detect_git_credential_manager", return_value=True) as mock_gcm,
        ):
            win._on_disconnect_github_clicked()

            # UI cleared immediately
            assert "Disconnected" in win.gh_status_pill.text()
            assert "Not connected" in win.gh_account_label.text()
            assert win.gh_method_label.text() == ""
            assert win.gh_method_label.isHidden() is True
            assert win.gh_disconnect_btn.isHidden() is True
            assert win.gh_test_btn.isHidden() is True
            assert win.gh_connect_btn.isHidden() is False
            assert win.gh_connect_btn.text() == "Connect GitHub"
            assert win.account_badge.avatar_btn._connected is False
            assert win.account_badge.avatar_btn._initial == ""
            assert gh.get_active_token() == ""
            mock_gh.assert_not_called()
            mock_ssh.assert_not_called()
            mock_gcm.assert_not_called()

        # Simulate complete app restart with fresh StateStore and GitHubService
        store_restarted = StateStore(db_path)
        gh_restarted = GitHubService(store_restarted)
        with (
            patch.object(gh_restarted, "_detect_gh_cli_auth", return_value="abhishekkr9406") as r_gh,
            patch.object(gh_restarted, "_detect_ssh_auth", return_value="abhishekkr9406") as r_ssh,
            patch.object(gh_restarted, "_detect_git_credential_manager", return_value=True) as r_gcm,
        ):
            status_after = gh_restarted.get_connection_status(force_refresh=True)
            assert status_after.is_connected is False
            assert status_after.username == ""
            assert status_after.auth_method == "Not Connected"
            r_gh.assert_not_called()
            r_ssh.assert_not_called()
            r_gcm.assert_not_called()
        win.close()


def test_one_click_connect_github_dialog_and_url(tmp_path: Path) -> None:
    """Connect GitHub opens pre-filled PAT URL, validates token, stores only in keyring."""
    from PySide6.QtWidgets import QLineEdit

    from githelper.git_integration.github_service import get_token_creation_url
    from githelper.ui.dialogs.connect_github_dialog import ConnectGitHubDialog

    _ = QApplication.instance() or QApplication([])
    expected_url = (
        "https://github.com/settings/tokens/new"
        "?description=GitHelper&scopes=repo,workflow,read:user"
    )
    assert get_token_creation_url() == expected_url

    store = StateStore(tmp_path / "connect.db")
    gh = GitHubService(store)
    gh.disconnect()
    assert store.load_settings().github_disconnected is True

    with patch("githelper.common.security.webbrowser.open") as mock_open:
        dlg = ConnectGitHubDialog(gh, open_browser=True)
        mock_open.assert_called_once_with(expected_url)

        assert dlg.token_input.echoMode() == QLineEdit.EchoMode.Password
        assert dlg.connect_btn.isEnabled() is False

        dlg.eye_btn.click()
        assert dlg.token_input.echoMode() == QLineEdit.EchoMode.Normal
        dlg.eye_btn.click()
        assert dlg.token_input.echoMode() == QLineEdit.EchoMode.Password

        dlg.token_input.setText("ghp_mocked_token_value_12345")
        assert dlg.connect_btn.isEnabled() is True

        with patch.object(gh, "verify_token", return_value=(True, "newdev", "")):
            dlg._on_connect_clicked()
            for _ in range(100):
                QApplication.processEvents()
                if dlg.result() == ConnectGitHubDialog.DialogCode.Accepted:
                    break
                import time

                time.sleep(0.01)

        assert dlg.result() == ConnectGitHubDialog.DialogCode.Accepted
        saved = store.load_settings()
        assert saved.github_disconnected is False
        assert saved.github_username == "newdev"
        assert saved.github_token == ""
        assert gh.get_active_token() == "ghp_mocked_token_value_12345"

    # Secondary explicit system auth fallback
    gh.disconnect()
    with (
        patch.object(gh, "_detect_gh_cli_auth", return_value=""),
        patch.object(gh, "_detect_ssh_auth", return_value=""),
        patch.object(gh, "_detect_git_credential_manager", return_value=True),
        patch.object(gh, "_resolve_gcm_username", return_value="sysdev"),
    ):
        ok, user, method = gh.connect_with_system_auth()
        assert ok is True
        assert user == "sysdev"
        assert method == "Git Credential Manager"
        assert store.load_settings().github_disconnected is False


def test_all_five_themes_switch_and_persist(tmp_path: Path) -> None:
    """All 5 themes (including both High Contrast themes) switch live and persist across restarts."""
    from PySide6.QtGui import QPalette

    from githelper.domain.models import ThemeMode
    from githelper.ui.theme_manager import (
        SELECTABLE_THEMES,
        THEME_PALETTES,
        apply_theme,
        build_stylesheet,
        get_current_tokens,
    )

    app = QApplication.instance() or QApplication([])
    assert len(SELECTABLE_THEMES) == 5
    assert ThemeMode.DARK in SELECTABLE_THEMES
    assert ThemeMode.LIGHT in SELECTABLE_THEMES
    assert ThemeMode.MIDNIGHT in SELECTABLE_THEMES
    assert ThemeMode.HIGH_CONTRAST_DARK in SELECTABLE_THEMES
    assert ThemeMode.HIGH_CONTRAST_LIGHT in SELECTABLE_THEMES

    hcd = THEME_PALETTES[ThemeMode.HIGH_CONTRAST_DARK]
    assert hcd.bg_window == "#000000"
    assert hcd.text_primary == "#ffffff"
    assert hcd.border_width == 2
    assert hcd.is_high_contrast is True
    assert "check_black.svg" in build_stylesheet(hcd)

    hcl = THEME_PALETTES[ThemeMode.HIGH_CONTRAST_LIGHT]
    assert hcl.bg_window == "#ffffff"
    assert hcl.text_primary == "#000000"
    assert hcl.border_width == 2
    assert hcl.is_high_contrast is True

    db_path = tmp_path / "themes.db"
    store = StateStore(db_path)
    gh = GitHubService(store)
    with patch.object(gh, "get_connection_status", return_value=GitHubConnectionStatus()):
        win = MainWindow(state_store=store, github_service=gh)

        for mode in SELECTABLE_THEMES:
            _card, radio = win._theme_cards[mode]
            radio.setChecked(True)
            QApplication.processEvents()
            assert get_current_tokens().mode == mode
            assert app.palette().color(QPalette.ColorRole.Window).name().lower() == THEME_PALETTES[mode].bg_window
            assert store.load_settings().theme_mode == mode

        # Leave on High Contrast Dark and verify persistence across restart
        win._theme_cards[ThemeMode.HIGH_CONTRAST_DARK][1].setChecked(True)
        win.close()

    reloaded = StateStore(db_path).load_settings()
    assert reloaded.theme_mode == ThemeMode.HIGH_CONTRAST_DARK
    apply_theme(app, ThemeMode.DARK)


def test_toggle_switches_alignment_and_standalone_account_badge(tmp_path: Path) -> None:
    """ToggleSwitch emits & responds to Space/Enter; sensitivity presets align; badge sits standalone."""
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent

    from githelper.ui.widgets.toggle_switch import ToggleSwitch

    _ = QApplication.instance() or QApplication([])
    sw = ToggleSwitch("Enable backup")
    emitted: list[bool] = []
    sw.toggled.connect(emitted.append)
    assert sw.isChecked() is False

    sw.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Space, Qt.KeyboardModifier.NoModifier))
    assert sw.isChecked() is True
    assert emitted[-1] is True

    sw.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier))
    assert sw.isChecked() is False
    assert emitted[-1] is False

    repo, _ = _init_repo_with_remote(tmp_path, "align_repo")
    (repo / "sample.py").write_text("print('hi')\n")
    store = StateStore(tmp_path / "toggle.db")
    store.save_repository(RepositoryRecord(path=repo, display_name=repo.name))
    gh = GitHubService(store)

    with patch.object(gh, "get_connection_status", return_value=GitHubConnectionStatus()):
        win = MainWindow(state_store=store, github_service=gh)
        win.show()
        QApplication.processEvents()

        for attr in (
            "chk_start_at_login",
            "chk_start_minimized",
            "chk_show_notifications",
            "chk_confirm_push",
            "chk_warn_risky",
            "chk_show_tray_dot",
            "chk_smart_reminders",
            "chk_shutdown_reminders",
            "chk_battery_reminders",
            "chk_recovery_notifications",
            "chk_quiet_hours",
            "chk_crash_recovery",
            "chk_recovery_snapshots",
        ):
            assert isinstance(getattr(win, attr), ToggleSwitch)

        # Account badge lives outside page header bar inside standalone accountContainer
        assert win.account_badge.parent() is win.account_container
        assert win.account_container.objectName() == "accountContainer"

        # Sensitivity presets match slider 0 / 50 / 100
        win._preset_buttons["relaxed"].click()
        assert win.sens_slider.value() == 0
        assert "Relaxed" in win.sens_value_label.text()

        win._preset_buttons["balanced"].click()
        assert win.sens_slider.value() == 50
        assert "Balanced" in win.sens_value_label.text()

        win._preset_buttons["frequent"].click()
        assert win.sens_slider.value() == 100
        assert "Frequent" in win.sens_value_label.text()

        # Files to Save preserves multi-select checkable list items (not ToggleSwitch)
        assert win.files_list.count() >= 1
        assert bool(win.files_list.item(0).flags() & Qt.ItemFlag.ItemIsUserCheckable)
        win.close()


# ---------------------------------------------------------------------------
# 8. Core Mission: Token Injection, Identity Fallback, Push, Pull, Forks & Publish
# ---------------------------------------------------------------------------


def test_pat_token_injected_via_env_and_redacted_in_errors(tmp_path: Path) -> None:
    """Git push/fetch inject keyring PAT via GIT_CONFIG_* env vars and redact errors."""
    import base64

    from githelper.git_integration.errors import GitAuthError

    repo, _ = _init_repo_with_remote(tmp_path, "pat_repo")
    store = StateStore(tmp_path / "pat.db")
    gh = GitHubService(store)

    with patch.object(gh, "verify_token", return_value=(True, "patdev", "")):
        ok, _, _ = gh.connect_with_token("ghp_super_secret_pat_token_999")
        assert ok is True

    captured_calls: list[tuple[list[str], dict[str, str]]] = []

    def fake_run(cmd: list[str], **kwargs: object) -> MagicMock:
        env = dict(kwargs.get("env", {}) or {})  # type: ignore[arg-type]
        captured_calls.append((list(cmd), env))
        if "rev-parse" in cmd and "--show-toplevel" in cmd:
            return MagicMock(returncode=0, stdout=str(repo), stderr="")
        if cmd[1:] == ["remote"]:
            return MagicMock(returncode=0, stdout="origin\n", stderr="")
        return MagicMock(returncode=0, stdout="", stderr="")

    with patch("githelper.git_integration.git_client.subprocess.run", side_effect=fake_run):
        git_client.fetch(repo)
        git_client.push(repo)

    assert len(captured_calls) >= 2
    expected_b64 = base64.b64encode(b"x-access-token:ghp_super_secret_pat_token_999").decode("ascii")
    for cmd, env in captured_calls:
        if any(op in cmd for op in ("fetch", "push")):
            assert env.get("GIT_TERMINAL_PROMPT") == "0"
            assert env.get("GCM_INTERACTIVE") == "never"
            assert env.get("GIT_CONFIG_KEY_0") == "http.https://github.com/.extraheader"
            assert env.get("GIT_CONFIG_VALUE_0") == f"AUTHORIZATION: basic {expected_b64}"
            assert "ghp_super_secret_pat_token_999" not in " ".join(cmd)
            assert expected_b64 not in " ".join(cmd)

    # SSH remote fails with publickey error -> automatically retries with HTTPS insteadOf + PAT
    ssh_calls: list[dict[str, str]] = []

    def fake_ssh_then_https(cmd: list[str], **kwargs: object) -> MagicMock:
        env = dict(kwargs.get("env", {}) or {})  # type: ignore[arg-type]
        if "rev-parse" in cmd and "--show-toplevel" in cmd:
            return MagicMock(returncode=0, stdout=str(repo), stderr="")
        if "push" in cmd:
            ssh_calls.append(env)
            if len(ssh_calls) == 1:
                return MagicMock(returncode=128, stdout="", stderr="Permission denied (publickey).")
        return MagicMock(returncode=0, stdout="", stderr="")

    with patch("githelper.git_integration.git_client.subprocess.run", side_effect=fake_ssh_then_https):
        git_client.push(repo, branch="main")

    assert len(ssh_calls) == 2
    assert ssh_calls[1].get("GIT_CONFIG_KEY_1") == "url.https://github.com/.insteadOf"
    assert ssh_calls[1].get("GIT_CONFIG_VALUE_1") == "git@github.com:"

    # Error handling strips both raw PAT and base64 Basic Auth header
    bad_res = MagicMock(
        returncode=128,
        stdout="",
        stderr=f"fatal: AUTHORIZATION: basic {expected_b64} and ghp_super_secret_pat_token_999 Authentication failed",
    )
    with pytest.raises(GitAuthError) as exc_info:
        git_client._handle_git_error(bad_res, "git push")
    assert expected_b64 not in str(exc_info.value)
    assert "ghp_super_secret_pat_token_999" not in str(exc_info.value)


def test_missing_git_identity_falls_back_cleanly_on_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Commits never fail with 'Author identity unknown' when user.name/user.email are unset."""
    empty_global = tmp_path / "empty_gitconfig"
    empty_global.write_text("", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty_global))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.delenv("GIT_AUTHOR_NAME", raising=False)
    monkeypatch.delenv("GIT_AUTHOR_EMAIL", raising=False)
    monkeypatch.delenv("GIT_COMMITTER_NAME", raising=False)
    monkeypatch.delenv("GIT_COMMITTER_EMAIL", raising=False)

    repo = tmp_path / "no_id_repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-b", "main"], cwd=str(repo), check=True, capture_output=True)
    (repo / "hello.txt").write_text("hi\n", encoding="utf-8")

    name, email = git_client.get_git_user_identity(repo)
    assert name == "" and email == ""

    sha = git_client.selective_stage_and_commit(
        repo,
        "Commit without prior git config",
        ["hello.txt"],
        author_name="octodev",
    )
    assert len(sha) == 40
    log_out = subprocess.run(
        ["git", "log", "-1", "--format=%an <%ae>"],
        cwd=str(repo),
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    assert log_out == "octodev <octodev@users.noreply.github.com>"


def test_selective_staging_spaces_deleted_and_unselected(tmp_path: Path) -> None:
    """Selective staging handles spaces, deletions, untracked files, and keeps unchecked files out."""
    repo, _ = _init_repo_with_remote(tmp_path, "sel_repo")
    to_delete = repo / "remove me.txt"
    to_delete.write_text("bye\n", encoding="utf-8")
    subprocess.run(["git", "add", "remove me.txt"], cwd=str(repo), check=True)
    subprocess.run(["git", "commit", "-m", "Add file to delete"], cwd=str(repo), check=True, capture_output=True)

    to_delete.unlink()
    spaced = repo / "notes with spaces.txt"
    spaced.write_text("important\n", encoding="utf-8")
    ignored = repo / "leave_uncommitted.txt"
    ignored.write_text("draft\n", encoding="utf-8")

    changed = dict(git_client.get_changed_files(repo))
    # Reverse key/val isn't unique; check path set
    paths = {fp for _, fp in git_client.get_changed_files(repo)}
    assert "remove me.txt" in paths
    assert "notes with spaces.txt" in paths
    assert "leave_uncommitted.txt" in paths
    assert changed is not None

    git_client.selective_stage_and_commit(repo, "Stage selected only", ["notes with spaces.txt", "remove me.txt"])
    remaining = {fp for _, fp in git_client.get_changed_files(repo)}
    assert remaining == {"leave_uncommitted.txt"}


def test_push_unpushed_commits_button_and_new_branch_upstream(tmp_path: Path) -> None:
    """Unpushed commits enable 'Push (N commits)' and new branches push with -u upstream."""
    _ = QApplication.instance() or QApplication([])
    repo, bare = _init_repo_with_remote(tmp_path, "ahead_repo")

    # Create a new branch with 2 local commits and no upstream yet
    subprocess.run(["git", "checkout", "-b", "feature/save-work"], cwd=str(repo), check=True, capture_output=True)
    (repo / "f1.txt").write_text("1\n", encoding="utf-8")
    git_client.commit(repo, "Commit one", ["f1.txt"])
    (repo / "f2.txt").write_text("2\n", encoding="utf-8")
    git_client.commit(repo, "Commit two", ["f2.txt"])

    store = StateStore(tmp_path / "ahead.db")
    store.save_repository(RepositoryRecord(path=repo, display_name=repo.name))
    gh = GitHubService(store)

    with patch.object(gh, "get_connection_status", return_value=GitHubConnectionStatus()):
        win = MainWindow(state_store=store, github_service=gh)
        assert win.commit_push_btn.isEnabled() is True
        assert win.commit_push_btn.text() == "⬆ Push (3 commits)"
        assert win.commit_msg_input.isEnabled() is False

        # Real push sets upstream tracking automatically (`git push -u origin feature/save-work`)
        git_client.push(repo)
        assert git_client.get_unpushed_count(repo) == 0
        upstream_ref = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "@{u}"],
            cwd=str(repo),
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        assert upstream_ref == "origin/feature/save-work"

        # Remote bare repo received the branch
        heads = subprocess.run(
            ["git", "ls-remote", "--heads", str(bare), "feature/save-work"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        assert "refs/heads/feature/save-work" in heads
        win.close()


def test_non_fast_forward_update_pull_and_conflict_abort(tmp_path: Path) -> None:
    """Non-fast-forward rejection recovers via safe pull --rebase --autostash; conflicts abort cleanly."""
    from githelper.git_integration.errors import GitConflictError, GitNonFastForwardError

    bare = tmp_path / "remote.git"
    bare.mkdir()
    subprocess.run(["git", "init", "--bare", "-b", "main"], cwd=str(bare), check=True, capture_output=True)

    clone_a = tmp_path / "clone_a"
    subprocess.run(["git", "clone", str(bare), str(clone_a)], check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "DevA"], cwd=str(clone_a), check=True)
    subprocess.run(["git", "config", "user.email", "deva@example.com"], cwd=str(clone_a), check=True)
    (clone_a / "shared.txt").write_text("line1\nline2\nline3\n", encoding="utf-8")
    git_client.commit(clone_a, "Init")
    git_client.push(clone_a, branch="main")

    clone_b = tmp_path / "clone_b"
    subprocess.run(["git", "clone", str(bare), str(clone_b)], check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "DevB"], cwd=str(clone_b), check=True)
    subprocess.run(["git", "config", "user.email", "devb@example.com"], cwd=str(clone_b), check=True)

    # DevA pushes ahead
    (clone_a / "from_a.txt").write_text("a\n", encoding="utf-8")
    git_client.commit(clone_a, "A commit")
    git_client.push(clone_a)

    # DevB commits different file -> push rejected -> pull_update -> push succeeds
    (clone_b / "from_b.txt").write_text("b\n", encoding="utf-8")
    git_client.commit(clone_b, "B commit")
    with pytest.raises(GitNonFastForwardError):
        git_client.push(clone_b)

    ok, _msg = git_client.pull_update(clone_b)
    assert ok is True
    git_client.push(clone_b)
    assert git_client.get_unpushed_count(clone_b) == 0

    # Conflicting change: clone_a updates, edits shared.txt, pushes; clone_b edits same line -> conflict abort
    git_client.pull_update(clone_a)
    (clone_a / "shared.txt").write_text("A edit\nline2\nline3\n", encoding="utf-8")
    git_client.commit(clone_a, "A conflict edit")
    git_client.push(clone_a)

    (clone_b / "shared.txt").write_text("B conflict edit\nline2\nline3\n", encoding="utf-8")
    git_client.commit(clone_b, "B conflict edit")
    with pytest.raises(GitConflictError) as exc_info:
        git_client.pull_update(clone_b)
    assert "shared.txt" in str(exc_info.value)
    assert git_client.check_in_progress_operations(clone_b) == (False, "")


def test_fork_detection_badge_and_auto_fork_on_no_permission(tmp_path: Path) -> None:
    """Forked repos show 'Forked from ...' badge and ForkAndPushWorker forks, sets origin/upstream, and pushes."""
    from githelper.domain.models import GitHubRepoMetadata
    from githelper.ui.dialogs.commit_push_dialog import ForkAndPushWorker

    _ = QApplication.instance() or QApplication([])
    upstream_bare = tmp_path / "upstream_repo.git"
    upstream_bare.mkdir()
    subprocess.run(["git", "init", "--bare", "-b", "main"], cwd=str(upstream_bare), check=True, capture_output=True)

    fork_bare = tmp_path / "my_fork.git"
    fork_bare.mkdir()
    subprocess.run(["git", "init", "--bare", "-b", "main"], cwd=str(fork_bare), check=True, capture_output=True)

    local_repo = tmp_path / "cloned_external"
    local_repo.mkdir()
    subprocess.run(["git", "init", "-b", "main"], cwd=str(local_repo), check=True, capture_output=True)
    git_client.set_or_add_remote(local_repo, str(upstream_bare), "origin", allow_overwrite=True)
    (local_repo / "work.txt").write_text("change\n", encoding="utf-8")

    store = StateStore(tmp_path / "fork.db")
    gh = GitHubService(store)
    fork_meta = GitHubRepoMetadata(
        full_name="myuser/cool-repo",
        owner="myuser",
        name="cool-repo",
        is_fork=True,
        parent_full_name="original-owner/cool-repo",
        can_push=True,
        clone_url=str(fork_bare),
    )

    with patch.object(gh, "fork_repository", return_value=(True, fork_meta, "")):
        worker = ForkAndPushWorker(
            repo_path=local_repo,
            github_service=gh,
            owner="original-owner",
            repo_name="cool-repo",
            commit_message="Save my improvements",
            selected_files=["work.txt"],
            author_name="myuser",
            author_email="myuser@users.noreply.github.com",
        )
        results: list[tuple[bool, str, str, str]] = []
        worker.finished.connect(lambda ok, url, sha, msg: results.append((ok, url, sha, msg)))
        worker.run()

    assert len(results) == 1
    assert results[0][0] is True
    assert git_client.get_remote_url(local_repo, "upstream") == str(upstream_bare)
    assert git_client.get_remote_url(local_repo, "origin") == str(fork_bare)
    assert git_client.get_unpushed_count(local_repo) == 0

    # UI shows prominent Forked badge when upstream remote / fork metadata exists
    store.save_repository(RepositoryRecord(path=local_repo, display_name=local_repo.name))
    with patch.object(gh, "get_connection_status", return_value=GitHubConnectionStatus()):
        win = MainWindow(state_store=store, github_service=gh)
        assert win.fork_badge_label.isHidden() is False
        assert "Forked" in win.fork_badge_label.text()
        assert win.sync_fork_btn.isHidden() is False
        win.close()


def test_publish_repo_worker_initializes_creates_and_pushes(tmp_path: Path) -> None:
    """PublishRepoWorker turns a plain folder into a Git repo, attaches remote, commits, and pushes."""
    from githelper.domain.models import GitHubRepositorySummary
    from githelper.ui.dialogs.commit_push_dialog import PublishRepoWorker

    _ = QApplication.instance() or QApplication([])
    remote_bare = tmp_path / "published.git"
    remote_bare.mkdir()
    subprocess.run(["git", "init", "--bare", "-b", "main"], cwd=str(remote_bare), check=True, capture_output=True)

    folder = tmp_path / "BrandNewApp"
    folder.mkdir()
    (folder / "main.py").write_text("print('ready')\n", encoding="utf-8")

    store = StateStore(tmp_path / "pub.db")
    gh = GitHubService(store)
    summary = GitHubRepositorySummary(
        name="BrandNewApp",
        full_name="myuser/BrandNewApp",
        owner="myuser",
        html_url="https://github.com/myuser/BrandNewApp",
        clone_url=str(remote_bare),
        ssh_url="git@github.com:myuser/BrandNewApp.git",
        is_private=True,
    )

    with patch.object(gh, "create_repository", return_value=(True, summary, "")):
        worker = PublishRepoWorker(
            repo_path=folder,
            github_service=gh,
            repo_name="BrandNewApp",
            private=True,
            description="",
            commit_message="Initial publish",
            selected_files=["main.py"],
            author_name="myuser",
            author_email="myuser@users.noreply.github.com",
        )
        results: list[tuple[bool, str, str, str]] = []
        worker.finished.connect(lambda ok, url, sha, msg: results.append((ok, url, sha, msg)))
        worker.run()

    assert len(results) == 1
    assert results[0][0] is True
    assert git_client.is_git_repository(folder) is True
    assert git_client.get_remote_url(folder, "origin") == str(remote_bare)
    assert git_client.get_unpushed_count(folder) == 0


# ---------------------------------------------------------------------------
# 9. Security Hardening Regression & Static Codebase Audit Tests
# ---------------------------------------------------------------------------


def test_security_url_allowlist_and_git_ref_injection_guards(tmp_path: Path) -> None:
    """Block untrusted external URLs, Git flag injection, Zip Slip, and private key leaks."""
    import zipfile

    from githelper.common.security import (
        create_verified_ssl_context,
        is_safe_external_url,
        resolve_safe_subpath,
        safe_extract_zip,
        safe_open_external_url,
        validate_git_commit_ish,
        validate_git_ref_name,
        validate_remote_name,
        validate_safe_id,
    )
    from githelper.git_integration.errors import GitError

    # External URL allowlist
    assert is_safe_external_url("https://github.com/abhishekkr9406/Git-Helper/releases/latest") is True
    assert is_safe_external_url("https://git-scm.com/download/win") is True
    assert is_safe_external_url("https://www.ccleaner.com/recuva/download") is True
    assert is_safe_external_url("http://github.com/foo/bar") is False
    assert is_safe_external_url("file:///C:/Windows/System32/calc.exe") is False
    assert is_safe_external_url("https://evil.example.com/phish") is False
    assert is_safe_external_url("https://user:pass@github.com/foo") is False

    with patch("githelper.common.security.webbrowser.open") as mock_open:
        assert safe_open_external_url("https://evil.example.com") is False
        mock_open.assert_not_called()
        assert safe_open_external_url("https://github.com/settings/tokens/new") is True
        mock_open.assert_called_once()

    # TLS verified context
    ctx = create_verified_ssl_context()
    assert ctx.check_hostname is True

    # Git flag injection & ref validation
    for bad_ref in ("-u", "--upload-pack=calc", "main\x00evil", "feat..bar", "a b"):
        with pytest.raises(ValueError):
            validate_git_ref_name(bad_ref)
    with pytest.raises(ValueError):
        validate_git_commit_ish("--exec=bad")
    with pytest.raises(ValueError):
        validate_remote_name("-origin")
    with pytest.raises(ValueError):
        validate_safe_id("../escape")

    repo, _ = _init_repo_with_remote(tmp_path, "sec_repo")
    with pytest.raises(GitError):
        git_client.create_tag(repo, "-malicious-flag")

    # Bounded paths & Zip Slip block
    with pytest.raises(ValueError):
        resolve_safe_subpath(tmp_path, "../outside.txt")
    bad_zip = tmp_path / "slip.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("../../evil.txt", "pwn")
    with pytest.raises(ValueError):
        safe_extract_zip(bad_zip, tmp_path / "extract_target")

    # Private key redaction
    raw_pem = "-----BEGIN OPENSSH PRIVATE KEY-----\nAAAAB3Nza...\n-----END OPENSSH PRIVATE KEY-----"
    cleaned = redact_secrets(raw_pem)
    assert "AAAAB3Nza" not in cleaned
    assert "[REDACTED_PRIVATE_KEY]" in cleaned


def test_single_instance_user_access_and_payload_restriction() -> None:
    """SingleInstanceManager sets UserAccessOption and ignores non-ACTIVATE IPC payloads."""
    from PySide6.QtCore import QByteArray
    from PySide6.QtNetwork import QLocalServer

    from githelper.app.single_instance import SingleInstanceManager

    _ = QApplication.instance() or QApplication([])
    mgr = SingleInstanceManager(server_name="GitHelper_Test_Sec_IPC_v1")
    try:
        assert mgr.is_primary_instance(activate_if_running=False) is True
        assert mgr._server is not None
        assert bool(mgr._server.socketOptions() & QLocalServer.SocketOption.UserAccessOption)

        activated: list[bool] = []
        mgr.activation_requested.connect(lambda: activated.append(True))

        bad_sock = MagicMock()
        bad_sock.read.return_value = QByteArray(b"EXEC calc.exe")
        bad_sock.bytesAvailable.return_value = 0
        mgr._handle_client_data(bad_sock)
        assert activated == []

        ok_sock = MagicMock()
        ok_sock.read.return_value = QByteArray(b"ACTIVATE\n")
        ok_sock.bytesAvailable.return_value = 0
        mgr._handle_client_data(ok_sock)
        assert activated == [True]
    finally:
        mgr.close()


def test_source_tree_has_zero_dangerous_constructs_or_personal_paths() -> None:
    """Static security check over src/ confirms zero unsafe primitives, sockets, or personal paths."""
    import ast
    import re

    src_root = Path(__file__).resolve().parent.parent / "src" / "githelper"
    banned = [
        (re.compile(r"shell\s*=\s*True"), "shell=True"),
        (re.compile(r"\bpickle\."), "pickle."),
        (re.compile(r"yaml\.load\("), "yaml.load("),
        (re.compile(r"QTcpServer|QUdpSocket|HTTPServer|0\.0\.0\.0|\.bind\("), "network listener"),
        (re.compile(r"D:\\\\?Project|C:\\\\?Users\\\\?Abhishek", re.IGNORECASE), "personal filesystem path"),
    ]
    personal_user_re = re.compile(r"abhishekkr9406", re.IGNORECASE)
    for py_file in src_root.rglob("*.py"):
        text = py_file.read_text(encoding="utf-8")
        for pat, desc in banned:
            assert pat.search(text) is None, f"Disallowed {desc} found in {py_file}"
        # Only core/updater.py may reference the official public GitHub Releases slug
        if py_file.name != "updater.py":
            assert personal_user_re.search(text) is None, (
                f"Unexpected developer username found in {py_file}"
            )

        tree = ast.parse(text, filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in ("eval", "exec"), (
                    f"Disallowed call {node.func.id}() found in {py_file}"
                )


def test_workflow_scope_and_non_fast_forward_push_error_classification() -> None:
    """Missing workflow scope raises GitAuthError (not GitNonFastForwardError) on push rejection."""
    from githelper.git_integration.git_client import (
        GitAuthError,
        GitCommandFailedError,
        GitNonFastForwardError,
    )

    workflow_stderr = (
        "To https://github.com/example-user/example-repo.git\n"
        " ! [remote rejected] main -> main (refusing to allow a Personal Access Token "
        "to create or update workflow `.github/workflows/release.yml` without `workflow` scope)\n"
        "error: failed to push some refs to 'https://github.com/example-user/example-repo.git'\n"
    )
    res_wf = MagicMock(returncode=1, stdout="", stderr=workflow_stderr)
    with pytest.raises(GitAuthError) as exc_wf:
        git_client._handle_git_error(res_wf, "git push")
    assert "workflow" in str(exc_wf.value).lower()
    assert not isinstance(exc_wf.value, GitNonFastForwardError)

    hook_stderr = (
        "remote: error: GH013: Repository rule violations found for refs/heads/main.\n"
        "error: failed to push some refs to 'https://github.com/example-user/example-repo.git'\n"
    )
    res_hook = MagicMock(returncode=1, stdout="", stderr=hook_stderr)
    with pytest.raises(GitCommandFailedError) as exc_hook:
        git_client._handle_git_error(res_hook, "git push")
    assert not isinstance(exc_hook.value, GitNonFastForwardError)

    nff_stderr = (
        " ! [rejected] main -> main (non-fast-forward)\n"
        "error: failed to push some refs to 'https://github.com/example-user/example-repo.git'\n"
        "hint: Updates were rejected because the tip of your current branch is behind\n"
    )
    res_nff = MagicMock(returncode=1, stdout="", stderr=nff_stderr)
    with pytest.raises(GitNonFastForwardError):
        git_client._handle_git_error(res_nff, "git push")


def test_clean_token_url_and_bundled_guide_asset(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Token creation URL is strictly clean and token_guide.png resolves from source and _MEIPASS."""
    import sys

    from githelper.assets import get_token_guide_path
    from githelper.git_integration.github_service import get_token_creation_url

    url = get_token_creation_url()
    assert url == "https://github.com/settings/tokens/new?description=GitHelper&scopes=repo,workflow,read:user"
    assert not any(ch in url for ch in "[]() \t\r\n")

    # Source resolution
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)
    src_asset = get_token_guide_path()
    assert src_asset.exists()
    assert src_asset.name == "token_guide.png"
    assert src_asset.stat().st_size > 1000

    # PyInstaller _MEIPASS resolution
    bundled = tmp_path / "meipass" / "githelper" / "assets" / "token_guide.png"
    bundled.parent.mkdir(parents=True, exist_ok=True)
    bundled.write_bytes(src_asset.read_bytes())
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "meipass"), raising=False)
    assert get_token_guide_path() == bundled


def test_all_token_types_and_rate_limit_fallback_supported(tmp_path: Path) -> None:
    """Classic minimal/full PATs, Fine-Grained PATs (no X-OAuth-Scopes, 403 /user), and gho_ connect."""
    import base64
    import io
    import json
    import urllib.error

    store = StateStore(tmp_path / "tokens.db")
    gh = GitHubService(store)
    vault: dict[str, str] = {}

    def _mock_open_for_case(
        token_expect: str,
        user_code: int,
        user_body: dict[str, object] | None = None,
        headers_out: dict[str, str] | None = None,
        rate_limit_ok: bool = True,
    ) -> object:
        def _fake_urlopen(req: object, timeout: float = 8.0, context: object = None) -> object:
            _ = (timeout, context)
            req_url = getattr(req, "full_url", "")
            req_headers = {k.lower(): v for k, v in getattr(req, "headers", {}).items()}
            assert req_headers.get("authorization") == f"Bearer {token_expect}"
            if headers_out is not None:
                headers_out.update(req_headers)
            if req_url.endswith("/user"):
                if user_code == 200:
                    resp = MagicMock()
                    resp.__enter__.return_value = resp
                    resp.read.return_value = json.dumps(user_body or {"login": "octo"}).encode("utf-8")
                    # Explicitly omit X-OAuth-Scopes header (matches Fine-Grained PAT)
                    resp.headers = {}
                    return resp
                raise urllib.error.HTTPError(
                    req_url, user_code, "Forbidden", hdrs=None, fp=io.BytesIO(b"{}")  # type: ignore[arg-type]
                )
            if req_url.endswith("/rate_limit"):
                if rate_limit_ok:
                    resp = MagicMock()
                    resp.__enter__.return_value = resp
                    resp.read.return_value = b'{"resources":{"core":{"limit":5000}}}'
                    return resp
                raise urllib.error.HTTPError(
                    req_url, 401, "Unauthorized", hdrs=None, fp=io.BytesIO(b"{}")  # type: ignore[arg-type]
                )
            raise AssertionError(f"Unexpected URL: {req_url}")

        return _fake_urlopen

    with (
        patch.object(gh, "_set_keyring_token", side_effect=lambda t: vault.__setitem__("tok", t)),
        patch.object(gh, "_get_keyring_token", side_effect=lambda: vault.get("tok", "")),
        patch.object(gh, "_delete_keyring_token", side_effect=lambda: vault.pop("tok", None)),
    ):
        # 1. Minimal Classic repo-only PAT (no X-OAuth-Scopes workflow required)
        tok_classic_min = "ghp_minimalRepoOnlyToken1234567890"
        seen_headers: dict[str, str] = {}
        with patch(
            "githelper.git_integration.github_service.urllib.request.urlopen",
            side_effect=_mock_open_for_case(tok_classic_min, 200, {"login": "classic_min"}, seen_headers),
        ):
            ok, user, err = gh.connect_with_token(tok_classic_min)
            assert (ok, user, err) == (True, "classic_min", "GitHub connected successfully.")
            assert seen_headers.get("x-github-api-version") == "2022-11-28"
            st = gh.get_connection_status(force_refresh=True)
            assert st.is_connected is True
            assert "Classic Token" in st.auth_method

        # 2. Full Classic PAT
        tok_classic_full = "ghp_fullClassicWorkflowToken123456"
        with patch(
            "githelper.git_integration.github_service.urllib.request.urlopen",
            side_effect=_mock_open_for_case(tok_classic_full, 200, {"login": "classic_full"}),
        ):
            ok, user, _ = gh.connect_with_token(tok_classic_full)
            assert ok is True and user == "classic_full"
            assert "Classic Token" in gh.get_connection_status(force_refresh=True).auth_method

        # 3. Fine-Grained PAT returning 200 on /user without X-OAuth-Scopes
        tok_fg_200 = "github_pat_11ABC_fine_grained_token_200"
        with patch(
            "githelper.git_integration.github_service.urllib.request.urlopen",
            side_effect=_mock_open_for_case(tok_fg_200, 200, {"login": "fg_user"}),
        ):
            ok, user, _ = gh.connect_with_token(tok_fg_200)
            assert ok is True and user == "fg_user"
            assert "Fine-Grained Token" in gh.get_connection_status(force_refresh=True).auth_method

        # 4. Tightly scoped Fine-Grained PAT returning 403 on /user -> /rate_limit fallback
        tok_fg_403 = "github_pat_11XYZ_contents_only_403_fallback"
        with patch(
            "githelper.git_integration.github_service.urllib.request.urlopen",
            side_effect=_mock_open_for_case(tok_fg_403, 403, rate_limit_ok=True),
        ), patch.object(gh, "_resolve_fallback_username", return_value="GitHub User"):
            ok, user, _ = gh.connect_with_token(tok_fg_403)
            assert ok is True and user == "GitHub User"
            st = gh.get_connection_status(force_refresh=True)
            assert st.is_connected is True
            assert "Fine-Grained Token" in st.auth_method

        # 5. OAuth / Device token (gho_...) + git env injection check
        tok_oauth = "gho_deviceFlowOAuthToken987654321"
        with patch(
            "githelper.git_integration.github_service.urllib.request.urlopen",
            side_effect=_mock_open_for_case(tok_oauth, 200, {"login": "oauth_user"}),
        ):
            ok, user, _ = gh.connect_with_token(tok_oauth)
            assert ok is True and user == "oauth_user"
            assert "GitHub Sign-In" in gh.get_connection_status(force_refresh=True).auth_method

        for sample_tok in (tok_classic_min, tok_fg_403, tok_oauth):
            env: dict[str, str] = {}
            with patch("githelper.git_integration.git_client._get_keyring_token_raw", return_value=sample_tok):
                injected = git_client._inject_keyring_github_auth(env)
            expected_b64 = base64.b64encode(f"x-access-token:{sample_tok}".encode()).decode("ascii")
            assert injected is True
            assert env.get("GIT_CONFIG_KEY_0") == "http.https://github.com/.extraheader"
            assert env.get("GIT_CONFIG_VALUE_0") == f"AUTHORIZATION: basic {expected_b64}"


def test_github_device_flow_state_machine_and_dialog(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Device flow handles pending -> slow_down -> access_token, expiry, cancel, and UI state."""
    import json
    import threading

    from githelper.common import oauth_config
    from githelper.git_integration import device_auth
    from githelper.ui.dialogs.connect_github_dialog import ConnectGitHubDialog
    from githelper.ui.theme_manager import ThemeMode, apply_theme

    # 1. Code request + poll state machine: authorization_pending -> slow_down -> access_token
    responses = [
        {"device_code": "dc_secret_123", "user_code": "ABCD-1234", "verification_uri": "https://github.com/login/device", "expires_in": 900, "interval": 1},
        {"error": "authorization_pending"},
        {"error": "slow_down", "interval": 3},
        {"access_token": "gho_approved_device_token_777"},
    ]
    call_idx = {"i": 0}
    sleeps: list[float] = []

    def _fake_urlopen(req: object, timeout: float = 10.0, context: object = None) -> object:
        _ = (req, timeout, context)
        payload = responses[call_idx["i"]]
        call_idx["i"] += 1
        resp = MagicMock()
        resp.__enter__.return_value = resp
        resp.read.return_value = json.dumps(payload).encode("utf-8")
        return resp

    with patch("githelper.git_integration.device_auth.urllib.request.urlopen", side_effect=_fake_urlopen):
        code = device_auth.request_device_code("Iv1.testclientid")
        assert code.user_code == "ABCD-1234"
        statuses: list[str] = []
        res = device_auth.poll_for_device_token(
            "Iv1.testclientid",
            code,
            on_status=lambda r: statuses.append(r.status),
            sleep_fn=lambda s: sleeps.append(s),
        )
        assert res.status == "authorized"
        assert res.access_token == "gho_approved_device_token_777"
        assert statuses == ["pending", "slow_down"]
        assert sleeps == [1.0, 1.0, 3.0]

    # 2. Expired token handling
    with patch(
        "githelper.git_integration.device_auth._post_form_json",
        return_value={"error": "expired_token"},
    ):
        expired = device_auth.poll_for_device_token(
            "Iv1.testclientid",
            code,
            sleep_fn=lambda _: None,
        )
        assert expired.status == "expired"

    # 3. Cancel handling
    ev = threading.Event()
    ev.set()
    cancelled = device_auth.poll_for_device_token("Iv1.testclientid", code, cancel_event=ev)
    assert cancelled.status == "cancelled"

    # 4. ConnectGitHubDialog UI behavior with/without OAuth client ID + Visual Guide + Paste feedback
    app = QApplication.instance() or QApplication([])
    assert isinstance(app, QApplication)
    store = StateStore(tmp_path / "ui_connect.db")
    gh = GitHubService(store)

    # Empty client ID hides Device Flow button cleanly
    monkeypatch.setattr(oauth_config, "GITHUB_OAUTH_CLIENT_ID", "")
    apply_theme(app, ThemeMode.LIGHT)
    dlg = ConnectGitHubDialog(gh, open_browser=False)
    assert dlg.device_frame.isHidden() is True
    assert dlg.guide_image_frame.isHidden() is False
    assert dlg.guide_image_label.pixmap() is not None and not dlg.guide_image_label.pixmap().isNull()

    # Toggle guide visibility & simple token tip
    dlg.guide_toggle_btn.click()
    assert dlg.guide_image_frame.isHidden() is True
    dlg.guide_toggle_btn.click()
    assert dlg.guide_image_frame.isHidden() is False
    dlg.simple_tip_btn.click()
    assert dlg.simple_tip_panel.isHidden() is False

    # Paste + live token hint
    clip = QApplication.clipboard()
    assert clip is not None
    clip.setText("github_pat_11_pasted_test_value")
    dlg.paste_btn.click()
    assert dlg.token_input.text() == "github_pat_11_pasted_test_value"
    assert "Fine-Grained GitHub Token detected" in dlg.token_hint_label.text()
    dlg.token_input.setText("ghp_123456")
    assert "Classic GitHub Token detected" in dlg.token_hint_label.text()
    dlg.token_input.setText("gho_123456")
    assert "GitHub OAuth Token detected" in dlg.token_hint_label.text()
    dlg.token_input.setText("custom_value")
    assert "usually start with ghp_ or github_pat_" in dlg.token_hint_label.text()
    dlg.close()

    # Non-empty OAuth client ID displays Device Flow panel cleanly in Dark / High Contrast themes
    monkeypatch.setattr(oauth_config, "GITHUB_OAUTH_CLIENT_ID", "Iv1.demoClientId")
    apply_theme(app, ThemeMode.HIGH_CONTRAST_DARK)
    dlg_dev = ConnectGitHubDialog(gh, open_browser=False)
    assert dlg_dev.device_frame.isHidden() is False
    assert dlg_dev.device_login_btn.isHidden() is False
    dlg_dev.close()
    apply_theme(app, ThemeMode.DARK)


def test_version_is_1_1_2_across_app_and_packaging(tmp_path: Path) -> None:
    """App, QApplication, pyproject.toml, Inno Setup, and build script agree cleanly on 1.1.2."""
    import tomllib

    import githelper
    from githelper.common.constants import APP_VERSION

    repo_root = Path(__file__).resolve().parent.parent
    assert githelper.__version__ == "1.1.2"
    assert APP_VERSION == "1.1.2"

    with open(repo_root / "pyproject.toml", "rb") as f:
        pyproject_ver = tomllib.load(f)["project"]["version"]
    assert pyproject_ver == "1.1.2"

    iss_text = (repo_root / "installer" / "GitHelper.iss").read_text(encoding="utf-8")
    assert '#define AppVersion "1.1.2"' in iss_text
    assert "AppId={{8D7B2B1C-5E49-4F0A-91D4-4F92C51B2E01}" in iss_text
    assert "UsePreviousAppDir=yes" in iss_text
    assert "UsePreviousGroup=yes" in iss_text
    assert "UsePreviousTasks=yes" in iss_text
    assert "AppMutex=GitHelper_SingleInstance_Mutex_Key" in iss_text
    assert "CloseApplications=force" in iss_text
    assert "RestartApplications=yes" in iss_text

    # No hardcoded stale version strings in app source or build script
    for py_file in (repo_root / "src" / "githelper").rglob("*.py"):
        content = py_file.read_text(encoding="utf-8")
        assert "1.0.0" not in content, f"Stale 1.0.0 in {py_file}"
        assert "1.1.0" not in content, f"Stale 1.1.0 in {py_file}"
        assert "1.1.1" not in content, f"Stale 1.1.1 in {py_file}"
    build_bat = (repo_root / "scripts" / "build.bat").read_text(encoding="utf-8")
    assert "1.0.0" not in build_bat and "1.1.0" not in build_bat and "1.1.1" not in build_bat

    # Orchestrator sets QApplication.applicationVersion() to 1.1.2
    app = QApplication.instance() or QApplication([])
    assert isinstance(app, QApplication)
    with patch("githelper.app.orchestrator.get_default_data_dir", return_value=tmp_path), \
         patch("githelper.app.orchestrator.startup_manager.is_autostart_enabled", return_value=False), \
         patch("githelper.app.orchestrator.SingleInstanceManager.is_primary_instance", return_value=True), \
         patch("githelper.ui.tray_icon.GitHelperTrayIcon.show"), \
         patch.object(app, "exec", return_value=0):
        orch = Orchestrator(db_path=tmp_path / "ver.db")
        try:
            orch.run(["GitHelper.exe", "--autostart"])
            assert app.applicationVersion() == "1.1.2"
        finally:
            orch.shutdown()


def test_single_instance_quit_signal_and_orchestrator_quit_flag(tmp_path: Path) -> None:
    """SingleInstanceManager handles fixed QUIT IPC payload and Orchestrator handles --quit cleanly."""
    from PySide6.QtCore import QByteArray

    from githelper.app.single_instance import SINGLE_INSTANCE_MUTEX_NAME, SingleInstanceManager

    _ = QApplication.instance() or QApplication([])
    assert SINGLE_INSTANCE_MUTEX_NAME == "GitHelper_SingleInstance_Mutex_Key"

    srv_name = "GitHelper_Test_Quit_IPC_v1"
    primary = SingleInstanceManager(server_name=srv_name)
    client = SingleInstanceManager(server_name=srv_name)
    try:
        assert primary.is_primary_instance(activate_if_running=False) is True
        quit_events: list[bool] = []
        primary.quit_requested.connect(lambda: quit_events.append(True))

        sent = client.request_quit_running_instance(timeout_ms=1000)
        assert sent is True

        for _ in range(40):
            QApplication.processEvents()
            if quit_events:
                break
        assert quit_events == [True]

        # Direct socket read unit test for QUIT vs garbage payload
        bad_sock = MagicMock()
        bad_sock.read.return_value = QByteArray(b"SHUTDOWN NOW")
        bad_sock.bytesAvailable.return_value = 0
        primary._handle_client_data(bad_sock)
        assert quit_events == [True]
    finally:
        client.close()
        primary.close()
        QApplication.processEvents()

    # Orchestrator --quit returns 0 immediately without starting UI
    orch_quit = Orchestrator(db_path=tmp_path / "quit_only.db")
    try:
        with patch("githelper.app.single_instance.SingleInstanceManager.request_quit_running_instance", return_value=False) as mock_q:
            rc = orch_quit.run(["GitHelper.exe", "--quit"])
            assert rc == 0
            mock_q.assert_called_once()
    finally:
        orch_quit.shutdown()


def test_updater_semver_mode_detection_and_strict_sha256_verification(tmp_path: Path) -> None:
    """Updater compares semver, detects installed vs standalone assets, and strictly enforces SHA-256."""
    import hashlib

    from githelper.core import updater

    # Semver comparison
    assert updater.is_newer_version("v1.1.2", "1.1.1") is True
    assert updater.is_newer_version("v1.1.1", "1.1.0") is True
    assert updater.is_newer_version("1.2.0", "1.1.2") is True
    assert updater.is_newer_version("v1.1.2", "1.1.2") is False
    assert updater.is_newer_version("1.1.1", "1.1.2") is False

    # Redirect / URL allowlist
    assert updater.is_safe_release_url("https://github.com/abhishekkr9406/Git-Helper/releases/latest") is True
    assert updater.is_safe_release_url("https://objects.githubusercontent.com/github-production-release/GitHelper.exe") is True
    assert updater.is_safe_release_url("http://github.com/insecure") is False
    assert updater.is_safe_release_url("https://evil.example.com/GitHelper.exe") is False

    # Install mode detection: installed (unins000.exe sibling) vs standalone
    inst_dir = tmp_path / "InstalledApp"
    inst_dir.mkdir()
    inst_exe = inst_dir / "GitHelper.exe"
    inst_exe.write_bytes(b"exe")
    (inst_dir / "unins000.exe").write_bytes(b"unins")
    mode_inst, path_inst = updater.detect_install_mode(inst_exe)
    assert mode_inst == "installed" and path_inst == inst_dir

    port_dir = tmp_path / "PortableApp"
    port_dir.mkdir()
    port_exe = port_dir / "GitHelper.exe"
    port_exe.write_bytes(b"exe")
    with patch("githelper.core.updater._is_registered_install_dir", return_value=False):
        mode_port, path_port = updater.detect_install_mode(port_exe)
    assert mode_port == "standalone" and path_port == port_exe

    # Asset selection per mode
    release = updater.ReleaseInfo(
        tag_name="v1.2.0",
        version="1.2.0",
        html_url="https://github.com/abhishekkr9406/Git-Helper/releases/tag/v1.2.0",
        body="Release notes",
        assets=(
            updater.ReleaseAsset(
                name="GitHelper-Setup-v1.2.0.exe",
                download_url="https://github.com/abhishekkr9406/Git-Helper/releases/download/v1.2.0/GitHelper-Setup-v1.2.0.exe",
                size=100,
            ),
            updater.ReleaseAsset(
                name="GitHelper.exe",
                download_url="https://github.com/abhishekkr9406/Git-Helper/releases/download/v1.2.0/GitHelper.exe",
                size=80,
            ),
            updater.ReleaseAsset(
                name="SHA256SUMS.txt",
                download_url="https://github.com/abhishekkr9406/Git-Helper/releases/download/v1.2.0/SHA256SUMS.txt",
                size=64,
            ),
        ),
    )
    inst_bin, inst_sums = updater.select_release_assets(release, "installed")
    assert inst_bin is not None and inst_bin.name == "GitHelper-Setup-v1.2.0.exe"
    assert inst_sums is not None and inst_sums.name == "SHA256SUMS.txt"

    port_bin, port_sums = updater.select_release_assets(release, "standalone")
    assert port_bin is not None and port_bin.name == "GitHelper.exe"
    assert port_sums is not None

    # SHA-256 verification: matching hash succeeds; tampered or missing hash aborts & cleans up
    payload_bytes = b"verified-githelper-binary-content"
    good_hash = hashlib.sha256(payload_bytes).hexdigest()
    good_sums = f"\ufeff{good_hash}  GitHelper.exe\n"

    dl_dir_ok = tmp_path / "dl_ok"

    def _mock_dl_good(
        url: str,
        dest_path: Path | None = None,
        **_kwargs: object,
    ) -> bytes:
        if url.endswith("SHA256SUMS.txt"):
            return good_sums.encode("utf-8")
        assert dest_path is not None
        dest_path.write_bytes(payload_bytes)
        return b""

    with patch("githelper.core.updater._download_with_retry", side_effect=_mock_dl_good):
        ok, path_out, resolved_mode, err = updater.download_and_verify_release(
            release, mode="standalone", download_dir=dl_dir_ok
        )
    assert ok is True and err == "" and resolved_mode == "standalone"
    assert path_out is not None and path_out.exists()

    # Tampered binary must fail and delete the temp file
    dl_dir_bad = tmp_path / "dl_bad"

    def _mock_dl_tampered(
        url: str,
        dest_path: Path | None = None,
        **_kwargs: object,
    ) -> bytes:
        if url.endswith("SHA256SUMS.txt"):
            return good_sums.encode("utf-8")
        assert dest_path is not None
        dest_path.write_bytes(b"TAMPERED_MALICIOUS_PAYLOAD")
        return b""

    with patch("githelper.core.updater._download_with_retry", side_effect=_mock_dl_tampered):
        ok_bad, path_bad, _m, err_bad = updater.download_and_verify_release(
            release, mode="standalone", download_dir=dl_dir_bad
        )
    assert ok_bad is False and path_bad is None
    assert "mismatch" in err_bad.lower()
    assert not (dl_dir_bad / "GitHelper.exe").exists()

    # Standalone swap script generation includes backup + rollback + target replacement
    ps_script = updater.write_standalone_swap_script(
        downloaded_exe=path_out,
        target_exe=port_exe,
        parent_pid=999999,
        relaunch_args=["--autostart"],
        script_path=tmp_path / "swap.ps1",
    )
    ps_text = ps_script.read_text(encoding="utf-8")
    assert "$BackupExe" in ps_text
    assert "--autostart" in ps_text


def test_is_busy_defers_auto_update_and_toggles_persist(tmp_path: Path) -> None:
    """Orchestrator.is_busy() blocks mid-commit restart until idle, and Update toggles persist."""
    from githelper.core import updater
    from githelper.domain.models import ThemeMode
    from githelper.ui.theme_manager import apply_theme

    app = QApplication.instance() or QApplication([])
    assert isinstance(app, QApplication)
    apply_theme(app, ThemeMode.DARK)

    db_path = tmp_path / "updater_ui.db"
    store = StateStore(db_path)
    gh = GitHubService(store)

    # Toggle persistence in MainWindow Settings -> General -> Software Updates
    with patch.object(gh, "get_connection_status", return_value=GitHubConnectionStatus()):
        win = MainWindow(state_store=store, github_service=gh)
        assert win.chk_notify_updates.isChecked() is True
        assert win.chk_auto_update.isChecked() is False

        win.chk_notify_updates.setChecked(False)
        win.chk_auto_update.setChecked(True)
        QApplication.processEvents()

        reloaded = store.load_settings()
        assert reloaded.notify_on_updates is False
        assert reloaded.auto_update_enabled is True
        win.close()

    # Busy deferral test on Orchestrator
    with patch("githelper.app.orchestrator.get_default_data_dir", return_value=tmp_path):
        orch = Orchestrator(db_path=db_path)
        fake_rel = updater.ReleaseInfo(
            tag_name="v1.2.0",
            version="1.2.0",
            html_url="https://github.com/abhishekkr9406/Git-Helper/releases/tag/v1.2.0",
            body="Notes",
            assets=(),
        )
        fake_file = tmp_path / "GitHelper.exe"
        fake_file.write_bytes(b"ok")

        orch._is_git_busy = True
        assert orch.is_busy() is True

        with patch.object(orch, "_execute_update_and_exit") as mock_exec:
            applied_now = orch.request_apply_update(fake_rel, fake_file, "standalone", silent=True)
            assert applied_now is False
            mock_exec.assert_not_called()
            assert orch._deferred_update is not None

            orch._is_git_busy = False
            assert orch.is_busy() is False
            orch._try_apply_deferred_update()
            mock_exec.assert_called_once_with(fake_rel, fake_file, "standalone", True)

        orch.shutdown()


def test_sqlite_forward_migration_preserves_repos_and_settings(tmp_path: Path) -> None:
    """Upgrading an older v1 SQLite database preserves every tracked repo, key, and setting."""
    import sqlite3

    legacy_db = tmp_path / "legacy_v1.db"
    conn = sqlite3.connect(str(legacy_db))
    conn.executescript(
        """
        CREATE TABLE repositories (
            path TEXT PRIMARY KEY,
            display_name TEXT NOT NULL,
            status TEXT NOT NULL,
            push_pending INTEGER NOT NULL DEFAULT 0,
            last_commit_hash TEXT,
            last_commit_time TIMESTAMP,
            last_reminder_time TIMESTAMP,
            snooze_until TIMESTAMP
        );
        CREATE TABLE app_settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE schema_version (
            version INTEGER PRIMARY KEY
        );
        INSERT INTO schema_version (version) VALUES (1);
        INSERT INTO repositories (path, display_name, status, push_pending)
        VALUES ('C:/Users/Dev/MyProject', 'MyProject', 'idle', 1);
        INSERT INTO app_settings (key, value) VALUES
            ('github_username', 'octodev'),
            ('quiet_hours_start', '23:00'),
            ('quiet_hours_end', '07:00'),
            ('theme_mode', 'light');
        """
    )
    conn.commit()
    conn.close()

    # Open with v1.1.1 StateStore -> runs forward migrations idempotently
    store = StateStore(legacy_db)
    repos = store.load_repositories()
    assert len(repos) == 1
    assert repos[0].display_name == "MyProject"
    assert repos[0].push_pending is True
    assert repos[0].is_git_repo is True

    settings = store.load_settings()
    assert settings.github_username == "octodev"
    assert settings.quiet_hours_start == "23:00"
    assert settings.quiet_hours_end == "07:00"
    assert settings.notify_on_updates is True
    assert settings.auto_update_enabled is False

    # Re-opening a second time must also remain completely idempotent
    store2 = StateStore(legacy_db)
    assert len(store2.load_repositories()) == 1


def test_startup_handles_non_git_deleted_and_corrupted_repos_without_crashing(tmp_path: Path) -> None:
    """MainWindow starts and switches cleanly with non-Git, missing, corrupted, and valid repos."""
    from githelper.diagnostics.error_boundary import handle_uncaught_exception

    _ = QApplication.instance() or QApplication([])

    # 1. Plain non-Git folder EVEN with stale is_git_repo=True in SQLite
    plain_dir = tmp_path / "plain_notes"
    plain_dir.mkdir()
    (plain_dir / "notes.txt").write_text("hello\n", encoding="utf-8")

    store1 = StateStore(tmp_path / "non_git.db")
    store1.save_repository(RepositoryRecord(path=plain_dir, display_name="plain_notes", is_git_repo=True))
    gh1 = GitHubService(store1)
    with patch.object(gh1, "get_connection_status", return_value=GitHubConnectionStatus()):
        win1 = MainWindow(state_store=store1, github_service=gh1)
        win1.show()
        QApplication.processEvents()
        assert win1.non_git_guide_row.isVisible() is True
        assert "Not a Git repository yet" in win1.non_git_lbl.text()
        assert win1.missing_folder_card.isVisible() is False
        assert win1.files_list.count() == 1
        win1.close()

    # 2. Missing / deleted folder on disk
    deleted_dir = tmp_path / "moved_or_deleted"
    store2 = StateStore(tmp_path / "deleted.db")
    store2.save_repository(RepositoryRecord(path=deleted_dir, display_name="moved_or_deleted", is_git_repo=True))
    gh2 = GitHubService(store2)
    with patch.object(gh2, "get_connection_status", return_value=GitHubConnectionStatus()):
        win2 = MainWindow(state_store=store2, github_service=gh2)
        win2.show()
        QApplication.processEvents()
        assert win2.missing_folder_card.isVisible() is True
        assert "Folder not found on disk" in win2.missing_folder_desc.text()
        assert win2.commit_push_btn.isEnabled() is False
        assert win2.remove_repo_btn.isEnabled() is True

        removed: list[Path] = []
        win2.remove_repository_requested.connect(removed.append)
        win2.missing_remove_btn.click()
        assert removed == [deleted_dir]
        win2.close()

    # 3. Corrupted .git directory
    corrupt_dir = tmp_path / "corrupt_repo"
    (corrupt_dir / ".git").mkdir(parents=True)
    (corrupt_dir / ".git" / "HEAD").write_text("CORRUPTED_GARBAGE", encoding="utf-8")

    store3 = StateStore(tmp_path / "corrupt.db")
    store3.save_repository(RepositoryRecord(path=corrupt_dir, display_name="corrupt_repo", is_git_repo=True))
    gh3 = GitHubService(store3)
    with patch.object(gh3, "get_connection_status", return_value=GitHubConnectionStatus()):
        win3 = MainWindow(state_store=store3, github_service=gh3)
        win3.show()
        QApplication.processEvents()
        assert win3.non_git_guide_row.isVisible() is True
        assert "corrupted" in win3.non_git_lbl.text().lower()
        assert win3.commit_push_btn.isEnabled() is False
        win3.close()

    # 4. Mixed DB: deleted/invalid repo + valid Git repository -> switching works cleanly
    valid_repo, _remote = _init_repo_with_remote(tmp_path, "valid_repo")
    (valid_repo / "work.py").write_text("x = 1\n", encoding="utf-8")

    store4 = StateStore(tmp_path / "mixed.db")
    store4.save_repository(RepositoryRecord(path=deleted_dir, display_name="aa_deleted", is_git_repo=True))
    store4.save_repository(RepositoryRecord(path=valid_repo, display_name="valid_repo", is_git_repo=True))
    gh4 = GitHubService(store4)
    with patch.object(gh4, "get_connection_status", return_value=GitHubConnectionStatus()):
        win4 = MainWindow(state_store=store4, github_service=gh4)
        win4.show()
        QApplication.processEvents()

        # Starts cleanly even if invalid/missing entry appears first
        valid_idx = -1
        for i in range(win4.repo_combo.count()):
            if win4.repo_combo.itemData(i) == valid_repo:
                valid_idx = i
                break
        assert valid_idx >= 0
        win4.repo_combo.setCurrentIndex(valid_idx)
        QApplication.processEvents()

        assert win4.missing_folder_card.isVisible() is False
        assert win4.repo_card.isVisible() is True
        win4.commit_msg_input.setText("Save valid work")
        assert win4.commit_push_btn.isEnabled() is True
        win4.close()

    # 5. Global exception boundary redacts secrets before logging/showing dialog
    try:
        raise RuntimeError("Push error using token ghp_SuperSecretTestValue12345")
    except RuntimeError as exc:
        with patch("PySide6.QtWidgets.QMessageBox.critical") as mock_crit:
            handle_uncaught_exception(type(exc), exc, exc.__traceback__, show_dialog=True)
            mock_crit.assert_called_once()
            dialog_text = mock_crit.call_args[0][2]
            assert "ghp_SuperSecretTestValue12345" not in dialog_text
            assert "[REDACTED_GH_TOKEN]" in dialog_text


def test_stage_files_literal_pathspecs_unborn_head_and_git_version_fallback(tmp_path: Path) -> None:
    """stage_files uses --literal-pathspecs + NUL stdin without trailing `--`, handles [1]/spaces/Unicode/D/R & unborn HEAD, and falls back < 2.25."""
    repo = tmp_path / "repo_literal"
    repo.mkdir()
    subprocess.run(["git", "init", "-b", "main"], cwd=str(repo), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=str(repo), check=True)
    subprocess.run(["git", "config", "user.email", "tester@example.com"], cwd=str(repo), check=True)

    # 1. Unborn HEAD with brackets, spaces, subfolder, and Unicode
    (repo / "folder with spaces").mkdir()
    (repo / "report [1].txt").write_text("bracket content\n", encoding="utf-8")
    (repo / "folder with spaces" / "café résumé [2].md").write_text("unicode content\n", encoding="utf-8")
    (repo / "old_name [3].txt").write_text("rename source\n", encoding="utf-8")
    (repo / "to_delete [4].txt").write_text("will be deleted later\n", encoding="utf-8")

    recorded_cmds: list[tuple[list[str], bytes | None]] = []
    real_run = git_client._run_git

    def _spy_run_git(
        repo_path: Path,
        args: list[str],
        timeout: float = 10.0,
        check_repo: bool = True,
        input_bytes: bytes | None = None,
    ) -> subprocess.CompletedProcess[str]:
        recorded_cmds.append((list(args), input_bytes))
        return real_run(
            repo_path,
            args,
            timeout=timeout,
            check_repo=check_repo,
            input_bytes=input_bytes,
        )

    selected_initial = [
        "./report [1].txt",
        "folder with spaces\\café résumé [2].md",
        "old_name [3].txt",
        "to_delete [4].txt",
    ]
    with patch("githelper.git_integration.git_client._run_git", side_effect=_spy_run_git):
        sha1 = git_client.selective_stage_and_commit(repo, "Initial commit with brackets and unicode", selected_initial)

    assert len(sha1) == 40
    # Verify NO `git reset` was ever called on unborn HEAD
    assert not any(args and args[0] == "reset" for args, _ in recorded_cmds)
    add_calls = [(args, inp) for args, inp in recorded_cmds if "add" in args]
    assert len(add_calls) == 1
    add_args, add_stdin = add_calls[0]
    assert add_args[:2] == ["--literal-pathspecs", "add"]
    assert "--pathspec-from-file=-" in add_args
    assert "--pathspec-file-nul" in add_args
    assert add_args[-1] != "--"  # NEVER trailing `--` with --pathspec-from-file=-
    assert add_stdin is not None
    assert b"report [1].txt\0" in add_stdin
    assert b"folder with spaces/caf\xc3\xa9 r\xc3\xa9sum\xc3\xa9 [2].md\0" in add_stdin

    # 2. Subsequent commit testing tracked deletion [D] and rename [R]
    (repo / "to_delete [4].txt").unlink()
    subprocess.run(
        ["git", "mv", "old_name [3].txt", "renamed_target [3].txt"],
        cwd=str(repo),
        check=True,
    )
    sha2 = git_client.selective_stage_and_commit(
        repo,
        "Delete and rename files cleanly",
        ["to_delete [4].txt", "renamed_target [3].txt"],
    )
    assert len(sha2) == 40 and sha2 != sha1

    # 3. Git < 2.25 chunked fallback (batches of 50 with `--literal-pathspecs add -- <batch>`)
    batch_files: list[str] = []
    for idx in range(65):
        name = f"batch_{idx:02d} [x].txt"
        (repo / name).write_text(f"data {idx}\n", encoding="utf-8")
        batch_files.append(name)

    recorded_cmds.clear()
    with patch("githelper.git_integration.git_client._run_git", side_effect=_spy_run_git):
        git_client.stage_files(repo, batch_files, git_version=(2, 20, 1))

    fallback_adds = [args for args, inp in recorded_cmds if "add" in args and inp is None]
    assert len(fallback_adds) == 2
    assert fallback_adds[0][:4] == ["--literal-pathspecs", "add", "--", "batch_00 [x].txt"]
    assert len(fallback_adds[0][3:]) == 50
    assert len(fallback_adds[1][3:]) == 15


def test_commit_auto_fills_missing_git_identity_and_filters_transient_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Commits auto-populate missing local user.name/email and skip Office ~$ locks & vanished untracked files."""
    empty_global_cfg = tmp_path / "empty.gitconfig"
    empty_global_cfg.write_text("", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty_global_cfg))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")

    repo = tmp_path / "fresh_user_repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-b", "main"], cwd=str(repo), check=True, capture_output=True)

    (repo / "app [1].py").write_text("print('ok')\n", encoding="utf-8")
    (repo / "~$report.docx").write_text("lock", encoding="utf-8")
    (repo / "~$budget.xlsx").write_text("lock", encoding="utf-8")
    (repo / "Thumbs.db").write_text("junk", encoding="utf-8")
    (repo / "desktop.ini").write_text("junk", encoding="utf-8")
    (repo / "~WRL0001.tmp").write_text("lock", encoding="utf-8")

    selected = [
        "app [1].py",
        "~$report.docx",
        "~$budget.xlsx",
        "Thumbs.db",
        "desktop.ini",
        "~WRL0001.tmp",
        "vanished_untracked.txt",
    ]
    sha = git_client.selective_stage_and_commit(
        repo,
        "First clean save without preconfigured git identity",
        selected,
        author_name="octo-user",
        github_user_id=4242,
    )
    assert len(sha) == 40

    cfg_name, cfg_email = git_client.get_git_user_identity(repo)
    assert cfg_name == "octo-user"
    assert cfg_email == "4242+octo-user@users.noreply.github.com"

    show_res = subprocess.run(
        ["git", "show", "--stat", "--oneline", sha],
        cwd=str(repo),
        capture_output=True,
        text=True,
        check=True,
    )
    assert "app [1].py" in show_res.stdout
    assert "~$report.docx" not in show_res.stdout
    assert "Thumbs.db" not in show_res.stdout


def test_git_error_diagnosis_and_recovery_actions_cover_all_user_errors(tmp_path: Path) -> None:
    """GitCommandFailedError exposes redacted stderr and diagnose_git_failure classifies every recovery case."""
    from githelper.git_integration.errors import (
        GitAuthError,
        GitCommandFailedError,
        GitFileLockedError,
    )

    err = GitCommandFailedError(
        command="git add",
        exit_code=128,
        stdout="",
        stderr="fatal: cannot lock using token ghp_LeakValue123456",
    )
    assert "exit code 128" in str(err)
    assert "fatal: cannot lock" in str(err)
    assert "ghp_LeakValue123456" not in str(err)
    assert "[REDACTED_GH_TOKEN]" in str(err)

    locked_res = MagicMock(
        returncode=128,
        stdout="",
        stderr="error: open('docs/report.xlsx'): Permission denied\nfatal: unable to index file 'docs/report.xlsx'\n",
    )
    with pytest.raises(GitFileLockedError) as exc_lock:
        git_client._handle_git_error(locked_res, "git add", selected_files=["docs/report.xlsx", "src/main.py"])
    assert not isinstance(exc_lock.value, GitAuthError)
    diag_lock = git_client.diagnose_git_failure(exc_lock.value, selected_files=["docs/report.xlsx", "src/main.py"])
    assert diag_lock.kind == "locked_file"
    assert diag_lock.target_path == "docs/report.xlsx"

    diag_own = git_client.diagnose_git_failure(
        "fatal: detected dubious ownership in repository at 'C:/Shared/repo'",
        repo_path=tmp_path,
    )
    assert diag_own.kind == "dubious_ownership"

    repo = tmp_path / "lock_repo"
    (repo / ".git").mkdir(parents=True)
    lock_file = repo / ".git" / "index.lock"
    lock_file.write_text("stale", encoding="utf-8")

    with patch("githelper.git_integration.git_client.is_git_process_running", return_value=False):
        diag_stale = git_client.diagnose_git_failure(
            "fatal: Unable to create '.git/index.lock': File exists.",
            repo_path=repo,
        )
        assert diag_stale.kind == "stale_index_lock"
        assert diag_stale.can_clear_stale_lock is True
        assert git_client.clear_stale_index_lock(repo) is True
        assert not lock_file.exists()

    lock_file.write_text("busy", encoding="utf-8")
    with patch("githelper.git_integration.git_client.is_git_process_running", return_value=True):
        diag_busy = git_client.diagnose_git_failure(
            "fatal: Unable to create '.git/index.lock': File exists.",
            repo_path=repo,
        )
        assert diag_busy.kind == "stale_index_lock"
        assert diag_busy.can_clear_stale_lock is False

    diag_emb = git_client.diagnose_git_failure(
        "error: 'vendor/nested-lib/' does not have a commit checked out\nfatal: adding files failed",
        selected_files=["src/app.py", "vendor/nested-lib/mod.py"],
    )
    assert diag_emb.kind == "embedded_git"
    assert diag_emb.target_path == "vendor/nested-lib"

    assert git_client.diagnose_git_failure("refusing to allow without `workflow` scope").kind == "workflow_scope"
    assert git_client.diagnose_git_failure("! [rejected] main -> main (non-fast-forward)").kind == "non_fast_forward"


def test_commit_push_dialog_displays_full_redacted_stderr_and_skips_locked_file(tmp_path: Path) -> None:
    """CommitPushDialog shows redacted stderr box, Copy Error Details, and 1-click Skip Locked File recovery."""
    from PySide6.QtWidgets import QPushButton

    from githelper.git_integration.errors import GitCommandFailedError
    from githelper.ui.dialogs.commit_push_dialog import CommitPushDialog

    _ = QApplication.instance() or QApplication([])
    repo, _remote = _init_repo_with_remote(tmp_path, "dialog_err_repo")
    (repo / "locked [1].docx").write_text("locked data\n", encoding="utf-8")
    (repo / "good.py").write_text("print('good')\n", encoding="utf-8")

    dlg = CommitPushDialog(repo, files=["locked [1].docx", "good.py"])
    dlg.message_input.setText("Save remaining work")
    dlg.show()
    QApplication.processEvents()

    fake_err = GitCommandFailedError(
        command="git add",
        exit_code=128,
        stdout="",
        stderr="error: unable to index file 'locked [1].docx': Permission denied (using ghp_SecretToken999)",
    )
    dlg._show_commit_failure_view(fake_err)
    QApplication.processEvents()

    assert dlg.error_panel.isVisible() is True
    details_txt = dlg.error_details_edit.toPlainText()
    assert "exit code 128" in details_txt
    assert "unable to index file 'locked [1].docx'" in details_txt
    assert "ghp_SecretToken999" not in details_txt
    assert "[REDACTED_GH_TOKEN]" in details_txt

    skip_btn: QPushButton | None = None
    for idx in range(dlg.error_recovery_row.count()):
        item = dlg.error_recovery_row.itemAt(idx)
        w = item.widget() if item else None
        if isinstance(w, QPushButton) and "Skip Locked File" in w.text():
            skip_btn = w
            break
    assert skip_btn is not None

    with patch.object(dlg, "_start_commit_and_push") as mock_retry:
        skip_btn.click()
        QApplication.processEvents()
        assert dlg._files == ["good.py"]
        mock_retry.assert_called_once()
    dlg.close()


def test_connect_dialog_hd_token_guide_and_full_size_preview(tmp_path: Path) -> None:
    """2x HD token_guide.png renders at >=1700px wide and ConnectGitHubDialog exposes View Full-Size Guide."""
    from PySide6.QtGui import QPixmap

    from githelper.assets import get_token_guide_path
    from githelper.ui.dialogs.connect_github_dialog import ConnectGitHubDialog

    _ = QApplication.instance() or QApplication([])
    pix = QPixmap(str(get_token_guide_path()))
    assert not pix.isNull()
    assert pix.width() >= 1700 and pix.height() >= 800

    store = StateStore(tmp_path / "hd_guide.db")
    gh = GitHubService(store)
    dlg = ConnectGitHubDialog(gh, open_browser=False)
    assert "View Full-Size Guide" in dlg.full_guide_btn.text()
    dlg.close()







