"""Windows autostart manager.

Manages automatic application startup on Windows login via the user Registry key:
HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run
Does not require administrative privileges.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from githelper.diagnostics.logger import get_logger

logger = get_logger(__name__)

_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
_APP_KEY_NAME = "GitHelper"


def is_autostart_enabled() -> bool:
    """Check if GitHelper is registered to start on Windows login."""
    if os.name != "nt":
        return False

    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _REG_PATH, 0, winreg.KEY_READ) as key:
            value, _ = winreg.QueryValueEx(key, _APP_KEY_NAME)
            return bool(value)
    except FileNotFoundError:
        return False
    except Exception as e:
        logger.debug(f"Failed to query autostart registry key: {e}")
        return False


def set_autostart_enabled(enabled: bool) -> bool:
    """Enable or disable GitHelper startup on Windows login.

    Returns True if the operation succeeded, False otherwise.
    """
    if os.name != "nt":
        return False

    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                # If running as a frozen PyInstaller bundle, use sys.executable
                if getattr(sys, "frozen", False):
                    cmd = f'"{Path(sys.executable).resolve()}"'
                else:
                    # Running from source / Python interpreter
                    python_exe = Path(sys.executable).resolve()
                    cmd = f'"{python_exe}" -m githelper'

                winreg.SetValueEx(key, _APP_KEY_NAME, 0, winreg.REG_SZ, cmd)
                logger.info(f"Enabled Windows startup autostart: {cmd}")
            else:
                try:
                    winreg.DeleteValue(key, _APP_KEY_NAME)
                    logger.info("Disabled Windows startup autostart.")
                except FileNotFoundError:
                    pass
        return True
    except Exception as e:
        logger.error(f"Failed to update Windows autostart registry key: {e}")
        return False
