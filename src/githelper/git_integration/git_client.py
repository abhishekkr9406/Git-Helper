"""Git client.

Wraps the system git binary via subprocess. Provides a narrow set of operations:
status, commit, push, log, diff-against-commit. Uses porcelain/machine-readable
output formats. No other module may invoke git directly (Architecture DR-007).
"""

from __future__ import annotations

import base64
import contextlib
import os
import re
import shutil
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

import psutil  # type: ignore[import-untyped]

if TYPE_CHECKING:
    from collections.abc import Sequence

from githelper.common.security import (
    resolve_safe_subpath,
    safe_extract_zip,
    validate_git_commit_ish,
    validate_git_ref_name,
    validate_remote_name,
)
from githelper.diagnostics.log_config import redact_secrets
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
    GitEmbeddedRepoError,
    GitError,
    GitFailureDiagnosis,
    GitFileLockedError,
    GitIndexLockError,
    GitNetworkError,
    GitNonFastForwardError,
    GitNotFoundError,
    GitOwnershipError,
    GitPermissionError,
    GitRepositoryError,
    GitWorkingTreeChangedError,
)

# Optional timeout for standard git commands to prevent hanging processes.
_DEFAULT_TIMEOUT = 10.0
# Push can take longer over network.
_PUSH_TIMEOUT = 60.0


DEFAULT_GITIGNORE_CONTENT = """# OS & Editor files
Thumbs.db
Desktop.ini
.DS_Store
.idea/
.vscode/
*.swp

# Secrets & Environment
.env
.env.*
*.pem
*.key

# Python
__pycache__/
*.py[cod]
.venv/
venv/
.pytest_cache/
.mypy_cache/
.ruff_cache/

# Node / Web
node_modules/

# Build & Logs
dist/
build/
logs/
*.log
"""


def _get_git_path() -> str:
    """Find the git executable on PATH."""
    git_path = shutil.which("git")
    if not git_path:
        raise GitNotFoundError(
            "Git is not installed or not on PATH. Download Git from https://git-scm.com/download/win"
        )
    return git_path


def is_git_installed() -> tuple[bool, str]:
    """Check whether git CLI is installed and runnable without flashing console windows."""
    git_path = shutil.which("git")
    if not git_path:
        return False, "Git is not installed on this system."

    env = os.environ.copy()
    env["LC_ALL"] = "C"
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GCM_INTERACTIVE"] = "never"

    try:
        res = subprocess.run(
            [git_path, "--version"],
            env=env,
            capture_output=True,
            text=True,
            timeout=4.0,
            **_get_subprocess_kwargs(),
        )
        if res.returncode == 0:
            return True, (res.stdout or "git").strip()
        return False, (res.stderr or "Git check failed").strip()
    except Exception as e:
        return False, str(e)


def _get_subprocess_kwargs() -> dict[str, Any]:
    """Return creationflags and startupinfo on Windows to suppress console windows."""
    kwargs: dict[str, Any] = {}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startupinfo.wShowWindow = 0
        kwargs["startupinfo"] = startupinfo
    return kwargs


def _get_keyring_token_raw() -> str:
    """Read stored GitHub PAT from keyring safely without raising."""
    try:
        import keyring

        token = keyring.get_password("GitHelper", "github_token")
        return token.strip() if token else ""
    except Exception:
        return ""


def _inject_keyring_github_auth(env: dict[str, str], use_https_for_ssh: bool = False) -> bool:
    """Attach stored keyring GitHub PAT via ephemeral GIT_CONFIG_* env vars when present.

    Never writes credentials to disk, .git/config, command-line arguments, or logs.
    Returns True if a PAT header was injected.
    """
    token = _get_keyring_token_raw()
    if not token:
        return False
    try:
        basic_val = base64.b64encode(f"x-access-token:{token}".encode()).decode("ascii")
        count = int(env.get("GIT_CONFIG_COUNT", "0"))
        env[f"GIT_CONFIG_KEY_{count}"] = "http.https://github.com/.extraheader"
        env[f"GIT_CONFIG_VALUE_{count}"] = f"AUTHORIZATION: basic {basic_val}"
        count += 1
        if use_https_for_ssh:
            env[f"GIT_CONFIG_KEY_{count}"] = "url.https://github.com/.insteadOf"
            env[f"GIT_CONFIG_VALUE_{count}"] = "git@github.com:"
            count += 1
            env[f"GIT_CONFIG_KEY_{count}"] = "url.https://github.com/.insteadOf"
            env[f"GIT_CONFIG_VALUE_{count}"] = "ssh://git@github.com/"
            count += 1
        env["GIT_CONFIG_COUNT"] = str(count)
        return True
    except Exception:
        return False
    finally:
        token = ""


def _is_ssh_auth_failure(stderr: str) -> bool:
    """Return True if git stderr indicates an SSH transport/key failure."""
    lower = stderr.lower()
    return any(
        phrase in lower
        for phrase in (
            "permission denied (publickey)",
            "host key verification failed",
            "could not read from remote repository",
            "ssh:",
            "unable to fork",
            "connection closed by remote host",
        )
    )


_GIT_VERSION_CACHE: dict[str, tuple[int, int, int]] = {}
_TRANSIENT_EXACT_NAMES: frozenset[str] = frozenset({"thumbs.db", "desktop.ini"})
_STAGE_BATCH_SIZE = 50


def parse_git_version(version_output: str) -> tuple[int, int, int]:
    """Parse `git --version` stdout (e.g., 'git version 2.47.1.windows.2') -> `(2, 47, 1)`."""
    match = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", version_output or "")
    if not match:
        return (0, 0, 0)
    return (int(match.group(1)), int(match.group(2)), int(match.group(3) or 0))


def get_git_version(git_exe: str | None = None) -> tuple[int, int, int]:
    """Return installed Git version tuple cleanly via non-windowed subprocess."""
    exe = git_exe or _get_git_path()
    cached = _GIT_VERSION_CACHE.get(exe)
    if cached is not None:
        return cached

    env = os.environ.copy()
    env["LC_ALL"] = "C"
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GCM_INTERACTIVE"] = "never"

    try:
        res = subprocess.run(
            [exe, "--version"],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=4.0,
            **_get_subprocess_kwargs(),
        )
        ver = parse_git_version(res.stdout) if res.returncode == 0 else (0, 0, 0)
    except Exception:
        ver = (0, 0, 0)
    _GIT_VERSION_CACHE[exe] = ver
    return ver


def _extract_git_subcommand(args: Sequence[str]) -> str:
    """Return primary Git subcommand even when preceded by `-c key=val` or global flags."""
    i = 0
    while i < len(args):
        tok = args[i]
        if tok == "-c":
            i += 2
            continue
        if tok.startswith("--"):
            i += 1
            continue
        if tok.startswith("-"):
            i += 1
            continue
        return tok
    return ""


_PATH_CONFIG_SUBCOMMANDS: frozenset[str] = frozenset(
    {"status", "add", "commit", "pull", "push", "diff", "diff-tree", "ls-files"}
)


def _inject_global_git_config_args(args: Sequence[str]) -> list[str]:
    """Prepend Windows longpaths and quotepath=false config flags cleanly for path ops."""
    subcmd = _extract_git_subcommand(args)
    if subcmd not in _PATH_CONFIG_SUBCOMMANDS:
        return list(args)
    prefix: list[str] = []
    joined = " ".join(args).lower()
    if "core.longpaths" not in joined:
        prefix.extend(["-c", "core.longpaths=true"])
    if "core.quotepath" not in joined:
        prefix.extend(["-c", "core.quotepath=false"])
    return [*prefix, *args]


def _resolve_git_dir(repo_path: Path) -> Path:
    """Return actual `.git` directory path, handling `.git` `gitdir:` file indirection."""
    dot_git = repo_path / ".git"
    if dot_git.is_file():
        with contextlib.suppress(Exception):
            content = dot_git.read_text(encoding="utf-8", errors="replace").strip()
            if content.lower().startswith("gitdir:"):
                raw_target = content.split(":", 1)[1].strip()
                target_path = Path(raw_target)
                return target_path if target_path.is_absolute() else (repo_path / target_path)
    return dot_git


def is_git_process_running() -> bool:
    """Return True if any active `git` / `git.exe` process is currently running."""
    with contextlib.suppress(Exception):
        for proc in psutil.process_iter(["name"]):
            name = (proc.info.get("name") or "").lower()
            if name in ("git", "git.exe"):
                return True
    return False


def has_index_lock(repo_path: Path) -> Path | None:
    """Return `.git/index.lock` path if present, else None."""
    try:
        lock_file = _resolve_git_dir(repo_path) / "index.lock"
        return lock_file if lock_file.exists() else None
    except OSError:
        return None


