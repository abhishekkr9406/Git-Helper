"""Stable manager.

Owns reading/writing the Stable marker for a repository via the Persistence Layer
(Doc 09 ADR-008). Validates commit hashes with Git Integration before recording.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

from githelper.diagnostics.logger import get_logger
from githelper.domain.models import StableMarker
from githelper.git_integration import git_client
from githelper.git_integration.errors import GitRepositoryError

if TYPE_CHECKING:
    from pathlib import Path

    from githelper.persistence.state_store import StateStore

logger = get_logger(__name__)


class StableManager:
    """Manages the GitHelper-local 'Stable' commit marker for watched repositories."""

    def __init__(self, state_store: StateStore) -> None:
        """Initialize with a StateStore instance.

        Args:
            state_store: Persistence store for reading and writing markers.
        """
        self._state_store = state_store

    def get_marker(self, repo_path: Path) -> StableMarker | None:
        """Retrieve the stable marker for a repository, if set.

        Args:
            repo_path: Path to the repository.

        Returns:
            StableMarker if defined, None otherwise.
        """
        return self._state_store.get_stable_marker(repo_path)

    def set_marker(self, repo_path: Path, commit_hash: str, label: str = "") -> StableMarker:
        """Set or update the stable marker for a repository.

        Args:
            repo_path: Path to the repository.
            commit_hash: Git commit hash to mark as stable.
            label: Optional user-friendly label (e.g. 'v1.0-release', 'Working Auth').

        Returns:
            The newly created and persisted StableMarker.

        Raises:
            GitRepositoryError: If the repository path is not a valid Git repository.
            ValueError: If the commit hash is empty.
        """
        if not commit_hash or not commit_hash.strip():
            raise ValueError("commit_hash cannot be empty")

        if not git_client.is_git_repository(repo_path):
            raise GitRepositoryError(f"Not a valid git repository: {repo_path}")

        marker = StableMarker(
            commit_hash=commit_hash.strip(),
            label=label.strip(),
            marked_at=datetime.now(UTC),
            repo_path=repo_path,
        )

        self._state_store.save_stable_marker(marker)
        logger.info(
            f"Set stable marker for {repo_path.name} -> {marker.commit_hash[:7]} ('{marker.label}')"
        )
        return marker

    def clear_marker(self, repo_path: Path) -> None:
        """Remove the stable marker for a repository.

        Args:
            repo_path: Path to the repository.
        """
        self._state_store.delete_stable_marker(repo_path)
        logger.info(f"Cleared stable marker for {repo_path.name}")
