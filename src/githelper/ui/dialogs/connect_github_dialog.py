"""Guided 1-click GitHub connection dialog with visual guide and optional Device Flow."""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, Qt, QThread, Signal
from PySide6.QtGui import QCloseEvent, QFont, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from githelper.assets import get_token_guide_path
from githelper.common.security import safe_open_external_url
from githelper.git_integration import device_auth
from githelper.ui.theme_manager import get_current_tokens

if TYPE_CHECKING:
    from githelper.git_integration.device_auth import DeviceCodeResponse, DevicePollResult
    from githelper.git_integration.github_service import GitHubService


def classify_token_prefix_hint(text: str) -> tuple[str, str]:
    """Return `(hint_message, tone)` ('success' | 'warning' | '') for instant input feedback."""
    clean = (text or "").strip()
    if not clean:
        return "", ""
    if clean.startswith("ghp_"):
        return "Classic GitHub Token detected", "success"
    if clean.startswith("github_pat_"):
        return "Fine-Grained GitHub Token detected", "success"
    if clean.startswith("gho_"):
        return "GitHub OAuth Token detected", "success"
    return "Tokens usually start with ghp_ or github_pat_.", "warning"


class _TokenVerifyWorker(QObject):
    """Background worker to validate and save a GitHub token securely in keyring."""

    finished = Signal(bool, str, str)  # (success, username, message)

    def __init__(self, github_service: GitHubService, token: str) -> None:
        super().__init__()
        self.github_service = github_service
        self.token = token

    def run(self) -> None:
        try:
            ok, username, msg = self.github_service.connect_with_token(self.token)
            if ok:
                method = (
                    self.github_service._state_store.load_settings().github_auth_method
                    or "Personal Access Token (Keyring)"
                )
                self.finished.emit(True, username, method)
            else:
                self.finished.emit(False, "", msg)
        except Exception as exc:
            self.finished.emit(False, "", str(exc))
        finally:
            self.token = ""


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


class _DeviceFlowWorker(QObject):
    """Background worker managing GitHub OAuth Device Flow code request and polling."""

    code_ready = Signal(object)  # DeviceCodeResponse
    status_update = Signal(str)
    finished = Signal(bool, str, str)  # (success, username, message_or_method)

    def __init__(
        self,
        github_service: GitHubService,
        client_id: str,
        cancel_event: threading.Event,
    ) -> None:
        super().__init__()
        self.github_service = github_service
        self.client_id = client_id
        self.cancel_event = cancel_event

    def run(self) -> None:
        try:
            code_resp: DeviceCodeResponse = device_auth.request_device_code(self.client_id)
        except Exception as exc:
            self.finished.emit(False, "", str(exc))
            return

        self.code_ready.emit(code_resp)
        if self.cancel_event.is_set():
            self.finished.emit(False, "", "Sign-in cancelled.")
            return

        def _on_poll_status(poll_res: DevicePollResult) -> None:
            if poll_res.message:
                self.status_update.emit(poll_res.message)

        poll_res = device_auth.poll_for_device_token(
            self.client_id,
            code_resp,
            cancel_event=self.cancel_event,
            on_status=_on_poll_status,
        )
        if poll_res.status != "authorized" or not poll_res.access_token:
            self.finished.emit(False, "", poll_res.message or "GitHub sign-in was not completed.")
            return

        ok, username, msg = self.github_service.connect_with_token(poll_res.access_token)
        if ok:
            self.finished.emit(True, username, "GitHub Sign-In (Keyring)")
        else:
            self.finished.emit(False, "", msg)


