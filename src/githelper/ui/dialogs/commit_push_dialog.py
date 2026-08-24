"""Commit & Push Preflight and Execution Dialog.

Provides preflight safety review, sensitive file warnings, non-blocking commit
and push execution, and clear success/failure states with GitHub navigation (Doc 06 §4).
"""

from __future__ import annotations

import webbrowser
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QThread, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from githelper.git_integration import git_client
from githelper.git_integration.errors import GitError

if TYPE_CHECKING:
    from pathlib import Path

    from githelper.git_integration.github_service import GitHubService


class CommitPushWorker(QObject):
    """Background worker thread for running git commit and push operations."""

    finished = Signal(bool, str, str)  # (success, commit_hash, error_message)
    progress_status = Signal(str)      # status message

    def __init__(
        self,
        repo_path: Path,
        message: str,
        files: list[str] | None = None,
    ) -> None:
        super().__init__()
        self.repo_path = repo_path
        self.message = message
        self.files = files

    def run(self) -> None:
        """Execute commit and push safely."""
        try:
            self.progress_status.emit("Creating local commit...")
            commit_hash = git_client.commit(
                self.repo_path,
                message=self.message,
                files=self.files,
                push_after=False,
            )

            self.progress_status.emit("Pushing to GitHub remote...")
            try:
                git_client.push(self.repo_path)
                self.finished.emit(True, commit_hash, "")
            except GitError as push_err:
                # Local commit succeeded, push failed
                self.finished.emit(False, commit_hash, str(push_err))
        except Exception as e:
            self.finished.emit(False, "", str(e))


class RetryPushWorker(QObject):
    """Background worker for retrying push only (without creating new commit)."""

    finished = Signal(bool, str)  # (success, error_message)

    def __init__(self, repo_path: Path) -> None:
        super().__init__()
        self.repo_path = repo_path

    def run(self) -> None:
        """Retry git push."""
        try:
            git_client.push(self.repo_path)
            self.finished.emit(True, "")
        except Exception as e:
            self.finished.emit(False, str(e))


