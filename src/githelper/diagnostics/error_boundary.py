"""Global exception boundary and safe redacted crash handler for GitHelper."""

from __future__ import annotations

import os
import sys
import traceback
from typing import TYPE_CHECKING

from githelper.diagnostics.log_config import redact_secrets
from githelper.diagnostics.logger import get_logger

if TYPE_CHECKING:
    from types import TracebackType

logger = get_logger(__name__)


def handle_uncaught_exception(
    exc_type: type[BaseException],
    exc_value: BaseException,
    exc_tb: TracebackType | None,
    *,
    show_dialog: bool = True,
) -> None:
    """Log uncaught exception with secrets redacted and present a recoverable UI notice."""
    if issubclass(exc_type, (KeyboardInterrupt, SystemExit)):
        sys.__excepthook__(exc_type, exc_value, exc_tb)
        return

    raw_tb = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
    safe_tb = redact_secrets(raw_tb)
    safe_msg = redact_secrets(str(exc_value) or exc_type.__name__)
    logger.critical(f"Unhandled application error captured by boundary:\n{safe_tb}")

    if not show_dialog or os.environ.get("GITHELPER_NO_ERROR_DIALOG") == "1":
        return

    try:
        from PySide6.QtWidgets import QApplication, QMessageBox

        app = QApplication.instance()
        if app is not None:
            QMessageBox.critical(
                None,
                "GitHelper — Recoverable Error",
                "GitHelper encountered an unexpected error and prevented a crash.\n"
                "Your repositories and settings remain safe.\n\n"
                f"Details: {safe_msg}",
            )
    except Exception:
        pass


def install_global_exception_hook() -> None:
    """Install `sys.excepthook` pointing to the redacted recoverable error boundary."""
    sys.excepthook = handle_uncaught_exception