class ConnectGitHubDialog(QDialog):
    """Guided GitHub connection dialog with visual screenshot guide and optional Device Flow."""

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
        self._guide_visible = True
        self._tip_visible = False
        self._active_device_code: DeviceCodeResponse | None = None
        self._device_cancel_event = threading.Event()

        self.setWindowTitle("Connect GitHub Account")
        self.setMinimumWidth(560)
        self.resize(650, 620)
        self._setup_ui()
        self._apply_dialog_theme()

        if open_browser:
            self.github_service.open_browser_auth()

    def _setup_ui(self) -> None:
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(16, 14, 16, 14)
        root_layout.setSpacing(10)

        self.scroll_area = QScrollArea(self)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        root_layout.addWidget(self.scroll_area, 1)

        content = QWidget(self.scroll_area)
        self.scroll_area.setWidget(content)

        layout = QVBoxLayout(content)
        layout.setContentsMargins(4, 2, 4, 4)
        layout.setSpacing(10)

        # Header
        self.title_label = QLabel("Connect Your GitHub Account", content)
        t_font = QFont()
        t_font.setPointSize(13)
        t_font.setBold(True)
        self.title_label.setFont(t_font)
        layout.addWidget(self.title_label)

        # Optional 1-Click Browser Device Flow (shown ONLY when OAuth Client ID is set)
        self.device_frame = QFrame(content)
        self.device_frame.setObjectName("cardFrame")
        d_layout = QVBoxLayout(self.device_frame)
        d_layout.setContentsMargins(14, 12, 14, 12)
        d_layout.setSpacing(8)

        self.device_login_btn = QPushButton("Sign in with GitHub in Browser (Easiest)", self.device_frame)
        self.device_login_btn.setObjectName("primaryButton")
        self.device_login_btn.setMinimumHeight(34)
        self.device_login_btn.clicked.connect(self._on_device_login_clicked)
        d_layout.addWidget(self.device_login_btn)

        self.device_code_panel = QWidget(self.device_frame)
        dc_layout = QVBoxLayout(self.device_code_panel)
        dc_layout.setContentsMargins(0, 4, 0, 0)
        dc_layout.setSpacing(6)

        self.device_instruction_label = QLabel(
            "Enter this one-time code in GitHub to approve sign-in:",
            self.device_code_panel,
        )
        self.device_instruction_label.setWordWrap(True)
        dc_layout.addWidget(self.device_instruction_label)

        code_row = QHBoxLayout()
        code_row.setSpacing(8)

        self.device_code_label = QLabel("---- ----", self.device_code_panel)
        code_font = QFont("Consolas", 15)
        code_font.setBold(True)
        self.device_code_label.setFont(code_font)
        self.device_code_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.device_code_label.setMinimumWidth(140)
        code_row.addWidget(self.device_code_label)

        self.device_copy_open_btn = QPushButton("Copy Code && Open GitHub", self.device_code_panel)
        self.device_copy_open_btn.setObjectName("primaryButton")
        self.device_copy_open_btn.clicked.connect(self._on_copy_device_code_and_open)
        code_row.addWidget(self.device_copy_open_btn)

        self.device_cancel_btn = QPushButton("Cancel Sign-In", self.device_code_panel)
        self.device_cancel_btn.setObjectName("secondaryButton")
        self.device_cancel_btn.clicked.connect(self._on_cancel_device_flow)
        code_row.addWidget(self.device_cancel_btn)

        code_row.addStretch()
        dc_layout.addLayout(code_row)
        self.device_code_panel.setVisible(False)
        d_layout.addWidget(self.device_code_panel)

        self.device_frame.setVisible(device_auth.is_device_flow_enabled())
        layout.addWidget(self.device_frame)

        # Step-by-step Guided Token Card
        self.guide_card = QFrame(content)
        self.guide_card.setObjectName("cardFrame")
        g_layout = QVBoxLayout(self.guide_card)
        g_layout.setContentsMargins(14, 12, 14, 12)
        g_layout.setSpacing(8)

        top_step_row = QHBoxLayout()
        top_step_row.setSpacing(10)

        self.steps_label = QLabel(
            "<b>1.</b> Open GitHub's pre-filled token page.<br>"
            "<b>2.</b> Click the green <b>Generate token</b> button.<br>"
            "<b>3.</b> Copy the token, paste it below, and click <b>Connect</b>.",
            self.guide_card,
        )
        self.steps_label.setWordWrap(True)
        top_step_row.addWidget(self.steps_label, 1)

        self.reopen_btn = QPushButton("1. Open GitHub Token Page", self.guide_card)
        self.reopen_btn.setObjectName("primaryButton")
        self.reopen_btn.setMinimumHeight(32)
        self.reopen_btn.clicked.connect(self.github_service.open_browser_auth)
        top_step_row.addWidget(self.reopen_btn, 0, Qt.AlignmentFlag.AlignTop)

        g_layout.addLayout(top_step_row)

        # Toggleable Visual Guide Header + Full-Size Preview Button
        guide_hdr = QHBoxLayout()
        guide_hdr.setSpacing(10)

        self.guide_toggle_btn = QPushButton("▾ Hide Visual Guide", self.guide_card)
        self.guide_toggle_btn.setFlat(True)
        self.guide_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.guide_toggle_btn.clicked.connect(self._toggle_visual_guide)
        guide_hdr.addWidget(self.guide_toggle_btn)

        guide_hdr.addStretch()

        self.full_guide_btn = QPushButton("View Full-Size Guide", self.guide_card)
        self.full_guide_btn.setObjectName("secondaryButton")
        self.full_guide_btn.setFixedHeight(26)
        self.full_guide_btn.clicked.connect(self._open_full_size_guide)
        guide_hdr.addWidget(self.full_guide_btn)

        g_layout.addLayout(guide_hdr)

        self.guide_image_frame = QFrame(self.guide_card)
        self.guide_image_frame.setObjectName("guidePreviewFrame")
        gi_layout = QVBoxLayout(self.guide_image_frame)
        gi_layout.setContentsMargins(6, 6, 6, 6)
        gi_layout.setSpacing(0)

        self.guide_image_label = QLabel(self.guide_image_frame)
        self.guide_image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.guide_image_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._load_guide_pixmap()
        gi_layout.addWidget(self.guide_image_label)
        g_layout.addWidget(self.guide_image_frame)

        layout.addWidget(self.guide_card)

        # Frictionless Token Paste Row
        token_row = QHBoxLayout()
        token_row.setSpacing(6)

        self.token_input = QLineEdit(content)
        self.token_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.token_input.setPlaceholderText("Paste GitHub token here (ghp_... or github_pat_...)")
        self.token_input.textChanged.connect(self._on_token_text_changed)
        self.token_input.returnPressed.connect(self._on_connect_clicked)
        token_row.addWidget(self.token_input, 1)

        self.paste_btn = QPushButton("Paste", content)
        self.paste_btn.setObjectName("secondaryButton")
        self.paste_btn.setFixedWidth(68)
        self.paste_btn.setToolTip("Paste token from clipboard")
        self.paste_btn.clicked.connect(self._on_paste_clicked)
        token_row.addWidget(self.paste_btn)

        self.eye_btn = QPushButton("Show", content)
        self.eye_btn.setObjectName("secondaryButton")
        self.eye_btn.setFixedWidth(64)
        self.eye_btn.setToolTip("Show or hide token characters")
        self.eye_btn.clicked.connect(self._toggle_token_visibility)
        token_row.addWidget(self.eye_btn)

        layout.addLayout(token_row)

        # Instant Live Token Type Feedback
        self.token_hint_label = QLabel("", content)
        self.token_hint_label.setWordWrap(True)
        self.token_hint_label.setVisible(False)
        layout.addWidget(self.token_hint_label)

        # Collapsible Simple / Fine-Grained Token Permissions Tip
        self.simple_tip_btn = QPushButton("▸ Using a Fine-Grained / Simple Token?", content)
        self.simple_tip_btn.setFlat(True)
        self.simple_tip_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.simple_tip_btn.clicked.connect(self._toggle_simple_tip)
        layout.addWidget(self.simple_tip_btn, 0, Qt.AlignmentFlag.AlignLeft)

        self.simple_tip_panel = QFrame(content)
        self.simple_tip_panel.setObjectName("cardFrame")
        st_layout = QVBoxLayout(self.simple_tip_panel)
        st_layout.setContentsMargins(12, 8, 12, 8)
        self.simple_tip_label = QLabel(
            "<b>Minimal permissions supported:</b><br>"
            "• <b>Classic Token</b> (<code>ghp_...</code>): Check only <b>repo</b> "
            "(add <i>workflow</i> only if pushing GitHub Actions files).<br>"
            "• <b>Fine-Grained Token</b> (<code>github_pat_...</code>): Set "
            "<b>Repository permissions → Contents: Read and write</b>.",
            self.simple_tip_panel,
        )
        self.simple_tip_label.setWordWrap(True)
        st_layout.addWidget(self.simple_tip_label)
        self.simple_tip_panel.setVisible(False)
        layout.addWidget(self.simple_tip_panel)

        self.progress_bar = QProgressBar(content)
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setFixedHeight(4)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setVisible(False)
        layout.addWidget(self.progress_bar)

        self.status_label = QLabel("", content)
        self.status_label.setWordWrap(True)
        self.status_label.setVisible(False)
        layout.addWidget(self.status_label)

        # Action Row pinned cleanly at bottom of dialog
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        self.system_auth_btn = QPushButton("Use existing SSH / Git Credential Manager", self)
        self.system_auth_btn.setFlat(True)
        self.system_auth_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.system_auth_btn.clicked.connect(self._on_use_system_auth_clicked)
        btn_row.addWidget(self.system_auth_btn)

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

        root_layout.addLayout(btn_row)

    def _load_guide_pixmap(self) -> None:
        guide_path = get_token_guide_path()
        pixmap = QPixmap(str(guide_path))
        if pixmap.isNull():
            self.guide_image_label.setText(
                "1. Review Note & Expiration  →  2. Check Scopes  →  3. Generate token  →  4. Copy & Paste"
            )
            return
        dpr = self.devicePixelRatioF() or 1.0
        target_w = round(568 * max(2.0, dpr))
        scaled = pixmap.scaledToWidth(target_w, Qt.TransformationMode.SmoothTransformation)
        scaled.setDevicePixelRatio(max(2.0, dpr))
        self.guide_image_label.setPixmap(scaled)
        logical_h = max(180, round(scaled.height() / max(2.0, dpr)))
        self.guide_image_label.setFixedHeight(logical_h)

    def _open_full_size_guide(self) -> None:
        """Open the HD visual token guide in a clean zoomable preview window."""
        guide_path = get_token_guide_path()
        raw_pix = QPixmap(str(guide_path))
        if raw_pix.isNull():
            return
        t = get_current_tokens()

        preview = QDialog(self)
        preview.setWindowTitle("GitHub Token Setup Guide (Full Size)")
        preview.resize(960, 560)
        preview.setStyleSheet(f"QDialog {{ background-color: {t.bg_window}; color: {t.text_primary}; }}")

        vlay = QVBoxLayout(preview)
        vlay.setContentsMargins(14, 12, 14, 12)
        vlay.setSpacing(10)

        zoom_state = {"scale": 1.0}
        scroll = QScrollArea(preview)
        scroll.setWidgetResizable(True)
        img_lbl = QLabel(preview)
        img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        scroll.setWidget(img_lbl)

        def _render_zoom() -> None:
            raw_copy = raw_pix.copy()
            raw_copy.setDevicePixelRatio(1.0)
            target_w = max(480, round(900 * zoom_state["scale"]))
            scaled_p = raw_copy.scaledToWidth(target_w, Qt.TransformationMode.SmoothTransformation)
            img_lbl.setPixmap(scaled_p)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        tip = QLabel("Use Fit / Zoom controls to inspect GitHub token settings clearly:", preview)
        tip.setStyleSheet(f"color: {t.text_secondary};")
        bar.addWidget(tip, 1)

        def _set_zoom(val: float) -> None:
            zoom_state["scale"] = max(0.6, min(2.2, val))
            _render_zoom()

        for text, fn in (
            ("Fit", lambda: _set_zoom(1.0)),
            ("Zoom -", lambda: _set_zoom(zoom_state["scale"] - 0.25)),
            ("Zoom +", lambda: _set_zoom(zoom_state["scale"] + 0.25)),
            ("Native HD", lambda: _set_zoom(max(1.5, raw_pix.width() / 900.0))),
        ):
            btn = QPushButton(text, preview)
            btn.setObjectName("secondaryButton")
            btn.clicked.connect(fn)
            bar.addWidget(btn)

        close_b = QPushButton("Close", preview)
        close_b.setObjectName("primaryButton")
        close_b.clicked.connect(preview.accept)
        bar.addWidget(close_b)

        vlay.addLayout(bar)
        vlay.addWidget(scroll, 1)
        _render_zoom()
        preview.exec()

    def _apply_dialog_theme(self) -> None:
        t = get_current_tokens()
        self.setStyleSheet(f"QDialog {{ background-color: {t.bg_window}; color: {t.text_primary}; }}")
        self.title_label.setStyleSheet(f"color: {t.text_primary};")
        self.steps_label.setStyleSheet(f"color: {t.text_secondary}; line-height: 1.45;")
        self.simple_tip_label.setStyleSheet(f"color: {t.text_secondary}; font-size: 11px;")
        self.device_instruction_label.setStyleSheet(f"color: {t.text_secondary};")
        self.device_code_label.setStyleSheet(
            f"background-color: {t.bg_surface}; color: {t.text_primary}; "
            f"border: {t.border_width}px solid {t.border}; border-radius: 6px; padding: 6px 12px;"
        )
        self.guide_image_frame.setStyleSheet(
            f"QFrame#guidePreviewFrame {{ background-color: {t.bg_surface}; "
            f"border: {t.border_width}px solid {t.border}; border-radius: 8px; }}"
        )
        link_style = (
            f"color: {t.accent_text}; font-size: 11px; background-color: transparent; "
            "border: none; text-align: left; padding: 2px 0;"
        )
        self.guide_toggle_btn.setStyleSheet(link_style)
        self.simple_tip_btn.setStyleSheet(link_style)
        self.system_auth_btn.setStyleSheet(link_style)

    def _toggle_visual_guide(self) -> None:
        self._guide_visible = not self._guide_visible
        self.guide_image_frame.setVisible(self._guide_visible)
        self.guide_toggle_btn.setText(
            "▾ Hide Visual Guide" if self._guide_visible else "▸ Show Visual Guide"
        )
        self.adjustSize()

    def _toggle_simple_tip(self) -> None:
        self._tip_visible = not self._tip_visible
        self.simple_tip_panel.setVisible(self._tip_visible)
        self.simple_tip_btn.setText(
            "▾ Using a Fine-Grained / Simple Token?"
            if self._tip_visible
            else "▸ Using a Fine-Grained / Simple Token?"
        )
        self.adjustSize()

    def _toggle_token_visibility(self) -> None:
        self._show_token = not self._show_token
        self.token_input.setEchoMode(
            QLineEdit.EchoMode.Normal if self._show_token else QLineEdit.EchoMode.Password
        )
        self.eye_btn.setText("Hide" if self._show_token else "Show")

    def _on_paste_clicked(self) -> None:
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            pasted = clipboard.text().strip()
            if pasted:
                self.token_input.setText(pasted)

    def _on_token_text_changed(self, text: str) -> None:
        clean = text.strip()
        self.connect_btn.setEnabled(bool(clean))

        hint, tone = classify_token_prefix_hint(clean)
        if not hint:
            self.token_hint_label.setVisible(False)
            self.token_hint_label.setText("")
            return

        t = get_current_tokens()
        color = t.success if tone == "success" else t.warning
        prefix = "✓ " if tone == "success" else ""
        self.token_hint_label.setText(f"{prefix}{hint}")
        self.token_hint_label.setStyleSheet(f"color: {color}; font-size: 11px; font-weight: 500;")
        self.token_hint_label.setVisible(True)

    def _set_busy(self, busy: bool, status_text: str = "") -> None:
        t = get_current_tokens()
        self.token_input.setEnabled(not busy)
        self.paste_btn.setEnabled(not busy)
        self.eye_btn.setEnabled(not busy)
        self.connect_btn.setEnabled((not busy) and bool(self.token_input.text().strip()))
        self.reopen_btn.setEnabled(not busy)
        self.system_auth_btn.setEnabled(not busy)
        self.device_login_btn.setEnabled(not busy)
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
            self.connected.emit(username, message)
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

    def _on_device_login_clicked(self) -> None:
        client_id = device_auth.get_oauth_client_id()
        if not client_id:
            return
        self._stop_worker()
        self._device_cancel_event = threading.Event()
        self._set_busy(True, "Requesting one-time sign-in code from GitHub...")

        self._thread = QThread(self)
        self._worker = _DeviceFlowWorker(
            self.github_service,
            client_id=client_id,
            cancel_event=self._device_cancel_event,
        )
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.code_ready.connect(self._on_device_code_ready)
        self._worker.status_update.connect(self._on_device_status_update)
        self._worker.finished.connect(self._on_device_flow_finished)
        self._thread.start()

    def _on_device_code_ready(self, code_resp: object) -> None:
        self._active_device_code = code_resp  # type: ignore[assignment]
        user_code = getattr(code_resp, "user_code", "")
        self.device_code_label.setText(str(user_code))
        self.device_code_panel.setVisible(True)
        self._on_device_status_update("Copy the code above, click 'Copy Code & Open GitHub', and approve access.")

    def _on_copy_device_code_and_open(self) -> None:
        if not self._active_device_code:
            return
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self._active_device_code.user_code)
        safe_open_external_url(self._active_device_code.verification_uri)

    def _on_cancel_device_flow(self) -> None:
        self._device_cancel_event.set()
        self.device_code_panel.setVisible(False)
        self._stop_worker()
        self._set_busy(False)
        t = get_current_tokens()
        self.status_label.setText("GitHub browser sign-in cancelled.")
        self.status_label.setStyleSheet(f"color: {t.text_muted};")
        self.status_label.setVisible(True)

    def _on_device_status_update(self, text: str) -> None:
        t = get_current_tokens()
        self.status_label.setText(text)
        self.status_label.setStyleSheet(f"color: {t.accent_text};")
        self.status_label.setVisible(True)

    def _on_device_flow_finished(self, success: bool, username: str, msg_or_method: str) -> None:
        self._stop_worker()
        self.device_code_panel.setVisible(False)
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
        self._device_cancel_event.set()
        if self._thread and self._thread.isRunning():
            self._thread.quit()
            self._thread.wait(2000)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._stop_worker()
        super().closeEvent(event)

    def reject(self) -> None:
        self._stop_worker()
        super().reject()
