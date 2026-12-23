"""Windows autostart manager.

Manages automatic application startup on Windows login via the user Registry key:
HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run
Does not require administrative privileges.

Security / reliability invariant:
NEVER registers python, pythonw, cmd, powershell, or scripts — only a packaged
GitHelper.exe invoked with `--autostart`.
"""

from __future__ import annotations

import os
import shlex
import sys
from pathlib import Path

from githelper.diagnostics.logger import get_logger

logger = get_logger(__name__)

_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
_APP_KEY_NAME = "GitHelper"
_DISALLOWED_EXE_STEMS = frozenset({
    "python",
    "pythonw",
    "python3",
    "pythonw3",
    "py",
    "cmd",
    "powershell",
    "pwsh",
    "wscript",
    "cscript",
    "bash",
    "sh",
})


def _is_valid_autostart_exe(exe_path: Path) -> bool:
    """Return True only if exe_path is a compiled GitHelper executable (never an interpreter/script)."""
    name_lower = exe_path.name.lower()
    stem_lower = exe_path.stem.lower()
    if exe_path.suffix.lower() != ".exe":
        return False
    if stem_lower in _DISALLOWED_EXE_STEMS or stem_lower.startswith("python"):
        return False
    return "githelper" in name_lower


def _extract_exe_from_reg_value(raw_value: str) -> Path | None:
    """Extract the executable path from a Windows Run registry command string."""
    text = raw_value.strip()
    if not text:
        return None
    if text.startswith('"'):
        end_quote = text.find('"', 1)
        if end_quote > 1:
            return Path(text[1:end_quote])
    try:
        tokens = shlex.split(text, posix=False)
        if tokens:
            return Path(tokens[0].strip('"'))
    except ValueError:
        pass
    return Path(text.split()[0].strip('"'))


def resolve_autostart_executable(executable_path: Path | None = None) -> Path | None:
    """Resolve the packaged GitHelper.exe path suitable for Windows startup registration."""
    if executable_path is not None:
        resolved = executable_path.resolve()
        return resolved if _is_valid_autostart_exe(resolved) else None

    if getattr(sys, "frozen", False):
        frozen_exe = Path(sys.executable).resolve()
        return frozen_exe if _is_valid_autostart_exe(frozen_exe) and frozen_exe.exists() else None

    # When running from source, only register if an installed GitHelper.exe exists
    candidates: list[Path] = []
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        candidates.append(Path(local_app_data) / "Programs" / "GitHelper" / "GitHelper.exe")
    prog_files = os.environ.get("PROGRAMFILES")
    if prog_files:
        candidates.append(Path(prog_files) / "GitHelper" / "GitHelper.exe")

    for cand in candidates:
        if cand.is_file() and _is_valid_autostart_exe(cand):
            return cand.resolve()

    return None


def get_autostart_command() -> str:
    """Return the raw Windows Run registry value for GitHelper, or empty string."""
    if os.name != "nt":
        return ""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _REG_PATH, 0, winreg.KEY_READ) as key:
            value, _ = winreg.QueryValueEx(key, _APP_KEY_NAME)
            return str(value or "")
    except FileNotFoundError:
        return ""
    except Exception as e:
        logger.debug(f"Failed to query autostart registry key: {e}")
        return ""


def is_autostart_enabled() -> bool:
    """Check if GitHelper.exe is validly registered to start on Windows login."""
    if os.name != "nt":
        return False

    value = get_autostart_command()
    if not value:
        return False

    exe_path = _extract_exe_from_reg_value(value)
    return exe_path is not None and _is_valid_autostart_exe(exe_path)


def set_autostart_enabled(enabled: bool, executable_path: Path | None = None) -> bool:
    """Enable or disable GitHelper startup on Windows login.

    Returns True if the operation succeeded, False otherwise.
    """
    if os.name != "nt":
        return False

    try:
        import winreg

        if enabled:
            exe = resolve_autostart_executable(executable_path)
            if exe is None:
                logger.warning(
                    "Cannot enable Windows startup autostart: packaged GitHelper.exe not found "
                    "(Python interpreters and scripts are never registered)."
                )
                return False

            cmd = f'"{exe}" --autostart'
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, _APP_KEY_NAME, 0, winreg.REG_SZ, cmd)
            logger.info(f"Enabled Windows startup autostart: {cmd}")
            return True

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
            try:
                winreg.DeleteValue(key, _APP_KEY_NAME)
                logger.info("Disabled Windows startup autostart.")
            except FileNotFoundError:
                pass
        return True
    except Exception as e:
        logger.error(f"Failed to update Windows autostart registry key: {e}")
        return False
