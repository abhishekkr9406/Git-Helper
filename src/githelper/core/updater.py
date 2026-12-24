"""Secure in-place updater for GitHelper Releases on GitHub.

Checks GitHub Releases over verified TLS, strictly validates redirect hosts,
verifies mandatory SHA-256 checksums against `SHA256SUMS.txt`, never interrupts
active Git operations, and applies updates seamlessly for both Inno Setup installed
installations and standalone portable executables with zero console windows.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from githelper.common.constants import APP_VERSION
from githelper.common.security import create_verified_ssl_context
from githelper.diagnostics.log_config import redact_secrets
from githelper.diagnostics.logger import get_logger

if TYPE_CHECKING:
    from collections.abc import Callable

logger = get_logger(__name__)

GITHUB_RELEASE_REPO = "abhishekkr9406/Git-Helper"
GITHUB_LATEST_RELEASE_API = f"https://api.github.com/repos/{GITHUB_RELEASE_REPO}/releases/latest"
GITHUB_API_VERSION = "2022-11-28"
INNO_APP_ID_UNINSTALL_SUBKEY = (
    r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{8D7B2B1C-5E49-4F0A-91D4-4F92C51B2E01}_is1"
)

ALLOWED_RELEASE_HOSTS: frozenset[str] = frozenset(
    {
        "api.github.com",
        "github.com",
        "www.github.com",
        "objects.githubusercontent.com",
        "release-assets.githubusercontent.com",
    }
)

_SAFE_ASSET_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
_UNSAFE_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")


@dataclass(frozen=True)
class ReleaseAsset:
    """Downloadable asset attached to a GitHub Release."""

    name: str
    download_url: str
    size: int = 0


@dataclass(frozen=True)
class ReleaseInfo:
    """Normalized metadata for the latest GitHub Release."""

    tag_name: str
    version: str
    html_url: str
    body: str
    assets: tuple[ReleaseAsset, ...]
    published_at: str = ""


def _get_hidden_popen_kwargs() -> dict[str, Any]:
    """Return Windows subprocess flags suppressing any CMD/PowerShell window."""
    kwargs: dict[str, Any] = {}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0
        kwargs["startupinfo"] = si
    return kwargs


def is_safe_release_url(url: str) -> bool:
    """Allow ONLY strict https:// URLs targeting allowlisted GitHub release domains."""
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
    return host in ALLOWED_RELEASE_HOSTS


class _SafeReleaseRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Ensure every HTTP redirect hop stays strictly on allowlisted HTTPS GitHub hosts."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        if not is_safe_release_url(newurl):
            raise urllib.error.URLError(f"Blocked unsafe redirect host: {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open_release_url(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 15.0,
) -> Any:
    """Open an allowlisted HTTPS GitHub release/asset URL with verified TLS and redirect checks."""
    if not is_safe_release_url(url):
        raise ValueError(f"Blocked non-allowlisted release URL: {url!r}")

    req = urllib.request.Request(
        url,
        headers=headers or {"User-Agent": "GitHelper-Desktop-Updater"},
    )
    https_handler = urllib.request.HTTPSHandler(context=create_verified_ssl_context())
    opener = urllib.request.build_opener(https_handler, _SafeReleaseRedirectHandler())
    return opener.open(req, timeout=timeout)


def normalize_version_string(version_str: str) -> str:
    """Strip leading 'v'/'V' and whitespace from a release version/tag string."""
    return (version_str or "").strip().lstrip("vV")


def parse_semver(version_str: str) -> tuple[int, ...]:
    """Parse numeric semantic version tuple (e.g. 'v1.1.1' -> (1, 1, 1))."""
    clean = normalize_version_string(version_str)
    if not clean:
        return (0, 0, 0)
    core = re.split(r"[-+]", clean, maxsplit=1)[0]
    parts: list[int] = []
    for piece in core.split("."):
        m = re.match(r"^(\d+)", piece.strip())
        if not m:
            return (0, 0, 0)
        parts.append(int(m.group(1)))
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def is_newer_version(latest: str, current: str = APP_VERSION) -> bool:
    """Return True strictly when `latest` semver is greater than `current`."""
    lat_tup = parse_semver(latest)
    cur_tup = parse_semver(current)
    max_len = max(len(lat_tup), len(cur_tup))
    lat_padded = lat_tup + (0,) * (max_len - len(lat_tup))
    cur_padded = cur_tup + (0,) * (max_len - len(cur_tup))
    return lat_padded > cur_padded


