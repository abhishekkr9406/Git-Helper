"""GitHub integration and authentication service.

Detects existing system credentials (Git Credential Manager, SSH, GitHub CLI),
manages browser-based authentication, validates GitHub connection state, and
performs safe read-only connectivity tests (DR-007).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.request
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from githelper.diagnostics.logger import get_logger

if TYPE_CHECKING:
    from githelper.persistence.state_store import StateStore

logger = get_logger(__name__)

# GitHub OAuth scope URL for browser authorization
GITHUB_TOKEN_CREATION_URL = (
    "https://github.com/settings/tokens/new"
    "?scopes=repo,read:user,user:email"
    "&description=GitHelper%20Desktop%20Integration"
)

GITHUB_API_USER_URL = "https://api.github.com/user"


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


@dataclass(frozen=True)
class GitHubConnectionStatus:
    """Status summary of GitHub connection."""

    is_connected: bool = False
    username: str = ""
    auth_method: str = "Not Connected"
    avatar_url: str = ""
    message: str = ""


class GitHubService:
    """Manages GitHub authentication and connection status."""

    def __init__(self, state_store: StateStore) -> None:
        """Initialize with persistent state store."""
        self._state_store = state_store

    def get_connection_status(self, repo_path: Path | None = None) -> GitHubConnectionStatus:
        """Evaluate overall GitHub connection status across methods."""
        # 1. Check stored token in settings
        settings = self._state_store.load_settings()
        if settings.github_token:
            valid, username, _msg = self.verify_token(settings.github_token)
            if valid:
                return GitHubConnectionStatus(
                    is_connected=True,
                    username=username or settings.github_username,
                    auth_method="Browser / Personal Token",
                    message="Authenticated with GitHub API",
                )

        # 2. Check repository-specific remote authentication if path given
        if repo_path and repo_path.exists():
            status = self.check_repo_auth(repo_path)
            if status.is_connected:
                return status

        # 3. Check GitHub CLI (`gh`)
        gh_user = self._detect_gh_cli_auth()
        if gh_user:
            return GitHubConnectionStatus(
                is_connected=True,
                username=gh_user,
                auth_method="GitHub CLI (gh)",
                message=f"Connected via GitHub CLI as @{gh_user}",
            )

        # 4. Check SSH keys for GitHub
        ssh_user = self._detect_ssh_auth()
        if ssh_user:
            return GitHubConnectionStatus(
                is_connected=True,
                username=ssh_user,
                auth_method="SSH Key (~/.ssh)",
                message="SSH authentication configured for GitHub",
            )

        # 5. Check Git Credential Manager
        gcm_detected = self._detect_git_credential_manager()
        if gcm_detected:
            return GitHubConnectionStatus(
                is_connected=True,
                username=settings.github_username or "Git User",
                auth_method="Git Credential Manager",
                message="Git Credential Manager is active on this system",
            )

        return GitHubConnectionStatus(
            is_connected=False,
            username="",
            auth_method="Not Connected",
            message="No GitHub authentication detected. Click 'Connect GitHub' to authenticate.",
        )

    def check_repo_auth(self, repo_path: Path) -> GitHubConnectionStatus:
        """Test if current repository remote can be accessed via Git credentials."""
        try:
            # Check remote URL
            cmd = ["git", "remote", "get-url", "origin"]
            res = subprocess.run(
                cmd,
                cwd=str(repo_path),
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

            # Try read-only ls-remote to verify access without touching working tree
            env = os.environ.copy()
            env["GIT_TERMINAL_PROMPT"] = "0"
            ls_res = subprocess.run(
                ["git", "ls-remote", "--heads", "origin"],
                cwd=str(repo_path),
                env=env,
                capture_output=True,
                text=True,
                timeout=8.0,
                **_get_subprocess_kwargs(),
            )

            if ls_res.returncode == 0:
                method = "SSH Key" if is_ssh else "Git Credential Manager"
                # Parse owner/repo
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
        """Open default web browser to GitHub token authorization page."""
        webbrowser.open(GITHUB_TOKEN_CREATION_URL)

    def verify_token(self, token: str) -> tuple[bool, str, str]:
        """Validate a GitHub token via GitHub API.

        Returns (is_valid, username, error_message).
        """
        token = token.strip()
        if not token:
            return False, "", "Token cannot be empty."

        req = urllib.request.Request(
            GITHUB_API_USER_URL,
            headers={
                "Authorization": f"Bearer {token}",
                "User-Agent": "GitHelper-Desktop-App",
                "Accept": "application/vnd.github+json",
            },
        )

        try:
            with urllib.request.urlopen(req, timeout=10.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                username = data.get("login", "")
                return True, username, ""
        except urllib.error.HTTPError as e:
            if e.code == 401:
                return False, "", "Invalid GitHub token. Please verify token permissions."
            return False, "", f"GitHub API error (HTTP {e.code}): {e.reason}"
        except urllib.error.URLError as e:
            return False, "", f"Network connection error: {e.reason}"
        except Exception as e:
            return False, "", f"Verification failed: {e}"

    def connect_with_token(self, token: str) -> tuple[bool, str, str]:
        """Verify and persist a new GitHub token."""
        valid, username, err = self.verify_token(token)
        if not valid:
            return False, "", err

        settings = self._state_store.load_settings()
        settings.github_token = token
        settings.github_username = username
        settings.github_auth_method = "Browser / Personal Token"
        self._state_store.save_settings(settings)

        logger.info(f"GitHub connected successfully for user @{username}")
        return True, username, "GitHub connected successfully."

    def disconnect(self) -> None:
        """Remove saved GitHub credentials."""
        settings = self._state_store.load_settings()
        settings.github_token = ""
        settings.github_username = ""
        settings.github_auth_method = ""
        self._state_store.save_settings(settings)
        logger.info("GitHub disconnected.")

    # ---------------------------------------------------------------------------
    # System Credential Detectors
    # ---------------------------------------------------------------------------

    def _detect_gh_cli_auth(self) -> str:
        """Check if GitHub CLI (gh) is authenticated."""
        if not shutil.which("gh"):
            return ""

        try:
            res = subprocess.run(
                ["gh", "auth", "status"],
                capture_output=True,
                text=True,
                timeout=4.0,
                **_get_subprocess_kwargs(),
            )
            # gh auth status outputs to stderr or stdout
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
        """Check if SSH keys exist in ~/.ssh configured for GitHub."""
        ssh_dir = Path.home() / ".ssh"
        if not ssh_dir.exists():
            return ""

        has_key = any(
            (ssh_dir / key_name).exists()
            for key_name in ["id_rsa", "id_ed25519", "id_ecdsa", "id_dsa"]
        )
        if not has_key:
            return ""

        # Test SSH connection to GitHub without hanging
        if shutil.which("ssh"):
            try:
                res = subprocess.run(
                    ["ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=3", "git@github.com"],
                    capture_output=True,
                    text=True,
                    timeout=5.0,
                    **_get_subprocess_kwargs(),
                )
                output = (res.stdout or "") + (res.stderr or "")
                match = re.search(r"Hi ([a-zA-Z0-9_\-]+)!", output)
                if match:
                    return match.group(1)
            except Exception:
                pass

        return "SSH User"

    def _detect_git_credential_manager(self) -> bool:
        """Check if Git Credential Manager is configured."""
        try:
            res = subprocess.run(
                ["git", "config", "--get", "credential.helper"],
                capture_output=True,
                text=True,
                timeout=3.0,
                **_get_subprocess_kwargs(),
            )
            val = res.stdout.strip().lower()
            return "manager" in val or "gcm" in val or "wincred" in val
        except Exception:
            return False