def clear_stale_index_lock(repo_path: Path) -> bool:
    """Remove `.git/index.lock` safely ONLY when no `git` process is currently active."""
    lock_file = has_index_lock(repo_path)
    if lock_file is None:
        return False
    if is_git_process_running():
        raise GitIndexLockError(
            "Another Git process is currently active. Please wait a few seconds and retry.",
            lock_path=str(lock_file),
        )
    try:
        lock_file.unlink()
        return True
    except OSError as exc:
        raise GitIndexLockError(
            f"Could not remove stale lock file '{lock_file.name}': {exc}",
            lock_path=str(lock_file),
            stderr=str(exc),
        ) from exc


def has_dubious_ownership(repo_path: Path) -> tuple[bool, str]:
    """Return `(True, redacted_stderr)` if Git refuses `repo_path` due to `safe.directory`."""
    try:
        if not repo_path.is_dir():
            return False, ""
        res = _run_git(repo_path, ["rev-parse", "--show-toplevel"], check_repo=False, timeout=4.0)
        stderr_lower = res.stderr.lower()
        if "dubious ownership" in stderr_lower:
            return True, redact_secrets(res.stderr.strip())
    except (GitError, OSError):
        pass
    return False, ""


def add_safe_directory(repo_path: Path) -> None:
    """Add normalized POSIX `repo_path` to Git global `safe.directory` without shell."""
    git_exe = _get_git_path()
    norm_dir = repo_path.resolve().as_posix()
    env = os.environ.copy()
    env["LC_ALL"] = "C"
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GCM_INTERACTIVE"] = "never"
    res = subprocess.run(
        [git_exe, "config", "--global", "--add", "safe.directory", norm_dir],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=6.0,
        **_get_subprocess_kwargs(),
    )
    _handle_git_error(res, f"git config --global --add safe.directory {norm_dir}", repo_path=repo_path)


def normalize_repo_relative_path(raw_path: str) -> str:
    """Normalize a repository-relative file path to POSIX format without leading `./`."""
    clean = (raw_path or "").strip("\r\n")
    clean = clean.replace("\\", "/")
    while clean.startswith("./"):
        clean = clean[2:]
    clean = clean.lstrip("/")
    return clean


def is_transient_lock_or_junk_file(rel_path: str) -> bool:
    """Return True for transient Office locks (~$...), temp lock files, or Windows Explorer junk."""
    norm = normalize_repo_relative_path(rel_path)
    if not norm:
        return False
    name = PurePosixPath(norm).name
    lower = name.lower()
    if lower in _TRANSIENT_EXACT_NAMES:
        return True
    if name.startswith("~$"):
        return True
    if lower.startswith(".~lock."):
        return True
    return bool(
        lower.endswith(".tmp")
        and (name.startswith("~") or name.startswith(".$") or "lock" in lower)
    )


def _extract_locked_file_from_stderr(stderr: str, selected_files: Sequence[str] = ()) -> str:
    """Extract the locked filename from Git `unable to index` / `Permission denied` output."""
    patterns = (
        r"unable to index file ['\"]([^'\"]+)['\"]",
        r"error:\s*open\(['\"]([^'\"]+)['\"]\):\s*permission denied",
        r"open\(['\"]([^'\"]+)['\"]\):\s*permission denied",
        r"fatal:\s*cannot open ['\"]([^'\"]+)['\"]",
        r"['\"]([^'\"]+)['\"]:\s*permission denied",
    )
    for pat in patterns:
        m = re.search(pat, stderr, flags=re.IGNORECASE)
        if m:
            return normalize_repo_relative_path(m.group(1))
    stderr_lower = stderr.lower()
    for sf in selected_files:
        norm = normalize_repo_relative_path(sf)
        if norm and norm.lower() in stderr_lower:
            return norm
    return ""


def _extract_embedded_repo_from_stderr(stderr: str, selected_files: Sequence[str] = ()) -> str:
    """Extract embedded `.git` subfolder name from Git submodule/nested-repo errors."""
    patterns = (
        r"adding embedded git repository:\s*([^\r\n]+)",
        r"['\"]([^'\"]+?)['\"]\s+does not have a commit checked out",
        r"in unpopulated submodule\s+['\"]([^'\"]+)['\"]",
    )
    for pat in patterns:
        m = re.search(pat, stderr, flags=re.IGNORECASE)
        if m:
            return normalize_repo_relative_path(m.group(1).strip("'\" ").rstrip("/"))
    for sf in selected_files:
        norm = normalize_repo_relative_path(sf).rstrip("/")
        if norm and norm.lower() in stderr.lower():
            return norm
    return ""


