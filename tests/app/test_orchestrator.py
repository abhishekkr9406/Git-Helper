"""Tests for the Orchestrator."""

from pathlib import Path
from unittest.mock import patch

import pytest
from PySide6.QtWidgets import QApplication

from githelper.app.orchestrator import Orchestrator
from githelper.domain.models import ChangeStateSummary, RepoStatus


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    """Ensure QApplication instance exists for Qt tests."""
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


class TestOrchestrator:
    """Tests for application lifecycle and event orchestration."""

    @pytest.fixture
    def orchestrator(self, tmp_path: Path, qapp: QApplication) -> Orchestrator:
        """Create Orchestrator with isolated test database."""
        db_file = tmp_path / "test_githelper.db"
        with patch("githelper.app.orchestrator.get_default_data_dir", return_value=tmp_path):
            orch = Orchestrator(db_path=db_file)
        return orch

    def test_initialization(self, orchestrator: Orchestrator, tmp_path: Path) -> None:
        """Verify services are instantiated."""
        assert orchestrator.state_store is not None
        assert orchestrator.repository_monitor is not None
        assert orchestrator.snapshot_manager is not None
        assert orchestrator.stable_manager is not None
        assert orchestrator.compare_service is not None

    def test_add_and_remove_repository(self, orchestrator: Orchestrator, tmp_path: Path) -> None:
        """Verify repository adding and deletion."""
        repo_dir = tmp_path / "my_repo"
        repo_dir.mkdir()

        orchestrator.add_repository(repo_dir)
        assert len(orchestrator._get_active_repo_paths()) == 1
        assert repo_dir in orchestrator._get_active_repo_paths()

        orchestrator.remove_repository(repo_dir)
        assert len(orchestrator._get_active_repo_paths()) == 0

    def test_pause_and_resume_monitoring(self, orchestrator: Orchestrator, tmp_path: Path) -> None:
        """Verify pausing halts active paths list."""
        repo_dir = tmp_path / "my_repo"
        repo_dir.mkdir()
        orchestrator.add_repository(repo_dir)

        orchestrator.set_monitoring_paused(True)
        assert orchestrator.settings.monitoring_paused is True
        assert len(orchestrator._get_active_repo_paths()) == 0

        orchestrator.set_monitoring_paused(False)
        assert orchestrator.settings.monitoring_paused is False
        assert len(orchestrator._get_active_repo_paths()) == 1

    def test_snooze_and_dismiss_repo(self, orchestrator: Orchestrator, tmp_path: Path) -> None:
        """Verify snooze and dismiss timestamps."""
        repo_dir = tmp_path / "my_repo"
        repo_dir.mkdir()
        orchestrator.add_repository(repo_dir)

        orchestrator.snooze_repo(repo_dir, minutes=15)
        key = str(repo_dir.resolve())
        repo = orchestrator._repositories_map[key]
        assert repo.snooze_until is not None

        orchestrator.dismiss_reminder(repo_dir)
        assert repo.last_reminder_time is not None

    def test_process_repo_state_change_clean(self, orchestrator: Orchestrator, tmp_path: Path) -> None:
        """Verify clean change summary resets repo status to IDLE."""
        repo_dir = tmp_path / "my_repo"
        repo_dir.mkdir()
        orchestrator.add_repository(repo_dir)

        summary = ChangeStateSummary(is_clean=True, files_changed=0)
        orchestrator._process_repo_state_change(repo_dir, summary)

        key = str(repo_dir.resolve())
        assert orchestrator._repositories_map[key].status == RepoStatus.IDLE

    def test_shutdown_marks_clean_and_stops_services(
        self, orchestrator: Orchestrator, tmp_path: Path
    ) -> None:
        """Verify shutdown sequence."""
        with patch.object(orchestrator.snapshot_manager, "mark_clean_shutdown") as mock_mark:
            orchestrator.shutdown()
            mock_mark.assert_called_once()
            assert orchestrator._is_shutting_down is True

    def test_unclean_shutdown_recovery_emits_and_opens_dialog(
        self, orchestrator: Orchestrator, tmp_path: Path
    ) -> None:
        """Verify unclean shutdown with existing snapshot triggers recovery_detected without TypeError."""
        import zipfile
        from datetime import UTC, datetime

        from githelper.domain.models import SnapshotMetadata
        from githelper.ui.dialogs.snapshot_recovery_dialog import SnapshotRecoveryDialog

        repo_dir = tmp_path / "crashed_repo"
        repo_dir.mkdir()
        snap_id = "snap-crash-001"
        zip_path = orchestrator.snapshot_manager._storage.storage_dir / f"{snap_id}.zip"
        with zipfile.ZipFile(zip_path, "w") as zf:
            zf.writestr("notes.txt", "unsaved work")

        meta = SnapshotMetadata(
            snapshot_id=snap_id,
            repo_path=repo_dir,
            captured_at=datetime.now(UTC),
            files_changed=1,
            files=[],
        )
        orchestrator.state_store.save_snapshot_metadata(meta)
        orchestrator.state_store.set_clean_shutdown_flag(False)

        with patch.object(SnapshotRecoveryDialog, "exec", return_value=0) as mock_exec:
            orchestrator.snapshot_manager.perform_startup_check()
            qapp_inst = QApplication.instance()
            if qapp_inst is not None:
                qapp_inst.processEvents()
            mock_exec.assert_called_once()

