"""Application entry point. Configures logging, exception boundary, and launches the app."""

from __future__ import annotations

import sys


def main() -> int:
    """Launch GitHelper application or forward graceful `--quit` signal."""
    from githelper.diagnostics.error_boundary import (
        handle_uncaught_exception,
        install_global_exception_hook,
    )
    from githelper.diagnostics.log_config import configure_logging

    configure_logging()
    install_global_exception_hook()

    if "--quit" in sys.argv[1:]:
        from githelper.app.single_instance import SingleInstanceManager

        SingleInstanceManager().request_quit_running_instance()
        return 0

    try:
        from githelper.app.orchestrator import Orchestrator

        app = Orchestrator()
        return app.run(sys.argv)
    except Exception as exc:
        handle_uncaught_exception(type(exc), exc, exc.__traceback__, show_dialog=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