def _is_registered_install_dir(install_dir: Path) -> bool:
    """Return True if Windows Inno Setup Uninstall registry records `install_dir`."""
    if os.name != "nt":
        return False
    with contextlib.suppress(Exception):
        import winreg

        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(hive, INNO_APP_ID_UNINSTALL_SUBKEY, 0, winreg.KEY_READ) as key:
                    loc, _ = winreg.QueryValueEx(key, "InstallLocation")
                    if loc and Path(str(loc)).resolve() == install_dir:
                        return True
            except OSError:
                continue
    return False


def detect_install_mode(exe_path: Path | None = None) -> tuple[str, Path]:
    """Detect whether GitHelper runs as an Inno Setup installation or standalone EXE.

    Returns:
        `("installed", install_dir)` if Inno Setup uninstaller / uninstall registry matches.
        `("standalone", target_exe)` otherwise.
    """
    target = Path(exe_path).resolve() if exe_path is not None else Path(sys.executable).resolve()

    install_dir = target.parent
    if (install_dir / "unins000.exe").exists() or _is_registered_install_dir(install_dir):
        return "installed", install_dir

    return "standalone", target


def select_release_assets(
    release: ReleaseInfo,
    mode: str,
) -> tuple[ReleaseAsset | None, ReleaseAsset | None]:
    """Select matching release binary asset (`GitHelper-Setup-*.exe` or `GitHelper.exe`) and `SHA256SUMS.txt`."""
    checksum_asset: ReleaseAsset | None = None
    binary_asset: ReleaseAsset | None = None

    for asset in release.assets:
        lower = asset.name.lower()
        if lower == "sha256sums.txt":
            checksum_asset = asset
        elif mode == "installed":
            if lower.startswith("githelper-setup-") and lower.endswith(".exe"):
                binary_asset = asset
        elif mode == "standalone" and lower == "githelper.exe":
            binary_asset = asset

    return binary_asset, checksum_asset


def parse_sha256sums(content: str) -> dict[str, str]:
    """Parse standard `<64-hex>  <filename>` SHA256SUMS.txt into `{lowercase_name: lowercase_hex}`."""
    mapping: dict[str, str] = {}
    cleaned = (content or "").lstrip("\ufeff")
    for line in cleaned.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = re.match(r"^([A-Fa-f0-9]{64})\s+\*?(.+)$", stripped)
        if not match:
            continue
        digest = match.group(1).lower()
        fname = Path(match.group(2).strip()).name.lower()
        if _SHA256_HEX_RE.match(digest) and fname:
            mapping[fname] = digest
    return mapping


