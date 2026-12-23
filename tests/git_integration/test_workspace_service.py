"""Tests for the Workspace Staging Service for non-Git sources."""

import subprocess
from pathlib import Path

import pytest

from githelper.git_integration import workspace_service


@pytest.fixture
def non_git_source_folder(tmp_path: Path) -> Path:
    """Create a sample non-Git project folder with subdirectories and files."""
    source_dir = tmp_path / "AssignmentProject"
    source_dir.mkdir()

    # Create root files
    (source_dir / "main.py").write_text("print('main application')")
    (source_dir / "README.md").write_text("# Assignment Project")
    (source_dir / "notes.txt").write_text("My personal notes")

    # Create nested folder and file
    src_sub = source_dir / "src"
    src_sub.mkdir()
    (src_sub / "utils.py").write_text("def helper(): pass")
    (src_sub / "database.py").write_text("def connect(): pass")

    # Create ignored folder
    pycache = source_dir / "__pycache__"
    pycache.mkdir()
    (pycache / "main.cpython-314.pyc").write_text("bytecode")

    return source_dir


def test_get_source_files_discovers_files_and_ignores_noise(
    non_git_source_folder: Path,
) -> None:
    """Verify get_source_files discovers nested project files and preserves relative paths."""
    files = workspace_service.get_source_files(non_git_source_folder)
    rel_paths = [f[0] for f in files]

    # Verify structure preserved
    assert "main.py" in rel_paths
    assert "README.md" in rel_paths
    assert "notes.txt" in rel_paths
    assert "src/utils.py" in rel_paths
    assert "src/database.py" in rel_paths

    # Verify ignored noise omitted
    assert not any("__pycache__" in p for p in rel_paths)
    assert not any(".pyc" in p for p in rel_paths)


def test_stage_and_push_non_git_source_to_remote(
    tmp_path: Path, non_git_source_folder: Path
) -> None:
    """Verify pushing selected files from non-Git source to remote bare GitHub repository.

    Crucial assertion: the original source folder MUST remain untouched and MUST NOT contain .git.
    """
    bare_remote = tmp_path / "target_github_repo.git"
    subprocess.run(["git", "init", "--bare", str(bare_remote)], check=True, capture_output=True)

    ws_id = "test_workspace_unit_01"
    selected = ["main.py", "src/utils.py", "src/database.py"]

    ok, sha, err = workspace_service.stage_and_push_non_git_source(
        source_path=non_git_source_folder,
        selected_relative_files=selected,
        remote_url=str(bare_remote.resolve()),
        commit_message="Initial submission",
        workspace_id=ws_id,
        branch="main",
    )

    assert ok is True
    assert len(sha) == 40
    assert err == ""

    # 1. Verify commit exists on remote
    res = subprocess.run(
        ["git", "log", "-1", "--format=%s", "main"],
        cwd=str(bare_remote),
        capture_output=True,
        text=True,
        check=True,
    )
    assert "Initial submission" in res.stdout

    # 2. Verify files in remote commit
    files_res = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", "main"],
        cwd=str(bare_remote),
        capture_output=True,
        text=True,
        check=True,
    )
    remote_files = files_res.stdout.splitlines()
    assert "main.py" in remote_files
    assert "src/utils.py" in remote_files
    assert "src/database.py" in remote_files

    # 3. Verify unselected files were NOT included
    assert "README.md" not in remote_files
    assert "notes.txt" not in remote_files

    # 4. CRITICAL INVARIANT: The original source directory is 100% untouched and NEVER gets .git
    assert not (non_git_source_folder / ".git").exists()
    assert (non_git_source_folder / "README.md").exists()
    assert (non_git_source_folder / "notes.txt").exists()


def test_stage_and_push_rejects_empty_message_or_no_files(
    non_git_source_folder: Path,
) -> None:
    """Verify validation stops empty message or missing file selection."""
    ok, _, err = workspace_service.stage_and_push_non_git_source(
        source_path=non_git_source_folder,
        selected_relative_files=[],
        remote_url="https://github.com/owner/repo.git",
        commit_message="Valid msg",
    )
    assert ok is False
    assert "No files selected" in err

    ok, _, err = workspace_service.stage_and_push_non_git_source(
        source_path=non_git_source_folder,
        selected_relative_files=["main.py"],
        remote_url="https://github.com/owner/repo.git",
        commit_message="   ",
    )
    assert ok is False
    assert "Commit message cannot be empty" in err
