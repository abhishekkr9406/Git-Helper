"""Application entry point. Configures logging and launches the app."""

from __future__ import annotations

import sys


def main() -> int:
    """Launch GitHelper application."""
    from githelper.app.orchestrator import Orchestrator
    from githelper.diagnostics.log_config import configure_logging

    configure_logging()
    app = Orchestrator()
    return app.run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
