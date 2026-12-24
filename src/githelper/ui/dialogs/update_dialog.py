"""Theme-aware Update Available dialog with verified SHA-256 download flow."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QThread, Signal
from PySide6.QtGui import QCloseEvent, QFont
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from githelper.common.constants import APP_VERSION
from githelper.core import updater
from githelper.ui.theme_manager import get_current_tokens

if TYPE_CHECKING:
    from pathlib import Path

    from githelper.core.updater import ReleaseInfo


class _UpdateDownloadWorker(QObject):
    """Background worker downloading release binary + SHA256SUMS.txt and verifying checksum."""

    finished = Signal(bool, object, str, str)  # (ok, path_or_none, mode, error_msg)

    def __init__(self, release: ReleaseInfo) -> None:
        super().__init__()
        self.release = release

    def run(self) -> None:
        try:
            ok, path_obj, mode, msg = updater.download_and_verify_release(self.release)
            self.finished.emit(ok, path_obj, mode, msg)
        except Exception as exc:
            self.finished.emit(False, None, "standalone", str(exc))


class UpdateAvailableDialog(QDialog):
    """Popup presenting release comparison, release notes, Update Now, Later, and Skip."""

    apply_verified_update_requested = Signal(object, object, str)  # (ReleaseInfo, Path, mode)
    skip_version_requested = Signal(str)  # normalized version string
    remind_later_requested = Signal()

    def __init__(self, release: ReleaseInfo, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.release = release
        self._thread: QThread | None = None
        self._worker: QObject | None = None

        self.setWindowTitle(f"GitHelper Update Available — v{release.version}")
        self.setMinimumWidth(520)
        self.resize(560, 390)
        self._setup_ui()
        self._apply_dialog_theme()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(10)

        self.title_label = QLabel("A New Version of GitHelper Is Available", self)
        t_font = QFont()
        t_font.setPointSize(13)
        t_font.setBold(True)
        self.title_label.setFont(t_font)
        layout.addWidget(self.title_label)

        self.version_pill = QLabel(
            f"Current: v{APP_VERSION}   →   Latest: v{self.release.version}",
            self,
        )
        layout.addWidget(self.version_pill)

        notes_lbl = QLabel("What's New:", self)
        notes_lbl.setStyleSheet("font-weight: 600;")
        layout.addWidget(notes_lbl)

        self.notes_view = QPlainTextEdit(self)
        self.notes_view.setReadOnly(True)
        self.notes_view.setMinimumHeight(140)
        self.notes_view.setPlainText(
            self.release.body
            or f"GitHelper v{self.release.version} includes fixes, upgrades, and security improvements."
        )
        layout.addWidget(self.notes_view, 1)

        self.progress_bar = QProgressBar(self)
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setFixedHeight(5)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setVisible(False)
        layout.addWidget(self.progress_bar)

        self.status_label = QLabel("", self)
        self.status_label.setWordWrap(True)
        self.status_label.setVisible(False)
        layout.addWidget(self.status_label)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        self.skip_btn = QPushButton("Skip This Version", self)
        self.skip_btn.setObjectName("secondaryButton")
        self.skip_btn.clicked.connect(self._on_skip_clicked)
        btn_row.addWidget(self.skip_btn)

        btn_row.addStretch()

        self.later_btn = QPushButton("Remind Me Later", self)
        self.later_btn.setObjectName("secondaryButton")
        self.later_btn.clicked.connect(self._on_later_clicked)
        btn_row.addWidget(self.later_btn)

        self.update_now_btn = QPushButton("Update Now", self)
        self.update_now_btn.setObjectName("primaryButton")
        self.update_now_btn.clicked.connect(self._on_update_now_clicked)
        btn_row.addWidget(self.update_now_btn)

        layout.addLayout(btn_row)

    def _apply_dialog_theme(self) -> None:
        t = get_current_tokens()
        self.setStyleSheet(f"QDialog {{ background-color: {t.bg_window}; color: {t.text_primary}; }}")
        self.title_label.setStyleSheet(f"color: {t.text_primary};")
        self.version_pill.setStyleSheet(
            f"background-color: {t.info_bg}; color: {t.accent_text}; "
            f"border: {t.border_width}px solid {t.border_focus}; "
            "border-radius: 5px; padding: 6px 10px; font-weight: 600;"
        )
        self.notes_view.setStyleSheet(
            f"background-color: {t.bg_card}; color: {t.text_secondary}; "
            f"border: {t.border_width}px solid {t.border}; border-radius: 6px; padding: 8px;"
        )

    def _set_busy(self, busy: bool, status: str = "") -> None:
        t = get_current_tokens()
        self.update_now_btn.setEnabled(not busy)
        self.later_btn.setEnabled(not busy)
        self.skip_btn.setEnabled(not busy)
        self.progress_bar.setVisible(busy)
        if status:
            self.status_label.setText(status)
            self.status_label.setStyleSheet(f"color: {t.accent_text};")
            self.status_label.setVisible(True)

    def _on_update_now_clicked(self) -> None:
        self._stop_worker()
        self._set_busy(True, "Downloading release package and verifying SHA-256 checksum...")

        self._thread = QThread(self)
        self._worker = _UpdateDownloadWorker(self.release)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.finished.connect(self._on_download_finished)
        self._thread.start()

    def _on_download_finished(
        self,
        ok: bool,
        verified_path: object,
        mode: str,
        error_msg: str,
    ) -> None:
        self._stop_worker()
        self._set_busy(False)
        t = get_current_tokens()

        if ok and verified_path is not None:
            path_typed: Path = verified_path  # type: ignore[assignment]
            self.status_label.setText("✓ Checksum verified! Applying update cleanly...")
            self.status_label.setStyleSheet(f"color: {t.success}; font-weight: 600;")
            self.status_label.setVisible(True)
            self.apply_verified_update_requested.emit(self.release, path_typed, mode)
            self.accept()
        else:
            self.status_label.setText(f"✗ Update aborted safely: {error_msg}")
            self.status_label.setStyleSheet(f"color: {t.danger}; font-weight: 500;")
            self.status_label.setVisible(True)

    def _on_later_clicked(self) -> None:
        self.remind_later_requested.emit()
        self.reject()

    def _on_skip_clicked(self) -> None:
        self.skip_version_requested.emit(self.release.version)
        self.reject()

    def _stop_worker(self) -> None:
        if self._thread and self._thread.isRunning():
            self._thread.quit()
            self._thread.wait(2000)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._stop_worker()
        super().closeEvent(event)

    def reject(self) -> None:
        self._stop_worker()
        super().reject()
