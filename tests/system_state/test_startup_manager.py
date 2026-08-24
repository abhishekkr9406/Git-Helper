"""Tests for Windows Startup Manager."""

import sys
from unittest.mock import MagicMock, patch

from githelper.system_state.platform import startup_manager


def test_is_autostart_enabled_non_nt() -> None:
    """Test autostart check on non-Windows returns False."""
    with patch("os.name", "posix"):
        assert startup_manager.is_autostart_enabled() is False


def test_set_autostart_enabled_non_nt() -> None:
    """Test autostart set on non-Windows returns False."""
    with patch("os.name", "posix"):
        assert startup_manager.set_autostart_enabled(True) is False


def test_set_autostart_enabled_windows() -> None:
    """Test setting autostart registry entry on Windows."""
    mock_winreg = MagicMock()
    mock_key = MagicMock()
    mock_winreg.OpenKey.return_value.__enter__.return_value = mock_key

    with patch.dict(sys.modules, {"winreg": mock_winreg}), patch("os.name", "nt"):
        # Enable
        res = startup_manager.set_autostart_enabled(True)
        assert res is True
        assert mock_winreg.SetValueEx.called

        # Disable
        res = startup_manager.set_autostart_enabled(False)
        assert res is True
        assert mock_winreg.DeleteValue.called