def _run_git(
    repo_path: Path,
    args: list[str],
    timeout: float = _DEFAULT_TIMEOUT,
    check_repo: bool = True,
    input_bytes: bytes | None = None,
) -> subprocess.CompletedProcess[str]:
    """Execute a git command in the given repository path."""
    try:
        exists_dir = repo_path.is_dir()
    except OSError as exc:
        raise GitRepositoryError(f"Cannot access folder {repo_path}: {exc}") from exc

    subcmd = _extract_git_subcommand(args)
    if check_repo and subcmd not in ("init", "clone") and (
        not exists_dir or not is_git_repository(repo_path)
    ):
        if exists_dir:
            dubious, dub_err = has_dubious_ownership(repo_path)
            if dubious:
                raise GitOwnershipError(
                    f"Git requires trusting this folder before reading or staging changes: {dub_err}",
                    repo_path=str(repo_path),
                    stderr=dub_err,
                )
        raise GitRepositoryError(f"Not a git repository: {repo_path}")

    git_exe = _get_git_path()
    full_args = _inject_global_git_config_args(args)
    cmd = [git_exe, *full_args]

    is_remote_op = subcmd in ("push", "fetch", "pull", "ls-remote", "clone")

    def _exec_once(use_https_for_ssh: bool) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env["LC_ALL"] = "C"
        env["GIT_TERMINAL_PROMPT"] = "0"
        env["GCM_INTERACTIVE"] = "never"

        if is_remote_op:
            _inject_keyring_github_auth(env, use_https_for_ssh=use_https_for_ssh)

        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        startupinfo: subprocess.STARTUPINFO | None = None
        if os.name == "nt":
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = 0

        try:
            if input_bytes is not None:
                raw_res = subprocess.run(
                    cmd,
                    cwd=str(repo_path),
                    env=env,
                    input=input_bytes,
                    capture_output=True,
                    text=False,
                    timeout=timeout,
                    creationflags=creationflags,
                    startupinfo=startupinfo,
                )
                return subprocess.CompletedProcess(
                    args=raw_res.args,
                    returncode=raw_res.returncode,
                    stdout=raw_res.stdout.decode("utf-8", errors="replace"),
                    stderr=raw_res.stderr.decode("utf-8", errors="replace"),
                )
            return subprocess.run(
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
            out_s = (
                e.stdout.decode("utf-8", errors="replace")
                if isinstance(e.stdout, bytes)
                else str(e.stdout or "")
            )
            raise GitCommandFailedError(
                command=redact_secrets(" ".join(cmd)),
                exit_code=-1,
                stdout=out_s,
                stderr=f"Command timed out after {timeout} seconds",
            ) from e
        except Exception as e:
            raise GitCommandFailedError(
                command=redact_secrets(" ".join(cmd)),
                exit_code=-2,
                stdout="",
                stderr=redact_secrets(str(e)),
            ) from e

    result = _exec_once(use_https_for_ssh=False)
    # If an SSH remote failed and a PAT is stored in keyring, seamlessly retry over HTTPS with PAT
    if result.returncode != 0 and is_remote_op and _get_keyring_token_raw() and _is_ssh_auth_failure(result.stderr):
        result_https = _exec_once(use_https_for_ssh=True)
        return result_https
    return result


def _handle_git_error(
    result: subprocess.CompletedProcess[str],
    cmd_str: str,
    repo_path: Path | None = None,
    selected_files: Sequence[str] = (),
) -> None:
    """Translate non-zero exit codes into specific GitErrors with redacted user-friendly messages."""
    if result.returncode == 0:
        return

    stderr = redact_secrets((result.stderr or "").strip())
    stdout = redact_secrets((result.stdout or "").strip())
    safe_cmd = redact_secrets(cmd_str)
    stderr_lower = stderr.lower()
    cmd_lower = safe_cmd.lower()
    is_remote_cmd = any(tok in cmd_lower for tok in ("push", "fetch", "pull", "clone", "ls-remote"))

    if "dubious ownership" in stderr_lower:
        raise GitOwnershipError(
            f"Git flagged this folder as untrusted (dubious ownership): {stderr}",
            repo_path=str(repo_path or ""),
            stderr=stderr,
        )

    if "index.lock" in stderr_lower and (
        "file exists" in stderr_lower
        or "unable to create" in stderr_lower
        or "another git process" in stderr_lower
    ):
        lock_target = str(_resolve_git_dir(repo_path) / "index.lock") if repo_path else ".git/index.lock"
        raise GitIndexLockError(
            f"A lock file (.git/index.lock) is blocking this Git operation: {stderr}",
            lock_path=lock_target,
            stderr=stderr,
        )

    if "does not have a commit checked out" in stderr_lower or "adding embedded git repository" in stderr_lower:
        sub = _extract_embedded_repo_from_stderr(stderr, selected_files)
        label = sub or "a nested subfolder"
        raise GitEmbeddedRepoError(
            f"Subfolder '{label}' contains its own embedded .git folder without an initialized commit: {stderr}",
            subfolder_path=sub,
            stderr=stderr,
        )

    if "conflict" in stderr_lower or "unmerged" in stderr_lower or "could not apply" in stderr_lower:
        raise GitConflictError(f"Merge conflict detected: {stderr}")

    if "without `workflow` scope" in stderr_lower or (
        "refusing to allow" in stderr_lower and "workflow" in stderr_lower
    ):
        raise GitAuthError(
            "Your GitHub token connected fine, but pushing files inside `.github/workflows/` "
            "requires the `workflow` permission (Classic token: check `workflow`; Fine-Grained token: "
            "Workflows = Read and write). Reconnect GitHub to upgrade your token, or uncheck workflow files."
        )

    # Distinguish local locked file / OS permission error from remote repository permission/auth error
    if not is_remote_cmd and (
        "unable to index file" in stderr_lower
        or "the process cannot access the file" in stderr_lower
        or "cannot open" in stderr_lower
        or "permission denied" in stderr_lower
    ):
        locked = _extract_locked_file_from_stderr(stderr, selected_files)
        target_msg = f"'{locked}'" if locked else "one of the selected files"
        raise GitFileLockedError(
            f"Close {target_msg} (currently locked or open in another program) or skip it for now.\n{stderr}",
            file_path=locked,
            stderr=stderr,
        )

    if any(
        phrase in stderr_lower
        for phrase in [
            "permission to ",
            "write access to repository not granted",
            "requested url returned error: 403",
            "you are not allowed to push",
        ]
    ):
        raise GitPermissionError(
            f"You do not have write permission to push to this repository: {stderr}"
        )

    if any(
        phrase in stderr_lower
        for phrase in [
            "authentication failed",
            "could not read username",
            "permission denied",
            "invalid username or password",
            "bad credentials",
            "access denied",
        ]
    ):
        raise GitAuthError(
            f"Git authentication failed. Please check your GitHub credentials or connection: {stderr}"
        )

    if any(
        phrase in stderr_lower
        for phrase in [
            "could not resolve host",
            "unable to access",
            "timed out",
            "connection reset",
            "network is down",
            "failed to connect",
            "ssl_error",
            "fatal: unable to connect",
        ]
    ):
        raise GitNetworkError(
            f"GitHub could not be reached. Your local work is safe: {stderr}"
        )

    if any(
        phrase in stderr_lower
        for phrase in [
            "gh013",
            "repository rule",
            "secret scanning",
            "push declined",
            "pre-receive hook declined",
            "file size limit",
        ]
    ):
        raise GitCommandFailedError(
            command=safe_cmd,
            exit_code=result.returncode,
            stdout=stdout,
            stderr=f"GitHub rejected the push due to repository policy or hook rules: {stderr}",
        )

    if any(
        phrase in stderr_lower
        for phrase in [
            "non-fast-forward",
            "fetch first",
            "updates were rejected",
            "remote contains work that you do not have",
        ]
    ):
        raise GitNonFastForwardError(
            f"The remote repository has newer commits that you do not have locally. Please update/pull first: {stderr}"
        )

    raise GitCommandFailedError(
        command=safe_cmd,
        exit_code=result.returncode,
        stdout=stdout,
        stderr=stderr,
    )


def diagnose_git_failure(
    error: BaseException | str,
    repo_path: Path | None = None,
    selected_files: Sequence[str] = (),
) -> GitFailureDiagnosis:
    """Classify any Git exception or message into a user-friendly diagnosis & 1-click recovery."""
    if isinstance(error, GitFileLockedError):
        target = error.file_path or _extract_locked_file_from_stderr(error.stderr or str(error), selected_files)
        label = f"'{target}'" if target else "the locked file"
        return GitFailureDiagnosis(
            kind="locked_file",
            headline=f"Close {label} in other apps, or skip it and commit everything else.",
            details=redact_secrets(error.stderr or str(error)),
            target_path=target,
        )
    if isinstance(error, GitOwnershipError):
        return GitFailureDiagnosis(
            kind="dubious_ownership",
            headline="Git requires trusting this folder before modifying its index.",
            details=redact_secrets(error.stderr or str(error)),
            target_path=error.repo_path or str(repo_path or ""),
        )
    if isinstance(error, GitIndexLockError):
        stale_ok = bool(repo_path and has_index_lock(repo_path) and not is_git_process_running())
        return GitFailureDiagnosis(
            kind="stale_index_lock",
            headline="A Git lock file (.git/index.lock) is blocking this repository.",
            details=redact_secrets(error.stderr or str(error)),
            target_path=error.lock_path,
            can_clear_stale_lock=stale_ok,
        )
    if isinstance(error, GitEmbeddedRepoError):
        sub = error.subfolder_path or _extract_embedded_repo_from_stderr(error.stderr or str(error), selected_files)
        label = f"'{sub}'" if sub else "an embedded subfolder"
        return GitFailureDiagnosis(
            kind="embedded_git",
            headline=f"Subfolder {label} has its own nested .git repository with no checked-out commit.",
            details=redact_secrets(error.stderr or str(error)),
            target_path=sub,
        )

    raw_text = redact_secrets(str(error).strip())
    if isinstance(error, GitCommandFailedError):
        parts = [f"Command: {error.command} (exit code {error.exit_code})"]
        if error.stderr:
            parts.append(error.stderr)
        elif error.stdout:
            parts.append(error.stdout)
        details = redact_secrets("\n".join(parts))
    else:
        details = raw_text

    lower = details.lower()
    if "dubious ownership" in lower:
        return GitFailureDiagnosis(
            kind="dubious_ownership",
            headline="Git requires trusting this folder before modifying its index.",
            details=details,
            target_path=str(repo_path or ""),
        )
    if "index.lock" in lower:
        stale_ok = bool(repo_path and has_index_lock(repo_path) and not is_git_process_running())
        return GitFailureDiagnosis(
            kind="stale_index_lock",
            headline="A Git lock file (.git/index.lock) is blocking this repository.",
            details=details,
            target_path=str(_resolve_git_dir(repo_path) / "index.lock") if repo_path else ".git/index.lock",
            can_clear_stale_lock=stale_ok,
        )
    if "does not have a commit checked out" in lower or "adding embedded git repository" in lower:
        sub = _extract_embedded_repo_from_stderr(details, selected_files)
        label = f"'{sub}'" if sub else "an embedded subfolder"
        return GitFailureDiagnosis(
            kind="embedded_git",
            headline=f"Subfolder {label} has its own nested .git folder and cannot be staged directly.",
            details=details,
            target_path=sub,
        )
    if (
        "unable to index file" in lower
        or "the process cannot access the file" in lower
        or ("permission denied" in lower and "push" not in lower and "authentication" not in lower)
    ):
        locked = _extract_locked_file_from_stderr(details, selected_files)
        label = f"'{locked}'" if locked else "the locked file"
        return GitFailureDiagnosis(
            kind="locked_file",
            headline=f"Close {label} in other apps, or skip it and commit everything else.",
            details=details,
            target_path=locked,
        )
    if isinstance(error, GitNonFastForwardError) or any(
        p in lower for p in ("non-fast-forward", "fetch first", "newer commits")
    ):
        return GitFailureDiagnosis(
            kind="non_fast_forward",
            headline="GitHub has newer commits that aren't in your local branch yet.",
            details=details,
        )
    if "workflow" in lower and ("scope" in lower or "workflows/" in lower):
        return GitFailureDiagnosis(
            kind="workflow_scope",
            headline="Updating `.github/workflows/` requires a token with the `workflow` permission.",
            details=details,
        )
    if isinstance(error, GitPermissionError) or "do not have write permission" in lower:
        return GitFailureDiagnosis(
            kind="permission_denied",
            headline="Your GitHub account does not have write permission to this repository.",
            details=details,
        )
    if isinstance(error, GitAuthError) or "authentication failed" in lower:
        return GitFailureDiagnosis(
            kind="auth",
            headline="GitHub authentication failed. Reconnect your account or check token permissions.",
            details=details,
        )
    return GitFailureDiagnosis(
        kind="generic",
        headline=details.splitlines()[0] if details else "Git operation failed.",
        details=details,
    )


# ---------------------------------------------------------------------------
# Public Operations
# ---------------------------------------------------------------------------


def is_git_repository(path: Path) -> bool:
    """Check if the given path is a valid git repository root without raising OS/Git errors."""
    try:
        if not path.is_dir():
            return False

        result = _run_git(
            repo_path=path,
            args=["rev-parse", "--show-toplevel"],
            check_repo=False,
        )
        if result.returncode != 0 or not result.stdout.strip():
            return False

        top_level = Path(result.stdout.strip()).resolve()
        return top_level == path.resolve()
    except (GitError, OSError, ValueError):
        return False


def diagnose_repository_directory(repo_path: Path) -> tuple[bool, bool, bool, str]:
    """Safely inspect folder existence, Git validity, and `.git` corruption state.

    Returns `(exists_on_disk, is_valid_git, has_corrupt_git, status_message)` without raising.
    """
    try:
        if not repo_path.exists() or not repo_path.is_dir():
            return (
                False,
                False,
                False,
                "Folder not found on disk — it may have been moved or deleted.",
            )
    except OSError as exc:
        return False, False, False, redact_secrets(f"Folder is inaccessible: {exc}")

    try:
        has_git_entry = (repo_path / ".git").exists()
    except OSError as exc:
        return True, False, True, redact_secrets(f"Folder .git entry cannot be read: {exc}")

    dubious, dub_err = has_dubious_ownership(repo_path)
    if dubious:
        return (
            True,
            False,
            False,
            f"Git ownership check blocked this folder (safe.directory required): {dub_err}",
        )

    if is_git_repository(repo_path):
        return True, True, False, ""

    if has_git_entry:
        return (
            True,
            False,
            True,
            "The .git directory appears corrupted or unreadable. Initialize/repair Git or remove from list.",
        )

    return (
        True,
        False,
        False,
        "Not a Git repository yet — initialize Git or Publish to GitHub.",
    )


def get_status(repo_path: Path) -> ChangeStateSummary:
    """Get the current uncommitted state of the repository."""
    # Use porcelain v1 for broad compatibility and easy parsing.
    result = _run_git(repo_path, ["status", "--porcelain", "-z"])
    _handle_git_error(result, "git status")

    if not result.stdout:
        return ChangeStateSummary(is_clean=True)

    # -z uses NUL characters to separate entries.
    entries = result.stdout.split("\0")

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
        x, y = status_code[0], status_code[1]

        if x == "?" and y == "?":
            untracked += 1
        else:
            if x != " ":
                staged += 1
            if y != " ":
                unstaged += 1

        # If it's a rename (R or C in index), the next entry is the old path.
        if x in ("R", "C"):
            i += 1

        i += 1

    # Lines added/removed requires diff. We do one for tracked files.
    lines_added = 0
    lines_removed = 0

    diff_result = _run_git(repo_path, ["diff", "HEAD", "--numstat"])
    if diff_result.returncode == 0 and diff_result.stdout:
        for line in diff_result.stdout.strip().split("\n"):
            parts = line.split("\t")
            if len(parts) >= 2:
                try:
                    added = int(parts[0]) if parts[0] != "-" else 0
                    removed = int(parts[1]) if parts[1] != "-" else 0
                    lines_added += added
                    lines_removed += removed
                except ValueError:
                    pass

    files_changed = staged + unstaged + untracked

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
        is_clean=files_changed == 0,
    )


