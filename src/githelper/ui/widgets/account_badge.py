"""Standalone Chrome/Google-style circular top-right Account / Profile badge widget."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPaintEvent, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from githelper.ui.theme_manager import get_current_tokens, get_theme_notifier

if TYPE_CHECKING:
    from githelper.git_integration.github_service import GitHubConnectionStatus


class AccountAvatarButton(QPushButton):
    """Circular top-right profile avatar button with non-clipping status dot."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._initial = ""
        self._connected = False
        self._has_issue = False
        self.setObjectName("accountAvatarButton")
        self.setFixedSize(44, 44)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFlat(True)
        self.setStyleSheet(
            "QPushButton#accountAvatarButton {"
            " border: none; background: transparent; padding: 0px;"
            " min-width: 44px; max-width: 44px; min-height: 44px; max-height: 44px; }"
        )
        self.setToolTip("Not connected")
        get_theme_notifier().theme_changed.connect(self._on_theme_changed)

    def sizeHint(self) -> QSize:
        return QSize(44, 44)

    def _on_theme_changed(self, _tokens: object) -> None:
        self.update()

    def set_status(self, status: GitHubConnectionStatus) -> None:
        """Update avatar initial/glyph, status dot color, and tooltip."""
        self._connected = status.is_connected
        self._has_issue = status.has_auth_issue

        if status.is_connected and status.username:
            self._initial = status.username[0].upper()
            self.setToolTip(f"@{status.username} ({status.auth_method})")
        elif status.has_auth_issue:
            self._initial = status.username[0].upper() if status.username else "!"
            self.setToolTip(f"GitHub auth issue: {status.message}")
        else:
            self._initial = ""
            self.setToolTip("Not connected")
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        """Paint circular profile icon (initial when connected, user glyph when disconnected) + dot."""
        _ = event
        t = get_current_tokens()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        # Keep circle cleanly inset so status dot never clips at widget edges
        circle_rect = QRectF(4.0, 4.0, 34.0, 34.0)

        if self._connected and not self._has_issue:
            bg = QColor(t.accent)
            border = QColor(t.border_focus)
            fg = QColor(t.accent_fg)
            dot_color = QColor(t.success)
        elif self._has_issue:
            bg = QColor(t.warning_bg)
            border = QColor(t.warning)
            fg = QColor(t.warning)
            dot_color = QColor(t.warning)
        else:
            bg = QColor(t.bg_card)
            border = QColor(t.border)
            fg = QColor(t.text_muted)
            dot_color = QColor("#94a3b8")

        if self.underMouse():
            bg = bg.lighter(115) if t.is_dark else bg.darker(106)

        border_w = max(1.5, float(t.border_width))
        painter.setPen(QPen(border, border_w))
        painter.setBrush(QBrush(bg))
        painter.drawEllipse(circle_rect)

        if self._initial:
            font = QFont("Segoe UI", 12)
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QPen(fg))
            painter.drawText(circle_rect, Qt.AlignmentFlag.AlignCenter, self._initial)
        else:
            # Draw neutral user silhouette glyph (head + shoulders)
            cx = circle_rect.center().x()
            cy = circle_rect.center().y()
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(fg))
            painter.drawEllipse(QRectF(cx - 4.2, cy - 7.5, 8.4, 8.4))
            shoulders = QPainterPath()
            shoulders.moveTo(cx - 8.0, cy + 7.5)
            shoulders.quadTo(cx, cy + 0.5, cx + 8.0, cy + 7.5)
            shoulders.lineTo(cx + 8.0, cy + 9.0)
            shoulders.lineTo(cx - 8.0, cy + 9.0)
            shoulders.closeSubpath()
            painter.drawPath(shoulders)

        # Clean bottom-right status dot inside bounds (44x44)
        dot_rect = QRectF(29.0, 29.0, 11.5, 11.5)
        painter.setPen(QPen(QColor(t.bg_card), 2.0))
        painter.setBrush(QBrush(dot_color))
        painter.drawEllipse(dot_rect)
        painter.end()


