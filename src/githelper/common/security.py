"""Centralized security guards for URLs, Git inputs, bounded paths, ZIP extraction, and TLS."""

from __future__ import annotations

import os
import re
import shutil
import ssl
import urllib.parse
import webbrowser
import zipfile
from typing import TYPE_CHECKING

from githelper.diagnostics.logger import get_logger

if TYPE_CHECKING:
    from pathlib import Path

logger = get_logger(__name__)

ALLOWED_EXTERNAL_HOSTS: frozenset[str] = frozenset(
    {
        "github.com",
        "www.github.com",
        "git-scm.com",
        "www.git-scm.com",
        "ccleaner.com",
        "www.ccleaner.com",
    }
)

_SAFE_REMOTE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_UNSAFE_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")


def create_verified_ssl_context() -> ssl.SSLContext:
    """Return a strict TLS context verifying server certificates against system CAs."""
    ctx = ssl.create_default_context()
    ctx.check_hostname = True
    ctx.verify_mode = ssl.CERT_REQUIRED
    return ctx


def is_safe_external_url(url: str) -> bool:
    """Allow ONLY clean https:// links targeting allowlisted official domains."""
    raw = (url or "").strip()
    if not raw or _UNSAFE_CONTROL_RE.search(raw) or any(ch.isspace() for ch in raw):
        return False

    try:
        parsed = urllib.parse.urlparse(raw)
    except Exception:
        return False

    if parsed.scheme.lower() != "https":
        return False
    if "@" in parsed.netloc or parsed.username or parsed.password:
        return False

    host = (parsed.hostname or "").lower()
    return host in ALLOWED_EXTERNAL_HOSTS


def safe_open_external_url(url: str) -> bool:
    """Open an allowlisted HTTPS external URL in the user's default browser."""
    if not is_safe_external_url(url):
        logger.warning(f"Blocked attempt to open non-allowlisted external URL: {url!r}")
        return False
    return bool(webbrowser.open(url))


def validate_git_ref_name(value: str, label: str = "ref") -> str:
    """Validate branch/tag ref strings against option injection and illegal characters."""
    clean = (value or "").strip()
    if not clean:
        raise ValueError(f"Git {label} cannot be empty.")
    if clean.startswith("-"):
        raise ValueError(f"Git {label} cannot start with '-'")
    if _UNSAFE_CONTROL_RE.search(clean) or any(ch.isspace() for ch in clean):
        raise ValueError(f"Git {label} contains illegal control or whitespace characters.")
    if ".." in clean or "@{" in clean or any(c in clean for c in ("\\", "~", "^", ":", "?", "*", "[")):
        raise ValueError(f"Git {label} contains disallowed ref characters.")
    if clean.endswith(".") or clean.endswith("/") or "//" in clean:
        raise ValueError(f"Git {label} format is invalid.")
    return clean


def validate_git_commit_ish(value: str, label: str = "commit") -> str:
    """Validate a commit SHA or ref-ish identifier against CLI flag injection."""
    clean = (value or "").strip()
    if not clean:
        raise ValueError(f"Git {label} cannot be empty.")
    if clean.startswith("-"):
        raise ValueError(f"Git {label} cannot start with '-'")
    if _UNSAFE_CONTROL_RE.search(clean) or any(ch.isspace() for ch in clean):
        raise ValueError(f"Git {label} contains illegal control or whitespace characters.")
    return clean


def validate_remote_name(value: str) -> str:
    """Validate a Git remote name cleanly (preventing flag injection or traversal)."""
    clean = (value or "").strip()
    if not _SAFE_REMOTE_RE.match(clean) or ".." in clean:
        raise ValueError(f"Invalid Git remote name: {value!r}")
    return clean


def validate_safe_id(value: str, label: str = "id") -> str:
    """Validate snapshot/workspace identifier strings strictly against traversal."""
    clean = (value or "").strip()
    if not _SAFE_ID_RE.match(clean) or ".." in clean:
        raise ValueError(f"Invalid {label}: {value!r}")
    return clean


def resolve_safe_subpath(root: Path, relative_path: str) -> Path:
    """Resolve `relative_path` inside `root` while blocking traversal and symlink escapes."""
    rel = (relative_path or "").replace("\\", "/")
    if not rel or "\x00" in rel or _UNSAFE_CONTROL_RE.search(rel):
        raise ValueError(f"Invalid relative path: {relative_path!r}")
    if rel.startswith("/") or (len(rel) >= 2 and rel[1] == ":"):
        raise ValueError(f"Absolute path not permitted: {relative_path!r}")
    parts = [p for p in rel.split("/") if p]
    if not parts or ".." in parts:
        raise ValueError(f"Path traversal not permitted: {relative_path!r}")

    root_resolved = root.resolve()
    candidate = root_resolved.joinpath(*parts)
    candidate_resolved = candidate.resolve()
    if candidate_resolved != root_resolved and not candidate_resolved.is_relative_to(root_resolved):
        raise ValueError(f"Path escapes root directory: {relative_path!r}")

    # Reject symlinks along any existing segment inside root
    cur = root_resolved
    for part in parts:
        cur = cur / part
        if cur.exists() and cur.is_symlink():
            raise ValueError(f"Symlink path component not permitted: {relative_path!r}")

    return candidate_resolved


def safe_extract_zip(zip_path: Path, dest_dir: Path) -> None:
    """Extract ZIP contents strictly within `dest_dir`, blocking Zip Slip and symlinks."""
    dest_resolved = dest_dir.resolve()
    dest_resolved.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            # Block POSIX symlink entries stored inside archives
            unix_mode = (member.external_attr >> 16) & 0o170000
            if unix_mode == 0o120000:
                raise ValueError(f"Refusing to extract symlink ZIP entry: {member.filename!r}")

            filename = member.filename.replace("\\", "/")
            if member.is_dir():
                clean_dir = filename.rstrip("/")
                if clean_dir:
                    target_dir = resolve_safe_subpath(dest_resolved, clean_dir)
                    target_dir.mkdir(parents=True, exist_ok=True)
                continue

            target_file = resolve_safe_subpath(dest_resolved, filename)
            target_file.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member, "r") as src, open(target_file, "wb") as dst:
                shutil.copyfileobj(src, dst)
            if os.name != "nt" and unix_mode:
                # Preserve regular file permissions safely without setuid/setgid bits
                safe_mode = (member.external_attr >> 16) & 0o755
                if safe_mode:
                    os.chmod(target_file, safe_mode)
