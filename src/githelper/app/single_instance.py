"""Single-instance IPC manager and Windows named mutex for GitHelper.

Enforces a single running instance of GitHelper on the user's desktop session.
If a second instance is launched (e.g. from shortcut or autostart), it signals
the primary instance to activate/raise its main window and exits immediately (DR-005).
Also supports `--quit` / IPC `QUIT` for clean graceful pre-upgrade shutdown.
"""

from __future__ import annotations

import contextlib
import ctypes
import os
from ctypes import wintypes

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from githelper.diagnostics.logger import get_logger

logger = get_logger(__name__)

_SERVER_NAME = "GitHelper_SingleInstance_IPC_v1"
SINGLE_INSTANCE_MUTEX_NAME = "GitHelper_SingleInstance_Mutex_Key"


class SingleInstanceManager(QObject):
    """Manages single application instance enforcement via local IPC socket and Windows mutex."""

    activation_requested = Signal()
    quit_requested = Signal()

    def __init__(self, server_name: str | None = None) -> None:
        super().__init__()
        env_name = os.environ.get("GITHELPER_IPC_SERVER", "").strip()
        self._using_default_ipc = server_name is None and not env_name
        self.server_name = server_name or env_name or _SERVER_NAME
        self._server: QLocalServer | None = None
        self._mutex_handle: int | None = None
        self._handled_socket_ids: set[int] = set()

    def _acquire_os_mutex(self) -> None:
        """Acquire Windows named mutex matching Inno Setup AppMutex when primary."""
        if os.name != "nt" or not self._using_default_ipc or self._mutex_handle is not None:
            return
        with contextlib.suppress(Exception):
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
            kernel32.CreateMutexW.restype = wintypes.HANDLE
            handle = kernel32.CreateMutexW(None, False, SINGLE_INSTANCE_MUTEX_NAME)
            if handle:
                self._mutex_handle = int(handle)

    def _release_os_mutex(self) -> None:
        """Release Windows named mutex cleanly on shutdown."""
        if os.name == "nt" and self._mutex_handle is not None:
            with contextlib.suppress(Exception):
                kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
                kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
                kernel32.CloseHandle.restype = wintypes.BOOL
                kernel32.CloseHandle(wintypes.HANDLE(self._mutex_handle))
            self._mutex_handle = None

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
            socket.close()
            socket.deleteLater()
            return False

        socket.abort()
        socket.deleteLater()

        # No server listening, claim primary instance restricted to the local Windows user only
        QLocalServer.removeServer(self.server_name)
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self._server.newConnection.connect(self._on_new_connection)

        if not self._server.listen(self.server_name):
            logger.warning(
                f"Failed to listen on local server {self.server_name}: {self._server.errorString()}"
            )
            self._acquire_os_mutex()
            return True

        self._acquire_os_mutex()
        logger.info("GitHelper primary instance acquired.")
        return True

    def request_quit_running_instance(self, timeout_ms: int = 800) -> bool:
        """Send fixed `QUIT` signal to any running GitHelper primary instance."""
        socket = QLocalSocket(self)
        socket.connectToServer(self.server_name)
        if not socket.waitForConnected(timeout_ms):
            socket.abort()
            socket.deleteLater()
            return False

        logger.info("Existing GitHelper instance detected (--quit). Sending QUIT signal.")
        socket.write(b"QUIT\n")
        socket.flush()
        socket.waitForBytesWritten(timeout_ms)
        socket.disconnectFromServer()
        socket.close()
        socket.deleteLater()
        return True

    def _on_new_connection(self) -> None:
        """Handle incoming connection from a secondary instance launch."""
        if not self._server:
            return

        client_socket = self._server.nextPendingConnection()
        if not client_socket:
            return

        client_socket.disconnected.connect(client_socket.deleteLater)
        if client_socket.bytesAvailable() > 0:
            self._handle_client_data(client_socket)
        else:
            client_socket.readyRead.connect(lambda sock=client_socket: self._handle_client_data(sock))

    def _handle_client_data(self, socket: QLocalSocket) -> None:
        """Accept strictly bounded fixed IPC commands and reject all other payloads."""
        sock_id = id(socket)
        if sock_id in self._handled_socket_ids:
            return
        self._handled_socket_ids.add(sock_id)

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
        elif data == "QUIT":
            logger.info("Received QUIT request from secondary instance / installer.")
            self.quit_requested.emit()
        elif data:
            logger.warning("Ignored unexpected local IPC command.")

    def close(self) -> None:
        """Clean up local IPC server and release Windows single-instance mutex."""
        if self._server:
            self._server.close()
            QLocalServer.removeServer(self.server_name)
            self._server.deleteLater()
            self._server = None
        self._handled_socket_ids.clear()
        self._release_os_mutex()
