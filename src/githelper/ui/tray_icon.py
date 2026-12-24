"""System tray icon for GitHelper.

The persistent entry point to GitHelper (Doc 06 §3). Provides real-time status
indicators, quick-action menus, and direct access to independent sections (DR-001 - DR-008).
"""

from __future__ import annotations

import sys
from pathlib import Path as _Path
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QMenu, QSystemTrayIcon, QWidget

from githelper.domain.models import RepositoryRecord, RepoStatus

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


def create_tray_pixmap(color: QColor, dot_color: QColor | None = None, size: int = 32) -> QPixmap:
    """Create a bold 'H' tray icon pixmap with optional status dot."""
    from PySide6.QtCore import QRectF

    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

    # Rounded background square
    bg_path = QPainterPath()
    margin = size * 0.06
    radius = size * 0.25
    bg_path.addRoundedRect(QRectF(margin, margin, size - 2 * margin, size - 2 * margin), radius, radius)

    grad = QLinearGradient(0, 0, size, size)
    grad.setColorAt(0.0, QColor(14, 165, 233))   # Sky blue
    grad.setColorAt(1.0, QColor(2, 132, 199))     # Darker sky blue
    painter.fillPath(bg_path, QBrush(grad))

    # Bold "H" letter
    font = QFont("Segoe UI", int(size * 0.6))
    font.setBold(True)
    painter.setFont(font)
    painter.setPen(QPen(QColor(255, 255, 255)))
    painter.drawText(QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, "H")

    # Status dot in bottom-right corner
    if dot_color is not None:
        dot_pen = QPen(QColor(255, 255, 255), 1.5)
        painter.setPen(dot_pen)
        painter.setBrush(QBrush(dot_color))
        painter.drawEllipse(size - 11, size - 11, 9, 9)

    painter.end()
    return pixmap


def get_status_color(status: RepoStatus) -> QColor:
    """Return the indicator color corresponding to a RepoStatus."""
    if status == RepoStatus.IDLE:
        return QColor(34, 197, 94)    # Green
    elif status == RepoStatus.MONITORING:
        return QColor(245, 158, 11)   # Amber
    elif status == RepoStatus.RISK_DETECTED:
        return QColor(249, 115, 22)   # Orange
    elif status == RepoStatus.REMINDER:
        return QColor(239, 68, 68)    # Red
    elif status in (RepoStatus.COMMIT, RepoStatus.PUSH):
        return QColor(14, 165, 233)   # Blue
    elif status == RepoStatus.RECOVERY:
        return QColor(168, 85, 247)   # Purple
    return QColor(148, 163, 184)      # Slate Gray


