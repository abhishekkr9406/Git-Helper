"""GitHub integration and authentication service.

Detects existing system credentials (Personal Access Token in Windows keyring,
GitHub CLI, SSH, Git Credential Manager), manages 1-click browser token setup,
persists explicit disconnected state, and performs safe read-only checks.

Strict separation: Global GitHub account status NEVER changes when switching
local repositories, and disconnecting NEVER silently re-detects system credentials.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import keyring
from keyring.errors import PasswordDeleteError

from githelper.common.security import create_verified_ssl_context, safe_open_external_url
from githelper.diagnostics.log_config import redact_secrets
from githelper.diagnostics.logger import get_logger
from githelper.domain.models import GitHubRepoMetadata, GitHubRepositorySummary

if TYPE_CHECKING:
    from githelper.persistence.state_store import StateStore

logger = get_logger(__name__)

# Direct 1-click GitHub PAT creation URL with pre-filled description and minimal scopes
GITHUB_TOKEN_CREATION_URL = (
    "https://github.com/settings/tokens/new"
    "?description=GitHelper&scopes=repo,workflow,read:user"
)

GITHUB_API_USER_URL = "https://api.github.com/user"
GITHUB_API_RATE_LIMIT_URL = "https://api.github.com/rate_limit"
GITHUB_API_REPOS_URL = "https://api.github.com/user/repos"
GITHUB_API_VERSION = "2022-11-28"

KEYRING_SERVICE = "GitHelper"
KEYRING_TOKEN_USERNAME = "github_token"

_STATUS_CACHE_TTL_SECONDS = 45.0
_META_CACHE_TTL_SECONDS = 120.0


def detect_token_type(token: str) -> str:
    """Detect user-friendly GitHub token type label from token prefix."""
    clean = (token or "").strip()
    if clean.startswith("github_pat_"):
        return "Fine-Grained Token"
    if clean.startswith("ghp_"):
        return "Classic Token"
    if clean.startswith("gho_"):
        return "GitHub Sign-In"
    return "Personal Access Token"


def get_token_auth_method_label(token: str) -> str:
    """Return persistent auth method label describing token kind + Keyring storage."""
    return f"{detect_token_type(token)} (Keyring)"


def _github_api_headers(token: str) -> dict[str, str]:
    """Build standard GitHub REST API headers compatible with Classic, Fine-Grained, and OAuth tokens."""
    return {
        "Authorization": f"Bearer {token}",
        "User-Agent": "GitHelper-Desktop-App",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": GITHUB_API_VERSION,
    }


def get_token_creation_url() -> str:
    """Return the pre-filled GitHub Personal Access Token generation URL."""
    return GITHUB_TOKEN_CREATION_URL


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


def _non_interactive_env() -> dict[str, str]:
    """Build subprocess environment with all interactive terminal/credential prompts disabled."""
    env = os.environ.copy()
    env["LC_ALL"] = "C"
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GCM_INTERACTIVE"] = "never"
    return env


@dataclass(frozen=True)
class GitHubConnectionStatus:
    """Status summary of GitHub connection."""

    is_connected: bool = False
    username: str = ""
    auth_method: str = "Not Connected"
    avatar_url: str = ""
    message: str = ""
    has_auth_issue: bool = False
    user_id: int | None = None


def _read_github_user_id_cache(username: str) -> int | None:
    return _USER_ID_CACHE.get(username.lower()) if username else None


_USER_ID_CACHE: dict[str, int] = {}


class GitHubService:
    """Manages global GitHub authentication, connection status, and repository discovery."""

    def __init__(self, state_store: StateStore) -> None:
        """Initialize with persistent state store."""
        self._state_store = state_store
        self._cached_repos: list[GitHubRepositorySummary] = []
        self._cached_status: GitHubConnectionStatus | None = None
        self._cached_status_at: float = 0.0
        self._cached_token_snapshot: str = ""
        self._cached_disconnected_snapshot: bool | None = None
        self._repo_meta_cache: dict[tuple[str, str], GitHubRepoMetadata] = {}

    def invalidate_status_cache(self) -> None:
        """Clear cached global GitHub status so next query re-checks credentials."""
        self._cached_status = None
        self._cached_status_at = 0.0
        self._cached_disconnected_snapshot = None
        self._repo_meta_cache.clear()

    # ---------------------------------------------------------------------------
    # Secure Keyring Token Storage (Never Plaintext SQLite or Logs)
    # ---------------------------------------------------------------------------

    def _set_keyring_token(self, token: str) -> None:
        """Persist GitHub PAT securely inside OS credential manager / keyring."""
        keyring.set_password(KEYRING_SERVICE, KEYRING_TOKEN_USERNAME, token)

    def _get_keyring_token(self) -> str:
        """Read stored GitHub PAT from OS credential manager / keyring."""
        try:
            tok = keyring.get_password(KEYRING_SERVICE, KEYRING_TOKEN_USERNAME)
            return tok.strip() if tok else ""
        except Exception as e:
            logger.debug(f"Keyring read skipped: {e}")
            return ""

    def _delete_keyring_token(self) -> None:
        """Remove GitHub PAT from OS credential manager / keyring."""
        with contextlib.suppress(PasswordDeleteError, Exception):
            keyring.delete_password(KEYRING_SERVICE, KEYRING_TOKEN_USERNAME)

    def get_active_token(self) -> str:
        """Return active token from keyring when connected, or empty string if disconnected."""
        settings = self._state_store.load_settings()
        if settings.github_disconnected:
            return ""
        tok = self._get_keyring_token()
        if tok:
            return tok
        # Migrate legacy plaintext SQLite token if present
        if settings.github_token:
            with contextlib.suppress(Exception):
                self._set_keyring_token(settings.github_token)
            legacy_tok = settings.github_token
            settings.github_token = ""
            self._state_store.save_settings(settings)
            return legacy_tok
        return ""

    # ---------------------------------------------------------------------------
    # Global Connection Status
    # ---------------------------------------------------------------------------

    def get_connection_status(
        self,
        repo_path: Path | None = None,
        force_refresh: bool = False,
    ) -> GitHubConnectionStatus:
        """Evaluate global GitHub connection status.

        When `github_disconnected` is True, returns Disconnected immediately without
        auto-detecting GCM, SSH, or `gh` CLI.
        """
        _ = repo_path
        settings = self._state_store.load_settings()

        if settings.github_disconnected:
            status = GitHubConnectionStatus(
                is_connected=False,
                username="",
                auth_method="Not Connected",
                message="Disconnected. Click 'Connect GitHub' to authenticate.",
            )
            self._cached_status = status
            self._cached_status_at = time.monotonic()
            self._cached_token_snapshot = ""
            self._cached_disconnected_snapshot = True
            return status

        token = self.get_active_token()
        now_mono = time.monotonic()
        if (
            not force_refresh
            and self._cached_status is not None
            and (now_mono - self._cached_status_at) < _STATUS_CACHE_TTL_SECONDS
            and token == self._cached_token_snapshot
            and self._cached_disconnected_snapshot is False
        ):
            return self._cached_status

        status = self._resolve_global_connection_status(token, settings.github_username)
        self._cached_status = status
        self._cached_status_at = now_mono
        self._cached_token_snapshot = token
        self._cached_disconnected_snapshot = False
        return status

    def _resolve_global_connection_status(
        self,
        stored_token: str,
        stored_username: str,
    ) -> GitHubConnectionStatus:
        """Resolve real global GitHub account status without synthetic placeholders."""
        # 1. Stored personal access token in keyring
        if stored_token:
            token_auth_label = get_token_auth_method_label(stored_token)
            valid, username, msg = self.verify_token(stored_token)
            if valid and username:
                return GitHubConnectionStatus(
                    is_connected=True,
                    username=username,
                    auth_method=token_auth_label,
                    message=f"Authenticated with GitHub API as @{username}",
                    user_id=_read_github_user_id_cache(username),
                )
            if "Invalid GitHub token" in msg or "401" in msg:
                return GitHubConnectionStatus(
                    is_connected=False,
                    username=stored_username,
                    auth_method=token_auth_label,
                    message=msg,
                    has_auth_issue=True,
                )
            if stored_username:
                return GitHubConnectionStatus(
                    is_connected=True,
                    username=stored_username,
                    auth_method=token_auth_label,
                    message=f"Saved token for @{stored_username} ({msg})",
                    has_auth_issue=True,
                )

        # 2. GitHub CLI (`gh`)
        gh_user = self._detect_gh_cli_auth()
        if gh_user:
            return GitHubConnectionStatus(
                is_connected=True,
                username=gh_user,
                auth_method="GitHub CLI (gh)",
                message=f"Connected via GitHub CLI as @{gh_user}",
            )

        # 3. SSH keys authenticated with GitHub
        ssh_user = self._detect_ssh_auth()
        if ssh_user:
            return GitHubConnectionStatus(
                is_connected=True,
                username=ssh_user,
                auth_method="SSH Key (~/.ssh)",
                message=f"Connected via SSH as @{ssh_user}",
            )

        # 4. Git Credential Manager
        if self._detect_git_credential_manager():
            gcm_user = self._resolve_gcm_username(stored_username)
            if gcm_user:
                return GitHubConnectionStatus(
                    is_connected=True,
                    username=gcm_user,
                    auth_method="Git Credential Manager",
                    message=f"Connected via Git Credential Manager as @{gcm_user}",
                )

        return GitHubConnectionStatus(
            is_connected=False,
            username="",
            auth_method="Not Connected",
            message="No GitHub authentication detected. Click 'Connect GitHub' to authenticate.",
        )

    def check_repo_auth(self, repo_path: Path) -> GitHubConnectionStatus:
        """Test if a specific repository remote can be reached via Git credentials."""
        try:
            cmd = ["git", "remote", "get-url", "origin"]
            res = subprocess.run(
                cmd,
                cwd=str(repo_path),
                env=_non_interactive_env(),
                capture_output=True,
                text=True,
                timeout=5.0,
                **_get_subprocess_kwargs(),
            )
            if res.returncode != 0 or not res.stdout.strip():
                return GitHubConnectionStatus(
                    is_connected=False,
                    message="Repository has no remote 'origin' configured.",
                )

            remote_url = res.stdout.strip()
            is_ssh = remote_url.startswith("git@github.com:") or remote_url.startswith("ssh://")

            ls_res = subprocess.run(
                ["git", "ls-remote", "--heads", "origin"],
                cwd=str(repo_path),
                env=_non_interactive_env(),
                capture_output=True,
                text=True,
                timeout=8.0,
                **_get_subprocess_kwargs(),
            )

            if ls_res.returncode == 0:
                method = "SSH Key" if is_ssh else "Git Credential Manager"
                match = re.search(r"github\.com[:/]([^/]+)/([^/\.]+)", remote_url)
                owner = match.group(1) if match else ""
                return GitHubConnectionStatus(
                    is_connected=True,
                    username=owner,
                    auth_method=method,
                    message=f"Connected to origin ({remote_url})",
                )
        except Exception as e:
            logger.debug(f"Repo auth check failed: {e}")

        return GitHubConnectionStatus(is_connected=False, message="Could not authenticate with remote.")

    def open_browser_auth(self) -> None:
        """Open default web browser directly to pre-filled GitHub PAT generation page."""
        safe_open_external_url(GITHUB_TOKEN_CREATION_URL)

    def _resolve_fallback_username(self) -> str:
        """Resolve a sensible display username for tokens restricted on GET /user."""
        if shutil.which("git"):
            with contextlib.suppress(Exception):
                res = subprocess.run(
                    ["git", "config", "--get", "github.user"],
                    env=_non_interactive_env(),
                    capture_output=True,
                    text=True,
                    timeout=3.0,
                    **_get_subprocess_kwargs(),
                )
                gh_cfg = str(res.stdout.strip())
                if gh_cfg:
                    return gh_cfg

        with contextlib.suppress(Exception):
            for rec in self._state_store.load_repositories():
                if not rec.path.exists() or not shutil.which("git"):
                    continue
                res = subprocess.run(
                    ["git", "remote", "get-url", "origin"],
                    cwd=str(rec.path),
                    env=_non_interactive_env(),
                    capture_output=True,
                    text=True,
                    timeout=3.0,
                    **_get_subprocess_kwargs(),
                )
                match = re.search(r"github\.com[:/]([^/]+)/[^/]+", str(res.stdout).strip())
                if match:
                    return str(match.group(1))

        return "GitHub User"

    def _verify_rate_limit_fallback(self, token: str) -> tuple[bool, str, str]:
        """Fallback validation for Fine-Grained PATs lacking account-read (/user) permission."""
        req = urllib.request.Request(
            GITHUB_API_RATE_LIMIT_URL,
            headers=_github_api_headers(token),
        )
        try:
            with urllib.request.urlopen(
                req, timeout=8.0, context=create_verified_ssl_context()
            ):
                return True, self._resolve_fallback_username(), ""
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                return False, "", "Invalid GitHub token. Please verify token permissions."
            return False, "", redact_secrets(f"GitHub API error (HTTP {exc.code}): {exc.reason}")
        except urllib.error.URLError as exc:
            return False, "", redact_secrets(f"Network connection error: {exc.reason}")
        except Exception as exc:
            return False, "", redact_secrets(f"Verification failed: {exc}")

    def verify_token(self, token: str) -> tuple[bool, str, str]:
        """Validate Classic, Fine-Grained, or OAuth GitHub tokens safely.

        Accepts tokens without `X-OAuth-Scopes` headers, accepts minimal `repo`-only
        classic tokens, and falls back to `GET /rate_limit` when a tightly scoped
        Fine-Grained PAT returns HTTP 403 on `GET /user`.
        Returns `(is_valid, username, error_message)`.
        """
        token = token.strip()
        if not token:
            return False, "", "Token cannot be empty."

        req = urllib.request.Request(
            GITHUB_API_USER_URL,
            headers=_github_api_headers(token),
        )

        try:
            with urllib.request.urlopen(
                req, timeout=8.0, context=create_verified_ssl_context()
            ) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                username = str(data.get("login", "")).strip() or self._resolve_fallback_username()
                uid_raw = data.get("id")
                if isinstance(uid_raw, int) and username:
                    _USER_ID_CACHE[username.lower()] = uid_raw
                return True, username, ""
        except urllib.error.HTTPError as e:
            if e.code == 401:
                return False, "", "Invalid GitHub token. Please verify token permissions."
            if e.code == 403:
                return self._verify_rate_limit_fallback(token)
            return False, "", redact_secrets(f"GitHub API error (HTTP {e.code}): {e.reason}")
        except urllib.error.URLError as e:
            return False, "", redact_secrets(f"Network connection error: {e.reason}")
        except Exception as e:
            return False, "", redact_secrets(f"Verification failed: {e}")
        finally:
            token = ""

    def connect_with_token(self, token: str) -> tuple[bool, str, str]:
        """Verify and persist a GitHub token securely in keyring (never plaintext SQLite)."""
        clean_token = token.strip()
        try:
            valid, username, err = self.verify_token(clean_token)
            if not valid:
                return False, "", err

            auth_label = get_token_auth_method_label(clean_token)
            self._set_keyring_token(clean_token)

            settings = self._state_store.load_settings()
            settings.github_token = ""  # Never store tokens in plaintext SQLite
            settings.github_username = username
            settings.github_auth_method = auth_label
            settings.github_disconnected = False
            self._state_store.save_settings(settings)

            self._cached_repos.clear()
            self.invalidate_status_cache()
            logger.info(f"GitHub connected successfully for user @{username} ({auth_label})")
            return True, username, "GitHub connected successfully."
        finally:
            clean_token = ""

    def connect_with_system_auth(self) -> tuple[bool, str, str]:
        """Explicitly connect using existing GitHub CLI, SSH key, or Git Credential Manager."""
        settings = self._state_store.load_settings()
        settings.github_disconnected = False
        self._state_store.save_settings(settings)
        self.invalidate_status_cache()

        status = self._resolve_global_connection_status("", "")
        if status.is_connected and status.username:
            settings.github_username = status.username
            settings.github_auth_method = status.auth_method
            settings.github_disconnected = False
            self._state_store.save_settings(settings)
            self._cached_repos.clear()
            self.invalidate_status_cache()
            logger.info(f"GitHub connected via {status.auth_method} for @{status.username}")
            return True, status.username, status.auth_method

        # Revert to disconnected if nothing resolved
        settings.github_disconnected = True
        settings.github_username = ""
        settings.github_auth_method = ""
        self._state_store.save_settings(settings)
        self.invalidate_status_cache()
        return (
            False,
            "",
            "No existing GitHub CLI (gh), SSH key, or Git Credential Manager account was found.",
        )

    def disconnect(self) -> None:
        """Clear stored keyring token/cache and persist explicit disconnected state."""
        self._delete_keyring_token()

        settings = self._state_store.load_settings()
        settings.github_token = ""
        settings.github_username = ""
        settings.github_auth_method = ""
        settings.github_disconnected = True
        self._state_store.save_settings(settings)

        self._cached_repos.clear()
        self.invalidate_status_cache()
        logger.info("GitHub disconnected explicitly.")

    # ---------------------------------------------------------------------------
    # Repository Discovery & Caching
    # ---------------------------------------------------------------------------

    def list_accessible_repositories(
        self,
        force_refresh: bool = False,
    ) -> tuple[bool, list[GitHubRepositorySummary], str]:
        """Fetch repositories accessible to the authenticated account."""
        if not force_refresh and self._cached_repos:
            return True, list(self._cached_repos), ""

        settings = self._state_store.load_settings()
        if settings.github_disconnected:
            return False, [], "GitHub account is disconnected. Click 'Connect GitHub' to sign in."

        token = self.get_active_token()
        if token:
            try:
                url = f"{GITHUB_API_REPOS_URL}?per_page=100&sort=updated&affiliation=owner,collaborator,organization_member"
                req = urllib.request.Request(
                    url,
                    headers={
                        "Authorization": f"Bearer {token}",
                        "User-Agent": "GitHelper-Desktop-App",
                        "Accept": "application/vnd.github+json",
                    },
                )
                with urllib.request.urlopen(
                    req, timeout=12.0, context=create_verified_ssl_context()
                ) as resp:
                    raw_data = json.loads(resp.read().decode("utf-8"))
                    repos: list[GitHubRepositorySummary] = []
                    for item in raw_data:
                        owner_dict = item.get("owner", {})
                        owner_name = owner_dict.get("login", "")
                        name = item.get("name", "")
                        full_name = item.get("full_name", f"{owner_name}/{name}")
                        html_url = item.get("html_url", f"https://github.com/{full_name}")
                        clone_url = item.get("clone_url", f"{html_url}.git")
                        ssh_url = item.get("ssh_url", f"git@github.com:{full_name}.git")
                        default_branch = item.get("default_branch") or "main"
                        is_private = bool(item.get("private", False))
                        description = item.get("description") or ""
                        updated_at = item.get("updated_at") or ""

                        repos.append(
                            GitHubRepositorySummary(
                                name=name,
                                full_name=full_name,
                                owner=owner_name,
                                html_url=html_url,
                                clone_url=clone_url,
                                ssh_url=ssh_url,
                                default_branch=default_branch,
                                is_private=is_private,
                                description=description,
                                updated_at=updated_at,
                            )
                        )

                    self._cached_repos = repos
                    logger.info(f"Discovered {len(repos)} GitHub repositories via API.")
                    return True, list(self._cached_repos), ""

            except urllib.error.HTTPError as e:
                logger.error(f"Failed to list GitHub repos via API: {e}")
                err_msg = "Invalid token or unauthorized." if e.code == 401 else f"GitHub API error: {e.reason}"
                return False, list(self._cached_repos), err_msg
            except urllib.error.URLError as e:
                logger.error(f"Network error listing repos: {e}")
                return False, list(self._cached_repos), f"Network error: {e.reason}"
            except Exception as exc:
                logger.error(f"Unexpected error listing repos: {exc}")
                return False, list(self._cached_repos), str(exc)

        if shutil.which("gh") and self._detect_gh_cli_auth():
            try:
                cmd = [
                    "gh",
                    "repo",
                    "list",
                    "--limit",
                    "100",
                    "--json",
                    "name,nameWithOwner,owner,url,sshUrl,defaultBranchRef,isPrivate,description,updatedAt",
                ]
                res = subprocess.run(
                    cmd,
                    env=_non_interactive_env(),
                    capture_output=True,
                    text=True,
                    timeout=15.0,
                    **_get_subprocess_kwargs(),
                )
                if res.returncode == 0 and res.stdout.strip():
                    raw_data = json.loads(res.stdout)
                    repos = []
                    for item in raw_data:
                        owner_val = item.get("owner", {})
                        owner_name = owner_val.get("login", "") if isinstance(owner_val, dict) else str(owner_val)
                        name = item.get("name", "")
                        full_name = item.get("nameWithOwner", f"{owner_name}/{name}")
                        html_url = item.get("url", f"https://github.com/{full_name}")
                        clone_url = f"{html_url}.git"
                        ssh_url = item.get("sshUrl", f"git@github.com:{full_name}.git")
                        dbr = item.get("defaultBranchRef") or {}
                        default_branch = dbr.get("name", "main") if isinstance(dbr, dict) else "main"
                        is_private = bool(item.get("isPrivate", False))
                        description = item.get("description") or ""
                        updated_at = item.get("updatedAt") or ""

                        repos.append(
                            GitHubRepositorySummary(
                                name=name,
                                full_name=full_name,
                                owner=owner_name,
                                html_url=html_url,
                                clone_url=clone_url,
                                ssh_url=ssh_url,
                                default_branch=default_branch,
                                is_private=is_private,
                                description=description,
                                updated_at=updated_at,
                            )
                        )
                    self._cached_repos = repos
                    logger.info(f"Discovered {len(repos)} GitHub repositories via CLI.")
                    return True, list(self._cached_repos), ""
            except Exception as e:
                logger.error(f"Failed to list repos via gh CLI: {e}")
                return False, list(self._cached_repos), f"GitHub CLI error: {e}"

        status = self.get_connection_status()
        if not status.is_connected:
            return False, [], "GitHub account is not connected. Connect your GitHub account to view available repositories."

        return False, list(self._cached_repos), "Unable to list repositories automatically. Please paste the repository URL manually."

    def search_cached_repositories(self, query: str) -> list[GitHubRepositorySummary]:
        """Perform instant client-side search across locally cached repositories."""
        q = query.strip().lower()
        if not q:
            return list(self._cached_repos)

        return [
            r
            for r in self._cached_repos
            if q in r.name.lower()
            or q in r.full_name.lower()
            or q in r.owner.lower()
            or q in r.description.lower()
        ]

    def test_repository_access(self, repo_url: str) -> tuple[bool, str]:
        """Test reachability and access permissions for a specific repository URL."""
        clean_url = (repo_url or "").strip()
        if not clean_url:
            return False, "Repository URL cannot be empty."
        if clean_url.startswith("-") or any(ord(c) < 32 for c in clean_url):
            return False, "Invalid repository URL."

        from githelper.git_integration import git_client

        env = _non_interactive_env()
        has_pat = git_client._inject_keyring_github_auth(env, use_https_for_ssh=False)

        try:
            res = subprocess.run(
                ["git", "ls-remote", "--heads", "--", clean_url],
                env=env,
                capture_output=True,
                text=True,
                timeout=8.0,
                **_get_subprocess_kwargs(),
            )
            if res.returncode != 0 and has_pat and git_client._is_ssh_auth_failure(res.stderr):
                https_env = _non_interactive_env()
                git_client._inject_keyring_github_auth(https_env, use_https_for_ssh=True)
                res = subprocess.run(
                    ["git", "ls-remote", "--heads", "--", clean_url],
                    env=https_env,
                    capture_output=True,
                    text=True,
                    timeout=8.0,
                    **_get_subprocess_kwargs(),
                )
            if res.returncode == 0:
                return True, "Repository reachable and accessible."
            msg = redact_secrets((res.stderr or res.stdout or "Failed to connect to remote").strip())
            return False, msg
        except subprocess.TimeoutExpired:
            return False, "Connection timed out checking repository."
        except Exception as exc:
            return False, redact_secrets(str(exc))

    # ---------------------------------------------------------------------------
    # Repository Creation, Fork Detection, Forking & Upstream Sync
    # ---------------------------------------------------------------------------

    def create_repository(
        self,
        name: str,
        private: bool = True,
        description: str = "",
    ) -> tuple[bool, GitHubRepositorySummary | None, str]:
        """Create a new repository in the connected GitHub account via API."""
        clean_name = name.strip()
        if not clean_name:
            return False, None, "Repository name cannot be empty."

        settings = self._state_store.load_settings()
        if settings.github_disconnected:
            return False, None, "GitHub account is disconnected. Connect your account first."

        token = self.get_active_token()
        if not token:
            return (
                False,
                None,
                "Creating a repository automatically requires a GitHub Personal Access Token (Connect GitHub).",
            )

        payload = json.dumps(
            {
                "name": clean_name,
                "description": description.strip(),
                "private": bool(private),
                "auto_init": False,
            }
        ).encode("utf-8")

        req = urllib.request.Request(
            GITHUB_API_REPOS_URL,
            data=payload,
            method="POST",
            headers={
                "Authorization": f"Bearer {token}",
                "User-Agent": "GitHelper-Desktop-App",
                "Accept": "application/vnd.github+json",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(
                req, timeout=15.0, context=create_verified_ssl_context()
            ) as resp:
                item = json.loads(resp.read().decode("utf-8"))
                owner_dict = item.get("owner") or {}
                owner_name = str(owner_dict.get("login", ""))
                repo_name = str(item.get("name", clean_name))
                full_name = str(item.get("full_name", f"{owner_name}/{repo_name}"))
                html_url = str(item.get("html_url", f"https://github.com/{full_name}"))
                clone_url = str(item.get("clone_url", f"{html_url}.git"))
                ssh_url = str(item.get("ssh_url", f"git@github.com:{full_name}.git"))
                summary = GitHubRepositorySummary(
                    name=repo_name,
                    full_name=full_name,
                    owner=owner_name,
                    html_url=html_url,
                    clone_url=clone_url,
                    ssh_url=ssh_url,
                    default_branch=str(item.get("default_branch") or "main"),
                    is_private=bool(item.get("private", private)),
                    description=str(item.get("description") or ""),
                    updated_at=str(item.get("updated_at") or ""),
                )
                self._cached_repos.insert(0, summary)
                logger.info(f"Created GitHub repository {full_name}")
                return True, summary, ""
        except urllib.error.HTTPError as e:
            body = ""
            with contextlib.suppress(Exception):
                body = e.read().decode("utf-8", errors="replace")
            if e.code == 422:
                return False, None, f"Repository '{clean_name}' already exists or name is invalid."
            if e.code in (401, 403):
                return False, None, "GitHub rejected repository creation. Ensure your token has the 'repo' scope."
            return False, None, redact_secrets(f"GitHub API error (HTTP {e.code}): {body or e.reason}")
        except urllib.error.URLError as e:
            return False, None, f"Network error creating repository: {e.reason}"
        except Exception as exc:
            return False, None, redact_secrets(str(exc))

    def get_repository_metadata(
        self,
        owner: str,
        repo: str,
        force_refresh: bool = False,
    ) -> GitHubRepoMetadata | None:
        """Fetch and cache fork/parent/push-permission metadata for `{owner}/{repo}`."""
        clean_owner = owner.strip()
        clean_repo = repo.strip().removesuffix(".git")
        if not clean_owner or not clean_repo:
            return None

        key = (clean_owner.lower(), clean_repo.lower())
        now = time.monotonic()
        if not force_refresh and key in self._repo_meta_cache:
            cached = self._repo_meta_cache[key]
            if (now - cached.fetched_at) < _META_CACHE_TTL_SECONDS:
                return cached

        settings = self._state_store.load_settings()
        token = "" if settings.github_disconnected else self.get_active_token()

        headers = {
            "User-Agent": "GitHelper-Desktop-App",
            "Accept": "application/vnd.github+json",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"

        url = f"https://api.github.com/repos/{clean_owner}/{clean_repo}"
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(
                req, timeout=8.0, context=create_verified_ssl_context()
            ) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                parent = data.get("parent") or {}
                perms = data.get("permissions") or {}
                has_perms = isinstance(perms, dict) and "push" in perms
                if has_perms:
                    can_push = bool(perms.get("push", False))
                elif settings.github_username and not settings.github_disconnected:
                    can_push = clean_owner.lower() == settings.github_username.lower()
                else:
                    can_push = True

                meta = GitHubRepoMetadata(
                    full_name=str(data.get("full_name", f"{clean_owner}/{clean_repo}")),
                    owner=str((data.get("owner") or {}).get("login", clean_owner)),
                    name=str(data.get("name", clean_repo)),
                    is_fork=bool(data.get("fork", False)),
                    parent_full_name=str(parent.get("full_name", "")) if isinstance(parent, dict) else "",
                    parent_clone_url=str(parent.get("clone_url", "")) if isinstance(parent, dict) else "",
                    default_branch=str(data.get("default_branch") or "main"),
                    can_push=can_push,
                    clone_url=str(data.get("clone_url", f"https://github.com/{clean_owner}/{clean_repo}.git")),
                    html_url=str(data.get("html_url", f"https://github.com/{clean_owner}/{clean_repo}")),
                    fetched_at=now,
                )
                self._repo_meta_cache[key] = meta
                return meta
        except Exception as exc:
            logger.debug(f"Metadata lookup skipped for {clean_owner}/{clean_repo}: {exc}")
            return self._repo_meta_cache.get(key)

    def fork_repository(
        self,
        owner: str,
        repo: str,
    ) -> tuple[bool, GitHubRepoMetadata | None, str]:
        """Fork `{owner}/{repo}` to the connected user's GitHub account and wait until ready."""
        clean_owner = owner.strip()
        clean_repo = repo.strip().removesuffix(".git")
        if not clean_owner or not clean_repo:
            return False, None, "Invalid repository owner/name."

        settings = self._state_store.load_settings()
        if settings.github_disconnected:
            return False, None, "GitHub account is disconnected. Connect your account first."

        token = self.get_active_token()
        if not token:
            return (
                False,
                None,
                "Forking a repository automatically requires a GitHub Personal Access Token (Connect GitHub).",
            )

        url = f"https://api.github.com/repos/{clean_owner}/{clean_repo}/forks"
        req = urllib.request.Request(
            url,
            data=b"{}",
            method="POST",
            headers={
                "Authorization": f"Bearer {token}",
                "User-Agent": "GitHelper-Desktop-App",
                "Accept": "application/vnd.github+json",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(
                req, timeout=15.0, context=create_verified_ssl_context()
            ) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                return False, None, "Permission denied creating fork. Verify your token has the 'repo' scope."
            if e.code == 404:
                return False, None, f"Repository '{clean_owner}/{clean_repo}' was not found or is private."
            return False, None, redact_secrets(f"Fork failed (HTTP {e.code}): {e.reason}")
        except urllib.error.URLError as e:
            return False, None, f"Network error while forking: {e.reason}"
        except Exception as exc:
            return False, None, redact_secrets(str(exc))
        finally:
            token = ""

        fork_owner = str((data.get("owner") or {}).get("login") or settings.github_username or "")
        fork_name = str(data.get("name") or clean_repo)
        clone_url = str(data.get("clone_url") or f"https://github.com/{fork_owner}/{fork_name}.git")
        html_url = str(data.get("html_url") or f"https://github.com/{fork_owner}/{fork_name}")
        default_branch = str(data.get("default_branch") or "main")

        # Poll briefly until GitHub finishes provisioning the fork so push immediately succeeds
        if fork_owner:
            for _ in range(8):
                meta = self.get_repository_metadata(fork_owner, fork_name, force_refresh=True)
                if meta is not None:
                    self._cached_repos.clear()
                    return True, meta, ""
                time.sleep(1.0)

        fallback_meta = GitHubRepoMetadata(
            full_name=f"{fork_owner}/{fork_name}",
            owner=fork_owner,
            name=fork_name,
            is_fork=True,
            parent_full_name=f"{clean_owner}/{clean_repo}",
            parent_clone_url=f"https://github.com/{clean_owner}/{clean_repo}.git",
            default_branch=default_branch,
            can_push=True,
            clone_url=clone_url,
            html_url=html_url,
            fetched_at=time.monotonic(),
        )
        if fork_owner:
            self._repo_meta_cache[(fork_owner.lower(), fork_name.lower())] = fallback_meta
        self._cached_repos.clear()
        return True, fallback_meta, ""

    def sync_fork_upstream(self, owner: str, repo: str, branch: str) -> tuple[bool, str]:
        """Sync a GitHub fork with its upstream parent via GitHub's merge-upstream API."""
        clean_owner = owner.strip()
        clean_repo = repo.strip().removesuffix(".git")
        clean_branch = branch.strip() or "main"
        token = self.get_active_token()
        if not token:
            return False, "Connecting with a Personal Access Token is required to sync fork via GitHub."

        url = f"https://api.github.com/repos/{clean_owner}/{clean_repo}/merge-upstream"
        payload = json.dumps({"branch": clean_branch}).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=payload,
            method="POST",
            headers={
                "Authorization": f"Bearer {token}",
                "User-Agent": "GitHelper-Desktop-App",
                "Accept": "application/vnd.github+json",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(
                req, timeout=15.0, context=create_verified_ssl_context()
            ) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                msg = str(data.get("message") or f"Synced '{clean_branch}' with upstream repository.")
                return True, msg
        except urllib.error.HTTPError as e:
            if e.code == 409:
                return (
                    False,
                    f"Merge conflict syncing '{clean_branch}' with upstream on GitHub. Resolve locally against upstream first.",
                )
            if e.code == 422:
                return False, f"Branch '{clean_branch}' could not be fast-forwarded or does not match upstream."
            return False, redact_secrets(f"Fork sync failed (HTTP {e.code}): {e.reason}")
        except urllib.error.URLError as e:
            return False, f"Network error syncing fork: {e.reason}"
        except Exception as exc:
            return False, redact_secrets(str(exc))
        finally:
            token = ""

    # ---------------------------------------------------------------------------
    # System Credential Detectors
    # ---------------------------------------------------------------------------

    def _detect_gh_cli_auth(self) -> str:
        """Check if GitHub CLI (gh) is authenticated and return real login."""
        if not shutil.which("gh"):
            return ""

        try:
            res = subprocess.run(
                ["gh", "auth", "status"],
                env=_non_interactive_env(),
                capture_output=True,
                text=True,
                timeout=4.0,
                **_get_subprocess_kwargs(),
            )
            combined = (res.stdout or "") + (res.stderr or "")
            match = re.search(r"Logged in to github\.com account ([a-zA-Z0-9_\-]+)", combined)
            if match:
                return match.group(1)
            match2 = re.search(r"Logged in to github\.com as ([a-zA-Z0-9_\-]+)", combined)
            if match2:
                return match2.group(1)
        except Exception:
            pass
        return ""

    def _detect_ssh_auth(self) -> str:
        """Check if SSH authentication succeeds for GitHub and return the real username."""
        ssh_dir = Path.home() / ".ssh"
        if not ssh_dir.exists():
            return ""

        has_key = any(
            (ssh_dir / key_name).exists()
            for key_name in ["id_rsa", "id_ed25519", "id_ecdsa", "id_dsa"]
        )
        if not has_key:
            return ""

        if shutil.which("ssh"):
            try:
                res = subprocess.run(
                    [
                        "ssh",
                        "-T",
                        "-o",
                        "BatchMode=yes",
                        "-o",
                        "ConnectTimeout=2",
                        "git@github.com",
                    ],
                    env=_non_interactive_env(),
                    capture_output=True,
                    text=True,
                    timeout=4.0,
                    **_get_subprocess_kwargs(),
                )
                output = (res.stdout or "") + (res.stderr or "")
                match = re.search(r"Hi ([a-zA-Z0-9_\-]+)!", output)
                if match:
                    return match.group(1)
            except Exception:
                pass

        return ""

    def _detect_git_credential_manager(self) -> bool:
        """Check if Git Credential Manager is configured."""
        if not shutil.which("git"):
            return False
        try:
            res = subprocess.run(
                ["git", "config", "--get", "credential.helper"],
                env=_non_interactive_env(),
                capture_output=True,
                text=True,
                timeout=3.0,
                **_get_subprocess_kwargs(),
            )
            val = res.stdout.strip().lower()
            return "manager" in val or "gcm" in val or "wincred" in val
        except Exception:
            return False

    def _resolve_gcm_username(self, fallback_username: str = "") -> str:
        """Resolve real GitHub username from Git Credential Manager without interactive prompts."""
        if not shutil.which("git"):
            return ""

        try:
            res = subprocess.run(
                ["git", "credential", "fill"],
                input="protocol=https\nhost=github.com\n\n",
                env=_non_interactive_env(),
                capture_output=True,
                text=True,
                timeout=3.0,
                **_get_subprocess_kwargs(),
            )
            if res.returncode != 0 or not res.stdout:
                return ""

            creds: dict[str, str] = {}
            for line in res.stdout.splitlines():
                if "=" in line:
                    k, v = line.split("=", 1)
                    creds[k.strip()] = v.strip()

            password = creds.get("password", "")
            username = creds.get("username", "")

            if password and (password.startswith("gh") or password.startswith("github_pat_")):
                ok, resolved_login, _ = self.verify_token(password)
                if ok and resolved_login:
                    return resolved_login

            if username and username.lower() not in (
                "personalaccesstoken",
                "x-access-token",
                "token",
                "git",
            ):
                return username
        except Exception as e:
            logger.debug(f"GCM credential lookup skipped: {e}")

        return fallback_username.strip() if fallback_username else ""
