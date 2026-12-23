"""Snapshot storage.

The only module in the codebase permitted to perform snapshot file I/O (Architecture DR-008).
Handles reading, writing, and cleaning up snapshot files. Snapshots are simple ZIP archives
of the repository's working tree, excluding .git and common massive directories.
"""

import contextlib
import os
import zipfile
from pathlib import Path

from githelper.common.constants import APP_AUTHOR, APP_NAME
from githelper.common.security import resolve_safe_subpath, safe_extract_zip, validate_safe_id
from githelper.diagnostics.logger import get_logger

logger = get_logger(__name__)

# Standard exclusions to prevent massive snapshots
_EXCLUSIONS = {
    ".git", "node_modules", ".venv", "venv", "__pycache__",
    "build", "dist", ".idea", ".vscode"
}


def _get_snapshot_dir() -> Path:
    """Get the cross-platform directory for storing snapshots."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or os.path.expanduser("~")
        return Path(base) / APP_AUTHOR / APP_NAME / "snapshots"
    elif os.name == "posix":
        import sys
        if sys.platform == "darwin":
            return Path(os.path.expanduser("~/Library/Application Support")) / APP_NAME / "snapshots"
        else:
            return Path(os.path.expanduser("~/.local/share")) / APP_NAME / "snapshots"

    return Path.cwd() / "snapshots"


class SnapshotStorage:
    """Handles snapshot file operations."""

    def __init__(self, storage_dir: Path | None = None):
        self.storage_dir = storage_dir or _get_snapshot_dir()
        self.storage_dir.mkdir(parents=True, exist_ok=True)

    def create_snapshot(self, repo_path: Path, snapshot_id: str) -> Path:
        """Create a ZIP snapshot of the repository.

        Args:
            repo_path: The repository to snapshot.
            snapshot_id: Unique identifier (usually UUID).

        Returns:
            The path to the created ZIP file.
        """
        clean_id = validate_safe_id(snapshot_id, "snapshot_id")
        zip_path = self.storage_dir / f"{clean_id}.zip"

        logger.debug(f"Creating snapshot {zip_path} for {repo_path}")

        try:
            repo_resolved = repo_path.resolve()
            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
                for root, dirs, files in os.walk(repo_resolved):
                    # Prune excluded directories and directory symlinks
                    dirs[:] = [
                        d
                        for d in dirs
                        if d not in _EXCLUSIONS and not (Path(root) / d).is_symlink()
                    ]

                    for f in files:
                        file_path = Path(root) / f
                        if file_path.is_symlink():
                            continue
                        rel_str = str(file_path.relative_to(repo_resolved)).replace("\\", "/")
                        safe_file = resolve_safe_subpath(repo_resolved, rel_str)
                        zf.write(safe_file, rel_str)

            return zip_path
        except Exception as e:
            # Clean up partial zip if it failed
            if zip_path.exists():
                with contextlib.suppress(Exception):
                    zip_path.unlink()
            raise OSError(f"Failed to create snapshot for {repo_path}: {e}") from e

    def restore_snapshot(self, zip_path: Path, target_repo: Path) -> None:
        """Extract a snapshot over the target repository.

        Does not delete existing files, only overwrites/adds.
        """
        logger.info(f"Restoring snapshot {zip_path} to {target_repo}")
        if not zip_path.exists():
            raise FileNotFoundError(f"Snapshot not found: {zip_path}")

        try:
            safe_extract_zip(zip_path, target_repo)
        except Exception as e:
            raise OSError(f"Failed to restore snapshot {zip_path}: {e}") from e

    def delete_snapshot(self, zip_path: Path) -> None:
        """Delete a snapshot file."""
        if zip_path.exists():
            try:
                zip_path.unlink()
                logger.debug(f"Deleted snapshot {zip_path}")
            except Exception as e:
                logger.error(f"Failed to delete snapshot {zip_path}: {e}")

    def cleanup_old_snapshots(self, active_snapshot_paths: set[Path]) -> None:
        """Delete any ZIP files in the storage dir that aren't in the active set."""
        for file in self.storage_dir.glob("*.zip"):
            if file not in active_snapshot_paths:
                self.delete_snapshot(file)
