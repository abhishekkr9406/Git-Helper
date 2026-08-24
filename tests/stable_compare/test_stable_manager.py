"""Tests for the Stable Manager."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from githelper.domain.models import StableMarker
from githelper.git_integration.errors import GitRepositoryError
from githelper.stable_compare.stable_manager import StableManager


class TestStableManager:
    """Tests for StableManager operations."""

    @pytest.fixture
    def mock_store(self) -> MagicMock:
        """Create a mock StateStore."""
        return MagicMock()

    @pytest.fixture
    def manager(self, mock_store: MagicMock) -> StableManager:
        """Create a StableManager with the mock store."""
        return StableManager(mock_store)

    def test_get_marker_returns_store_value(self, manager: StableManager, mock_store: MagicMock) -> None:
        """Verify get_marker queries the state store."""
        repo_path = Path("/fake/repo")
        expected_marker = StableMarker(commit_hash="abc1234", label="v1.0", repo_path=repo_path)
        mock_store.get_stable_marker.return_value = expected_marker

        result = manager.get_marker(repo_path)

        assert result == expected_marker
        mock_store.get_stable_marker.assert_called_once_with(repo_path)

    @patch("githelper.stable_compare.stable_manager.git_client.is_git_repository", return_value=True)
    def test_set_marker_success(
        self, mock_is_git: MagicMock, manager: StableManager, mock_store: MagicMock
    ) -> None:
        """Verify setting a valid marker persists it and returns the marker."""
        repo_path = Path("/fake/repo")
        marker = manager.set_marker(repo_path, commit_hash="deadbeef12345678", label="Stable Release")

        assert marker.commit_hash == "deadbeef12345678"
        assert marker.label == "Stable Release"
        assert marker.repo_path == repo_path
        assert marker.marked_at is not None

        mock_store.save_stable_marker.assert_called_once_with(marker)

    def test_set_marker_empty_hash_raises_value_error(self, manager: StableManager) -> None:
        """Verify empty commit hash is rejected."""
        with pytest.raises(ValueError, match="commit_hash cannot be empty"):
            manager.set_marker(Path("/fake/repo"), "   ")

    @patch("githelper.stable_compare.stable_manager.git_client.is_git_repository", return_value=False)
    def test_set_marker_non_git_repo_raises_error(
        self, mock_is_git: MagicMock, manager: StableManager
    ) -> None:
        """Verify non-git repo paths are rejected."""
        with pytest.raises(GitRepositoryError):
            manager.set_marker(Path("/fake/repo"), "abc1234")

    def test_clear_marker_deletes_from_store(self, manager: StableManager, mock_store: MagicMock) -> None:
        """Verify clear_marker delegates to state store."""
        repo_path = Path("/fake/repo")
        manager.clear_marker(repo_path)

        mock_store.delete_stable_marker.assert_called_once_with(repo_path)
