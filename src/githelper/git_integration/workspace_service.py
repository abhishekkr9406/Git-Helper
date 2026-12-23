"""Workspace Staging Service for Non-Git Sources.

Allows pushing any local folder, assignment, college project, or arbitrary file collection
to GitHub using an isolated, managed Git staging workspace (Doc DR-010).

Key Invariants:
1. The user's original source directory is NEVER modified and NEVER receives a `.git` folder.
2. Only user-selected files are copied into the workspace and staged for commit.
3. Folder structures and relative paths are faithfully preserved (e.g. `src/main.py`).
4. Safe Git initialization, upstream tracking, and commit/push without force-pushing.
"""

from __future__ import annotations

import hashlib
import os
import shutil
from pathlib import Path

from githelper.common.constants import APP_AUTHOR, APP_NAME
from githelper.common.security import resolve_safe_subpath, validate_safe_id
from githelper.diagnostics.logger import get_logger
from githelper.git_integration import git_client
from githelper.git_integration.errors import GitError

logger = get_logger(__name__)

# Standard directory names to ignore when scanning arbitrary source folders
_IGNORED_DIRS = frozenset({
    ".git",
    ".svn",
    ".hg",
    ".venv",
    "venv",
    "env",
    "__pycache__",
    "node_modules",
    ".idea",
    ".vscode",
    ".pytest_cache",
    ".mypy_cache",
    "dist",
    "build",
})

# Standard ignored file extensions or files
_IGNORED_FILES = frozenset({
    ".DS_Store",
    "Thumbs.db",
    "desktop.ini",
})


