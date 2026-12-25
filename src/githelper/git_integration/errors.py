"""Structured error types for the Git Integration Layer.

Callers receive meaningful redacted error messages and structured failure
diagnostics instead of opaque exit codes.
"""

from __future__ import annotations

from dataclasses import dataclass

from githelper.common.exceptions import GitHelperError
from githelper.diagnostics.log_config import redact_secrets


class GitError(GitHelperError):
    """Base class for all Git-related errors."""


class GitNotFoundError(GitError):
    """Raised when the git executable cannot be found on PATH."""


class GitRepositoryError(GitError):
    """Raised when an operation is attempted on a path that is not a git repository."""


class GitAuthError(GitError):
    """Raised when a git operation fails due to authentication/credentials."""


class GitPermissionError(GitAuthError):
    """Raised when authenticated user lacks push/write access to target repository."""


class GitNonFastForwardError(GitError):
    """Raised when remote contains commits not yet present locally."""


class GitConflictError(GitError):
    """Raised when an operation fails due to merge conflicts or unmerged paths."""


class GitNetworkError(GitError):
    """Raised when a git operation fails due to network connectivity."""


class GitWorkingTreeChangedError(GitError):
    """Raised when the repository changes between file selection and commit staging."""


class GitFileLockedError(GitError):
    """Raised when a local file cannot be staged because another process holds a lock."""

    def __init__(self, message: str, file_path: str = "", stderr: str = "") -> None:
        self.file_path = file_path
        self.stderr = redact_secrets(stderr.strip())
        super().__init__(redact_secrets(message))


class GitOwnershipError(GitError):
    """Raised when Git rejects a folder due to dubious ownership (`safe.directory`)."""

    def __init__(self, message: str, repo_path: str = "", stderr: str = "") -> None:
        self.repo_path = repo_path
        self.stderr = redact_secrets(stderr.strip())
        super().__init__(redact_secrets(message))


class GitIndexLockError(GitError):
    """Raised when `.git/index.lock` prevents staging or committing."""

    def __init__(self, message: str, lock_path: str = "", stderr: str = "") -> None:
        self.lock_path = lock_path
        self.stderr = redact_secrets(stderr.strip())
        super().__init__(redact_secrets(message))


class GitEmbeddedRepoError(GitError):
    """Raised when staging encounters an embedded/nested `.git` subfolder."""

    def __init__(self, message: str, subfolder_path: str = "", stderr: str = "") -> None:
        self.subfolder_path = subfolder_path
        self.stderr = redact_secrets(stderr.strip())
        super().__init__(redact_secrets(message))


class GitCommandFailedError(GitError):
    """Raised when a git subprocess returns a non-zero exit code unexpectedly."""

    def __init__(self, command: str, exit_code: int, stdout: str, stderr: str) -> None:
        safe_cmd = redact_secrets(command)
        safe_stdout = redact_secrets((stdout or "").strip())
        safe_stderr = redact_secrets((stderr or "").strip())
        self.command = safe_cmd
        self.exit_code = exit_code
        self.stdout = safe_stdout
        self.stderr = safe_stderr
        detail = safe_stderr or safe_stdout
        base = f"Git command failed (exit code {exit_code}): {safe_cmd}"
        super().__init__(f"{base}\n{detail}" if detail else base)


@dataclass(frozen=True)
class GitFailureDiagnosis:
    """User-friendly diagnosis + guided 1-click recovery metadata for Git failures."""

    kind: str  # locked_file | dubious_ownership | stale_index_lock | embedded_git | workflow_scope | non_fast_forward | permission_denied | auth | generic
    headline: str
    details: str
    target_path: str = ""
    can_clear_stale_lock: bool = False