def initialize_repository(
    repo_path: Path,
    default_branch: str = "main",
    create_gitignore: bool = True,
) -> Path | None:
    """Initialize a local folder as a Git repository with an optional default .gitignore."""
    if not repo_path.is_dir():
        raise GitRepositoryError(f"Folder does not exist: {repo_path}")

    gitignore_created: Path | None = None
    gitignore_path = repo_path / ".gitignore"
    if create_gitignore and not gitignore_path.exists():
        gitignore_path.write_text(DEFAULT_GITIGNORE_CONTENT, encoding="utf-8")
        gitignore_created = gitignore_path

    if not is_git_repository(repo_path):
        init_res = _run_git(
            repo_path,
            ["init", "-b", default_branch],
            check_repo=False,
            timeout=10.0,
        )
        if init_res.returncode != 0:
            # Fallback for older Git versions lacking -b
            fallback_res = _run_git(repo_path, ["init"], check_repo=False, timeout=10.0)
            _handle_git_error(fallback_res, "git init")
            _run_git(repo_path, ["checkout", "-B", default_branch], check_repo=False, timeout=5.0)

    return gitignore_created


def get_git_user_identity(repo_path: Path) -> tuple[str, str]:
    """Return configured (user.name, user.email) for the repository or global config."""
    name_res = _run_git(repo_path, ["config", "user.name"], check_repo=False, timeout=3.0)
    email_res = _run_git(repo_path, ["config", "user.email"], check_repo=False, timeout=3.0)
    name = name_res.stdout.strip() if name_res.returncode == 0 else ""
    email = email_res.stdout.strip() if email_res.returncode == 0 else ""
    return name, email


def resolve_commit_identity_args(
    repo_path: Path,
    fallback_name: str = "",
    fallback_email: str = "",
    github_user_id: int | None = None,
) -> list[str]:
    """Return `-c user.name=...` / `-c user.email=...` args when git author config is unset."""
    name, email = get_git_user_identity(repo_path)
    args: list[str] = []
    chosen_name = fallback_name.strip() or "GitHelper User"
    if not name:
        args.extend(["-c", f"user.name={chosen_name}"])
        name_for_email = fallback_name.strip() or "githelper"
    else:
        name_for_email = fallback_name.strip() or name.replace(" ", "").lower() or "githelper"

    if not email:
        if fallback_email.strip():
            chosen_email = fallback_email.strip()
        elif fallback_name.strip():
            clean_u = fallback_name.strip()
            chosen_email = (
                f"{github_user_id}+{clean_u}@users.noreply.github.com"
                if github_user_id
                else f"{clean_u}@users.noreply.github.com"
            )
        else:
            chosen_email = f"{name_for_email}@users.noreply.github.com"
        args.extend(["-c", f"user.email={chosen_email}"])
    return args


def set_local_git_identity(repo_path: Path, name: str, email: str) -> None:
    """Set repo-local user.name and user.email when Git config is missing."""
    if name.strip():
        res = _run_git(repo_path, ["config", "user.name", name.strip()], check_repo=True, timeout=3.0)
        _handle_git_error(res, "git config user.name", repo_path=repo_path)
    if email.strip():
        res = _run_git(repo_path, ["config", "user.email", email.strip()], check_repo=True, timeout=3.0)
        _handle_git_error(res, "git config user.email", repo_path=repo_path)


def ensure_local_git_identity(
    repo_path: Path,
    fallback_name: str = "",
    fallback_email: str = "",
    github_user_id: int | None = None,
) -> tuple[str, str]:
    """Ensure local repo `user.name` and `user.email` exist before committing.

    When either field is missing and a connected GitHub identity is supplied, persists
    repo-local config values (`git config user.name` / `git config user.email`) so commits
    never fail with "Author identity unknown".
    """
    cur_name, cur_email = get_git_user_identity(repo_path)
    clean_fallback = fallback_name.strip()
    if not cur_name and clean_fallback:
        set_local_git_identity(repo_path, clean_fallback, "")
        cur_name = clean_fallback

    if not cur_email and (fallback_email.strip() or clean_fallback):
        chosen_email = fallback_email.strip() or (
            f"{github_user_id}+{clean_fallback}@users.noreply.github.com"
            if github_user_id
            else f"{clean_fallback}@users.noreply.github.com"
        )
        set_local_git_identity(repo_path, "", chosen_email)
        cur_email = chosen_email

    return cur_name, cur_email


def get_log(repo_path: Path, max_count: int = 50) -> list[CommitRecord]:
    """Retrieve recent commit history."""
    head_chk = _run_git(repo_path, ["rev-parse", "--verify", "HEAD"], check_repo=True, timeout=3.0)
    if head_chk.returncode != 0:
        return []

    fmt = "%H|%h|%an|%aI|%s"
    result = _run_git(
        repo_path,
        ["log", f"-n{max_count}", f"--format={fmt}", "--no-patch"],
    )
    _handle_git_error(result, "git log")

    commits: list[CommitRecord] = []
    if not result.stdout.strip():
        return commits

    for line in result.stdout.strip().split("\n"):
        parts = line.split("|", 4)
        if len(parts) == 5:
            dt = None
            with contextlib.suppress(ValueError):
                dt = datetime.fromisoformat(parts[3]).astimezone(UTC)

            commits.append(
                CommitRecord(
                    hash=parts[0],
                    short_hash=parts[1],
                    author=parts[2],
                    timestamp=dt,
                    message=parts[4].strip(),
                )
            )

    return commits


def get_commit_tags(repo_path: Path) -> dict[str, list[str]]:
    """Map full commit SHA to tag names pointing to that commit."""
    res = _run_git(repo_path, ["show-ref", "--tags", "-d"], check_repo=True, timeout=5.0)
    if res.returncode != 0 or not res.stdout.strip():
        return {}

    tags_by_sha: dict[str, list[str]] = {}
    lightweight: dict[str, str] = {}
    peeled: dict[str, str] = {}

    for line in res.stdout.strip().splitlines():
        parts = line.split(None, 1)
        if len(parts) != 2:
            continue
        sha, ref = parts[0].strip(), parts[1].strip()
        if not ref.startswith("refs/tags/"):
            continue
        if ref.endswith("^{}"):
            tag_name = ref[len("refs/tags/"):-3]
            peeled[tag_name] = sha
        else:
            tag_name = ref[len("refs/tags/"):]
            lightweight[tag_name] = sha

    for tag_name, sha in lightweight.items():
        target_sha = peeled.get(tag_name, sha)
        tags_by_sha.setdefault(target_sha, []).append(tag_name)

    return tags_by_sha


