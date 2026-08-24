"""Git client.

Wraps the system git binary via subprocess. Provides a narrow set of operations:
status, commit, push, log, diff-against-commit. Uses porcelain/machine-readable
output formats. No other module may invoke git directly (Architecture DR-007).
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from githelper.domain.models import (
    ChangeStateSummary,
    CommitRecord,
    CompareResult,
    FileChangeType,
    FileDiffEntry,
    PreflightCheckResult,
    RemoteInfo,
)
from githelper.git_integration.errors import (
    GitAuthError,
    GitCommandFailedError,
    GitConflictError,
    GitError,
    GitNotFoundError,
    GitRepositoryError,
)

# Optional timeout for standard git commands to prevent hanging processes.
_DEFAULT_TIMEOUT = 10.0
# Push can take longer over network.
_PUSH_TIMEOUT = 60.0


def _get_git_path() -> str:
    """Find the git executable on PATH."""
    git_path = shutil.which("git")
    if not git_path:
        raise GitNotFoundError("git executable not found on PATH. Is Git installed?")
    return git_path


def _get_subprocess_kwargs() -> dict[str, object]:
    """Return creationflags and startupinfo on Windows to suppress console windows."""
    kwargs: dict[str, object] = {}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startupinfo.wShowWindow = 0
        kwargs["startupinfo"] = startupinfo
    return kwargs


def _run_git(
    repo_path: Path,
    args: list[str],
    timeout: float = _DEFAULT_TIMEOUT,
    check_repo: bool = True
) -> subprocess.CompletedProcess[str]:
    """Execute a git command in the given repository path."""
    if check_repo and not is_git_repository(repo_path):
        raise GitRepositoryError(f"Not a git repository: {repo_path}")

    git_exe = _get_git_path()
    cmd = [git_exe, *args]

    # Use a custom environment to force English output for predictable parsing,
    # and to disable interactive credential prompts if possible, though we
    # rely on the user's credential manager ultimately.
    env = os.environ.copy()
    env["LC_ALL"] = "C"
    env["GIT_TERMINAL_PROMPT"] = "0"

    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    startupinfo: subprocess.STARTUPINFO | None = None
    if os.name == "nt":
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startupinfo.wShowWindow = 0

    try:
        result: subprocess.CompletedProcess[str] = subprocess.run(
            cmd,
            cwd=str(repo_path),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=creationflags,
            startupinfo=startupinfo,
        )
    except subprocess.TimeoutExpired as e:
        # Wrap timeout in a standard GitCommandFailedError
        raise GitCommandFailedError(
            command=" ".join(cmd),
            exit_code=-1,
            stdout=str(e.stdout) if e.stdout else "",
            stderr=f"Command timed out after {timeout} seconds",
        ) from e
    except Exception as e:
        raise GitCommandFailedError(
            command=" ".join(cmd),
            exit_code=-2,
            stdout="",
            stderr=str(e),
        ) from e

    return result


def _handle_git_error(result: subprocess.CompletedProcess[str], cmd_str: str) -> None:
    """Translate non-zero exit codes into specific GitErrors."""
    if result.returncode == 0:
        return

    stderr_lower = result.stderr.lower()

    if "conflict" in stderr_lower or "unmerged" in stderr_lower:
        raise GitConflictError(f"Merge conflict detected: {result.stderr}")

    if "authentication failed" in stderr_lower or "could not read username" in stderr_lower or "permission denied" in stderr_lower:
        raise GitAuthError(f"Git authentication failed: {result.stderr}")

    raise GitCommandFailedError(
        command=cmd_str,
        exit_code=result.returncode,
        stdout=result.stdout,
        stderr=result.stderr,
    )


# ---------------------------------------------------------------------------
# Public Operations
# ---------------------------------------------------------------------------


def is_git_repository(path: Path) -> bool:
    """Check if the given path is a valid git repository root."""
    if not path.is_dir():
        return False

    try:
        result = _run_git(
            repo_path=path,
            args=["rev-parse", "--show-toplevel"],
            check_repo=False
        )
        if result.returncode != 0:
            return False

        top_level = Path(result.stdout.strip()).resolve()
        return top_level == path.resolve()
    except GitError:
        return False


def get_status(repo_path: Path) -> ChangeStateSummary:
    """Get the current uncommitted state of the repository."""
    # Use porcelain v1 for broad compatibility and easy parsing.
    result = _run_git(repo_path, ["status", "--porcelain", "-z"])
    _handle_git_error(result, "git status")

    if not result.stdout:
        return ChangeStateSummary(is_clean=True)

    # -z uses NUL characters to separate entries.
    entries = result.stdout.split('\0')

    staged = 0
    unstaged = 0
    untracked = 0
    extensions: set[str] = set()

    # With -z, a rename is "XY old_path\0new_path\0".
    # We iterate manually to handle the two-path entries.
    i = 0
    while i < len(entries):
        entry = entries[i]
        if not entry:
            i += 1
            continue

        status_code = entry[:2]
        filepath = entry[3:]

        # Track file extension
        ext = Path(filepath).suffix.lower()
        if ext:
            extensions.add(ext)

        # Count categories
        # status_code[0] is index, status_code[1] is working tree
        x, y = status_code[0], status_code[1]

        if x == '?' and y == '?':
            untracked += 1
        else:
            if x != ' ':
                staged += 1
            if y != ' ':
                unstaged += 1

        # If it's a rename (R or C in index), the next entry is the old path.
        if x in ('R', 'C'):
            i += 1

        i += 1

    # Lines added/removed requires diff. We do one for tracked files.
    lines_added = 0
    lines_removed = 0

    # We use numstat for tracked files (staged and unstaged).
    diff_result = _run_git(repo_path, ["diff", "HEAD", "--numstat"])
    if diff_result.returncode == 0 and diff_result.stdout:
        for line in diff_result.stdout.strip().split('\n'):
            parts = line.split('\t')
            if len(parts) >= 2:
                try:
                    added = int(parts[0]) if parts[0] != '-' else 0
                    removed = int(parts[1]) if parts[1] != '-' else 0
                    lines_added += added
                    lines_removed += removed
                except ValueError:
                    pass

    files_changed = staged + unstaged + untracked

    # Has source code? (Risk engine logic injected via models, but we check extensions here)
    # The actual source code logic is in the Risk Engine, but we populate the summary.
    from githelper.domain.risk_engine import SOURCE_CODE_EXTENSIONS
    has_source_code = not extensions.isdisjoint(SOURCE_CODE_EXTENSIONS)

    return ChangeStateSummary(
        files_changed=files_changed,
        files_staged=staged,
        files_unstaged=unstaged,
        files_untracked=untracked,
        lines_added=lines_added,
        lines_removed=lines_removed,
        file_extensions=frozenset(extensions),
        has_source_code=has_source_code,
        is_clean=files_changed == 0
    )


def get_log(repo_path: Path, max_count: int = 50) -> list[CommitRecord]:
    """Retrieve recent commit history."""
    # Format: %H (hash)|%h (short)|%an (author)|%aI (iso strict)|%s (subject)
    fmt = "%H|%h|%an|%aI|%s"
    result = _run_git(
        repo_path,
        ["log", f"-n{max_count}", f"--format={fmt}", "--no-patch"]
    )
    _handle_git_error(result, "git log")

    commits: list[CommitRecord] = []
    if not result.stdout.strip():
        return commits

    for line in result.stdout.strip().split('\n'):
        parts = line.split('|', 4)
        if len(parts) == 5:
            dt = None
            with contextlib.suppress(ValueError):
                dt = datetime.fromisoformat(parts[3]).astimezone(UTC)

            commits.append(CommitRecord(
                hash=parts[0],
                short_hash=parts[1],
                author=parts[2],
                timestamp=dt,
                message=parts[4].strip()
            ))

    return commits


def get_changed_files(repo_path: Path) -> list[tuple[str, str]]:
    """Return list of (status_code, relative_path) for all modified/untracked files."""
    result = _run_git(repo_path, ["status", "--porcelain"], check_repo=True)
    if result.returncode != 0:
        return []

    changes: list[tuple[str, str]] = []
    for line in result.stdout.splitlines():
        if len(line) < 4:
            continue
        status = line[:2].strip()
        filepath = line[3:].strip().strip('"')
        changes.append((status, filepath))
    return changes


def commit(
    repo_path: Path,
    message: str,
    files: list[str] | tuple[str, ...] | None = None,
    push_after: bool = False,
) -> str:
    """Commit specified files or all current changes (tracked and untracked).

    Args:
        repo_path: Path to the repository.
        message: Commit message.
        files: Optional list of relative file paths to stage. If None or empty, stages all (-A).
        push_after: Whether to push to remote after committing.

    Returns the new commit hash.
    """
    # 1. Stage files (specific files or all changes)
    if files:
        add_result = _run_git(repo_path, ["add", "--", *files])
    else:
        add_result = _run_git(repo_path, ["add", "-A"])
    _handle_git_error(add_result, "git add")

    # 2. Commit
    commit_result = _run_git(repo_path, ["commit", "-m", message])
    _handle_git_error(commit_result, "git commit")

    # 3. Get the new hash
    hash_result = _run_git(repo_path, ["rev-parse", "HEAD"])
    _handle_git_error(hash_result, "git rev-parse")

    new_hash = hash_result.stdout.strip()

    # 4. Push if requested
    if push_after:
        push(repo_path)

    return new_hash


def push(repo_path: Path, remote: str = "origin", branch: str | None = None) -> None:
    """Push the current branch or specified commits to the remote."""
    args = ["push", remote]
    if branch:
        args.append(branch)
    result = _run_git(repo_path, args, check_repo=True, timeout=_PUSH_TIMEOUT)
    _handle_git_error(result, "git push")


def diff_stat(repo_path: Path, from_commit: str) -> CompareResult:
    """Generate a file-level difference summary between current state and a commit."""
    # We use --name-status to get the change type, and --numstat to get lines.
    # It's easier to run them separately and combine.

    # Get status mapping (M, A, D, etc.)
    status_result = _run_git(repo_path, ["diff", "--name-status", from_commit])
    _handle_git_error(status_result, "git diff --name-status")

    status_map = {}
    for line in status_result.stdout.strip().split('\n'):
        if not line:
            continue
        parts = line.split('\t')
        if len(parts) >= 2:
            change_char = parts[0][0] # Could be 'M', 'A', 'D', 'R100', etc.
            status_map[parts[-1]] = change_char

    # Get line counts
    numstat_result = _run_git(repo_path, ["diff", "--numstat", from_commit])
    _handle_git_error(numstat_result, "git diff --numstat")

    entries = []
    total_added = 0
    total_removed = 0

    for line in numstat_result.stdout.strip().split('\n'):
        if not line:
            continue
        parts = line.split('\t')
        if len(parts) >= 3:
            try:
                added = int(parts[0]) if parts[0] != '-' else 0
                removed = int(parts[1]) if parts[1] != '-' else 0
            except ValueError:
                added = 0
                removed = 0

            filepath = parts[2]
            status_char = status_map.get(filepath, 'M')

            # Map git status char to our enum
            ctype = FileChangeType.MODIFIED
            if status_char == "A":
                ctype = FileChangeType.ADDED
            elif status_char == "D":
                ctype = FileChangeType.DELETED
            elif status_char == "R":
                ctype = FileChangeType.RENAMED
            elif status_char == "C":
                ctype = FileChangeType.COPIED

            entries.append(FileDiffEntry(
                relative_path=filepath,
                change_type=ctype,
                lines_added=added,
                lines_removed=removed
            ))

            total_added += added
            total_removed += removed

    return CompareResult(
        baseline_commit=from_commit,
        total_files_changed=len(entries),
        total_lines_changed=total_added + total_removed,
        files=tuple(entries)
    )


def get_unpushed_count(repo_path: Path) -> int:
    """Get the count of local commits ahead of upstream branch.

    Returns 0 if up to date or if no upstream tracking branch is configured.
    """
    result = _run_git(
        repo_path,
        ["rev-list", "@{u}..HEAD", "--count"],
        check_repo=True,
        timeout=5.0,
    )
    if result.returncode != 0:
        return 0
    try:
        return int(result.stdout.strip())
    except (ValueError, TypeError):
        return 0


def get_current_branch(repo_path: Path) -> str:
    """Get current active Git branch name."""
    result = _run_git(
        repo_path,
        ["rev-parse", "--abbrev-ref", "HEAD"],
        check_repo=True,
        timeout=3.0,
    )
    if result.returncode == 0 and result.stdout.strip():
        return result.stdout.strip()
    return "main"


def get_remote_url(repo_path: Path, remote: str = "origin") -> str:
    """Get remote repository URL."""
    result = _run_git(
        repo_path,
        ["remote", "get-url", remote],
        check_repo=True,
        timeout=3.0,
    )
    if result.returncode == 0 and result.stdout.strip():
        return result.stdout.strip()
    return ""


def get_remote_info(repo_path: Path, remote: str = "origin") -> RemoteInfo:
    """Parse remote URL into provider, owner, and repo details."""
    url = get_remote_url(repo_path, remote)
    if not url:
        return RemoteInfo()

    is_github = "github.com" in url.lower()
    owner = ""
    repository = ""

    # Match HTTPS: https://github.com/owner/repo.git or SSH: git@github.com:owner/repo.git
    match = re.search(r"github\.com[:/]([^/]+)/([^/\.]+)", url, re.IGNORECASE)
    if match:
        owner = match.group(1)
        repository = match.group(2)
    elif "/" in url:
        parts = url.rstrip("/").split("/")
        if len(parts) >= 2:
            repository = parts[-1].removesuffix(".git")
            owner = parts[-2].split(":")[-1]

    provider = "GitHub" if is_github else "Git Remote"
    return RemoteInfo(
        provider=provider,
        owner=owner,
        repository=repository,
        url=url,
        is_github=is_github,
    )


def check_in_progress_operations(repo_path: Path) -> tuple[bool, str]:
    """Check if repository is currently in a merge, rebase, or cherry-pick state.

    Returns (is_in_progress, operation_name).
    """
    git_dir = repo_path / ".git"
    if not git_dir.exists() and (repo_path / ".git").is_file():
        # Handle git worktree or submodule
        try:
            with open(repo_path / ".git", encoding="utf-8") as f:
                line = f.read().strip()
                if line.startswith("gitdir:"):
                    git_dir = Path(line.split("gitdir:", 1)[1].strip())
        except Exception:
            pass

    if (git_dir / "MERGE_HEAD").exists():
        return True, "Merge in progress"
    if (git_dir / "rebase-merge").exists() or (git_dir / "rebase-apply").exists():
        return True, "Rebase in progress"
    if (git_dir / "CHERRY_PICK_HEAD").exists():
        return True, "Cherry-pick in progress"
    if (git_dir / "BISECT_LOG").exists():
        return True, "Bisect in progress"

    return False, ""


def scan_sensitive_and_large_files(
    repo_path: Path,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Scan uncommitted files for sensitive credentials or unusually large files.

    Returns (sensitive_warnings, large_file_warnings).
    """
    sensitive_warnings: list[str] = []
    large_file_warnings: list[str] = []

    # Sensitive patterns
    sensitive_patterns = [
        re.compile(r"^\.env(\..+)?$", re.IGNORECASE),
        re.compile(r"^.*id_rsa(\.pub)?$", re.IGNORECASE),
        re.compile(r"^.*id_ed25519(\.pub)?$", re.IGNORECASE),
        re.compile(r"^.*\.pem$", re.IGNORECASE),
        re.compile(r"^.*\.key$", re.IGNORECASE),
        re.compile(r"^.*credentials.*\.json$", re.IGNORECASE),
        re.compile(r"^.*service_account.*\.json$", re.IGNORECASE),
        re.compile(r"^.*secret.*\.json$", re.IGNORECASE),
    ]

    # Get untracked and modified files
    result = _run_git(repo_path, ["status", "--porcelain"], check_repo=True)
    if result.returncode != 0:
        return (), ()

    for line in result.stdout.splitlines():
        if len(line) < 4:
            continue
        filepath_str = line[3:].strip().strip('"')
        file_path = repo_path / filepath_str
        filename = file_path.name

        # Check sensitive patterns
        for pat in sensitive_patterns:
            if pat.match(filename) or pat.match(filepath_str):
                sensitive_warnings.append(filepath_str)
                break

        # Check large files (> 10 MB)
        if file_path.exists() and not file_path.is_dir():
            try:
                size_mb = file_path.stat().st_size / (1024 * 1024)
                if size_mb > 10.0:
                    large_file_warnings.append(f"{filepath_str} ({size_mb:.1f} MB)")
            except Exception:
                pass

    return tuple(sensitive_warnings), tuple(large_file_warnings)