class CommitPushDialog(QDialog):
    """One-click Commit & Push window with safety preflight review."""

    operation_completed = Signal(object, str, bool)  # (repo_path, commit_hash, pushed)
    reconnect_github_requested = Signal()

    def __init__(
        self,
        repo_path: Path,
        github_service: GitHubService | None = None,
        files: list[str] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.repo_path = repo_path
        self._github_service = github_service
        self._files = files
        self._created_commit_hash = ""

        self.setWindowTitle(f"Commit & Push — {repo_path.name}")
        self.resize(580, 520)

        self._thread: QThread | None = None
        self._worker: QObject | None = None

        self._setup_ui()
        self._run_preflight()

    def _setup_ui(self) -> None:
        """Build the preflight review interface."""
        self.main_layout = QVBoxLayout(self)
        self.main_layout.setSpacing(14)
        self.main_layout.setContentsMargins(20, 20, 20, 20)

        # Header Title
        self.title_label = QLabel("Ready to Commit & Push")
        title_font = QFont()
        title_font.setPointSize(14)
        title_font.setBold(True)
        self.title_label.setFont(title_font)
        self.main_layout.addWidget(self.title_label)

        # Content Card Frame
        self.card_frame = QFrame(self)
        self.card_frame.setObjectName("cardFrame")
        self.card_layout = QVBoxLayout(self.card_frame)
        self.card_layout.setSpacing(10)

        # Meta Info Row
        self.repo_info_label = QLabel(f"<b>Repository:</b> {self.repo_path.name}")
        self.branch_info_label = QLabel("<b>Branch:</b> <code>checking...</code>")
        self.remote_info_label = QLabel("<b>Remote:</b> <code>checking...</code>")
        self.changes_info_label = QLabel("<b>Changes:</b> Calculating...")

        self.card_layout.addWidget(self.repo_info_label)
        self.card_layout.addWidget(self.branch_info_label)
        self.card_layout.addWidget(self.remote_info_label)
        self.card_layout.addWidget(self.changes_info_label)

        self.main_layout.addWidget(self.card_frame)

        # Commit Message Entry
        self._msg_group = QGroupBox("Commit Message", self)
        msg_layout = QVBoxLayout(self._msg_group)
        self.message_input = QLineEdit(self)
        self.message_input.setPlaceholderText("Describe the changes made...")
        self.message_input.textChanged.connect(self._validate_input)
        msg_layout.addWidget(self.message_input)
        self.main_layout.addWidget(self._msg_group)

        # Safety Preflight Checks Group
        self.checks_group = QGroupBox("Safety Checks", self)
        self.checks_layout = QVBoxLayout(self.checks_group)
        self.checks_layout.setSpacing(6)
        self.main_layout.addWidget(self.checks_group)

        # Progress / Status Section
        self.progress_bar = QProgressBar(self)
        self.progress_bar.setRange(0, 0)  # Indeterminate
        self.progress_bar.setVisible(False)
        self.main_layout.addWidget(self.progress_bar)

        self.status_label = QLabel("", self)
        self.status_label.setWordWrap(True)
        self.status_label.setVisible(False)
        self.main_layout.addWidget(self.status_label)

        # Action Buttons
        self.button_layout = QHBoxLayout()
        self.cancel_button = QPushButton("Cancel", self)
        self.cancel_button.setObjectName("secondaryButton")
        self.cancel_button.clicked.connect(self.reject)
        self.button_layout.addWidget(self.cancel_button)

        self.button_layout.addStretch()

        self.commit_push_button = QPushButton("Commit & Push", self)
        self.commit_push_button.setEnabled(False)
        self.commit_push_button.clicked.connect(self._start_commit_and_push)
        self.button_layout.addWidget(self.commit_push_button)

        self.main_layout.addLayout(self.button_layout)

    def _run_preflight(self) -> None:
        """Run safety preflight checks."""
        self._preflight = git_client.perform_preflight(self.repo_path)

        # Update Meta Info
        self.branch_info_label.setText(f"<b>Branch:</b> <code>{self._preflight.branch}</code>")
        remote_display = self._preflight.remote_owner_repo or self._preflight.remote_url or "No remote configured"
        self.remote_info_label.setText(f"<b>Destination:</b> <code>{remote_display} → {self._preflight.branch}</code>")

        changes_txt = (
            f"<b>Changes:</b> {self._preflight.files_modified} modified, "
            f"{self._preflight.files_added} new, "
            f"{self._preflight.files_deleted} deleted"
        )
        if self._preflight.unpushed_count > 0:
            changes_txt += f" | <span style='color: #f59e0b;'>● {self._preflight.unpushed_count} unpushed commit(s)</span>"
        self.changes_info_label.setText(changes_txt)

        # Clear checks layout
        while self.checks_layout.count():
            item = self.checks_layout.takeAt(0)
            if item is not None:
                w = item.widget()
                if w is not None:
                    w.deleteLater()

        # Build Check Badges
        def add_check(text: str, ok: bool, warn: bool = False) -> None:
            icon = "✓" if ok else ("⚠" if warn else "✗")
            color = "#22c55e" if ok else ("#f59e0b" if warn else "#ef4444")
            lbl = QLabel(f"<span style='color: {color}; font-weight: bold;'>{icon}</span> {text}")
            self.checks_layout.addWidget(lbl)

        add_check("Git repository valid", self._preflight.is_valid_repo)
        add_check("Remote destination configured", bool(self._preflight.remote_url))
        add_check("No merge conflicts", not self._preflight.has_conflicts)
        add_check("No rebase / cherry-pick in progress", not self._preflight.in_rebase_or_merge)
        add_check("No force push (safe standard push only)", True)

        # Sensitive files warning
        if self._preflight.sensitive_warnings:
            files_str = ", ".join(self._preflight.sensitive_warnings[:3])
            if len(self._preflight.sensitive_warnings) > 3:
                files_str += f" (+{len(self._preflight.sensitive_warnings) - 3} more)"
            add_check(f"Potential sensitive file(s) detected: <b>{files_str}</b>", False, warn=True)

        if self._preflight.large_file_warnings:
            files_str = ", ".join(self._preflight.large_file_warnings[:2])
            add_check(f"Large file(s) (>10MB): <b>{files_str}</b>", False, warn=True)

        if not self._preflight.is_ready:
            err_lbl = QLabel(
                f"<span style='color: #ef4444;'><b>Blocked:</b> {self._preflight.blocker_reason}</span>"
            )
            err_lbl.setWordWrap(True)
            self.checks_layout.addWidget(err_lbl)

        self._validate_input()

    def _validate_input(self) -> None:
        """Enable or disable the commit button based on message and preflight."""
        has_msg = bool(self.message_input.text().strip())
        is_ready = getattr(self, "_preflight", None) and self._preflight.is_ready
        has_changes = getattr(self, "_preflight", None) and (
            self._preflight.files_modified > 0
            or self._preflight.files_added > 0
            or self._preflight.files_deleted > 0
            or self._preflight.unpushed_count > 0
        )
        self.commit_push_button.setEnabled(bool(has_msg and is_ready and has_changes))

    def _start_commit_and_push(self) -> None:
        """Launch background worker for commit and push."""
        message = self.message_input.text().strip()
        if not message:
            return

        # Disable inputs
        self.message_input.setEnabled(False)
        self.commit_push_button.setEnabled(False)
        self.cancel_button.setEnabled(False)
        self.progress_bar.setVisible(True)
        self.status_label.setVisible(True)
        self.status_label.setText("Preparing commit...")

        # Worker thread
        self._thread = QThread(self)
        self._worker = CommitPushWorker(self.repo_path, message, files=self._files)
        self._worker.moveToThread(self._thread)

        self._thread.started.connect(self._worker.run)
        self._worker.progress_status.connect(self.status_label.setText)
        self._worker.finished.connect(self._handle_worker_finished)

        self._thread.start()

    def _handle_worker_finished(self, success: bool, commit_hash: str, error_msg: str) -> None:
        """Handle background commit & push completion."""
        if self._thread:
            self._thread.quit()
            self._thread.wait()

        self.progress_bar.setVisible(False)
        self._created_commit_hash = commit_hash

        if success:
            self._show_success_view(commit_hash)
            self.operation_completed.emit(self.repo_path, commit_hash, True)
        elif commit_hash:
            # Local commit succeeded, push failed
            self._show_push_failure_view(commit_hash, error_msg)
            self.operation_completed.emit(self.repo_path, commit_hash, False)
        else:
            # Commit failed completely
            self._show_commit_failure_view(error_msg)

    def _show_success_view(self, commit_hash: str) -> None:
        """Display clean push success screen with GitHub link."""
        self.title_label.setText("✓ Pushed Successfully")
        self.title_label.setStyleSheet("color: #22c55e;")

        self.checks_group.setVisible(False)
        self._msg_group.setVisible(False)

        short_sha = commit_hash[:7] if commit_hash else "HEAD"
        self.status_label.setText(
            f"<b>Commit:</b> <code>{short_sha}</code><br>"
            f"<b>Destination:</b> {self._preflight.remote_owner_repo} ({self._preflight.branch})<br><br>"
            "Your changes have been safely committed and pushed to GitHub."
        )

        # Update Buttons
        self.commit_push_button.setVisible(False)
        self.cancel_button.setText("Close")
        self.cancel_button.setEnabled(True)

        if self._preflight.is_github and self._preflight.remote_owner_repo:
            gh_btn = QPushButton("Open on GitHub", self)
            gh_btn.clicked.connect(lambda: self._open_github_commit(commit_hash))
            self.button_layout.insertWidget(1, gh_btn)

    def _show_push_failure_view(self, commit_hash: str, error_msg: str) -> None:
        """Display push failure screen with intact local commit confirmation."""
        self.title_label.setText("✗ Push Failed")
        self.title_label.setStyleSheet("color: #ef4444;")

        self.checks_group.setVisible(False)
        self._msg_group.setVisible(False)

        short_sha = commit_hash[:7] if commit_hash else "HEAD"
        self.status_label.setText(
            f"<span style='color: #22c55e;'>✓ Local commit created ({short_sha})</span><br>"
            "<span style='color: #ef4444;'>✗ GitHub push failed</span><br><br>"
            f"<b>Reason:</b><br><code>{error_msg}</code><br><br>"
            "Your work is safely preserved in your local Git repository."
        )

        # Action Buttons
        self.commit_push_button.setText("Retry Push")
        self.commit_push_button.setEnabled(True)
        self.commit_push_button.clicked.disconnect()
        self.commit_push_button.clicked.connect(self._retry_push)

        self.cancel_button.setText("Close")
        self.cancel_button.setEnabled(True)

        # If auth error, show Reconnect GitHub button
        if "auth" in error_msg.lower() or "permission" in error_msg.lower() or "denied" in error_msg.lower():
            reconnect_btn = QPushButton("Reconnect GitHub", self)
            reconnect_btn.setObjectName("secondaryButton")
            reconnect_btn.clicked.connect(self.reconnect_github_requested.emit)
            self.button_layout.insertWidget(0, reconnect_btn)

    def _show_commit_failure_view(self, error_msg: str) -> None:
        """Display commit failure error."""
        self.title_label.setText("✗ Commit Failed")
        self.title_label.setStyleSheet("color: #ef4444;")
        self.status_label.setText(f"<b>Error:</b><br><code>{error_msg}</code>")
        self.message_input.setEnabled(True)
        self.commit_push_button.setEnabled(True)
        self.cancel_button.setEnabled(True)

    def _retry_push(self) -> None:
        """Retry pushing the existing commit."""
        self.commit_push_button.setEnabled(False)
        self.cancel_button.setEnabled(False)
        self.progress_bar.setVisible(True)
        self.status_label.setText("Retrying push to GitHub...")

        self._thread = QThread(self)
        self._worker = RetryPushWorker(self.repo_path)
        self._worker.moveToThread(self._thread)

        self._thread.started.connect(self._worker.run)
        self._worker.finished.connect(self._handle_retry_finished)
        self._thread.start()

    def _handle_retry_finished(self, success: bool, error_msg: str) -> None:
        """Handle push retry completion."""
        if self._thread:
            self._thread.quit()
            self._thread.wait()

        self.progress_bar.setVisible(False)
        if success:
            self._show_success_view(self._created_commit_hash)
            self.operation_completed.emit(self.repo_path, self._created_commit_hash, True)
        else:
            self._show_push_failure_view(self._created_commit_hash, error_msg)

    def _open_github_commit(self, commit_hash: str) -> None:
        """Open web browser to commit on GitHub."""
        owner_repo = self._preflight.remote_owner_repo
        if owner_repo:
            url = f"https://github.com/{owner_repo}/commit/{commit_hash}"
            webbrowser.open(url)
