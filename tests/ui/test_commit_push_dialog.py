"""Tests for Commit & Push preflight dialog."""

import subprocess
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from githelper.ui.dialogs.commit_push_dialog import CommitPushDialog


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """Fixture providing an initialized git repository with user config."""
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()
    subprocess.run(["git", "init"], cwd=str(repo_dir), check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=str(repo_dir), check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=str(repo_dir), check=True)
    return repo_dir


def test_commit_push_dialog_preflight(repo: Path) -> None:
    """Verify preflight correctly reflects repo state and enables buttons."""
    _ = QApplication.instance() or QApplication([])

    # Create initial commit so branch exists
    (repo / "init.txt").write_text("initial")
    subprocess.run(["git", "add", "init.txt"], cwd=str(repo), check=True)
    subprocess.run(["git", "commit", "-m", "Initial"], cwd=str(repo), check=True)

    # Create an uncommitted change
    (repo / "new_file.txt").write_text("content")

    dlg = CommitPushDialog(repo)
    assert dlg.title_label.text() == "Ready to Commit & Push"
    assert "1 new" in dlg.changes_info_label.text() or "new_file.txt" in dlg.changes_info_label.text()

    # Commit button initially disabled because message is empty
    assert dlg.commit_push_button.isEnabled() is False

    # Setting message enables commit button
    dlg.message_input.setText("Test commit message")
    assert dlg.commit_push_button.isEnabled() is True


def test_commit_push_dialog_sensitive_warning(repo: Path) -> None:
    """Verify sensitive .env file generates warning in preflight."""
    _ = QApplication.instance() or QApplication([])

    # Create initial commit so branch exists
    (repo / "init.txt").write_text("initial")
    subprocess.run(["git", "add", "init.txt"], cwd=str(repo), check=True)
    subprocess.run(["git", "commit", "-m", "Initial"], cwd=str(repo), check=True)

    (repo / ".env").write_text("SECRET_KEY=12345")

    dlg = CommitPushDialog(repo)
    assert len(dlg._preflight.sensitive_warnings) > 0
    assert ".env" in dlg._preflight.sensitive_warnings
