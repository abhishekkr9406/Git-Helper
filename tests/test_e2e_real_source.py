import subprocess
from pathlib import Path

from githelper.git_integration import workspace_service


def test_mandatory_real_source_push(tmp_path: Path) -> None:
    """Execute end-to-end test with non-Git project files and bare remote."""
    source_dir = tmp_path / "TestGitHelperSource"
    source_dir.mkdir(parents=True)

    # 1. Create files in non-Git source folder
    (source_dir / "main.py").write_text("print('Hello GitHelper')\n")
    (source_dir / "test.py").write_text("def test_main(): assert True\n")
    (source_dir / "README.md").write_text("# GitHelper Source Test\n")

    assert not (source_dir / ".git").exists(), "Source folder must NOT be a Git repository"

    # 2. Create bare remote repository acting as destination
    remote_dir = tmp_path / "TestGitHelperRemote.git"
    subprocess.run(["git", "init", "--bare", str(remote_dir)], check=True)

    # 3. Stage and push selected files (main.py and test.py, omitting README.md)
    selected = ["main.py", "test.py"]
    ws_id = "ws_real_e2e_test"

    ok, sha, err = workspace_service.stage_and_push_non_git_source(
        source_path=source_dir,
        selected_relative_files=selected,
        remote_url=str(remote_dir.resolve()),
        commit_message="Initial test push",
        workspace_id=ws_id,
        branch="main",
    )

    assert ok is True, f"Push failed: {err}"
    assert len(sha) == 40

    # 4. Verify commit exists on remote destination
    log_res = subprocess.run(
        ["git", "log", "-1", "--format=%s", "main"],
        cwd=str(remote_dir),
        capture_output=True,
        text=True,
        check=True,
    )
    assert "Initial test push" in log_res.stdout

    # 5. Verify main.py and test.py exist on remote, and README.md was NOT included
    files_res = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", "main"],
        cwd=str(remote_dir),
        capture_output=True,
        text=True,
        check=True,
    )
    remote_files = files_res.stdout.splitlines()
    assert "main.py" in remote_files
    assert "test.py" in remote_files
    assert "README.md" not in remote_files

    # 6. CRITICAL INVARIANT: Original folder remains 100% untouched (NO .git created)
    assert not (source_dir / ".git").exists()
    assert (source_dir / "README.md").exists()
