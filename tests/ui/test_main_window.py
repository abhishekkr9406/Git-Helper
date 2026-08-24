"""Tests for MainWindow."""

import subprocess
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from githelper.git_integration.github_service import GitHubService
from githelper.persistence.state_store import StateStore
from githelper.ui.main_window import MainWindow


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """Fixture providing initialized Git repository."""
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    subprocess.run(["git", "init"], cwd=str(repo_dir), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=str(repo_dir), check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=str(repo_dir), check=True)
    (repo_dir / "init.txt").write_text("initial")
    subprocess.run(["git", "add", "init.txt"], cwd=str(repo_dir), check=True)
    subprocess.run(["git", "commit", "-m", "Initial commit"], cwd=str(repo_dir), check=True)
    return repo_dir


def test_main_window_sections(tmp_path: Path) -> None:
    """Verify navigation switching across independent sections."""
    _ = QApplication.instance() or QApplication([])

    db_path = tmp_path / "test.db"
    store = StateStore(db_path)
    gh = GitHubService(store)

    win = MainWindow(state_store=store, github_service=gh)
    assert win.content_stack.count() == 4

    win.show_section("repositories")
    assert win.content_stack.currentIndex() == 0

    win.show_section("reminders")
    assert win.content_stack.currentIndex() == 1

    win.show_section("recovery")
    assert win.content_stack.currentIndex() == 2

    win.show_section("settings")
    assert win.content_stack.currentIndex() == 3


def test_main_window_repo_and_changed_files(tmp_path: Path, repo: Path) -> None:
    """Verify repository inspection and checkable file list in Repositories section."""
    _ = QApplication.instance() or QApplication([])

    db_path = tmp_path / "test.db"
    store = StateStore(db_path)
    gh = GitHubService(store)

    from githelper.domain.models import RepositoryRecord

    # Modify a file and add untracked file
    (repo / "init.txt").write_text("modified content")
    (repo / "new_module.py").write_text("x = 1")

    store.save_repository(RepositoryRecord(path=repo, display_name=repo.name))
    win = MainWindow(state_store=store, github_service=gh)
    win.reload_data()

    # Verify changed files populated
    assert win.files_list.count() == 2
    selected = win._get_selected_files()
    assert len(selected) == 2

    # Verify commit validation
    assert win.commit_push_btn.isEnabled() is False
    win.commit_msg_input.setText("Implement new feature")
    assert win.commit_push_btn.isEnabled() is True
