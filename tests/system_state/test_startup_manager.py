"""Tests for Windows Startup Manager."""

import sys
from pathlib import Path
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


def test_set_autostart_enabled_windows(tmp_path: Path) -> None:
    """Test setting autostart registry entry with GitHelper.exe --autostart."""
    fake_exe = tmp_path / "GitHelper.exe"
    fake_exe.write_bytes(b"MZ")

    mock_winreg = MagicMock()
    mock_key = MagicMock()
    mock_winreg.OpenKey.return_value.__enter__.return_value = mock_key

    with patch.dict(sys.modules, {"winreg": mock_winreg}), patch("os.name", "nt"):
        res = startup_manager.set_autostart_enabled(True, executable_path=fake_exe)
        assert res is True
        assert mock_winreg.SetValueEx.called
        call_args = mock_winreg.SetValueEx.call_args[0]
        assert call_args[1] == "GitHelper"
        assert f'"{fake_exe.resolve()}" --autostart' == call_args[4]

        # Disable
        res = startup_manager.set_autostart_enabled(False)
        assert res is True
        assert mock_winreg.DeleteValue.called


def test_autostart_rejects_python_cmd_and_scripts(tmp_path: Path) -> None:
    """Verify python.exe, pythonw.exe, cmd.exe, and scripts are NEVER registered."""
    mock_winreg = MagicMock()
    mock_key = MagicMock()
    mock_winreg.OpenKey.return_value.__enter__.return_value = mock_key

    with patch.dict(sys.modules, {"winreg": mock_winreg}), patch("os.name", "nt"):
        for bad_name in ("python.exe", "pythonw.exe", "cmd.exe", "githelper.py", "run.bat"):
            bad_path = tmp_path / bad_name
            bad_path.write_text("dummy")
            assert startup_manager.set_autostart_enabled(True, executable_path=bad_path) is False
        assert not mock_winreg.SetValueEx.called


def test_is_autostart_enabled_syncs_and_rejects_python_entry() -> None:
    """Registry pointing to python.exe must report False; GitHelper.exe --autostart reports True."""
    mock_winreg = MagicMock()
    mock_key = MagicMock()
    mock_winreg.OpenKey.return_value.__enter__.return_value = mock_key

    with patch.dict(sys.modules, {"winreg": mock_winreg}), patch("os.name", "nt"):
        mock_winreg.QueryValueEx.return_value = (r'"C:\Python314\python.exe" -m githelper', 1)
        assert startup_manager.is_autostart_enabled() is False

        mock_winreg.QueryValueEx.return_value = (r'"C:\Users\User\AppData\Local\Programs\GitHelper\GitHelper.exe" --autostart', 1)
        assert startup_manager.is_autostart_enabled() is True