def get_unpushed_commit_hashes(repo_path: Path) -> set[str]:
    """Return full SHAs of local commits not yet pushed to upstream/origin."""
    if not is_git_repository(repo_path):
        return set()

    head_chk = _run_git(repo_path, ["rev-parse", "--verify", "HEAD"], check_repo=False, timeout=3.0)
    if head_chk.returncode != 0:
        return set()

    res = _run_git(repo_path, ["rev-list", "@{u}..HEAD"], check_repo=False, timeout=5.0)
    if res.returncode == 0:
        return {line.strip() for line in res.stdout.splitlines() if line.strip()}

    branch = get_current_branch(repo_path)
    chk = _run_git(repo_path, ["rev-parse", "--verify", f"origin/{branch}"], check_repo=False, timeout=3.0)
    if chk.returncode == 0:
        res2 = _run_git(repo_path, ["rev-list", f"origin/{branch}..HEAD"], check_repo=False, timeout=5.0)
        if res2.returncode == 0:
            return {line.strip() for line in res2.stdout.splitlines() if line.strip()}

    if has_remote(repo_path, "origin"):
        res_head = _run_git(repo_path, ["rev-list", "HEAD"], check_repo=False, timeout=5.0)
        if res_head.returncode == 0:
            return {line.strip() for line in res_head.stdout.splitlines() if line.strip()}

    return set()


def get_commit_history(repo_path: Path, max_count: int = 50) -> list[CommitRecord]:
    """Retrieve commit history enriched with pushed/local status and Git tags."""
    raw_commits = get_log(repo_path, max_count=max_count)
    if not raw_commits:
        return []

    unpushed = get_unpushed_commit_hashes(repo_path)
    tags_map = get_commit_tags(repo_path)

    return [
        CommitRecord(
            hash=c.hash,
            short_hash=c.short_hash,
            message=c.message,
            author=c.author,
            timestamp=c.timestamp,
            is_stable=c.is_stable,
            is_pushed=c.hash not in unpushed,
            tags=tuple(sorted(tags_map.get(c.hash, []))),
        )
        for c in raw_commits
    ]


def get_commit_changes(repo_path: Path, commit_hash: str) -> list[FileDiffEntry]:
    """Return file-level changes introduced by a specific commit."""
    try:
        safe_commit = validate_git_commit_ish(commit_hash, "commit_hash")
    except ValueError as e:
        raise GitError(str(e)) from e

    ns_res = _run_git(
        repo_path,
        ["diff-tree", "--no-commit-id", "--name-status", "-r", "--root", safe_commit, "--"],
        check_repo=True,
        timeout=8.0,
    )
    _handle_git_error(ns_res, "git diff-tree --name-status")

    status_map: dict[str, str] = {}
    for line in ns_res.stdout.strip().splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            status_map[parts[-1]] = parts[0][0]

    num_res = _run_git(
        repo_path,
        ["diff-tree", "--no-commit-id", "--numstat", "-r", "--root", safe_commit, "--"],
        check_repo=True,
        timeout=8.0,
    )
    _handle_git_error(num_res, "git diff-tree --numstat")

    entries: list[FileDiffEntry] = []
    for line in num_res.stdout.strip().splitlines():
        parts = line.split("\t")
        if len(parts) >= 3:
            try:
                added = int(parts[0]) if parts[0] != "-" else 0
                removed = int(parts[1]) if parts[1] != "-" else 0
            except ValueError:
                added, removed = 0, 0

            filepath = parts[2]
            s_char = status_map.get(filepath, "M")
            ctype = FileChangeType.MODIFIED
            if s_char == "A":
                ctype = FileChangeType.ADDED
            elif s_char == "D":
                ctype = FileChangeType.DELETED
            elif s_char == "R":
                ctype = FileChangeType.RENAMED
            elif s_char == "C":
                ctype = FileChangeType.COPIED

            entries.append(
                FileDiffEntry(
                    relative_path=filepath,
                    change_type=ctype,
                    lines_added=added,
                    lines_removed=removed,
                )
            )
    return entries


def create_tag(
    repo_path: Path,
    tag_name: str,
    commit_hash: str = "HEAD",
    push_tag: bool = False,
    remote: str = "origin",
) -> None:
    """Create a Git tag on a commit and optionally push that tag to remote."""
    try:
        clean_tag = validate_git_ref_name(tag_name, "tag")
        safe_commit = validate_git_commit_ish(commit_hash, "commit_hash")
        safe_remote = validate_remote_name(remote)
    except ValueError as e:
        raise GitError(str(e)) from e

    chk = _run_git(
        repo_path,
        ["check-ref-format", f"refs/tags/{clean_tag}"],
        check_repo=True,
        timeout=3.0,
    )
    if chk.returncode != 0:
        raise GitError(f"Invalid Git tag name: '{clean_tag}'")

    tag_res = _run_git(repo_path, ["tag", "--", clean_tag, safe_commit], check_repo=True, timeout=5.0)
    _handle_git_error(tag_res, f"git tag {clean_tag}")

    if push_tag and has_remote(repo_path, safe_remote):
        push_res = _run_git(
            repo_path,
            ["push", safe_remote, "--", f"refs/tags/{clean_tag}"],
            check_repo=True,
            timeout=_PUSH_TIMEOUT,
        )
        _handle_git_error(push_res, f"git push {safe_remote} {clean_tag}")


def export_commit_to_folder(repo_path: Path, commit_hash: str, dest_dir: Path) -> Path:
    """Safely export a non-destructive copy of a commit snapshot into dest_dir.

    Never modifies the active working tree and never executes reset --hard.
    """
    if not is_git_repository(repo_path):
        raise GitRepositoryError(f"Not a git repository: {repo_path}")

    try:
        safe_commit = validate_git_commit_ish(commit_hash, "commit_hash")
    except ValueError as e:
        raise GitError(str(e)) from e

    short_res = _run_git(repo_path, ["rev-parse", "--short", safe_commit, "--"], check_repo=True, timeout=5.0)
    _handle_git_error(short_res, "git rev-parse --short")
    short_sha = validate_git_commit_ish(short_res.stdout.strip() or safe_commit[:7], "short_sha")

    folder_name = f"{repo_path.name}-{short_sha}"
    export_root = resolve_safe_subpath(dest_dir, folder_name)
    export_root.mkdir(parents=True, exist_ok=True)

    with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tmp_zip:
        tmp_zip_path = Path(tmp_zip.name)

    try:
        arch_res = _run_git(
            repo_path,
            ["archive", "--format=zip", f"--output={tmp_zip_path}", safe_commit],
            check_repo=True,
            timeout=30.0,
        )
        _handle_git_error(arch_res, "git archive")

        safe_extract_zip(tmp_zip_path, export_root)
    finally:
        with contextlib.suppress(Exception):
            if tmp_zip_path.exists():
                tmp_zip_path.unlink()

    return export_root


def _parse_porcelain_path(raw: str) -> tuple[str, str]:
    """Parse a porcelain v1 path fragment into `(new_path, old_path_if_renamed)`."""
    text = raw.rstrip("\r\n")
    if " -> " in text:
        old_p, new_p = text.split(" -> ", 1)
        old_clean = old_p.strip()
        new_clean = new_p.strip()
        if old_clean.startswith('"') and old_clean.endswith('"') and len(old_clean) >= 2:
            old_clean = old_clean[1:-1]
        if new_clean.startswith('"') and new_clean.endswith('"') and len(new_clean) >= 2:
            new_clean = new_clean[1:-1]
        return new_clean, old_clean
    if text.startswith('"') and text.endswith('"') and len(text) >= 2:
        text = text[1:-1]
    return text, ""


def get_changed_files(repo_path: Path) -> list[tuple[str, str]]:
    """Return list of (status_code, relative_path) for all modified/untracked files."""
    result = _run_git(
        repo_path,
        ["status", "--porcelain=v1", "-uall"],
        check_repo=True,
    )
    if result.returncode != 0:
        if "dubious ownership" in result.stderr.lower():
            _handle_git_error(result, "git status", repo_path=repo_path)
        return []

    changes: list[tuple[str, str]] = []
    for line in result.stdout.splitlines():
        if len(line) < 4:
            continue
        status = line[:2].strip()
        filepath, _old_path = _parse_porcelain_path(line[3:])
        changes.append((status, normalize_repo_relative_path(filepath)))
    return changes


