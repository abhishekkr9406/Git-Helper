"""Tests for the Push Now reminder workflow and context safety."""

import subprocess
from pathlib import Path

from PySide6.QtWidgets import QApplication

from githelper.domain.models import (
    ChangeStateSummary,
    PopupPosition,
    ReminderDecision,
    RepositoryRecord,
)
from githelper.git_integration.github_service import GitHubService
from githelper.persistence.state_store import StateStore
from githelper.ui.dialogs.reminder_dialog import ReminderDialog
from githelper.ui.main_window import MainWindow


def test_reminder_dialog_emits_push_now_signal(tmp_path: Path) -> None:
    """Verify clicking Push Now emits push_now_requested with the correct repo path."""
    _ = QApplication.instance() or QApplication([])

    repo_dir = tmp_path / "ProjectA"
    repo_dir.mkdir()

    decision = ReminderDecision(should_show=True, reason_text="Uncommitted changes ready to push.")
    summary = ChangeStateSummary(files_changed=3, lines_added=50, lines_removed=10, is_clean=False)

    dialog = ReminderDialog(
        repo_path=repo_dir,
        decision=decision,
        summary=summary,
        position=PopupPosition.BOTTOM_RIGHT,
    )

    emitted_paths: list[Path] = []
    dialog.push_now_requested.connect(emitted_paths.append)

    # Click Push Now
    dialog._push_now_btn.click()

    assert len(emitted_paths) == 1
    assert emitted_paths[0] == repo_dir


def test_select_repository_by_path_switches_context_safely(tmp_path: Path) -> None:
    """Verify select_repository_by_path restores repo context and displays pending files."""
    _ = QApplication.instance() or QApplication([])

    repo_a = tmp_path / "ProjectA"
    repo_a.mkdir()
    subprocess.run(["git", "init"], cwd=str(repo_a), check=True, capture_output=True)
    (repo_a / "fileA.txt").write_text("Hello A")

    repo_b = tmp_path / "ProjectB"
    repo_b.mkdir()
    subprocess.run(["git", "init"], cwd=str(repo_b), check=True, capture_output=True)
    (repo_b / "fileB.txt").write_text("Hello B")

    db_file = tmp_path / "test.db"
    store = StateStore(db_file)
    store.save_repository(RepositoryRecord(path=repo_a, display_name="ProjectA"))
    store.save_repository(RepositoryRecord(path=repo_b, display_name="ProjectB"))

    gh = GitHubService(store)
    win = MainWindow(state_store=store, github_service=gh)
    win.reload_data()

    # Initially on ProjectA (index 0)
    assert win._current_repo_path == repo_a

    # User manually switches to ProjectB
    win.repo_combo.setCurrentIndex(1)
    assert win._current_repo_path == repo_b

    # A reminder for ProjectA triggers Push Now -> selects ProjectA safely
    win.select_repository_by_path(repo_a)

    assert win._current_repo_path == repo_a
    assert win.repo_combo.currentIndex() == 0
    assert "fileA.txt" in [f for f in win._get_selected_files()]
    assert win.focusWidget() == win.commit_msg_input or win.commit_msg_input.hasFocus()


def test_push_now_does_not_silently_push(tmp_path: Path) -> None:
    """Verify Push Now merely opens the review UI and DOES NOT execute push silently."""
    _ = QApplication.instance() or QApplication([])

    repo_dir = tmp_path / "MyProject"
    repo_dir.mkdir()
    subprocess.run(["git", "init"], cwd=str(repo_dir), check=True, capture_output=True)
    (repo_dir / "code.py").write_text("print('test')")

    db_file = tmp_path / "test.db"
    store = StateStore(db_file)
    store.save_repository(RepositoryRecord(path=repo_dir, display_name="MyProject"))

    gh = GitHubService(store)
    win = MainWindow(state_store=store, github_service=gh)
    win.reload_data()

    win.select_repository_by_path(repo_dir)

    # Invariant: No background operation has started silently
    assert win._is_operating is False
    assert win._op_thread is None
    # Commit message is required before push can proceed
    assert win.commit_push_btn.isEnabled() is False