def compute_file_sha256(file_path: Path) -> str:
    """Compute SHA-256 hex digest of a file in streaming 64 KB chunks."""
    hasher = hashlib.sha256()
    with open(file_path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            hasher.update(chunk)
    return hasher.hexdigest().lower()


def verify_downloaded_file_sha256(
    file_path: Path,
    asset_name: str,
    sha256sums_text: str,
) -> tuple[bool, str]:
    """Strictly verify downloaded file against `SHA256SUMS.txt` using constant-time compare."""
    if not file_path.exists():
        return False, "Downloaded update file does not exist."

    sums = parse_sha256sums(sha256sums_text)
    expected = sums.get(Path(asset_name).name.lower(), "")
    if not expected:
        return False, f"SHA-256 checksum entry for '{asset_name}' is missing in SHA256SUMS.txt."

    actual = compute_file_sha256(file_path)
    if not hmac.compare_digest(actual, expected):
        return (
            False,
            f"SHA-256 mismatch for '{asset_name}': expected {expected[:12]}..., got {actual[:12]}...",
        )
    return True, actual


def fetch_latest_release(
    timeout: float = 10.0,
    api_url: str = GITHUB_LATEST_RELEASE_API,
) -> tuple[bool, ReleaseInfo | None, str]:
    """Query GitHub Releases API asynchronously-ready for the latest release metadata."""
    headers = {
        "User-Agent": "GitHelper-Desktop-Updater",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": GITHUB_API_VERSION,
    }
    try:
        with _open_release_url(api_url, headers=headers, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return False, None, "No published releases found on GitHub yet."
        return False, None, redact_secrets(f"Update check failed (HTTP {exc.code}): {exc.reason}")
    except urllib.error.URLError as exc:
        return False, None, redact_secrets(f"Offline or unreachable: {exc.reason}")
    except Exception as exc:
        return False, None, redact_secrets(f"Update check failed: {exc}")

    if not isinstance(data, dict):
        return False, None, "Unexpected response format from GitHub Releases API."

    tag_name = str(data.get("tag_name") or "").strip()
    version = normalize_version_string(tag_name)
    html_url = str(data.get("html_url") or f"https://github.com/{GITHUB_RELEASE_REPO}/releases/latest").strip()
    if not is_safe_release_url(html_url):
        html_url = f"https://github.com/{GITHUB_RELEASE_REPO}/releases/latest"

    raw_assets = data.get("assets") or []
    assets: list[ReleaseAsset] = []
    if isinstance(raw_assets, list):
        for item in raw_assets:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            dl_url = str(item.get("browser_download_url") or "").strip()
            raw_size = item.get("size", 0)
            size = int(raw_size) if isinstance(raw_size, (int, float)) else 0
            if name and _SAFE_ASSET_NAME_RE.match(name) and is_safe_release_url(dl_url):
                assets.append(ReleaseAsset(name=name, download_url=dl_url, size=size))

    release = ReleaseInfo(
        tag_name=tag_name,
        version=version,
        html_url=html_url,
        body=str(data.get("body") or "").strip(),
        assets=tuple(assets),
        published_at=str(data.get("published_at") or "").strip(),
    )
    return True, release, ""


def _download_with_retry(
    url: str,
    dest_path: Path | None = None,
    *,
    max_attempts: int = 3,
    sleep_fn: Callable[[float], None] = time.sleep,
    timeout: float = 30.0,
) -> bytes | None:
    """Download URL with retry/backoff on transient network/5xx failures.

    If `dest_path` is provided, streams bytes directly to `dest_path` and returns `b""` on success.
    """
    last_exc: Exception | None = None
    attempts = max(1, max_attempts)
    for attempt in range(attempts):
        try:
            with _open_release_url(url, timeout=timeout) as resp:
                if dest_path is None:
                    raw: bytes = resp.read()
                    return raw
                with open(dest_path, "wb") as out_file:
                    shutil.copyfileobj(resp, out_file, length=65536)
                return b""
        except urllib.error.HTTPError as exc:
            last_exc = exc
            if exc.code < 500:
                break
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_exc = exc

        if attempt + 1 < attempts:
            sleep_fn(float(2**attempt))

    if last_exc is not None:
        raise last_exc
    return None


def download_and_verify_release(
    release: ReleaseInfo,
    *,
    mode: str | None = None,
    exe_path: Path | None = None,
    download_dir: Path | None = None,
    max_attempts: int = 3,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[bool, Path | None, str, str]:
    """Download matching release binary + SHA256SUMS.txt and verify integrity strictly.

    Never leaves unverified or tampered binaries on disk.
    Returns `(ok, verified_file_path, detected_mode, error_message)`.
    """
    resolved_mode = mode
    if resolved_mode is None:
        resolved_mode, _ = detect_install_mode(exe_path)

    binary_asset, checksum_asset = select_release_assets(release, resolved_mode)
    if binary_asset is None:
        return (
            False,
            None,
            resolved_mode,
            f"Release {release.tag_name} does not contain a matching {resolved_mode} binary.",
        )
    if checksum_asset is None:
        return (
            False,
            None,
            resolved_mode,
            f"Release {release.tag_name} is missing SHA256SUMS.txt — aborting update for safety.",
        )

    stage_dir = (
        Path(download_dir)
        if download_dir is not None
        else Path(tempfile.mkdtemp(prefix="githelper_update_"))
    )
    stage_dir.mkdir(parents=True, exist_ok=True)
    target_file = stage_dir / binary_asset.name

    try:
        sums_raw = _download_with_retry(
            checksum_asset.download_url,
            None,
            max_attempts=max_attempts,
            sleep_fn=sleep_fn,
            timeout=15.0,
        )
        if not sums_raw:
            return False, None, resolved_mode, "Downloaded SHA256SUMS.txt is empty."
        sums_text = sums_raw.decode("utf-8-sig", errors="replace")

        _download_with_retry(
            binary_asset.download_url,
            target_file,
            max_attempts=max_attempts,
            sleep_fn=sleep_fn,
            timeout=60.0,
        )

        ok, msg = verify_downloaded_file_sha256(target_file, binary_asset.name, sums_text)
        if not ok:
            logger.error(f"Update verification failed: {msg}")
            target_file.unlink(missing_ok=True)
            if download_dir is None:
                shutil.rmtree(stage_dir, ignore_errors=True)
            return False, None, resolved_mode, msg

        logger.info(
            f"Verified update download {binary_asset.name} (sha256={msg[:16]}...) for mode={resolved_mode}"
        )
        return True, target_file, resolved_mode, ""
    except Exception as exc:
        safe_err = redact_secrets(str(exc))
        logger.warning(f"Update download aborted safely: {safe_err}")
        target_file.unlink(missing_ok=True)
        if download_dir is None:
            shutil.rmtree(stage_dir, ignore_errors=True)
        return False, None, resolved_mode, safe_err


def build_installed_updater_command(setup_exe: Path, install_dir: Path) -> list[str]:
    """Construct silent in-place Inno Setup command upgrading the existing directory."""
    return [
        str(setup_exe),
        "/VERYSILENT",
        "/SUPPRESSMSGBOXES",
        "/NORESTART",
        "/CLOSEAPPLICATIONS",
        "/RESTARTAPPLICATIONS",
        f"/DIR={install_dir}",
        "/RELAUNCH=1",
    ]


def launch_installed_updater(setup_exe: Path, install_dir: Path) -> subprocess.Popen[bytes]:
    """Launch verified Inno Setup installer silently without flashing any console window."""
    cmd = build_installed_updater_command(setup_exe, install_dir)
    return subprocess.Popen(
        cmd,
        shell=False,
        **_get_hidden_popen_kwargs(),
    )


def _ps_quote(value: str) -> str:
    """Safely single-quote a literal string inside PowerShell script source."""
    return "'" + value.replace("'", "''") + "'"


def write_standalone_swap_script(
    downloaded_exe: Path,
    target_exe: Path,
    parent_pid: int,
    relaunch_args: list[str] | None = None,
    script_path: Path | None = None,
) -> Path:
    """Write a temporary hidden PowerShell helper that atomically replaces standalone GitHelper.exe."""
    out_script = script_path or (
        Path(tempfile.gettempdir()) / f"githelper_self_update_{int(parent_pid)}.ps1"
    )
    backup_exe = target_exe.with_suffix(".exe.bak")
    stage_dir = downloaded_exe.parent
    args_ps = ", ".join(_ps_quote(a) for a in (relaunch_args or []))
    args_block = (
        f"Start-Process -FilePath $TargetExe -ArgumentList @({args_ps})"
        if args_ps
        else "Start-Process -FilePath $TargetExe"
    )

    script_content = (
        f"$ParentPid = {int(parent_pid)}\n"
        f"$DownloadedExe = {_ps_quote(str(downloaded_exe))}\n"
        f"$TargetExe = {_ps_quote(str(target_exe))}\n"
        f"$BackupExe = {_ps_quote(str(backup_exe))}\n"
        f"$StageDir = {_ps_quote(str(stage_dir))}\n"
        "$deadline = (Get-Date).AddSeconds(30)\n"
        "while ((Get-Date) -lt $deadline) {\n"
        "    if (-not (Get-Process -Id $ParentPid -ErrorAction SilentlyContinue)) { break }\n"
        "    Start-Sleep -Milliseconds 250\n"
        "}\n"
        "Start-Sleep -Milliseconds 300\n"
        "try {\n"
        "    if (Test-Path -LiteralPath $BackupExe) { Remove-Item -LiteralPath $BackupExe -Force -ErrorAction SilentlyContinue }\n"
        "    if (Test-Path -LiteralPath $TargetExe) { Move-Item -LiteralPath $TargetExe -Destination $BackupExe -Force }\n"
        "    Move-Item -LiteralPath $DownloadedExe -Destination $TargetExe -Force\n"
        "    if (Test-Path -LiteralPath $BackupExe) { Remove-Item -LiteralPath $BackupExe -Force -ErrorAction SilentlyContinue }\n"
        "    if (Test-Path -LiteralPath $StageDir) { Remove-Item -LiteralPath $StageDir -Recurse -Force -ErrorAction SilentlyContinue }\n"
        f"    {args_block}\n"
        "} catch {\n"
        "    if ((Test-Path -LiteralPath $BackupExe) -and (-not (Test-Path -LiteralPath $TargetExe))) {\n"
        "        Move-Item -LiteralPath $BackupExe -Destination $TargetExe -Force -ErrorAction SilentlyContinue\n"
        "    }\n"
        "} finally {\n"
        "    Remove-Item -LiteralPath $PSCommandPath -Force -ErrorAction SilentlyContinue\n"
        "}\n"
    )
    out_script.write_text(script_content, encoding="utf-8")
    return out_script


def launch_standalone_updater(
    downloaded_exe: Path,
    target_exe: Path,
    *,
    parent_pid: int | None = None,
    relaunch_args: list[str] | None = None,
) -> subprocess.Popen[bytes]:
    """Launch hidden standalone `.exe` replacer helper (`CREATE_NO_WINDOW`)."""
    pid = parent_pid if parent_pid is not None else os.getpid()
    script_path = write_standalone_swap_script(
        downloaded_exe=downloaded_exe,
        target_exe=target_exe,
        parent_pid=pid,
        relaunch_args=relaunch_args,
    )
    ps_exe = shutil.which("powershell") or "powershell.exe"
    cmd = [
        ps_exe,
        "-NoProfile",
        "-NonInteractive",
        "-WindowStyle",
        "Hidden",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(script_path),
    ]
    return subprocess.Popen(
        cmd,
        shell=False,
        **_get_hidden_popen_kwargs(),
    )