def unstage_all_safely(repo_path: Path) -> None:
    """Reset the index cleanly without ever calling `git reset` on an unborn HEAD."""
    head_chk = _run_git(repo_path, ["rev-parse", "--verify", "HEAD"], check_repo=False, timeout=3.0)
    if head_chk.returncode == 0:
        _run_git(repo_path, ["reset", "-q", "HEAD", "--"], check_repo=False, timeout=5.0)
        return

    cached_chk = _run_git(
        repo_path,
        ["diff", "--cached", "--name-only"],
        check_repo=False,
        timeout=3.0,
    )
    if cached_chk.returncode == 0 and cached_chk.stdout.strip():
        _run_git(
            repo_path,
            ["rm", "--cached", "-q", "-r", "--ignore-unmatch", "--", "."],
            check_repo=False,
            timeout=5.0,
        )


def stage_files(
    repo_path: Path,
    paths: Sequence[str],
    git_version: tuple[int, int, int] | None = None,
) -> list[str]:
    """Stage normalized repo-relative paths safely on Windows.

    Uses `git --literal-pathspecs -c core.longpaths=true -c core.quotepath=false
    add --pathspec-from-file=- --pathspec-file-nul` (NO trailing `--`) on Git >= 2.25,
    and falls back to 50-path chunked `git --literal-pathspecs ... add -- <batch>`
    on older Git releases.
    """
    normalized: list[str] = []
    seen: set[str] = set()
    for raw in paths:
        norm = normalize_repo_relative_path(raw)
        if not norm:
            continue
        try:
            resolve_safe_subpath(repo_path, norm)
        except ValueError as exc:
            raise GitError(str(exc)) from exc
        if norm not in seen:
            seen.add(norm)
            normalized.append(norm)

    if not normalized:
        return []

    ver = git_version if git_version is not None else get_git_version()
    if ver >= (2, 25, 0):
        nul_payload = b"\0".join(p.encode("utf-8") for p in normalized) + b"\0"
        add_res = _run_git(
            repo_path,
            ["--literal-pathspecs", "add", "--pathspec-from-file=-", "--pathspec-file-nul"],
            check_repo=True,
            timeout=30.0,
            input_bytes=nul_payload,
        )
        _handle_git_error(add_res, "git add", repo_path=repo_path, selected_files=normalized)
    else:
        for idx in range(0, len(normalized), _STAGE_BATCH_SIZE):
            batch = normalized[idx : idx + _STAGE_BATCH_SIZE]
            add_res = _run_git(
                repo_path,
                ["--literal-pathspecs", "add", "--", *batch],
                check_repo=True,
                timeout=30.0,
            )
            _handle_git_error(add_res, "git add", repo_path=repo_path, selected_files=batch)

    return normalized


def selective_stage_and_commit(
    repo_path: Path,
    message: str,
    selected_files: list[str] | tuple[str, ...],
    author_name: str = "",
    author_email: str = "",
    github_user_id: int | None = None,
) -> str:
    """Stage ONLY the user-selected files and create a single commit.

    1. Validates commit message is not empty.
    2. Reconciles selected paths against live `git status` & filesystem (auto-skipping
       untracked Office/OS lock junk and vanished untracked entries while keeping tracked deletions).
    3. Unstages index safely without calling `git reset` on unborn HEAD.
    4. Stages via `stage_files` (literal pathspecs + longpaths + NUL stdin).
    5. Auto-fills missing local repo `user.name`/`user.email` when connected GitHub info exists.
    6. Creates exactly one commit and returns new commit SHA.
    """
    clean_msg = message.strip()
    if not clean_msg:
        raise GitError("Commit message cannot be empty.")

    if not selected_files:
        raise GitError("No files selected for commit.")

    status_res = _run_git(
        repo_path,
        ["status", "--porcelain=v1", "-uall"],
        check_repo=True,
    )
    _handle_git_error(status_res, "git status", repo_path=repo_path)

    status_by_path: dict[str, str] = {}
    rename_sources: dict[str, str] = {}
    for line in status_res.stdout.splitlines():
        if len(line) < 4:
            continue
        st = line[:2].strip()
        new_p, old_p = _parse_porcelain_path(line[3:])
        norm_new = normalize_repo_relative_path(new_p)
        status_by_path[norm_new] = st
        if old_p:
            rename_sources[norm_new] = normalize_repo_relative_path(old_p)

    paths_to_stage: list[str] = []
    seen_paths: set[str] = set()
    vanished_or_missing: list[str] = []
    skipped_transient: list[str] = []

    for sf in selected_files:
        norm_sf = normalize_repo_relative_path(sf)
        if not norm_sf:
            continue
        try:
            resolve_safe_subpath(repo_path, norm_sf)
        except ValueError as e:
            raise GitError(str(e)) from e

        file_status = status_by_path.get(norm_sf)
        if file_status is None:
            if is_transient_lock_or_junk_file(norm_sf):
                skipped_transient.append(norm_sf)
                continue
            vanished_or_missing.append(norm_sf)
            continue

        # Skip untracked Office/OS lock files cleanly
        if file_status == "??" and is_transient_lock_or_junk_file(norm_sf):
            skipped_transient.append(norm_sf)
            continue

        # Drop vanished untracked files while preserving tracked deletions ('D')
        if file_status == "??" and not (repo_path / norm_sf).exists():
            vanished_or_missing.append(norm_sf)
            continue

        if norm_sf not in seen_paths:
            paths_to_stage.append(norm_sf)
            seen_paths.add(norm_sf)
        old_src = rename_sources.get(norm_sf)
        if old_src and old_src not in seen_paths:
            paths_to_stage.append(old_src)
            seen_paths.add(old_src)

    if not paths_to_stage:
        if vanished_or_missing:
            raise GitWorkingTreeChangedError(
                f"Repository changed since you selected the files. '{vanished_or_missing[0]}' is no longer modified."
            )
        raise GitError(
            "Only temporary lock/system files were selected and were automatically skipped."
        )

    unstage_all_safely(repo_path)
    stage_files(repo_path, paths_to_stage)

    ensure_local_git_identity(
        repo_path,
        fallback_name=author_name,
        fallback_email=author_email,
        github_user_id=github_user_id,
    )
    identity_args = resolve_commit_identity_args(
        repo_path,
        fallback_name=author_name,
        fallback_email=author_email,
        github_user_id=github_user_id,
    )

    commit_result = _run_git(
        repo_path,
        [*identity_args, "commit", "-m", clean_msg],
        check_repo=True,
        timeout=15.0,
    )
    _handle_git_error(commit_result, "git commit", repo_path=repo_path, selected_files=paths_to_stage)

    hash_result = _run_git(repo_path, ["rev-parse", "HEAD"], check_repo=True, timeout=5.0)
    _handle_git_error(hash_result, "git rev-parse HEAD", repo_path=repo_path)

    return hash_result.stdout.strip()


def commit(
    repo_path: Path,
    message: str,
    files: list[str] | tuple[str, ...] | None = None,
    push_after: bool = False,
    author_name: str = "",
    author_email: str = "",
    github_user_id: int | None = None,
) -> str:
    """Commit specified files or all current non-transient changes.

    Returns the new commit hash.
    """
    clean_msg = message.strip()
    if not clean_msg:
        raise GitError("Commit message cannot be empty.")

    if files:
        new_hash = selective_stage_and_commit(
            repo_path,
            clean_msg,
            files,
            author_name=author_name,
            author_email=author_email,
            github_user_id=github_user_id,
        )
    else:
        changes = get_changed_files(repo_path)
        stage_candidates = [
            fp
            for st, fp in changes
            if not (st == "??" and is_transient_lock_or_junk_file(fp))
            and not (st == "??" and not (repo_path / fp).exists())
        ]
        if stage_candidates:
            stage_files(repo_path, stage_candidates)
        else:
            cached = _run_git(repo_path, ["diff", "--cached", "--name-only"], check_repo=True, timeout=5.0)
            if not cached.stdout.strip():
                raise GitError("No commit-ready changes found (temporary lock/system files were skipped).")

        ensure_local_git_identity(
            repo_path,
            fallback_name=author_name,
            fallback_email=author_email,
            github_user_id=github_user_id,
        )
        identity_args = resolve_commit_identity_args(
            repo_path,
            fallback_name=author_name,
            fallback_email=author_email,
            github_user_id=github_user_id,
        )
        commit_result = _run_git(
            repo_path,
            [*identity_args, "commit", "-m", clean_msg],
            check_repo=True,
            timeout=15.0,
        )
        _handle_git_error(commit_result, "git commit", repo_path=repo_path)

        hash_result = _run_git(repo_path, ["rev-parse", "HEAD"], check_repo=True, timeout=5.0)
        _handle_git_error(hash_result, "git rev-parse", repo_path=repo_path)
        new_hash = hash_result.stdout.strip()

    if push_after:
        push(repo_path)

    return new_hash


