"""Theme-aware modern pill ToggleSwitch widget."""

from __future__ import annotations

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
)
from PySide6.QtGui import QBrush, QColor, QKeyEvent, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QAbstractButton, QSizePolicy, QWidget

from githelper.ui.theme_manager import get_current_tokens, get_theme_notifier


class ToggleSwitch(QAbstractButton):
    """Modern pill-shaped toggle switch with smooth thumb animation and full keyboard support."""

    _TRACK_W = 40
    _TRACK_H = 22
    _THUMB_D = 16
    _GAP = 10

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        if text:
            self.setText(text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

        self._thumb_pos: float = 0.0
        self._anim = QPropertyAnimation(self, b"thumb_position", self)
        self._anim.setDuration(120)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self.toggled.connect(self._on_toggled)
        get_theme_notifier().theme_changed.connect(self._on_theme_changed)

    def _on_theme_changed(self, _tokens: object) -> None:
        self.update()

    def get_thumb_position(self) -> float:
        return self._thumb_pos

    def set_thumb_position(self, value: float) -> None:
        self._thumb_pos = float(value)
        self.update()

    thumb_position = Property(float, get_thumb_position, set_thumb_position)

    def _on_toggled(self, checked: bool) -> None:
        target = 1.0 if checked else 0.0
        if self.isVisible():
            self._anim.stop()
            self._anim.setStartValue(self._thumb_pos)
            self._anim.setEndValue(target)
            self._anim.start()
        else:
            self._thumb_pos = target
            self.update()

    def checkStateSet(self) -> None:
        super().checkStateSet()
        self._thumb_pos = 1.0 if self.isChecked() else 0.0
        self.update()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.toggle()
            event.accept()
            return
        super().keyPressEvent(event)

    def sizeHint(self) -> QSize:
        fm = self.fontMetrics()
        h = max(self._TRACK_H + 6, fm.height() + 6)
        if not self.text():
            return QSize(self._TRACK_W + 6, h)
        text_w = fm.horizontalAdvance(self.text())
        return QSize(self._TRACK_W + self._GAP + text_w + 10, h)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def paintEvent(self, event: QPaintEvent) -> None:
        _ = event
        t = get_current_tokens()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        y_off = (self.height() - self._TRACK_H) / 2.0
        x_off = 2.0
        track_rect = QRectF(x_off, y_off, self._TRACK_W, self._TRACK_H)
        radius = self._TRACK_H / 2.0

        checked = self.isChecked()
        enabled = self.isEnabled()

        if checked:
            track_bg = QColor(t.accent)
            track_border = QColor(t.border_focus if t.is_high_contrast else t.accent)
            thumb_col = QColor(t.toggle_thumb_on)
        else:
            track_bg = QColor(t.toggle_off_bg)
            track_border = QColor(t.toggle_off_border)
            thumb_col = QColor(t.toggle_thumb)

        if not enabled:
            track_bg.setAlpha(120)
            thumb_col.setAlpha(150)

        # Accessible keyboard focus ring
        if self.hasFocus():
            focus_rect = track_rect.adjusted(-2.0, -2.0, 2.0, 2.0)
            painter.setPen(QPen(QColor(t.border_focus), 1.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(focus_rect, radius + 2.0, radius + 2.0)

        border_w = max(1.5, float(t.border_width)) if t.is_high_contrast else 1.2
        painter.setPen(QPen(track_border, border_w))
        painter.setBrush(QBrush(track_bg))
        painter.drawRoundedRect(track_rect, radius, radius)

        # Sliding circular thumb
        margin = (self._TRACK_H - self._THUMB_D) / 2.0
        travel = self._TRACK_W - self._THUMB_D - 2.0 * margin
        thumb_x = x_off + margin + travel * self._thumb_pos
        thumb_y = y_off + margin
        thumb_rect = QRectF(thumb_x, thumb_y, self._THUMB_D, self._THUMB_D)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(thumb_col))
        painter.drawEllipse(thumb_rect)

        # Label text
        label = self.text()
        if label:
            text_color = QColor(t.text_primary if enabled else t.text_muted)
            painter.setPen(QPen(text_color))
            painter.setFont(self.font())
            text_x = int(x_off + self._TRACK_W + self._GAP)
            text_rect = QRectF(text_x, 0, max(0, self.width() - text_x), self.height())
            painter.drawText(
                text_rect,
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                label,
            )

        painter.end()
