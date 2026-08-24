"""Tests for SingleInstanceManager."""

from PySide6.QtWidgets import QApplication

from githelper.app.single_instance import SingleInstanceManager


def test_single_instance_lifecycle() -> None:
    """Verify primary instance acquires server and secondary instance detects it."""
    _ = QApplication.instance() or QApplication([])

    server_name = "GitHelper_Test_SingleInstance_IPC"

    # Instance 1 should be primary
    inst1 = SingleInstanceManager(server_name=server_name)
    try:
        is_pri1 = inst1.is_primary_instance()
        assert is_pri1 is True

        # Instance 2 should detect instance 1 and return False
        inst2 = SingleInstanceManager(server_name=server_name)
        is_pri2 = inst2.is_primary_instance()
        assert is_pri2 is False
    finally:
        inst1.close()