def push(repo_path: Path, remote: str = "origin", branch: str | None = None) -> None:
    """Push the current branch or specified commits to the remote without force."""
    if not is_git_repository(repo_path):
        raise GitRepositoryError(f"Not a git repository: {repo_path}")

    try:
        safe_remote = validate_remote_name(remote)
        current_branch = validate_git_ref_name(branch or get_current_branch(repo_path), "branch")
    except ValueError as e:
        raise GitError(str(e)) from e

    # Check if upstream tracking branch is configured
    upstream_chk = _run_git(
        repo_path,
        ["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"],
        check_repo=False,
        timeout=3.0,
    )
    has_upstream = upstream_chk.returncode == 0 and bool(upstream_chk.stdout.strip())

    if has_upstream and not branch:
        args = ["push", safe_remote]
    else:
        args = ["push", "-u", safe_remote, "--", current_branch]

    result = _run_git(repo_path, args, check_repo=True, timeout=_PUSH_TIMEOUT)
    if result.returncode != 0 and args == ["push", safe_remote]:
        stderr_lower = result.stderr.lower()
        if "no upstream branch" in stderr_lower or "does not match" in stderr_lower:
            result = _run_git(
                repo_path,
                ["push", "-u", safe_remote, "--", current_branch],
                check_repo=True,
                timeout=_PUSH_TIMEOUT,
            )
    _handle_git_error(result, "git push")


def fetch(repo_path: Path, remote: str = "origin") -> None:
    """Fetch remote refs safely with keyring PAT authentication if connected."""
    if not is_git_repository(repo_path):
        raise GitRepositoryError(f"Not a git repository: {repo_path}")
    try:
        safe_remote = validate_remote_name(remote)
    except ValueError as e:
        raise GitError(str(e)) from e
    if not has_remote(repo_path, safe_remote):
        raise GitError(f"Remote '{safe_remote}' is not configured.")
    result = _run_git(repo_path, ["fetch", safe_remote], check_repo=True, timeout=_PUSH_TIMEOUT)
    _handle_git_error(result, f"git fetch {safe_remote}")


def get_behind_count(repo_path: Path, remote: str = "origin") -> int:
    """Return number of remote commits not yet present locally (0 if unknown or up to date)."""
    if not is_git_repository(repo_path):
        return 0
    upstream_res = _run_git(
        repo_path,
        ["rev-list", "HEAD..@{u}", "--count"],
        check_repo=False,
        timeout=5.0,
    )
    if upstream_res.returncode == 0:
        try:
            return int(upstream_res.stdout.strip())
        except (ValueError, TypeError):
            return 0
    branch = get_current_branch(repo_path)
    chk = _run_git(
        repo_path,
        ["rev-parse", "--verify", f"{remote}/{branch}"],
        check_repo=False,
        timeout=3.0,
    )
    if chk.returncode == 0:
        res = _run_git(
            repo_path,
            ["rev-list", f"HEAD..{remote}/{branch}", "--count"],
            check_repo=False,
            timeout=5.0,
        )
        if res.returncode == 0:
            try:
                return int(res.stdout.strip())
            except (ValueError, TypeError):
                return 0
    return 0


def get_conflicting_files(repo_path: Path) -> list[str]:
    """Return relative paths of currently conflicted / unmerged files."""
    diff_res = _run_git(
        repo_path,
        ["-c", "core.quotePath=false", "diff", "--name-only", "--diff-filter=U"],
        check_repo=False,
        timeout=5.0,
    )
    files: list[str] = [line.strip() for line in diff_res.stdout.splitlines() if line.strip()]
    if files:
        return files

    st_res = _run_git(
        repo_path,
        ["-c", "core.quotePath=false", "status", "--porcelain=v1"],
        check_repo=False,
        timeout=5.0,
    )
    for line in st_res.stdout.splitlines():
        if len(line) >= 4:
            xy = line[:2]
            if "U" in xy or xy in ("DD", "AA"):
                fp, _ = _parse_porcelain_path(line[3:])
                if fp not in files:
                    files.append(fp)
    return files


def pull_update(
    repo_path: Path,
    remote: str = "origin",
    branch: str | None = None,
) -> tuple[bool, str]:
    """Fetch remote and safely pull with `--rebase --autostash` (never `--force`).

    If a merge/rebase conflict occurs, aborts rebase cleanly and raises GitConflictError
    listing the exact conflicting file paths.
    """
    if not is_git_repository(repo_path):
        raise GitRepositoryError(f"Not a git repository: {repo_path}")

    in_op, op_name = check_in_progress_operations(repo_path)
    if in_op:
        raise GitError(f"Cannot pull update while '{op_name}' is already in progress.")

    cur_branch = branch or get_current_branch(repo_path)
    if cur_branch == "HEAD":
        raise GitError("Cannot pull while in detached HEAD state. Switch to a branch first.")

    fetch(repo_path, remote=remote)

    # Check if remote branch exists yet; an empty remote repo has no branches to pull
    has_remote_branch = (
        _run_git(
            repo_path,
            ["rev-parse", "--verify", f"refs/remotes/{remote}/{cur_branch}"],
            check_repo=False,
            timeout=3.0,
        ).returncode
        == 0
    )
    if not has_remote_branch:
        return True, f"Remote '{remote}' has no '{cur_branch}' branch yet — ready to push."

    before_sha = _run_git(repo_path, ["rev-parse", "HEAD"], check_repo=False, timeout=3.0).stdout.strip()
    pull_res = _run_git(
        repo_path,
        ["pull", "--rebase", "--autostash", remote, cur_branch],
        check_repo=True,
        timeout=_PUSH_TIMEOUT,
    )
    if pull_res.returncode != 0:
        combined = f"{pull_res.stdout}\n{pull_res.stderr}".lower()
        in_rebase, _ = check_in_progress_operations(repo_path)
        conflicting = get_conflicting_files(repo_path)
        if in_rebase or conflicting or "conflict" in combined or "could not apply" in combined:
            if in_rebase:
                _run_git(repo_path, ["rebase", "--abort"], check_repo=False, timeout=10.0)
            file_list = ", ".join(conflicting) if conflicting else "one or more modified files"
            raise GitConflictError(
                f"Update aborted safely to protect your changes due to conflicts in: {file_list}"
            )
        _handle_git_error(pull_res, f"git pull --rebase --autostash {remote} {cur_branch}")

    after_sha = _run_git(repo_path, ["rev-parse", "HEAD"], check_repo=False, timeout=3.0).stdout.strip()
    if before_sha == after_sha:
        return True, "Already up to date with remote."
    return True, f"Updated '{cur_branch}' from '{remote}' cleanly."


def verify_push(repo_path: Path) -> bool:
    """Verify that push succeeded and no unpushed commits remain."""
    return get_unpushed_count(repo_path) == 0


def diff_stat(repo_path: Path, from_commit: str) -> CompareResult:
    """Generate a file-level difference summary between current state and a commit."""
    status_result = _run_git(repo_path, ["diff", "--name-status", from_commit])
    _handle_git_error(status_result, "git diff --name-status")

    status_map = {}
    for line in status_result.stdout.strip().split("\n"):
        if not line:
            continue
        parts = line.split("\t")
        if len(parts) >= 2:
            change_char = parts[0][0]
            status_map[parts[-1]] = change_char

    numstat_result = _run_git(repo_path, ["diff", "--numstat", from_commit])
    _handle_git_error(numstat_result, "git diff --numstat")

    entries = []
    total_added = 0
    total_removed = 0

    for line in numstat_result.stdout.strip().split("\n"):
        if not line:
            continue
        parts = line.split("\t")
        if len(parts) >= 3:
            try:
                added = int(parts[0]) if parts[0] != "-" else 0
                removed = int(parts[1]) if parts[1] != "-" else 0
            except ValueError:
                added = 0
                removed = 0

            filepath = parts[2]
            status_char = status_map.get(filepath, "M")

            ctype = FileChangeType.MODIFIED
            if status_char == "A":
                ctype = FileChangeType.ADDED
            elif status_char == "D":
                ctype = FileChangeType.DELETED
            elif status_char == "R":
                ctype = FileChangeType.RENAMED
            elif status_char == "C":
                ctype = FileChangeType.COPIED

            entries.append(
                FileDiffEntry(
                    relative_path=filepath,
                    change_type=ctype,
                    lines_added=added,
                    lines_removed=removed,
                )
            )

            total_added += added
            total_removed += removed

    return CompareResult(
        baseline_commit=from_commit,
        total_files_changed=len(entries),
        total_lines_changed=total_added + total_removed,
        files=tuple(entries),
    )