def perform_preflight(repo_path: Path) -> PreflightCheckResult:
    """Execute complete safety preflight before allowing commit & push."""
    if not is_git_repository(repo_path):
        return PreflightCheckResult(
            is_valid_repo=False,
            is_ready=False,
            blocker_reason="Selected directory is not a valid Git repository.",
        )

    branch = get_current_branch(repo_path)
    remote_info = get_remote_info(repo_path)

    # In-progress operations check
    in_op, op_name = check_in_progress_operations(repo_path)
    if in_op:
        return PreflightCheckResult(
            is_valid_repo=True,
            branch=branch,
            remote_url=remote_info.url,
            remote_owner_repo=remote_info.display_name,
            in_rebase_or_merge=True,
            in_progress_op_name=op_name,
            is_ready=False,
            blocker_reason=f"Cannot commit & push: {op_name}. Please complete or abort it first.",
        )

    # Status & change counts
    result = _run_git(repo_path, ["status", "--porcelain"], check_repo=True)
    modified = 0
    added = 0
    deleted = 0
    has_conflicts = False

    for line in result.stdout.splitlines():
        if len(line) < 2:
            continue
        xy = line[:2]
        if xy in ("DD", "AU", "UD", "UA", "DU", "AA", "UU") or "U" in xy:
            has_conflicts = True
        elif "?" in xy or "A" in xy:
            added += 1
        elif "D" in xy:
            deleted += 1
        elif "M" in xy or "R" in xy or "C" in xy:
            modified += 1

    if has_conflicts:
        return PreflightCheckResult(
            is_valid_repo=True,
            branch=branch,
            remote_url=remote_info.url,
            remote_owner_repo=remote_info.display_name,
            has_conflicts=True,
            is_ready=False,
            blocker_reason="Repository has merge conflicts. Please resolve conflicts before committing.",
        )

    # Sensitive and large files check
    sens_warn, large_warn = scan_sensitive_and_large_files(repo_path)
    unpushed = get_unpushed_count(repo_path)

    return PreflightCheckResult(
        is_valid_repo=True,
        branch=branch,
        remote_url=remote_info.url,
        remote_owner_repo=remote_info.display_name,
        is_github=remote_info.is_github,
        auth_available=bool(remote_info.url),
        auth_method="Configured Remote",
        files_modified=modified,
        files_added=added,
        files_deleted=deleted,
        has_conflicts=False,
        in_rebase_or_merge=False,
        unpushed_count=unpushed,
        sensitive_warnings=sens_warn,
        large_file_warnings=large_warn,
        is_ready=True,
        blocker_reason="",
    )


