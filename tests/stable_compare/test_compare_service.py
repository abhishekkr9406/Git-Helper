"""Tests for the Compare Service."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from githelper.domain.models import CompareResult, FileChangeType, FileDiffEntry, StableMarker
from githelper.git_integration.errors import GitRepositoryError
from githelper.stable_compare.compare_service import CompareService


class TestCompareService:
    """Tests for CompareService diff calculation and marker handling."""

    @pytest.fixture
    def mock_stable_manager(self) -> MagicMock:
        """Create a mock StableManager."""
        return MagicMock()

    @pytest.fixture
    def service(self, mock_stable_manager: MagicMock) -> CompareService:
        """Create a CompareService with mock manager."""
        return CompareService(mock_stable_manager)

    def test_has_stable_marker_true_and_false(
        self, service: CompareService, mock_stable_manager: MagicMock
    ) -> None:
        """Verify has_stable_marker correctly checks presence."""
        repo_path = Path("/fake/repo")
        mock_stable_manager.get_marker.return_value = StableMarker("abc1234")
        assert service.has_stable_marker(repo_path) is True

        mock_stable_manager.get_marker.return_value = None
        assert service.has_stable_marker(repo_path) is False

    def test_compare_to_stable_returns_none_when_no_marker(
        self, service: CompareService, mock_stable_manager: MagicMock
    ) -> None:
        """Verify compare_to_stable returns None if no marker exists."""
        repo_path = Path("/fake/repo")
        mock_stable_manager.get_marker.return_value = None
        assert service.compare_to_stable(repo_path) is None

    @patch("githelper.stable_compare.compare_service.git_client.is_git_repository", return_value=True)
    @patch("githelper.stable_compare.compare_service.git_client.diff_stat")
    def test_compare_to_stable_success(
        self,
        mock_diff_stat: MagicMock,
        mock_is_git: MagicMock,
        service: CompareService,
        mock_stable_manager: MagicMock,
    ) -> None:
        """Verify compare_to_stable retrieves marker and computes diff."""
        repo_path = Path("/fake/repo")
        mock_stable_manager.get_marker.return_value = StableMarker(
            commit_hash="abc1234",
            label="Release 1.0",
            repo_path=repo_path,
        )

        dummy_diff = CompareResult(
            baseline_commit="abc1234",
            baseline_label="",
            total_files_changed=2,
            total_lines_changed=15,
            files=(
                FileDiffEntry("main.py", FileChangeType.MODIFIED, lines_added=10, lines_removed=5),
                FileDiffEntry("test.py", FileChangeType.ADDED, lines_added=20, lines_removed=0),
            ),
        )
        mock_diff_stat.return_value = dummy_diff

        result = service.compare_to_stable(repo_path)

        assert result is not None
        assert result.baseline_commit == "abc1234"
        assert result.baseline_label == "Release 1.0"
        assert result.total_files_changed == 2
        assert len(result.files) == 2
        mock_diff_stat.assert_called_once_with(repo_path, from_commit="abc1234")

    @patch("githelper.stable_compare.compare_service.git_client.is_git_repository", return_value=False)
    def test_compare_to_commit_non_git_repo_raises(
        self, mock_is_git: MagicMock, service: CompareService
    ) -> None:
        """Verify non-git repo path raises error."""
        with pytest.raises(GitRepositoryError):
            service.compare_to_commit(Path("/fake/repo"), "abc1234")