def get_unpushed_count(repo_path: Path) -> int:
    """Get count of local commits ahead of remote.

    Checks:
    1. Upstream tracking branch (@{u}..HEAD)
    2. If no tracking branch, checks remote 'origin/<current_branch>..HEAD'
    3. If remote branch does not exist yet, counts all commits on current branch.
    4. Returns 0 if up to date or empty repo.
    """
    if not is_git_repository(repo_path):
        return 0

    # 1. Try standard upstream tracking
    result = _run_git(
        repo_path,
        ["rev-list", "@{u}..HEAD", "--count"],
        check_repo=False,
        timeout=5.0,
    )
    if result.returncode == 0:
        try:
            return int(result.stdout.strip())
        except (ValueError, TypeError):
            return 0

    # 2. Check if origin/<branch> exists locally
    branch = get_current_branch(repo_path)
    chk = _run_git(
        repo_path,
        ["rev-parse", "--verify", f"origin/{branch}"],
        check_repo=False,
        timeout=3.0,
    )
    if chk.returncode == 0:
        res = _run_git(
            repo_path,
            ["rev-list", f"origin/{branch}..HEAD", "--count"],
            check_repo=False,
            timeout=5.0,
        )
        if res.returncode == 0:
            try:
                return int(res.stdout.strip())
            except (ValueError, TypeError):
                return 0

    # 3. Check if origin exists at all
    if has_remote(repo_path, "origin"):
        res_head = _run_git(repo_path, ["rev-list", "HEAD", "--count"], check_repo=False, timeout=5.0)
        if res_head.returncode == 0:
            try:
                return int(res_head.stdout.strip())
            except (ValueError, TypeError):
                return 0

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


def has_remote(repo_path: Path, remote_name: str = "origin") -> bool:
    """Check if repository has a named remote configured."""
    result = _run_git(repo_path, ["remote"], check_repo=False, timeout=3.0)
    if result.returncode != 0:
        return False
    remotes = [r.strip() for r in result.stdout.splitlines() if r.strip()]
    return remote_name in remotes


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


def normalize_github_url(url: str) -> tuple[bool, str, str, str]:
    """Normalize and validate a GitHub repository URL.

    Accepts HTTPS: https://github.com/owner/repo(.git)
    Accepts SSH: git@github.com:owner/repo(.git)

    Returns (is_valid, normalized_url, owner, repo_name).
    """
    raw = url.strip()
    if not raw:
        return False, "", "", ""

    https_match = re.match(
        r"^https?://github\.com/([a-zA-Z0-9_.-]+)/([a-zA-Z0-9_.-]+?)(?:\.git)?/?$",
        raw,
        re.IGNORECASE,
    )
    if https_match:
        owner, repo_name = https_match.group(1), https_match.group(2)
        norm_url = f"https://github.com/{owner}/{repo_name}.git"
        return True, norm_url, owner, repo_name

    ssh_match = re.match(
        r"^git@github\.com:([a-zA-Z0-9_.-]+)/([a-zA-Z0-9_.-]+?)(?:\.git)?/?$",
        raw,
        re.IGNORECASE,
    )
    if ssh_match:
        owner, repo_name = ssh_match.group(1), ssh_match.group(2)
        norm_url = f"git@github.com:{owner}/{repo_name}.git"
        return True, norm_url, owner, repo_name

    return False, "", "", ""


def rename_remote(repo_path: Path, old_name: str, new_name: str) -> None:
    """Rename an existing git remote safely."""
    try:
        old_safe = validate_remote_name(old_name)
        new_safe = validate_remote_name(new_name)
    except ValueError as e:
        raise GitError(str(e)) from e
    res = _run_git(repo_path, ["remote", "rename", old_safe, new_safe], check_repo=True, timeout=5.0)
    _handle_git_error(res, f"git remote rename {old_safe} {new_safe}")


def convert_ssh_to_https_url(url: str) -> str:
    """Convert a GitHub SSH URL (git@github.com:o/r.git) to HTTPS URL if applicable."""
    ok, _norm, owner, repo = normalize_github_url(url)
    if ok and owner and repo:
        return f"https://github.com/{owner}/{repo}.git"
    return url


def sync_upstream_branch_locally(
    repo_path: Path,
    branch: str | None = None,
) -> tuple[bool, str]:
    """Fetch `upstream` remote and rebase current branch onto `upstream/<branch>` safely."""
    if not has_remote(repo_path, "upstream"):
        raise GitError("No local 'upstream' remote is configured for this repository.")
    return pull_update(repo_path, remote="upstream", branch=branch)


def set_or_add_remote(
    repo_path: Path,
    url: str,
    remote_name: str = "origin",
    allow_overwrite: bool = False,
) -> None:
    """Safely configure remote URL without silently overwriting."""
    existing_url = get_remote_url(repo_path, remote_name)
    if not existing_url:
        res = _run_git(repo_path, ["remote", "add", remote_name, url], check_repo=True)
        _handle_git_error(res, f"git remote add {remote_name}")
    elif existing_url != url:
        if not allow_overwrite:
            raise GitError(
                f"Remote '{remote_name}' already exists with URL '{existing_url}'. Explicit confirmation is required to replace it."
            )
        res = _run_git(repo_path, ["remote", "set-url", remote_name, url], check_repo=True)
        _handle_git_error(res, f"git remote set-url {remote_name}")


def test_remote_connectivity(
    repo_path: Path,
    remote_name: str = "origin",
    timeout: float = 6.0,
) -> tuple[bool, str]:
    """Perform non-destructive ls-remote check against remote."""
    res = _run_git(
        repo_path,
        ["ls-remote", "--heads", remote_name],
        check_repo=True,
        timeout=timeout,
    )
    if res.returncode == 0:
        return True, ""
    return False, res.stderr.strip() or "Could not reach remote repository."


def check_in_progress_operations(repo_path: Path) -> tuple[bool, str]:
    """Check if repository is currently in a merge, rebase, or cherry-pick state."""
    git_dir = repo_path / ".git"
    if not git_dir.exists() and (repo_path / ".git").is_file():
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
    """Scan uncommitted files for sensitive credentials or unusually large files."""
    sensitive_warnings: list[str] = []
    large_file_warnings: list[str] = []

    sensitive_patterns = [
        re.compile(r"^\.env(\..+)?$", re.IGNORECASE),
        re.compile(r"^.*id_rsa(\.pub)?$", re.IGNORECASE),
        re.compile(r"^.*id_ed25519(\.pub)?$", re.IGNORECASE),
        re.compile(r"^.*id_ecdsa(\.pub)?$", re.IGNORECASE),
        re.compile(r"^.*id_dsa(\.pub)?$", re.IGNORECASE),
        re.compile(r"^.*\.pem$", re.IGNORECASE),
        re.compile(r"^.*\.key$", re.IGNORECASE),
        re.compile(r"^.*\.pfx$", re.IGNORECASE),
        re.compile(r"^.*\.p12$", re.IGNORECASE),
        re.compile(r"^\.npmrc$", re.IGNORECASE),
        re.compile(r"^\.pypirc$", re.IGNORECASE),
        re.compile(r"^.*credentials.*\.json$", re.IGNORECASE),
        re.compile(r"^.*service_account.*\.json$", re.IGNORECASE),
        re.compile(r"^.*secret.*\.(json|txt|yml|yaml|env)$", re.IGNORECASE),
        re.compile(r"^.*token.*\.(json|txt|yml|yaml|env)$", re.IGNORECASE),
    ]

    result = _run_git(repo_path, ["status", "--porcelain"], check_repo=True)
    if result.returncode != 0:
        return (), ()

    for line in result.stdout.splitlines():
        if len(line) < 4:
            continue
        filepath_str = line[3:].strip().strip('"')
        if " -> " in filepath_str:
            filepath_str = filepath_str.split(" -> ")[-1].strip().strip('"')
        file_path = repo_path / filepath_str
        filename = file_path.name

        for pat in sensitive_patterns:
            if pat.match(filename) or pat.match(filepath_str):
                sensitive_warnings.append(filepath_str)
                break

        if file_path.exists() and not file_path.is_dir():
            try:
                size_mb = file_path.stat().st_size / (1024 * 1024)
                if size_mb > 50.0:
                    large_file_warnings.append(f"{filepath_str} ({size_mb:.1f} MB)")
            except Exception:
                pass

    return tuple(sensitive_warnings), tuple(large_file_warnings)


def perform_preflight(repo_path: Path) -> PreflightCheckResult:
    """Execute complete safety preflight before allowing commit & push."""
    git_ok, git_msg = is_git_installed()
    if not git_ok:
        return PreflightCheckResult(
            is_valid_repo=False,
            is_ready=False,
            blocker_reason=f"{git_msg} Download Git from https://git-scm.com/download/win",
        )

    dubious, dub_err = has_dubious_ownership(repo_path)
    if dubious:
        return PreflightCheckResult(
            is_valid_repo=False,
            is_ready=False,
            blocker_reason=f"Git flagged this folder as untrusted (dubious ownership): {dub_err}",
        )

    if not is_git_repository(repo_path):
        return PreflightCheckResult(
            is_valid_repo=False,
            is_ready=False,
            blocker_reason="Selected directory is not a valid Git repository.",
        )

    branch = get_current_branch(repo_path)
    remote_info = get_remote_info(repo_path)

    # Detached HEAD check
    if branch == "HEAD":
        return PreflightCheckResult(
            is_valid_repo=True,
            branch="HEAD (detached)",
            remote_url=remote_info.url,
            remote_owner_repo=remote_info.display_name,
            is_ready=False,
            blocker_reason="Repository is in detached HEAD state. Switch to a named branch before committing.",
        )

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
