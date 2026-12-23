"""Integration tests for the Git client.

Tests run against real temporary Git repositories.
"""

import os
import subprocess
from pathlib import Path

import pytest

from githelper.domain.models import FileChangeType
from githelper.git_integration import git_client
from githelper.git_integration.errors import (
    GitAuthError,
    GitConflictError,
    GitError,
    GitNetworkError,
    GitRepositoryError,
    GitWorkingTreeChangedError,
)


@pytest.fixture
def temp_repo(tmp_path: Path) -> Path:
    """Fixture to create and return a temporary git repository."""
    repo_dir = tmp_path / "repo"
    repo_dir.mkdir()

    # Initialize repo
    subprocess.run(["git", "init"], cwd=str(repo_dir), check=True, capture_output=True)

    # Configure dummy user for commits
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=str(repo_dir), check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=str(repo_dir), check=True)

    return repo_dir


class TestGitClient:
    """Tests for the Git client."""

    def test_is_git_repository(self, temp_repo: Path, tmp_path: Path) -> None:
        """Verify repository detection."""
        assert git_client.is_git_repository(temp_repo) is True

        # tmp_path itself is not a git repo
        assert git_client.is_git_repository(tmp_path) is False

        # Non-existent path
        assert git_client.is_git_repository(tmp_path / "does_not_exist") is False

    def test_get_status_clean(self, temp_repo: Path) -> None:
        """Verify status on a clean repository."""
        status = git_client.get_status(temp_repo)
        assert status.is_clean is True
        assert status.files_changed == 0

    def test_get_status_untracked(self, temp_repo: Path) -> None:
        """Verify status detects untracked files."""
        (temp_repo / "new_file.txt").write_text("hello")

        status = git_client.get_status(temp_repo)
        assert status.is_clean is False
        assert status.files_changed == 1
        assert status.files_untracked == 1
        assert status.files_staged == 0
        assert status.has_source_code is False

    def test_get_status_source_code(self, temp_repo: Path) -> None:
        """Verify status detects source code files."""
        (temp_repo / "main.py").write_text("print('hello')")

        status = git_client.get_status(temp_repo)
        assert status.has_source_code is True

    def test_commit_and_log(self, temp_repo: Path) -> None:
        """Verify committing changes and reading the log."""
        (temp_repo / "file.txt").write_text("initial")

        hash1 = git_client.commit(temp_repo, "Initial commit")
        assert len(hash1) == 40

        log = git_client.get_log(temp_repo)
        assert len(log) == 1
        assert log[0].hash == hash1
        assert log[0].message == "Initial commit"
        assert log[0].author == "Test User"

        (temp_repo / "file.txt").write_text("updated")
        hash2 = git_client.commit(temp_repo, "Update file")

        log2 = git_client.get_log(temp_repo)
        assert len(log2) == 2
        assert log2[0].hash == hash2
        assert log2[1].hash == hash1

    def test_diff_stat(self, temp_repo: Path) -> None:
        """Verify diff stat generation against a baseline commit."""
        f1 = temp_repo / "file1.txt"
        f1.write_text("line 1\nline 2\n")
        baseline_hash = git_client.commit(temp_repo, "Baseline")

        f1.write_text("line 1\nnew line 2\n")
        f2 = temp_repo / "file2.txt"
        f2.write_text("line 1\n")
        subprocess.run(["git", "add", "file2.txt"], cwd=str(temp_repo))

        result = git_client.diff_stat(temp_repo, baseline_hash)

        assert result.baseline_commit == baseline_hash
        assert result.total_files_changed == 2

        f1_entry = next(f for f in result.files if f.relative_path == "file1.txt")
        assert f1_entry.change_type == FileChangeType.MODIFIED
        assert f1_entry.lines_added == 1
        assert f1_entry.lines_removed == 1

        f2_entry = next(f for f in result.files if f.relative_path == "file2.txt")
        assert f2_entry.change_type == FileChangeType.ADDED
        assert f2_entry.lines_added == 1
        assert f2_entry.lines_removed == 0

    def test_not_a_repository_error(self, tmp_path: Path) -> None:
        """Verify operations fail on non-repositories."""
        with pytest.raises(GitRepositoryError):
            git_client.get_status(tmp_path)

    def test_conflict_error_parsing(self, temp_repo: Path) -> None:
        """Verify merge conflicts are detected and raise GitConflictError."""
        class FakeResult:
            returncode = 1
            stderr = "error: Merging is not possible because you have unmerged files."
            stdout = ""

        with pytest.raises(GitConflictError):
            git_client._handle_git_error(FakeResult(), "git commit")

    def test_get_unpushed_count_no_upstream(self, temp_repo: Path) -> None:
        """Verify get_unpushed_count returns 0 when no upstream branch is configured."""
        (temp_repo / "test.txt").write_text("hello")
        git_client.commit(temp_repo, "Commit 1")
        assert git_client.get_unpushed_count(temp_repo) == 0

    def test_push_remote(self, tmp_path: Path) -> None:
        """Verify git push to a local bare repository."""
        bare_repo = tmp_path / "remote.git"
        subprocess.run(["git", "init", "--bare", str(bare_repo)], check=True)

        local_repo = tmp_path / "local"
        subprocess.run(["git", "clone", str(bare_repo), str(local_repo)], check=True)
        subprocess.run(["git", "config", "user.name", "Tester"], cwd=str(local_repo))
        subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=str(local_repo))

        (local_repo / "doc.txt").write_text("new content")
        git_client.commit(local_repo, "Initial push commit")
        git_client.push(local_repo)

        res = subprocess.run(
            ["git", "log", "-1", "--format=%s"], cwd=str(bare_repo), capture_output=True, text=True
        )
        assert "Initial push commit" in res.stdout

    def test_get_changed_files_and_selective_commit(self, temp_repo: Path) -> None:
        """Verify get_changed_files detects modified and untracked files, and selective commit."""
        (temp_repo / "file1.txt").write_text("file 1 content")
        (temp_repo / "file2.txt").write_text("file 2 content")

        changes = git_client.get_changed_files(temp_repo)
        assert len(changes) == 2

        sha = git_client.commit(temp_repo, "Commit only file1", files=["file1.txt"])
        assert len(sha) == 40

        remaining = git_client.get_changed_files(temp_repo)
        assert len(remaining) == 1
        assert "file2.txt" in remaining[0][1]

    def test_selective_stage_and_commit_rejects_empty_or_whitespace_message(
        self, temp_repo: Path
    ) -> None:
        """Verify committing rejects empty and whitespace-only commit messages."""
        (temp_repo / "file1.txt").write_text("content")

        with pytest.raises(GitError, match="Commit message cannot be empty"):
            git_client.commit(temp_repo, "", files=["file1.txt"])

        with pytest.raises(GitError, match="Commit message cannot be empty"):
            git_client.commit(temp_repo, "   \t\n  ", files=["file1.txt"])

    def test_selective_stage_and_commit_detects_working_tree_changed(
        self, temp_repo: Path
    ) -> None:
        """Verify selective staging detects if selected file was deleted or un-modified."""
        (temp_repo / "file1.txt").write_text("content 1")
        (temp_repo / "file2.txt").write_text("content 2")

        # Now remove file1 before commit
        (temp_repo / "file1.txt").unlink()

        # Since file1 is untracked and removed, it is no longer in changed files
        with pytest.raises(GitWorkingTreeChangedError):
            git_client.selective_stage_and_commit(temp_repo, "Msg", ["file1.txt"])

    def test_normalize_github_url(self) -> None:
        """Verify URL validation and normalization for HTTPS and SSH formats."""
        # Valid HTTPS
        ok, url, owner, repo = git_client.normalize_github_url("https://github.com/octocat/GitHelper.git")
        assert ok is True
        assert url == "https://github.com/octocat/GitHelper.git"
        assert owner == "octocat"
        assert repo == "GitHelper"

        ok, url, owner, repo = git_client.normalize_github_url("https://github.com/owner/project-x")
        assert ok is True
        assert url == "https://github.com/owner/project-x.git"
        assert owner == "owner"
        assert repo == "project-x"

        # Valid SSH
        ok, url, owner, repo = git_client.normalize_github_url("git@github.com:octocat/Hello-World.git")
        assert ok is True
        assert url == "git@github.com:octocat/Hello-World.git"
        assert owner == "octocat"
        assert repo == "Hello-World"

        # Invalid URLs
        assert git_client.normalize_github_url("")[0] is False
        assert git_client.normalize_github_url("not a url")[0] is False
        assert git_client.normalize_github_url("https://gitlab.com/owner/repo.git")[0] is False

    def test_set_or_add_remote_and_overwrite_safety(self, temp_repo: Path) -> None:
        """Verify safe addition of remote and explicit confirmation required for overwrite."""
        assert git_client.has_remote(temp_repo, "origin") is False

        # Add origin
        git_client.set_or_add_remote(temp_repo, "https://github.com/user/repo1.git", "origin")
        assert git_client.has_remote(temp_repo, "origin") is True
        assert git_client.get_remote_url(temp_repo, "origin") == "https://github.com/user/repo1.git"

        # Try to overwrite without allow_overwrite flag -> raises GitError
        with pytest.raises(GitError, match="Explicit confirmation is required"):
            git_client.set_or_add_remote(
                temp_repo, "https://github.com/user/repo2.git", "origin", allow_overwrite=False
            )

        # Overwrite with allow_overwrite = True
        git_client.set_or_add_remote(
            temp_repo, "https://github.com/user/repo2.git", "origin", allow_overwrite=True
        )
        assert git_client.get_remote_url(temp_repo, "origin") == "https://github.com/user/repo2.git"

    def test_unpushed_count_with_origin_remote(self, tmp_path: Path) -> None:
        """Verify get_unpushed_count detects local unpushed commits when remote is configured."""
        bare_repo = tmp_path / "remote.git"
        subprocess.run(["git", "init", "--bare", str(bare_repo)], check=True)

        local_repo = tmp_path / "local"
        subprocess.run(["git", "clone", str(bare_repo), str(local_repo)], check=True)
        subprocess.run(["git", "config", "user.name", "Tester"], cwd=str(local_repo))
        subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=str(local_repo))

        # Initial commit + push
        (local_repo / "f.txt").write_text("v1")
        git_client.commit(local_repo, "Commit 1", push_after=True)
        assert git_client.get_unpushed_count(local_repo) == 0

        # Second commit without push
        (local_repo / "f.txt").write_text("v2")
        git_client.commit(local_repo, "Commit 2", push_after=False)
        assert git_client.get_unpushed_count(local_repo) == 1

        # Third commit without push
        (local_repo / "f.txt").write_text("v3")
        git_client.commit(local_repo, "Commit 3", push_after=False)
        assert git_client.get_unpushed_count(local_repo) == 2

        # Push commits
        git_client.push(local_repo)
        assert git_client.get_unpushed_count(local_repo) == 0
        assert git_client.verify_push(local_repo) is True

    def test_push_retry_does_not_create_duplicate_commits(self, tmp_path: Path) -> None:
        """Verify push or retry push operates on existing commits without duplicating."""
        bare_repo = tmp_path / "remote.git"
        subprocess.run(["git", "init", "--bare", str(bare_repo)], check=True)

        local_repo = tmp_path / "local"
        subprocess.run(["git", "clone", str(bare_repo), str(local_repo)], check=True)
        subprocess.run(["git", "config", "user.name", "Tester"], cwd=str(local_repo))
        subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=str(local_repo))

        (local_repo / "doc.txt").write_text("data")
        sha = git_client.commit(local_repo, "Unique commit", push_after=False)

        # Local commits count = 1
        log_before = git_client.get_log(local_repo)
        assert len(log_before) == 1
        assert log_before[0].hash == sha

        # Push only (retry scenario)
        git_client.push(local_repo)

        # Local commits count is still exactly 1
        log_after = git_client.get_log(local_repo)
        assert len(log_after) == 1
        assert log_after[0].hash == sha

    def test_error_translation_network_and_auth(self) -> None:
        """Verify friendly translation of network and auth git errors."""
        class FakeRes:
            returncode = 1
            stdout = ""
            stderr = ""

        # Network error
        res_net = FakeRes()
        res_net.stderr = "fatal: unable to access 'https://github.com/user/repo': Could not resolve host"
        with pytest.raises(GitNetworkError, match="GitHub could not be reached"):
            git_client._handle_git_error(res_net, "git push")

        # Auth error
        res_auth = FakeRes()
        res_auth.stderr = "fatal: Authentication failed for 'https://github.com/user/repo'"
        with pytest.raises(GitAuthError, match="Git authentication failed"):
            git_client._handle_git_error(res_auth, "git push")

    def test_subprocess_creation_flags_windows(self) -> None:
        """Verify Windows subprocess kwargs include CREATE_NO_WINDOW and hidden window."""
        kwargs = git_client._get_subprocess_kwargs()
        if os.name == "nt":
            assert kwargs.get("creationflags") == subprocess.CREATE_NO_WINDOW
            startupinfo = kwargs.get("startupinfo")
            assert startupinfo is not None
            assert startupinfo.wShowWindow == 0
