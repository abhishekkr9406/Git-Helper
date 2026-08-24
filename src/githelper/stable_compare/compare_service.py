"""Compare service.

Computes the categorized file-level comparison between current working state and
the Stable commit via the Git Integration Layer (Doc 06 §8).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from githelper.diagnostics.logger import get_logger
from githelper.domain.models import CompareResult
from githelper.git_integration import git_client
from githelper.git_integration.errors import GitRepositoryError

if TYPE_CHECKING:
    from pathlib import Path

    from githelper.stable_compare.stable_manager import StableManager

logger = get_logger(__name__)


class CompareService:
    """Computes differences between working tree state and baseline/stable commits."""

    def __init__(self, stable_manager: StableManager) -> None:
        """Initialize with a StableManager instance.

        Args:
            stable_manager: Manager for retrieving repository stable markers.
        """
        self._stable_manager = stable_manager

    def has_stable_marker(self, repo_path: Path) -> bool:
        """Check if a repository has a stable marker configured.

        Args:
            repo_path: Path to the repository.

        Returns:
            True if a marker exists, False otherwise.
        """
        return self._stable_manager.get_marker(repo_path) is not None

    def compare_to_stable(self, repo_path: Path) -> CompareResult | None:
        """Compute the diff summary between the current working state and the stable marker.

        Args:
            repo_path: Path to the repository.

        Returns:
            CompareResult if a stable marker exists, None otherwise.

        Raises:
            GitRepositoryError: If the path is not a valid git repository.
            GitError: If running git diff fails.
        """
        marker = self._stable_manager.get_marker(repo_path)
        if not marker:
            logger.debug(f"No stable marker for {repo_path.name}")
            return None

        result = self.compare_to_commit(
            repo_path=repo_path,
            commit_hash=marker.commit_hash,
            label=marker.label,
        )
        return result

    def compare_to_commit(self, repo_path: Path, commit_hash: str, label: str = "") -> CompareResult:
        """Compute the diff summary between the current working state and any commit.

        Args:
            repo_path: Path to the repository.
            commit_hash: Commit hash to compare against.
            label: Optional label for the baseline commit.

        Returns:
            CompareResult containing categorized file entries and change metrics.

        Raises:
            GitRepositoryError: If the path is not a valid git repository.
            GitError: If running git diff fails.
        """
        if not git_client.is_git_repository(repo_path):
            raise GitRepositoryError(f"Not a valid git repository: {repo_path}")

        raw_result = git_client.diff_stat(repo_path, from_commit=commit_hash)

        return CompareResult(
            baseline_commit=raw_result.baseline_commit,
            baseline_label=label,
            total_files_changed=raw_result.total_files_changed,
            total_lines_changed=raw_result.total_lines_changed,
            files=raw_result.files,
        )