def get_default_workspaces_dir() -> Path:
    """Return root directory for GitHelper managed staging workspaces."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or os.path.expanduser("~")
        ws_dir = Path(base) / APP_AUTHOR / APP_NAME / "workspaces"
    else:
        ws_dir = Path(os.path.expanduser("~/.local/share")) / APP_NAME / "workspaces"

    ws_dir.mkdir(parents=True, exist_ok=True)
    return ws_dir


def generate_workspace_id(source_path: Path, remote_url: str = "") -> str:
    """Generate deterministic unique workspace ID for a source directory."""
    raw = f"{source_path.resolve()}|{remote_url.strip()}"
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
    safe_name = "".join(c if c.isalnum() else "_" for c in source_path.name)[:20]
    return f"ws_{safe_name}_{digest}"


def get_source_files(source_path: Path) -> list[tuple[str, str, int]]:
    """Scan a local directory or single file and return list of available source files.

    Returns:
        List of tuples: `(relative_path, absolute_path_str, size_bytes)` sorted by relative path.
    """
    if not source_path.exists():
        return []

    # Single file
    if source_path.is_file():
        return [(source_path.name, str(source_path.resolve()), source_path.stat().st_size)]

    # Directory
    files: list[tuple[str, str, int]] = []
    source_resolved = source_path.resolve()

    try:
        for root, dirs, filenames in os.walk(source_resolved):
            # Prune ignored directories and directory symlinks
            dirs[:] = [
                d
                for d in dirs
                if d not in _IGNORED_DIRS
                and not d.startswith(".")
                and not (Path(root) / d).is_symlink()
            ]

            for fname in filenames:
                if fname in _IGNORED_FILES or fname.endswith(".pyc"):
                    continue

                abs_file = Path(root) / fname
                if abs_file.is_symlink():
                    continue
                try:
                    rel_path = str(abs_file.relative_to(source_resolved)).replace("\\", "/")
                    resolve_safe_subpath(source_resolved, rel_path)
                    files.append((rel_path, str(abs_file), abs_file.stat().st_size))
                except (ValueError, OSError):
                    continue

    except Exception as e:
        logger.error(f"Error scanning source directory {source_path}: {e}")

    files.sort(key=lambda x: x[0])
    return files


def prepare_staging_workspace(
    workspace_id: str,
    remote_url: str,
    default_branch: str = "main",
) -> Path:
    """Initialize or update the isolated Git staging workspace for a non-Git source.

    Args:
        workspace_id: Unique identifier for workspace.
        remote_url: Normalized target GitHub repository URL or local bare path.
        default_branch: Target branch name (default 'main').

    Returns:
        Path to the managed workspace directory.
    """
    clean_ws_id = validate_safe_id(workspace_id, "workspace_id")
    ws_root = get_default_workspaces_dir()
    ws_path = ws_root / clean_ws_id
    ws_path.mkdir(parents=True, exist_ok=True)

    git_dir = ws_path / ".git"

    if not git_dir.exists():
        logger.info(f"Initializing new managed staging workspace at {ws_path}")
        git_client._run_git(ws_path, ["init", "-b", default_branch])
        git_client._run_git(ws_path, ["config", "user.name", "GitHelper User"])
        git_client._run_git(ws_path, ["config", "user.email", "githelper@local"])

    # Configure / Update remote
    if remote_url:
        if git_client.has_remote(ws_path, "origin"):
            cur_url = git_client.get_remote_url(ws_path, "origin")
            if cur_url != remote_url:
                git_client.set_or_add_remote(ws_path, remote_url, "origin", allow_overwrite=True)
        else:
            git_client.set_or_add_remote(ws_path, remote_url, "origin")

    return ws_path


def stage_and_push_non_git_source(
    source_path: Path,
    selected_relative_files: list[str],
    remote_url: str,
    commit_message: str,
    workspace_id: str = "",
    branch: str = "main",
    author_name: str = "",
    author_email: str = "",
) -> tuple[bool, str, str]:
    """Safely copy selected files to staging workspace, commit, and push to GitHub.

    The original source_path is NEVER modified or initialized as a Git repository.

    Args:
        source_path: Original folder or file path containing user's work.
        selected_relative_files: List of relative filepaths chosen by the user.
        remote_url: Target GitHub repository URL.
        commit_message: Commit message for this push.
        workspace_id: Workspace ID (auto-generated if empty).
        branch: Target branch name.

    Returns:
        Tuple: `(success: bool, commit_sha: str, error_message: str)`
    """
    if not source_path.exists():
        return False, "", f"Source path does not exist: {source_path}"

    if not selected_relative_files:
        return False, "", "No files selected for commit and push."

    msg = commit_message.strip()
    if not msg:
        return False, "", "Commit message cannot be empty."

    ok, norm_url, _, _ = git_client.normalize_github_url(remote_url)
    if not ok:
        # Fallback for local bare paths or test URLs
        if Path(remote_url).exists() or remote_url.endswith(".git"):
            norm_url = remote_url
        else:
            return False, "", f"Invalid GitHub repository destination URL: {remote_url}"

    if not workspace_id:
        workspace_id = generate_workspace_id(source_path, norm_url)

    try:
        # 1. Prepare managed workspace
        ws_path = prepare_staging_workspace(workspace_id, norm_url, default_branch=branch)

        # 2. Check if remote branch exists and try non-destructive fetch
        try:
            res = git_client._run_git(ws_path, ["fetch", "origin", branch])
            if res.returncode == 0:
                # Origin branch exists: sync local branch to tracking ref if not already
                git_client._run_git(ws_path, ["checkout", "-B", branch, f"origin/{branch}"])
        except Exception as e:
            logger.debug(f"Remote fetch skipped or remote is empty: {e}")

        # 3. Copy ONLY selected files from source into workspace (preserving relative paths)
        copied_rel_paths: list[str] = []
        source_resolved = source_path.resolve()

        for rel_fp in selected_relative_files:
            clean_rel = rel_fp.replace("\\", "/").lstrip("/")
            try:
                src_file = (
                    source_resolved
                    if source_path.is_file()
                    else resolve_safe_subpath(source_resolved, clean_rel)
                )
                dst_file = resolve_safe_subpath(ws_path, clean_rel)
            except ValueError:
                logger.warning(f"Blocked unsafe file path in non-Git staging: {rel_fp!r}")
                continue

            if not src_file.exists():
                logger.warning(f"Selected file not found in source: {src_file}")
                continue

            dst_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_file, dst_file)
            copied_rel_paths.append(clean_rel)

        if not copied_rel_paths:
            return False, "", "None of the selected files could be found in the source directory."

        # 4. Commit selected files in workspace
        head_chk = git_client._run_git(ws_path, ["rev-parse", "HEAD"], check_repo=False, timeout=3.0)
        if head_chk.returncode == 0:
            git_client._run_git(ws_path, ["reset", "HEAD", "--"], check_repo=False, timeout=5.0)
        else:
            git_client._run_git(ws_path, ["rm", "--cached", "-r", "--ignore-unmatch", "."], check_repo=False, timeout=5.0)

        add_res = git_client._run_git(ws_path, ["add", "--", *copied_rel_paths], check_repo=True, timeout=15.0)
        git_client._handle_git_error(add_res, "git add")

        diff_res = git_client._run_git(ws_path, ["diff", "--cached", "--quiet"], check_repo=False, timeout=5.0)
        if diff_res.returncode == 0 and head_chk.returncode == 0:
            sha = head_chk.stdout.strip()
        else:
            identity_args = git_client.resolve_commit_identity_args(
                ws_path,
                fallback_name=author_name,
                fallback_email=author_email,
            )
            commit_res = git_client._run_git(
                ws_path, [*identity_args, "commit", "-m", msg], check_repo=True, timeout=15.0
            )
            git_client._handle_git_error(commit_res, "git commit")
            hash_res = git_client._run_git(ws_path, ["rev-parse", "HEAD"], check_repo=True, timeout=5.0)
            sha = hash_res.stdout.strip()

        if not sha:
            return False, "", "Failed to create commit in workspace."

        # 5. Push to GitHub
        git_client.push(ws_path, remote="origin", branch=branch)

        # 6. Verify push
        git_client.verify_push(ws_path)

        logger.info(f"Successfully pushed non-Git source {source_path.name} to {norm_url} (commit {sha[:7]})")
        return True, sha, ""

    except GitError as ge:
        logger.error(f"Git error pushing non-git source: {ge}")
        return False, "", str(ge)
    except Exception as exc:
        logger.error(f"Unexpected error pushing non-git source: {exc}", exc_info=True)
        return False, "", str(exc)
