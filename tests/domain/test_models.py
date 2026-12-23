"""Tests for domain models."""

from datetime import UTC, datetime
from pathlib import Path

from githelper.domain.models import (
    AppSettings,
    ChangeStateSummary,
    CompareResult,
    FileChangeType,
    FileDiffEntry,
    PopupPosition,
    PreflightCheckResult,
    ReminderDecision,
    ReminderSensitivity,
    RemoteInfo,
    RepoStatus,
    RiskAssessment,
    RiskLevel,
    StableMarker,
    ThemeMode,
    TimeDecision,
)


class TestDomainModels:
    """Verify domain dataclass creation, defaults, and immutability."""

    def test_repo_status_enums(self) -> None:
        """Verify RepoStatus enum values."""
        assert RepoStatus.IDLE.value == "idle"
        assert RepoStatus.MONITORING.value == "monitoring"
        assert RepoStatus.RISK_DETECTED.value == "risk_detected"
        assert RepoStatus.REMINDER.value == "reminder"
        assert RepoStatus.COMMIT.value == "commit"
        assert RepoStatus.PUSH.value == "push"
        assert RepoStatus.RECOVERY.value == "recovery"

    def test_change_state_summary_defaults(self) -> None:
        """Verify ChangeStateSummary default values."""
        summary = ChangeStateSummary()
        assert summary.files_changed == 0
        assert summary.lines_added == 0
        assert summary.lines_removed == 0
        assert summary.is_clean is True
        assert len(summary.file_extensions) == 0

    def test_risk_assessment(self) -> None:
        """Verify RiskAssessment attributes."""
        risk = RiskAssessment(
            level=RiskLevel.HIGH,
            score=0.85,
            contributing_factors=("3 files changed", "~150 lines changed"),
            is_reminder_worthy=True,
        )
        assert risk.level == RiskLevel.HIGH
        assert risk.score == 0.85
        assert risk.is_reminder_worthy is True
        assert len(risk.contributing_factors) == 2

    def test_time_decision(self) -> None:
        """Verify TimeDecision attributes."""
        decision = TimeDecision(
            should_remind=True,
            cooldown_remaining_seconds=0.0,
            minutes_since_last_commit=45.0,
            reason="45 min since last commit",
        )
        assert decision.should_remind is True
        assert decision.minutes_since_last_commit == 45.0

    def test_reminder_decision(self) -> None:
        """Verify ReminderDecision combines risk and time."""
        reminder = ReminderDecision(
            should_show=True,
            reason_text="3 files changed · ~45 min of work",
        )
        assert reminder.should_show is True
        assert "3 files changed" in reminder.reason_text

    def test_stable_marker(self) -> None:
        """Verify StableMarker fields."""
        marker = StableMarker(
            commit_hash="a1b2c3d4",
            label="Sprint 1 Baseline",
            marked_at=datetime.now(UTC),
            repo_path=Path("/fake/repo"),
        )
        assert marker.commit_hash == "a1b2c3d4"
        assert marker.label == "Sprint 1 Baseline"
        assert marker.repo_path == Path("/fake/repo")

    def test_compare_result(self) -> None:
        """Verify CompareResult computation shape."""
        files = (
            FileDiffEntry(relative_path="file1.py", change_type=FileChangeType.MODIFIED, lines_added=10, lines_removed=2),
            FileDiffEntry(relative_path="file2.py", change_type=FileChangeType.ADDED, lines_added=50, lines_removed=0),
        )
        res = CompareResult(
            baseline_commit="a1b2c3d4",
            baseline_label="v1.0",
            total_files_changed=2,
            total_lines_changed=62,
            files=files,
        )
        assert res.total_files_changed == 2
        assert res.total_lines_changed == 62
        assert res.files[0].change_type == FileChangeType.MODIFIED

    def test_app_settings_defaults(self) -> None:
        """Verify AppSettings default preset values."""
        settings = AppSettings()
        assert settings.start_at_login is False
        assert settings.start_minimized is False
        assert settings.show_notifications is True
        assert settings.confirm_commit_push is True
        assert settings.warn_risky_operations is True
        assert settings.show_tray_status_dot is True
        assert settings.popup_position == PopupPosition.BOTTOM_RIGHT
        assert settings.reminder_sensitivity == ReminderSensitivity.BALANCED
        assert settings.reminder_sensitivity_level == 50
        assert settings.quiet_hours_enabled is False
        assert settings.quiet_hours_start == "22:00"
        assert settings.quiet_hours_end == "08:00"
        assert settings.snapshot_retention_days == 7
        assert settings.theme_mode == ThemeMode.DARK
        assert settings.github_disconnected is False

    def test_theme_mode_enum(self) -> None:
        """Verify ThemeMode enum values."""
        assert ThemeMode.SYSTEM.value == "system"
        assert ThemeMode.LIGHT.value == "light"
        assert ThemeMode.DARK.value == "dark"
        assert ThemeMode.MIDNIGHT.value == "midnight"
        assert ThemeMode.HIGH_CONTRAST_DARK.value == "high_contrast_dark"
        assert ThemeMode.HIGH_CONTRAST_LIGHT.value == "high_contrast_light"

    def test_remote_info_and_preflight(self) -> None:
        """Verify RemoteInfo and PreflightCheckResult creation."""
        info = RemoteInfo(provider="GitHub", owner="user", repository="repo", url="https://github.com/user/repo", is_github=True)
        assert info.display_name == "user/repo"
        assert info.is_github is True

        preflight = PreflightCheckResult(branch="main", remote_owner_repo="user/repo", is_ready=True)
        assert preflight.branch == "main"
        assert preflight.is_ready is True