class GitHelperTrayIcon(QSystemTrayIcon):
    """GitHelper persistent system tray icon with context menu."""

    open_main_requested = Signal()
    open_section_requested = Signal(str)        # section name e.g. "repositories", "reminders", "recovery", "settings"
    open_settings_requested = Signal()
    open_stable_requested = Signal(object)      # (repo_path: Path)
    open_compare_requested = Signal(object)     # (repo_path: Path)
    trigger_commit_requested = Signal(object)   # (repo_path: Path)
    push_requested = Signal(object)             # (repo_path: Path)
    check_recovery_requested = Signal()
    update_available_clicked = Signal()
    pause_toggled = Signal(bool)
    exit_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        """Initialize the tray icon and its context menu."""
        super().__init__(parent)

        self._repositories: list[RepositoryRecord] = []
        self._is_paused = False
        self._show_dot = True
        self._available_update_version: str | None = None
        self._toast_is_update = False

        self._menu = QMenu(parent)
        self.setContextMenu(self._menu)
        self.activated.connect(self._handle_activation)
        self.messageClicked.connect(self._on_message_clicked)

        self.update_tray_state()

    def show_toast_notification(
        self,
        title: str,
        message: str,
        icon: QSystemTrayIcon.MessageIcon = QSystemTrayIcon.MessageIcon.Information,
        msecs: int = 5000,
    ) -> None:
        """Display a native desktop notification banner in Windows Action Center."""
        self._toast_is_update = False
        self.showMessage(title, message, icon, msecs)

    def show_update_notification(self, version: str) -> None:
        """Show clickable notification prompting user about an available update."""
        clean_ver = version.lstrip("vV")
        self._toast_is_update = True
        self.showMessage(
            "GitHelper Update Available",
            f"GitHelper v{clean_ver} is available — click to update",
            QSystemTrayIcon.MessageIcon.Information,
            7000,
        )

    def set_available_update(self, version: str | None) -> None:
        """Expose an Update Available shortcut in the tray menu when a newer release exists."""
        self._available_update_version = version.lstrip("vV") if version else None
        self.update_tray_state()

    def set_repositories(self, repos: list[RepositoryRecord]) -> None:
        """Update the displayed list of repositories and rebuild the menu."""
        self._repositories = list(repos)
        self.update_tray_state()

    def set_monitoring_paused(self, paused: bool) -> None:
        """Update the paused state of monitoring."""
        self._is_paused = paused
        self.update_tray_state()

    def set_show_status_dot(self, show: bool) -> None:
        """Enable or disable the status indicator dot."""
        self._show_dot = show
        self.update_tray_state()

    def update_tray_state(self) -> None:
        """Recalculate aggregate status, icon, tooltip, and rebuild menu."""
        # 1. Determine aggregate highest-risk status
        highest_status = RepoStatus.IDLE
        if self._is_paused:
            dot_color = QColor(150, 150, 150)
            status_text = "Paused"
        elif not self._repositories:
            dot_color = None
            status_text = "No repositories configured"
        else:
            severity_order = [
                RepoStatus.RECOVERY,
                RepoStatus.REMINDER,
                RepoStatus.RISK_DETECTED,
                RepoStatus.COMMIT,
                RepoStatus.PUSH,
                RepoStatus.MONITORING,
                RepoStatus.IDLE,
            ]
            repo_statuses = {r.status for r in self._repositories}
            for s in severity_order:
                if s in repo_statuses:
                    highest_status = s
                    break

            dot_color = get_status_color(highest_status) if self._show_dot else None
            status_text = f"{len(self._repositories)} watched | Status: {highest_status.value.title()}"

        # 2. Update Icon
        icon = self._load_branded_icon(dot_color)
        self.setIcon(icon)
        self.setToolTip(f"GitHelper — {status_text}")

        # 3. Rebuild Context Menu
        self._rebuild_menu(highest_status)

    def _load_branded_icon(self, dot_color: QColor | None) -> QIcon:
        """Load the branded .ico/.png icon with an optional status dot overlay."""
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            res_dir = _Path(meipass) / "resources"
        else:
            res_dir = _Path(__file__).resolve().parent.parent.parent.parent / "resources"

        ico_path = res_dir / "icons" / "githelper.ico"
        png_path = res_dir / "icons" / "githelper.png"

        base_pixmap: QPixmap | None = None
        for p in (ico_path, png_path):
            if p.exists():
                pix = QPixmap(str(p))
                if not pix.isNull():
                    base_pixmap = pix.scaled(
                        32, 32,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                    break

        if base_pixmap is None:
            base_pixmap = create_tray_pixmap(QColor(14, 165, 233), dot_color)
            return QIcon(base_pixmap)

        if dot_color is not None:
            overlay = QPixmap(base_pixmap)
            painter = QPainter(overlay)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            size = overlay.width()
            dot_pen = QPen(QColor(255, 255, 255), 1.5)
            painter.setPen(dot_pen)
            painter.setBrush(QBrush(dot_color))
            painter.drawEllipse(size - 11, size - 11, 9, 9)
            painter.end()
            return QIcon(overlay)

        return QIcon(base_pixmap)

    def _rebuild_menu(self, current_status: RepoStatus) -> None:
        """Reconstruct clean, concise context menu actions."""
        self._menu.clear()

        # 1. Header Status Item
        status_label = "Paused" if self._is_paused else current_status.value.title()
        header_act = self._menu.addAction(f"GitHelper: ● {status_label}")
        header_act.setEnabled(False)

        if self._available_update_version:
            upd_act = self._menu.addAction(f"⬇ Update Available (v{self._available_update_version})...")
            upd_act.triggered.connect(self.update_available_clicked.emit)

        self._menu.addSeparator()

        # 2. Main Action: Open GitHelper
        open_act = self._menu.addAction("Open GitHelper")
        open_act.triggered.connect(self.open_main_requested.emit)

        # Primary Commit & Push Action
        first_repo_path = self._repositories[0].path if self._repositories else None
        commit_push_act = self._menu.addAction("Commit && Push...")
        if first_repo_path:
            commit_push_act.triggered.connect(self._create_callback(self.trigger_commit_requested.emit, first_repo_path))
        else:
            commit_push_act.setEnabled(False)

        self._menu.addSeparator()

        # 3. Top-Level Section Shortcuts
        repos_act = self._menu.addAction("📁 Repositories")
        repos_act.triggered.connect(lambda: self.open_section_requested.emit("repositories"))

        reminders_act = self._menu.addAction("🔔 Reminders")
        reminders_act.triggered.connect(lambda: self.open_section_requested.emit("reminders"))

        recovery_act = self._menu.addAction("🛡️ Recovery")
        recovery_act.triggered.connect(lambda: self.open_section_requested.emit("recovery"))

        settings_act = self._menu.addAction("⚙️ Settings")
        settings_act.triggered.connect(lambda: self.open_section_requested.emit("settings"))

        # Repositories Quick Submenu if multiple repos
        if len(self._repositories) > 1:
            repos_menu = self._menu.addMenu("Watched Repositories")
            for repo in self._repositories:
                r_submenu = repos_menu.addMenu(f"{repo.display_name} ({repo.status.value.title()})")
                c_act = r_submenu.addAction("Commit && Push...")
                c_act.triggered.connect(self._create_callback(self.trigger_commit_requested.emit, repo.path))
                p_act = r_submenu.addAction("Push Changes...")
                p_act.triggered.connect(self._create_callback(self.push_requested.emit, repo.path))

        self._menu.addSeparator()

        # 4. Monitoring Toggle
        pause_action = self._menu.addAction("Pause Monitoring")
        pause_action.setCheckable(True)
        pause_action.setChecked(self._is_paused)
        pause_action.triggered.connect(self.pause_toggled.emit)

        self._menu.addSeparator()

        # 5. Exit
        exit_action = self._menu.addAction("Quit")
        exit_action.triggered.connect(self.exit_requested.emit)

    def _create_callback(self, emit_func: Callable[[Path], None], path: Path) -> Callable[[], None]:
        """Helper to bind repo_path correctly in loop closures."""
        return lambda: emit_func(path)

    def _handle_activation(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        """Handle user clicking tray icon (left-click opens GitHelper)."""
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.open_main_requested.emit()

    def _on_message_clicked(self) -> None:
        """Open Update dialog when clicking an update toast, or MainWindow otherwise."""
        if self._toast_is_update:
            self._toast_is_update = False
            self.update_available_clicked.emit()
        else:
            self.open_main_requested.emit()
