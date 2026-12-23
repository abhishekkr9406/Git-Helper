"""1-Click Connect GitHub Dialog with direct token generation page flow."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtGui import QCloseEvent, QFont
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from githelper.ui.theme_manager import get_current_tokens

if TYPE_CHECKING:
    from githelper.git_integration.github_service import GitHubService


class _TokenVerifyWorker(QObject):
    """Background worker to validate and save a Personal Access Token."""

    finished = Signal(bool, str, str)  # (success, username, message)

    def __init__(self, github_service: GitHubService, token: str) -> None:
        super().__init__()
        self.github_service = github_service
        self.token = token

    def run(self) -> None:
        try:
            ok, username, msg = self.github_service.connect_with_token(self.token)
            self.finished.emit(ok, username, msg)
        except Exception as exc:
            self.finished.emit(False, "", str(exc))


class _SystemAuthWorker(QObject):
    """Background worker to connect via existing SSH / gh / GCM when user chooses."""

    finished = Signal(bool, str, str)  # (success, username, message_or_method)

    def __init__(self, github_service: GitHubService) -> None:
        super().__init__()
        self.github_service = github_service

    def run(self) -> None:
        try:
            ok, username, msg = self.github_service.connect_with_system_auth()
            self.finished.emit(ok, username, msg)
        except Exception as exc:
            self.finished.emit(False, "", str(exc))


class ConnectGitHubDialog(QDialog):
    """1-click GitHub connection dialog paired with GitHub's pre-filled PAT page."""

    connected = Signal(str, str)  # (username, auth_method)

    def __init__(
        self,
        github_service: GitHubService,
        open_browser: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.github_service = github_service
        self._thread: QThread | None = None
        self._worker: QObject | None = None
        self._show_token = False

        self.setWindowTitle("Connect GitHub Account")
        self.resize(500, 340)
        self.setMinimumWidth(460)
        self._setup_ui()

        if open_browser:
            self.github_service.open_browser_auth()

    def _setup_ui(self) -> None:
        t = get_current_tokens()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(12)

        title = QLabel("Connect Your GitHub Account", self)
        t_font = QFont()
        t_font.setPointSize(13)
        t_font.setBold(True)
        title.setFont(t_font)
        title.setStyleSheet(f"color: {t.text_primary};")
        layout.addWidget(title)

        guide_card = QFrame(self)
        guide_card.setObjectName("cardFrame")
        g_layout = QVBoxLayout(guide_card)
        g_layout.setContentsMargins(14, 10, 14, 10)
        g_layout.setSpacing(6)

        steps = QLabel(
            "<b>1.</b> Click <b>Generate token</b> in the GitHub page that just opened in your browser.<br>"
            "<b>2.</b> Copy the generated token.<br>"
            "<b>3.</b> Paste it below and click <b>Connect</b>.",
            self,
        )
        steps.setWordWrap(True)
        steps.setStyleSheet(f"color: {t.text_secondary}; line-height: 1.5;")
        g_layout.addWidget(steps)
        layout.addWidget(guide_card)

        token_row = QHBoxLayout()
        token_row.setSpacing(6)

        self.token_input = QLineEdit(self)
        self.token_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.token_input.setPlaceholderText("Paste GitHub Personal Access Token (ghp_... / github_pat_...)")
        self.token_input.textChanged.connect(self._on_token_text_changed)
        self.token_input.returnPressed.connect(self._on_connect_clicked)
        token_row.addWidget(self.token_input, 1)

        self.eye_btn = QPushButton("Show", self)
        self.eye_btn.setObjectName("secondaryButton")
        self.eye_btn.setFixedWidth(68)
        self.eye_btn.setToolTip("Show or hide token characters")
        self.eye_btn.clicked.connect(self._toggle_token_visibility)
        token_row.addWidget(self.eye_btn)

        layout.addLayout(token_row)

        self.progress_bar = QProgressBar(self)
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setFixedHeight(4)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setVisible(False)
        layout.addWidget(self.progress_bar)

        self.status_label = QLabel("", self)
        self.status_label.setWordWrap(True)
        self.status_label.setVisible(False)
        layout.addWidget(self.status_label)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        self.reopen_btn = QPushButton("Open Token Page Again", self)
        self.reopen_btn.setObjectName("secondaryButton")
        self.reopen_btn.clicked.connect(self.github_service.open_browser_auth)
        btn_row.addWidget(self.reopen_btn)

        btn_row.addStretch()

        self.cancel_btn = QPushButton("Cancel", self)
        self.cancel_btn.setObjectName("secondaryButton")
        self.cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.cancel_btn)

        self.connect_btn = QPushButton("Connect", self)
        self.connect_btn.setObjectName("primaryButton")
        self.connect_btn.setEnabled(False)
        self.connect_btn.clicked.connect(self._on_connect_clicked)
        btn_row.addWidget(self.connect_btn)

        layout.addLayout(btn_row)

        # Discreet secondary option for SSH / Git Credential Manager
        self.system_auth_btn = QPushButton(
            "Use existing SSH / Git Credential Manager instead",
            self,
        )
        self.system_auth_btn.setFlat(True)
        self.system_auth_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.system_auth_btn.setStyleSheet(
            f"color: {t.accent_text}; font-size: 11px; background-color: transparent; "
            "border: none; text-align: left; padding: 4px 2px;"
        )
        self.system_auth_btn.clicked.connect(self._on_use_system_auth_clicked)
        layout.addWidget(self.system_auth_btn)

    def _toggle_token_visibility(self) -> None:
        self._show_token = not self._show_token
        self.token_input.setEchoMode(
            QLineEdit.EchoMode.Normal if self._show_token else QLineEdit.EchoMode.Password
        )
        self.eye_btn.setText("Hide" if self._show_token else "Show")

    def _on_token_text_changed(self, text: str) -> None:
        self.connect_btn.setEnabled(bool(text.strip()))

    def _set_busy(self, busy: bool, status_text: str = "") -> None:
        t = get_current_tokens()
        self.token_input.setEnabled(not busy)
        self.eye_btn.setEnabled(not busy)
        self.connect_btn.setEnabled((not busy) and bool(self.token_input.text().strip()))
        self.reopen_btn.setEnabled(not busy)
        self.system_auth_btn.setEnabled(not busy)
        self.progress_bar.setVisible(busy)
        if status_text:
            self.status_label.setText(status_text)
            self.status_label.setStyleSheet(f"color: {t.accent_text};")
            self.status_label.setVisible(True)

    def _on_connect_clicked(self) -> None:
        token = self.token_input.text().strip()
        if not token:
            return
        self._stop_worker()
        self._set_busy(True, "Verifying token with GitHub API...")

        self._thread = QThread(self)
        self._worker = _TokenVerifyWorker(self.github_service, token)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.finished.connect(self._on_token_verified)
        self._thread.start()

    def _on_token_verified(self, success: bool, username: str, message: str) -> None:
        self._stop_worker()
        self._set_busy(False)
        t = get_current_tokens()

        if success:
            self.connected.emit(username, "Personal Access Token (Keyring)")
            self.accept()
        else:
            self.status_label.setText(f"✗ {message}")
            self.status_label.setStyleSheet(f"color: {t.danger}; font-weight: 500;")
            self.status_label.setVisible(True)

    def _on_use_system_auth_clicked(self) -> None:
        self._stop_worker()
        self._set_busy(True, "Checking existing SSH / GitHub CLI / Git Credential Manager...")

        self._thread = QThread(self)
        self._worker = _SystemAuthWorker(self.github_service)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.finished.connect(self._on_system_auth_finished)
        self._thread.start()

    def _on_system_auth_finished(self, success: bool, username: str, msg_or_method: str) -> None:
        self._stop_worker()
        self._set_busy(False)
        t = get_current_tokens()

        if success:
            self.connected.emit(username, msg_or_method)
            self.accept()
        else:
            self.status_label.setText(f"✗ {msg_or_method}")
            self.status_label.setStyleSheet(f"color: {t.warning};")
            self.status_label.setVisible(True)

    def _stop_worker(self) -> None:
        if self._thread and self._thread.isRunning():
            self._thread.quit()
            self._thread.wait(1500)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._stop_worker()
        super().closeEvent(event)

    def reject(self) -> None:
        self._stop_worker()
        super().reject()
