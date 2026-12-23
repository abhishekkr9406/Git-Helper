"""Single-instance IPC manager for GitHelper.

Enforces a single running instance of GitHelper on the user's desktop session.
If a second instance is launched (e.g. from shortcut or autostart), it signals
the primary instance to activate/raise its main window and exits immediately (DR-005).
"""

from __future__ import annotations

import os

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from githelper.diagnostics.logger import get_logger

logger = get_logger(__name__)

_SERVER_NAME = "GitHelper_SingleInstance_IPC_v1"


class SingleInstanceManager(QObject):
    """Manages single application instance enforcement via local IPC socket."""

    activation_requested = Signal()

    def __init__(self, server_name: str | None = None) -> None:
        super().__init__()
        self.server_name = server_name or os.environ.get("GITHELPER_IPC_SERVER", _SERVER_NAME)
        self._server: QLocalServer | None = None

    def is_primary_instance(self, activate_if_running: bool = True) -> bool:
        """Check if this process is the primary instance.

        If another instance is already running, optionally sends an activation
        signal to it and returns False. Otherwise, binds the local server and returns True.
        """
        socket = QLocalSocket(self)
        socket.connectToServer(self.server_name)

        if socket.waitForConnected(400):
            if activate_if_running:
                logger.info("Existing GitHelper instance detected. Sending activation request.")
                socket.write(b"ACTIVATE\n")
                socket.flush()
                socket.waitForBytesWritten(400)
            else:
                logger.info("Existing GitHelper instance detected during silent launch; staying in tray.")
            socket.disconnectFromServer()
            return False

        # No server listening, claim primary instance restricted to the local Windows user only
        QLocalServer.removeServer(self.server_name)
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self._server.newConnection.connect(self._on_new_connection)

        if not self._server.listen(self.server_name):
            logger.warning(f"Failed to listen on local server {self.server_name}: {self._server.errorString()}")
            # If listening failed, still treat as primary to allow app to run
            return True

        logger.info("GitHelper primary instance acquired.")
        return True

    def _on_new_connection(self) -> None:
        """Handle incoming connection from a secondary instance launch."""
        if not self._server:
            return

        client_socket = self._server.nextPendingConnection()
        if not client_socket:
            return

        client_socket.readyRead.connect(lambda: self._handle_client_data(client_socket))
        client_socket.disconnected.connect(client_socket.deleteLater)
        if client_socket.bytesAvailable() > 0:
            self._handle_client_data(client_socket)

    def _handle_client_data(self, socket: QLocalSocket) -> None:
        """Accept strictly bounded fixed activation token and reject all other payloads."""
        raw = bytes(socket.read(64).data())
        has_extra = socket.bytesAvailable() > 0
        socket.disconnectFromServer()
        if has_extra:
            logger.warning("Rejected oversized local IPC payload.")
            return
        data = raw.decode("utf-8", errors="replace").strip()
        if data == "ACTIVATE":
            logger.info("Received activation request from secondary instance.")
            self.activation_requested.emit()
        elif data:
            logger.warning("Ignored unexpected local IPC command.")

    def close(self) -> None:
        """Clean up the local server."""
        if self._server:
            self._server.close()
            QLocalServer.removeServer(self.server_name)
            self._server = None
