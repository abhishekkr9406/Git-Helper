"""Tests for GitHub service and credential detection."""

from pathlib import Path
from unittest.mock import patch

from githelper.git_integration.github_service import GitHubService
from githelper.persistence.state_store import StateStore


def test_github_service_status_not_connected(tmp_path: Path) -> None:
    """Verify default status is Not Connected."""
    db_path = tmp_path / "test.db"
    store = StateStore(db_path)
    service = GitHubService(store)

    with patch.object(service, "_detect_gh_cli_auth", return_value=""), \
         patch.object(service, "_detect_ssh_auth", return_value=""), \
         patch.object(service, "_detect_git_credential_manager", return_value=False):
        status = service.get_connection_status()
        assert status.is_connected is False
        assert status.username == ""


def test_github_service_connect_and_disconnect(tmp_path: Path) -> None:
    """Verify connect_with_token and disconnect."""
    db_path = tmp_path / "test.db"
    store = StateStore(db_path)
    service = GitHubService(store)

    with patch.object(service, "verify_token", return_value=(True, "octocat", "")):
        ok, user, _msg = service.connect_with_token("fake_token_123")
        assert ok is True
        assert user == "octocat"

        # Check persisted
        settings = store.load_settings()
        assert settings.github_token == "fake_token_123"
        assert settings.github_username == "octocat"

        # Check get_connection_status
        status = service.get_connection_status()
        assert status.is_connected is True
        assert status.username == "octocat"

        # Disconnect
        service.disconnect()
        settings_after = store.load_settings()
        assert settings_after.github_token == ""
        assert settings_after.github_username == ""


def test_github_service_detect_gh_cli(tmp_path: Path) -> None:
    """Verify detection via GitHub CLI."""
    db_path = tmp_path / "test.db"
    store = StateStore(db_path)
    service = GitHubService(store)

    with patch.object(service, "_detect_gh_cli_auth", return_value="gh_tester"):
        status = service.get_connection_status()
        assert status.is_connected is True
        assert status.username == "gh_tester"
        assert "GitHub CLI" in status.auth_method