class AccountBadgeWidget(QWidget):
    """Standalone top-right account container with Chrome-style dropdown popover."""

    connect_requested = Signal()
    disconnect_requested = Signal()
    test_connection_requested = Signal()
    manage_account_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._status: GitHubConnectionStatus | None = None
        self.setFixedSize(44, 44)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.avatar_btn = AccountAvatarButton(self)
        self.avatar_btn.clicked.connect(self._open_dropdown)
        layout.addWidget(self.avatar_btn)

        self._menu = QMenu(self)
        self._menu.setMinimumWidth(275)

    def update_status(self, status: GitHubConnectionStatus) -> None:
        """Update displayed account status."""
        self._status = status
        self.avatar_btn.set_status(status)

    def _open_dropdown(self) -> None:
        """Open compact Chrome-style dropdown showing status, method, and actions."""
        self._menu.clear()
        t = get_current_tokens()

        card = QFrame(self._menu)
        card.setObjectName("accountPopoverCard")
        card.setStyleSheet(
            f"QFrame#accountPopoverCard {{ background-color: {t.bg_card}; border-radius: 6px; border: none; }}"
        )
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(12, 10, 12, 10)
        card_layout.setSpacing(7)

        status = self._status
        is_connected = bool(status and status.is_connected)
        has_issue = bool(status and status.has_auth_issue)

        if is_connected and not has_issue and status is not None:
            state_txt = "● Connected"
            state_col = t.success
            user_txt = f"@{status.username}" if status.username else "Authenticated"
            method_txt = status.auth_method
        elif has_issue and status is not None:
            state_txt = "● Auth Issue"
            state_col = t.warning
            user_txt = f"@{status.username}" if status.username else "Token invalid or expired"
            method_txt = status.auth_method
        else:
            state_txt = "● Not connected"
            state_col = t.text_muted
            user_txt = "No GitHub account connected"
            method_txt = "None"

        pill_lbl = QLabel(state_txt, card)
        pill_lbl.setStyleSheet(f"color: {state_col}; font-weight: bold; font-size: 12px;")
        card_layout.addWidget(pill_lbl)

        user_lbl = QLabel(f"<b>{user_txt}</b>", card)
        user_lbl.setStyleSheet(f"color: {t.text_primary}; font-size: 13px;")
        card_layout.addWidget(user_lbl)

        method_lbl = QLabel(f"Method: {method_txt}", card)
        method_lbl.setStyleSheet(f"color: {t.text_muted}; font-size: 11px;")
        card_layout.addWidget(method_lbl)

        sep = QFrame(card)
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"background-color: {t.border}; max-height: 1px;")
        card_layout.addWidget(sep)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)

        if is_connected:
            test_btn = QPushButton("Test Connection", card)
            test_btn.setObjectName("secondaryButton")
            test_btn.clicked.connect(self._on_test_clicked)
            btn_row.addWidget(test_btn)

            disc_btn = QPushButton("Disconnect", card)
            disc_btn.setObjectName("dangerButton")
            disc_btn.clicked.connect(self._on_disconnect_clicked)
            btn_row.addWidget(disc_btn)
        else:
            conn_btn = QPushButton("Connect GitHub", card)
            conn_btn.setObjectName("primaryButton")
            conn_btn.clicked.connect(self._on_connect_clicked)
            btn_row.addWidget(conn_btn)

        card_layout.addLayout(btn_row)

        acct_btn = QPushButton("Account Settings", card)
        acct_btn.setObjectName("secondaryButton")
        acct_btn.clicked.connect(self._on_manage_clicked)
        card_layout.addWidget(acct_btn)

        w_action = QWidgetAction(self._menu)
        w_action.setDefaultWidget(card)
        self._menu.addAction(w_action)

        pos = self.avatar_btn.mapToGlobal(
            QPoint(self.avatar_btn.width() - 275, self.avatar_btn.height() + 4)
        )
        self._menu.exec(pos)

    def _on_connect_clicked(self) -> None:
        self._menu.close()
        self.connect_requested.emit()

    def _on_disconnect_clicked(self) -> None:
        self._menu.close()
        self.disconnect_requested.emit()

    def _on_test_clicked(self) -> None:
        self._menu.close()
        self.test_connection_requested.emit()

    def _on_manage_clicked(self) -> None:
        self._menu.close()
        self.manage_account_requested.emit()
