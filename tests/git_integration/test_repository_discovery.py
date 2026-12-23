"""Tests for GitHub repository discovery, caching, searching, and access testing."""

import json
import urllib.error
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from githelper.domain.models import GitHubRepositorySummary
from githelper.git_integration.github_service import GitHubService
from githelper.persistence.state_store import StateStore


@pytest.fixture
def mock_store(tmp_path: Path) -> StateStore:
    """Create a test StateStore with a mock token."""
    db_file = tmp_path / "test.db"
    store = StateStore(db_file)
    settings = store.load_settings()
    settings.github_token = "ghp_mock_token_12345"
    settings.github_username = "TestUser"
    settings.github_auth_method = "Browser / Personal Token"
    store.save_settings(settings)
    return store


def test_list_accessible_repositories_api_success(mock_store: StateStore) -> None:
    """Verify list_accessible_repositories parses GitHub API responses into GitHubRepositorySummary."""
    gh = GitHubService(mock_store)

    fake_api_response = [
        {
            "name": "RepoOne",
            "full_name": "TestUser/RepoOne",
            "owner": {"login": "TestUser"},
            "html_url": "https://github.com/TestUser/RepoOne",
            "clone_url": "https://github.com/TestUser/RepoOne.git",
            "ssh_url": "git@github.com:TestUser/RepoOne.git",
            "default_branch": "main",
            "private": False,
            "description": "My first repository",
            "updated_at": "2026-08-28T12:00:00Z",
        },
        {
            "name": "SecretProject",
            "full_name": "OrgName/SecretProject",
            "owner": {"login": "OrgName"},
            "html_url": "https://github.com/OrgName/SecretProject",
            "clone_url": "https://github.com/OrgName/SecretProject.git",
            "ssh_url": "git@github.com:OrgName/SecretProject.git",
            "default_branch": "master",
            "private": True,
            "description": "Private organization project",
            "updated_at": "2026-08-27T10:00:00Z",
        },
    ]

    mock_resp = MagicMock()
    mock_resp.read.return_value = json.dumps(fake_api_response).encode("utf-8")
    mock_resp.__enter__.return_value = mock_resp

    with patch("urllib.request.urlopen", return_value=mock_resp):
        ok, repos, err = gh.list_accessible_repositories(force_refresh=True)

    assert ok is True
    assert err == ""
    assert len(repos) == 2

    # Check first repo
    r1 = repos[0]
    assert r1.name == "RepoOne"
    assert r1.full_name == "TestUser/RepoOne"
    assert r1.owner == "TestUser"
    assert r1.is_private is False
    assert r1.default_branch == "main"
    assert r1.description == "My first repository"

    # Check second repo (organization private repo)
    r2 = repos[1]
    assert r2.name == "SecretProject"
    assert r2.full_name == "OrgName/SecretProject"
    assert r2.owner == "OrgName"
    assert r2.is_private is True
    assert r2.default_branch == "master"


def test_search_cached_repositories_instant_filtering(mock_store: StateStore) -> None:
    """Verify search_cached_repositories filters locally without calling network."""
    gh = GitHubService(mock_store)
    gh._cached_repos = [
        GitHubRepositorySummary(
            name="PythonApp",
            full_name="User/PythonApp",
            owner="User",
            html_url="https://github.com/User/PythonApp",
            clone_url="https://github.com/User/PythonApp.git",
            ssh_url="git@github.com:User/PythonApp.git",
            description="Python desktop app",
        ),
        GitHubRepositorySummary(
            name="ReactWeb",
            full_name="User/ReactWeb",
            owner="User",
            html_url="https://github.com/User/ReactWeb",
            clone_url="https://github.com/User/ReactWeb.git",
            ssh_url="git@github.com:User/ReactWeb.git",
            description="Frontend React website",
        ),
        GitHubRepositorySummary(
            name="DataAnalysis",
            full_name="AcmeCorp/DataAnalysis",
            owner="AcmeCorp",
            html_url="https://github.com/AcmeCorp/DataAnalysis",
            clone_url="https://github.com/AcmeCorp/DataAnalysis.git",
            ssh_url="git@github.com:AcmeCorp/DataAnalysis.git",
            description="Pandas data analysis pipeline",
        ),
    ]

    # Search by name
    res1 = gh.search_cached_repositories("React")
    assert len(res1) == 1
    assert res1[0].name == "ReactWeb"

    # Search by owner
    res2 = gh.search_cached_repositories("AcmeCorp")
    assert len(res2) == 1
    assert res2[0].name == "DataAnalysis"

    # Search by description
    res3 = gh.search_cached_repositories("desktop")
    assert len(res3) == 1
    assert res3[0].name == "PythonApp"

    # Empty query returns all
    assert len(gh.search_cached_repositories("")) == 3


def test_list_accessible_repositories_handles_http_error(mock_store: StateStore) -> None:
    """Verify graceful handling when GitHub API returns an HTTP error."""
    gh = GitHubService(mock_store)

    http_err = urllib.error.HTTPError(
        url="https://api.github.com/user/repos",
        code=401,
        msg="Unauthorized",
        hdrs=None,  # type: ignore
        fp=None,
    )

    with patch("urllib.request.urlopen", side_effect=http_err):
        ok, _repos, err = gh.list_accessible_repositories(force_refresh=True)

    assert ok is False
    assert "Invalid token or unauthorized" in err
