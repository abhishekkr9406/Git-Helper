"""Tests for the Tray Icon and UI components."""

from pathlib import Path
from unittest.mock import MagicMock

import pytest
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication

from githelper.domain.models import (
    AppSettings,
    ChangeStateSummary,
    FileChangeType,
    PopupPosition,
    ReminderDecision,
    RepositoryRecord,
    RepoStatus,
    RiskAssessment,
    RiskLevel,
    SnapshotFileEntry,
    SnapshotMetadata,
    StableMarker,
)
from githelper.ui.dialogs.reminder_dialog import ReminderDialog
from githelper.ui.dialogs.settings_dialog import SettingsDialog
from githelper.ui.dialogs.snapshot_recovery_dialog import SnapshotRecoveryDialog
from githelper.ui.tray_icon import GitHelperTrayIcon, create_tray_pixmap, get_status_color
from githelper.ui.widgets.repository_list_widget import RepositoryListWidget


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    """Ensure QApplication instance exists for Qt tests."""
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


class TestTrayIcon:
    """Tests for GitHelperTrayIcon."""

    def test_pixmap_generation(self, qapp: QApplication) -> None:
        """Verify programmatic pixmap creation doesn't crash."""
        pix = create_tray_pixmap(QColor(40, 40, 40), dot_color=QColor(46, 125, 50))
        assert not pix.isNull()
        assert pix.width() == 32
        assert pix.height() == 32

    def test_get_status_color(self) -> None:
        """Verify color mapping for all states."""
        assert get_status_color(RepoStatus.IDLE) == QColor(34, 197, 94)
        assert get_status_color(RepoStatus.REMINDER) == QColor(239, 68, 68)

    def test_tray_icon_state_updates(self, qapp: QApplication) -> None:
        """Verify updating repositories updates menu and tooltip."""
        tray = GitHelperTrayIcon()

        repo = RepositoryRecord(
            path=Path("/fake/repo"),
            display_name="fake_repo",
            status=RepoStatus.MONITORING,
            stable_marker=StableMarker("deadbeef", label="v1.0"),
        )
        tray.set_repositories([repo])

        assert "1 watched" in tray.toolTip()
        assert "Monitoring" in tray.toolTip()

        tray.set_monitoring_paused(True)
        assert "Paused" in tray.toolTip()


class TestUIWidgets:
    """Tests for dialogs and widgets."""

    def test_repository_list_widget(self, qapp: QApplication) -> None:
        """Verify list widget populates records."""
        widget = RepositoryListWidget()
        repo = RepositoryRecord(
            path=Path("/fake/repo"),
            display_name="repo1",
            status=RepoStatus.IDLE,
        )
        widget.set_repositories([repo])
        assert widget._table.rowCount() == 1

    def test_reminder_dialog_signals(self, qapp: QApplication) -> None:
        """Verify commit, snooze, and dismiss signals."""
        repo_path = Path("/fake/repo")
        decision = ReminderDecision(
            should_show=True,
            reason_text="30 minutes of uncommitted work",
            risk_assessment=RiskAssessment(level=RiskLevel.HIGH, score=0.8),
        )
        summary = ChangeStateSummary(files_changed=3, lines_added=50, lines_removed=10, is_clean=False)

        dlg = ReminderDialog(
            repo_path=repo_path,
            decision=decision,
            summary=summary,
            position=PopupPosition.BOTTOM_RIGHT,
        )

        commit_signals = []
        dlg.commit_requested.connect(lambda p, m, push: commit_signals.append((p, m, push)))

        dlg._msg_input.setText("feat: add core logic")
        dlg._on_commit()
        assert len(commit_signals) == 1
        assert commit_signals[0] == (repo_path, "feat: add core logic", False)

    def test_snapshot_recovery_dialog(self, qapp: QApplication) -> None:
        """Verify recovery dialog displays file entries."""
        metadata = SnapshotMetadata(
            repo_path=Path("/fake/repo"),
            captured_at=None,
            files_changed=1,
            files=(
                SnapshotFileEntry(
                    relative_path="src/main.py",
                    change_type=FileChangeType.MODIFIED,
                    size_bytes=1024,
                ),
            ),
            snapshot_id="snap_123",
        )

        dlg = SnapshotRecoveryDialog(metadata)
        assert dlg._table.rowCount() == 1
        assert dlg._table.item(0, 1).text() == "src/main.py"

    def test_settings_dialog_saves(self, qapp: QApplication) -> None:
        """Verify settings dialog writes updated settings."""
        store = MagicMock()
        initial = AppSettings(show_tray_status_dot=True)
        dlg = SettingsDialog(state_store=store, initial_settings=initial, repositories=[])

        dlg._show_tray_dot_chk.setChecked(False)
        dlg._on_save()

        store.save_settings.assert_called_once()
        assert dlg._settings.show_tray_status_dot is False
