"""Commit & Push Preflight and Execution Dialog with Self-Healing Recovery.

Provides preflight safety review, sensitive file warnings, non-blocking commit
and push execution, full redacted technical stderr details, and 1-click guided
recovery actions for real-world Windows Git errors.
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QThread, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from githelper.common.security import safe_open_external_url
from githelper.diagnostics.log_config import redact_secrets
from githelper.git_integration import git_client
from githelper.git_integration.errors import (
    GitAuthError,
    GitError,
    GitFailureDiagnosis,
    GitNonFastForwardError,
    GitPermissionError,
)
from githelper.ui.theme_manager import get_current_tokens

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from githelper.git_integration.github_service import GitHubService


def _clear_layout(layout: QHBoxLayout | QVBoxLayout) -> None:
    """Safely remove and delete all child widgets/items from a layout."""
    while layout.count():
        item = layout.takeAt(0)
        if item is not None:
            w = item.widget()
            if w is not None:
                w.deleteLater()


def exclude_file_from_selection(
    files: list[str] | None,
    all_changed: list[str],
    locked_target: str,
) -> list[str]:
    """Return updated selected file list excluding `locked_target` (case/slash normalized)."""
    base = list(files) if files is not None else list(all_changed)
    norm_target = git_client.normalize_repo_relative_path(locked_target).lower()
    if not norm_target:
        return base
    return [
        fp
        for fp in base
        if git_client.normalize_repo_relative_path(fp).lower() != norm_target
    ]


def exclude_subfolder_from_selection(
    files: list[str] | None,
    all_changed: list[str],
    subfolder: str,
) -> list[str]:
    """Return updated selected file list excluding an embedded `.git` subfolder."""
    base = list(files) if files is not None else list(all_changed)
    norm_sub = git_client.normalize_repo_relative_path(subfolder).rstrip("/").lower()
    if not norm_sub:
        return base
    prefix = f"{norm_sub}/"
    result: list[str] = []
    for fp in base:
        norm_fp = git_client.normalize_repo_relative_path(fp).rstrip("/").lower()
        if norm_fp == norm_sub or norm_fp.startswith(prefix):
            continue
        result.append(fp)
    return result


def build_error_panel(
    parent: QWidget,
) -> tuple[QFrame, QLabel, QHBoxLayout, QPlainTextEdit, QPushButton]:
    """Create the reusable structured Git error + redacted stderr + recovery box."""
    t = get_current_tokens()
    panel = QFrame(parent)
    panel.setObjectName("cardFrame")
    panel.setStyleSheet(
        f"QFrame#cardFrame {{ background-color: {t.bg_card}; "
        f"border: {t.border_width}px solid {t.danger}; border-radius: 8px; }}"
    )
    layout = QVBoxLayout(panel)
    layout.setContentsMargins(12, 10, 12, 10)
    layout.setSpacing(8)

    headline = QLabel("", panel)
    headline.setWordWrap(True)
    headline.setStyleSheet(f"color: {t.text_primary}; font-weight: 600;")
    layout.addWidget(headline)

    recovery_row = QHBoxLayout()
    recovery_row.setSpacing(8)
    layout.addLayout(recovery_row)

    details_header = QHBoxLayout()
    details_lbl = QLabel("Technical Details (redacted Git output):", panel)
    details_lbl.setStyleSheet(f"color: {t.text_muted}; font-size: 11px;")
    details_header.addWidget(details_lbl, 1)

    copy_btn = QPushButton("Copy Error Details", panel)
    copy_btn.setObjectName("secondaryButton")
    copy_btn.setFixedHeight(24)
    details_header.addWidget(copy_btn)
    layout.addLayout(details_header)

    details_edit = QPlainTextEdit(panel)
    details_edit.setReadOnly(True)
    details_edit.setMaximumHeight(110)
    details_edit.setMinimumHeight(70)
    details_edit.setStyleSheet(
        f"QPlainTextEdit {{ background-color: {t.bg_surface}; color: {t.text_secondary}; "
        f"border: 1px solid {t.border}; border-radius: 5px; "
        f"font-family: Consolas, monospace; font-size: 11px; padding: 4px; }}"
    )
    layout.addWidget(details_edit)

    def _copy() -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(details_edit.toPlainText())
            copy_btn.setText("Copied ✓")

    copy_btn.clicked.connect(_copy)
    return panel, headline, recovery_row, details_edit, copy_btn


class GitErrorRecoveryDialog(QDialog):
    """Guided error dialog for inline Commit/Pull/Push failures with full redacted stderr."""

    def __init__(
        self,
        title: str,
        diagnosis: GitFailureDiagnosis,
        repo_path: Path,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.diagnosis = diagnosis
        self.repo_path = repo_path
        self.chosen_action: str = ""
        self.setWindowTitle(title)
        self.resize(580, 340)

        t = get_current_tokens()
        self.setStyleSheet(f"QDialog {{ background-color: {t.bg_window}; color: {t.text_primary}; }}")

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        hdr = QLabel(title, self)
        hfont = QFont()
        hfont.setPointSize(13)
        hfont.setBold(True)
        hdr.setFont(hfont)
        hdr.setStyleSheet(f"color: {t.danger};")
        root.addWidget(hdr)

        panel, headline, rec_row, details_edit, _copy_btn = build_error_panel(self)
        headline.setText(diagnosis.headline)
        details_edit.setPlainText(redact_secrets(diagnosis.details))

        def _choose(action_name: str) -> None:
            self.chosen_action = action_name
            self.accept()

        self._populate_buttons(rec_row, diagnosis, _choose)
        root.addWidget(panel)

        bottom = QHBoxLayout()
        bottom.addStretch()
        close_btn = QPushButton("Close", self)
        close_btn.setObjectName("secondaryButton")
        close_btn.clicked.connect(self.reject)
        bottom.addWidget(close_btn)
        root.addLayout(bottom)

    @staticmethod
    def _populate_buttons(
        row: QHBoxLayout,
        diagnosis: GitFailureDiagnosis,
        handler: Callable[[str], None],
    ) -> None:
        kind = diagnosis.kind
        if kind == "locked_file":
            b1 = QPushButton("Skip Locked File && Commit Rest")
            b1.setObjectName("primaryButton")
            b1.clicked.connect(lambda: handler("skip_locked"))
            row.addWidget(b1)
            b2 = QPushButton("Retry")
            b2.setObjectName("secondaryButton")
            b2.clicked.connect(lambda: handler("retry"))
            row.addWidget(b2)
        elif kind == "dubious_ownership":
            b1 = QPushButton("Trust This Folder && Retry")
            b1.setObjectName("primaryButton")
            b1.clicked.connect(lambda: handler("trust_folder"))
            row.addWidget(b1)
        elif kind == "stale_index_lock":
            if diagnosis.can_clear_stale_lock:
                b1 = QPushButton("Clear Stale Lock && Retry")
                b1.setObjectName("primaryButton")
                b1.clicked.connect(lambda: handler("clear_lock"))
                row.addWidget(b1)
            else:
                b2 = QPushButton("Retry")
                b2.setObjectName("secondaryButton")
                b2.clicked.connect(lambda: handler("retry"))
                row.addWidget(b2)
        elif kind == "embedded_git":
            b1 = QPushButton("Exclude Subfolder && Commit Rest")
            b1.setObjectName("primaryButton")
            b1.clicked.connect(lambda: handler("exclude_subfolder"))
            row.addWidget(b1)
        elif kind in ("workflow_scope", "auth", "permission_denied"):
            b1 = QPushButton("Reconnect GitHub")
            b1.setObjectName("secondaryButton")
            b1.clicked.connect(lambda: handler("reconnect"))
            row.addWidget(b1)
            b2 = QPushButton("Retry")
            b2.setObjectName("primaryButton")
            b2.clicked.connect(lambda: handler("retry"))
            row.addWidget(b2)
        elif kind == "non_fast_forward":
            b1 = QPushButton("Update / Pull && Retry Push")
            b1.setObjectName("primaryButton")
            b1.clicked.connect(lambda: handler("pull_retry"))
            row.addWidget(b1)
        else:
            b1 = QPushButton("Retry")
            b1.setObjectName("secondaryButton")
            b1.clicked.connect(lambda: handler("retry"))
            row.addWidget(b1)
        row.addStretch()


class CommitPushWorker(QObject):
    """Background worker thread for running git commit and push operations."""

    finished = Signal(bool, str, str)  # (success, commit_hash, error_message)
    progress_status = Signal(str)

    def __init__(
        self,
        repo_path: Path,
        message: str,
        files: list[str] | None = None,
        version_tag: str = "",
        author_name: str = "",
        author_email: str = "",
        github_user_id: int | None = None,
    ) -> None:
        super().__init__()
        self.repo_path = repo_path
        self.message = message
        self.files = files
        self.version_tag = version_tag.strip()
        self.author_name = author_name.strip()
        self.author_email = author_email.strip()
        self.github_user_id = github_user_id
        self.last_error_type: str = ""
        self.last_exception: BaseException | None = None

    def run(self) -> None:
        """Execute commit and push safely."""
        self.last_error_type = ""
        self.last_exception = None
        try:
            self.progress_status.emit("Creating local commit...")
            commit_hash = git_client.commit(
                self.repo_path,
                message=self.message,
                files=self.files,
                push_after=False,
                author_name=self.author_name,
                author_email=self.author_email,
                github_user_id=self.github_user_id,
            )

            if self.version_tag:
                self.progress_status.emit(f"Creating version tag {self.version_tag}...")
                git_client.create_tag(
                    self.repo_path,
                    tag_name=self.version_tag,
                    commit_hash=commit_hash,
                    push_tag=False,
                )

            self.progress_status.emit("Pushing to GitHub remote...")
            try:
                git_client.push(self.repo_path)
                if self.version_tag and git_client.has_remote(self.repo_path, "origin"):
                    res = git_client._run_git(
                        self.repo_path,
                        ["push", "origin", "--", self.version_tag],
                        check_repo=True,
                        timeout=30.0,
                    )
                    git_client._handle_git_error(res, f"git push origin {self.version_tag}", repo_path=self.repo_path)
                self.finished.emit(True, commit_hash, "")
            except GitNonFastForwardError as nff_err:
                self.last_error_type = "non_fast_forward"
                self.last_exception = nff_err
                self.finished.emit(False, commit_hash, redact_secrets(str(nff_err)))
            except GitPermissionError as perm_err:
                self.last_error_type = "permission_denied"
                self.last_exception = perm_err
                self.finished.emit(False, commit_hash, redact_secrets(str(perm_err)))
            except GitAuthError as auth_err:
                self.last_error_type = "auth"
                self.last_exception = auth_err
                self.finished.emit(False, commit_hash, redact_secrets(str(auth_err)))
            except GitError as push_err:
                self.last_error_type = "git_error"
                self.last_exception = push_err
                self.finished.emit(False, commit_hash, redact_secrets(str(push_err)))
        except Exception as e:
            self.last_error_type = "exception"
            self.last_exception = e
            self.finished.emit(False, "", redact_secrets(str(e)))


class RetryPushWorker(QObject):
    """Background worker for retrying push only (without creating a duplicate commit)."""

    finished = Signal(bool, str)

    def __init__(self, repo_path: Path) -> None:
        super().__init__()
        self.repo_path = repo_path
        self.last_error_type: str = ""
        self.last_exception: BaseException | None = None

    def run(self) -> None:
        """Retry git push for existing local commits."""
        self.last_error_type = ""
        self.last_exception = None
        try:
            git_client.push(self.repo_path)
            self.finished.emit(True, "")
        except GitNonFastForwardError as nff_err:
            self.last_error_type = "non_fast_forward"
            self.last_exception = nff_err
            self.finished.emit(False, redact_secrets(str(nff_err)))
        except GitPermissionError as perm_err:
            self.last_error_type = "permission_denied"
            self.last_exception = perm_err
            self.finished.emit(False, redact_secrets(str(perm_err)))
        except GitAuthError as auth_err:
            self.last_error_type = "auth"
            self.last_exception = auth_err
            self.finished.emit(False, redact_secrets(str(auth_err)))
        except Exception as e:
            self.last_error_type = "git_error"
            self.last_exception = e
            self.finished.emit(False, redact_secrets(str(e)))


class NonGitPushWorker(QObject):
    """Background worker for staging and pushing non-Git source files via managed workspace."""

    finished = Signal(bool, str, str)
    progress_status = Signal(str)

    def __init__(
        self,
        source_path: Path,
        selected_files: list[str],
        remote_url: str,
        message: str,
        workspace_id: str = "",
        branch: str = "main",
        author_name: str = "",
        author_email: str = "",
    ) -> None:
        super().__init__()
        self.source_path = source_path
        self.selected_files = selected_files
        self.remote_url = remote_url
        self.message = message
        self.workspace_id = workspace_id
        self.branch = branch
        self.author_name = author_name.strip()
        self.author_email = author_email.strip()

    def run(self) -> None:
        """Execute non-Git source staging and push."""
        try:
            self.progress_status.emit("Preparing staging workspace...")
            from githelper.git_integration import workspace_service

            self.progress_status.emit("Copying selected files & committing...")
            ok, sha, err = workspace_service.stage_and_push_non_git_source(
                source_path=self.source_path,
                selected_relative_files=self.selected_files,
                remote_url=self.remote_url,
                commit_message=self.message,
                workspace_id=self.workspace_id,
                branch=self.branch,
                author_name=self.author_name,
                author_email=self.author_email,
            )
            self.finished.emit(ok, sha, redact_secrets(err))
        except Exception as e:
            self.finished.emit(False, "", redact_secrets(str(e)))


class UpdatePullWorker(QObject):
    """Background worker for safely fetching and pulling (`--rebase --autostash`)."""

    finished = Signal(bool, str)

    def __init__(self, repo_path: Path, remote: str = "origin", push_after: bool = False) -> None:
        super().__init__()
        self.repo_path = repo_path
        self.remote = remote
        self.push_after = push_after
        self.last_exception: BaseException | None = None

    def run(self) -> None:
        self.last_exception = None
        try:
            _ok, msg = git_client.pull_update(self.repo_path, remote=self.remote)
            if self.push_after:
                git_client.push(self.repo_path, remote=self.remote)
                msg = f"{msg} Pushed pending commits to '{self.remote}'."
            self.finished.emit(True, msg)
        except Exception as exc:
            self.last_exception = exc
            self.finished.emit(False, redact_secrets(str(exc)))


class ForkAndPushWorker(QObject):
    """Forks an external GitHub repo, swaps `origin` -> `upstream`, sets new `origin`, and pushes."""

    finished = Signal(bool, str, str, str)
    progress_status = Signal(str)

    def __init__(
        self,
        repo_path: Path,
        github_service: GitHubService,
        owner: str,
        repo_name: str,
        commit_message: str = "",
        selected_files: list[str] | None = None,
        version_tag: str = "",
        author_name: str = "",
        author_email: str = "",
        github_user_id: int | None = None,
    ) -> None:
        super().__init__()
        self.repo_path = repo_path
        self.github_service = github_service
        self.owner = owner
        self.repo_name = repo_name
        self.commit_message = commit_message.strip()
        self.selected_files = selected_files
        self.version_tag = version_tag.strip()
        self.author_name = author_name.strip()
        self.author_email = author_email.strip()
        self.github_user_id = github_user_id

    def run(self) -> None:
        sha = ""
        try:
            if self.commit_message and self.selected_files:
                self.progress_status.emit("Creating local commit...")
                sha = git_client.commit(
                    self.repo_path,
                    message=self.commit_message,
                    files=self.selected_files,
                    push_after=False,
                    author_name=self.author_name,
                    author_email=self.author_email,
                    github_user_id=self.github_user_id,
                )
                if self.version_tag:
                    git_client.create_tag(
                        self.repo_path,
                        tag_name=self.version_tag,
                        commit_hash=sha,
                        push_tag=False,
                    )

            self.progress_status.emit(f"Forking {self.owner}/{self.repo_name} to your GitHub account...")
            ok, meta, err = self.github_service.fork_repository(self.owner, self.repo_name)
            if not ok or meta is None or not meta.clone_url:
                self.finished.emit(False, "", sha, err or "Failed to create fork on GitHub.")
                return

            self.progress_status.emit("Updating git remotes (origin -> upstream)...")
            if git_client.has_remote(self.repo_path, "origin"):
                if not git_client.has_remote(self.repo_path, "upstream"):
                    git_client.rename_remote(self.repo_path, "origin", "upstream")
                else:
                    old_origin_url = git_client.get_remote_url(self.repo_path, "origin")
                    if old_origin_url:
                        git_client.set_or_add_remote(
                            self.repo_path, old_origin_url, "upstream", allow_overwrite=True
                        )
            git_client.set_or_add_remote(self.repo_path, meta.clone_url, "origin", allow_overwrite=True)

            self.progress_status.emit(f"Pushing to your fork ({meta.full_name})...")
            git_client.push(self.repo_path, remote="origin")
            if self.version_tag:
                res = git_client._run_git(
                    self.repo_path,
                    ["push", "origin", "--", self.version_tag],
                    check_repo=True,
                    timeout=30.0,
                )
                git_client._handle_git_error(res, f"git push origin {self.version_tag}", repo_path=self.repo_path)

            self.finished.emit(
                True,
                meta.clone_url,
                sha,
                f"Forked to {meta.full_name} and pushed cleanly.",
            )
        except Exception as exc:
            self.finished.emit(False, "", sha, redact_secrets(str(exc)))


class SyncForkWorker(QObject):
    """Syncs a forked repository with its parent via GitHub API and/or local upstream remote."""

    finished = Signal(bool, str)

    def __init__(
        self,
        repo_path: Path,
        github_service: GitHubService,
        owner: str,
        repo_name: str,
        branch: str,
    ) -> None:
        super().__init__()
        self.repo_path = repo_path
        self.github_service = github_service
        self.owner = owner
        self.repo_name = repo_name
        self.branch = branch

    def run(self) -> None:
        try:
            api_msg = ""
            if self.owner and self.repo_name:
                ok_api, msg_api = self.github_service.sync_fork_upstream(
                    self.owner, self.repo_name, self.branch
                )
                if ok_api:
                    api_msg = msg_api
                    _ok, pull_msg = git_client.pull_update(
                        self.repo_path, remote="origin", branch=self.branch
                    )
                    self.finished.emit(True, f"{api_msg} ({pull_msg})")
                    return

            if git_client.has_remote(self.repo_path, "upstream"):
                _ok, msg = git_client.sync_upstream_branch_locally(
                    self.repo_path, branch=self.branch
                )
                self.finished.emit(True, msg)
                return

            self.finished.emit(False, api_msg or "Could not sync fork with upstream.")
        except Exception as exc:
            self.finished.emit(False, redact_secrets(str(exc)))


class PublishRepoWorker(QObject):
    """1-click Publish to GitHub: create GitHub repo -> git init (if needed) -> origin -> commit & push."""

    finished = Signal(bool, str, str, str)
    progress_status = Signal(str)

    def __init__(
        self,
        repo_path: Path,
        github_service: GitHubService,
        repo_name: str,
        private: bool,
        description: str,
        commit_message: str,
        selected_files: list[str],
        author_name: str = "",
        author_email: str = "",
        github_user_id: int | None = None,
    ) -> None:
        super().__init__()
        self.repo_path = repo_path
        self.github_service = github_service
        self.repo_name = repo_name.strip()
        self.private = private
        self.description = description.strip()
        self.commit_message = commit_message.strip() or "Initial commit"
        self.selected_files = selected_files
        self.author_name = author_name.strip()
        self.author_email = author_email.strip()
        self.github_user_id = github_user_id

    def run(self) -> None:
        sha = ""
        try:
            self.progress_status.emit(f"Creating '{self.repo_name}' on GitHub...")
            ok, summary, err = self.github_service.create_repository(
                self.repo_name,
                private=self.private,
                description=self.description,
            )
            if not ok or summary is None:
                self.finished.emit(False, "", "", err or "Could not create repository on GitHub.")
                return

            if not git_client.is_git_repository(self.repo_path):
                self.progress_status.emit("Initializing local Git repository...")
                git_client.initialize_repository(
                    self.repo_path, default_branch="main", create_gitignore=True
                )

            git_client.set_or_add_remote(
                self.repo_path, summary.clone_url, remote_name="origin", allow_overwrite=True
            )

            changes = git_client.get_changed_files(self.repo_path)
            if changes:
                self.progress_status.emit("Committing project files...")
                files_to_stage = [fp for _, fp in changes if not self.selected_files or fp in self.selected_files]
                if not files_to_stage:
                    files_to_stage = [fp for _, fp in changes]
                sha = git_client.commit(
                    self.repo_path,
                    message=self.commit_message,
                    files=files_to_stage,
                    push_after=False,
                    author_name=self.author_name,
                    author_email=self.author_email,
                    github_user_id=self.github_user_id,
                )

            unpushed = git_client.get_unpushed_count(self.repo_path)
            if sha or unpushed > 0:
                self.progress_status.emit(f"Pushing to {summary.full_name}...")
                git_client.push(self.repo_path, remote="origin")

            self.finished.emit(
                True,
                summary.clone_url,
                sha,
                f"Published to {summary.full_name}.",
            )
        except Exception as exc:
            self.finished.emit(False, "", sha, redact_secrets(str(exc)))


class CommitPushDialog(QDialog):
    """One-click Commit & Push window with safety preflight review and guided recovery."""

    operation_completed = Signal(object, str, bool)  # (repo_path, commit_hash, pushed)
    reconnect_github_requested = Signal()

    def __init__(
        self,
        repo_path: Path,
        github_service: GitHubService | None = None,
        files: list[str] | None = None,
        version_tag: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.repo_path = repo_path
        self._github_service = github_service
        self._files = list(files) if files is not None else None
        self._initial_tag = version_tag
        self._created_commit_hash = ""
        self._last_diagnosis: GitFailureDiagnosis | None = None

        self.setWindowTitle(f"Commit & Push — {repo_path.name}")
        self.resize(620, 620)

        self._thread: QThread | None = None
        self._worker: QObject | None = None

        self._setup_ui()
        self._run_preflight()

    def _setup_ui(self) -> None:
        """Build the preflight review interface."""
        self.main_layout = QVBoxLayout(self)
        self.main_layout.setSpacing(12)
        self.main_layout.setContentsMargins(20, 18, 20, 18)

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
        self.card_layout.setSpacing(8)

        self.repo_info_label = QLabel(f"<b>Repository:</b> {self.repo_path.name}")
        self.branch_info_label = QLabel("<b>Branch:</b> <code>checking...</code>")
        self.remote_info_label = QLabel("<b>Destination:</b> <code>checking...</code>")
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

        tag_row = QHBoxLayout()
        tag_row.addWidget(QLabel("Optional Version Tag:", self))
        self.tag_input = QLineEdit(self)
        self.tag_input.setPlaceholderText("e.g. v1.1.2 or backup-2026-12-25 (optional)")
        if self._initial_tag:
            self.tag_input.setText(self._initial_tag)
        tag_row.addWidget(self.tag_input, 1)
        msg_layout.addLayout(tag_row)

        self.main_layout.addWidget(self._msg_group)

        # Safety Preflight Checks Group
        self.checks_group = QGroupBox("Safety Checks", self)
        self.checks_layout = QVBoxLayout(self.checks_group)
        self.checks_layout.setSpacing(6)
        self.main_layout.addWidget(self.checks_group)

        # Progress / Status Section
        self.progress_bar = QProgressBar(self)
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setVisible(False)
        self.main_layout.addWidget(self.progress_bar)

        self.status_label = QLabel("", self)
        self.status_label.setWordWrap(True)
        self.status_label.setVisible(False)
        self.main_layout.addWidget(self.status_label)

        # Structured Redacted Error & Guided Recovery Panel
        (
            self.error_panel,
            self.error_headline_label,
            self.error_recovery_row,
            self.error_details_edit,
            self.copy_error_btn,
        ) = build_error_panel(self)
        self.error_panel.setVisible(False)
        self.main_layout.addWidget(self.error_panel)

        # Action Buttons
        self.button_layout = QHBoxLayout()
        self.cancel_button = QPushButton("Cancel", self)
        self.cancel_button.setObjectName("secondaryButton")
        self.cancel_button.clicked.connect(self.reject)
        self.button_layout.addWidget(self.cancel_button)

        self.button_layout.addStretch()

        self.commit_push_button = QPushButton("Commit && Push", self)
        self.commit_push_button.setObjectName("primaryButton")
        self.commit_push_button.setEnabled(False)
        self.commit_push_button.clicked.connect(self._start_commit_and_push)
        self.button_layout.addWidget(self.commit_push_button)

        self.main_layout.addLayout(self.button_layout)

    def _run_preflight(self) -> None:
        """Run safety preflight checks."""
        self._preflight = git_client.perform_preflight(self.repo_path)

        self.branch_info_label.setText(f"<b>Branch:</b> <code>{self._preflight.branch}</code>")
        remote_display = self._preflight.remote_owner_repo or self._preflight.remote_url or "No remote configured"
        self.remote_info_label.setText(f"<b>Destination:</b> <code>{remote_display} → {self._preflight.branch}</code>")

        self._refresh_changes_summary_label()

        _clear_layout(self.checks_layout)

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

        if self._preflight.sensitive_warnings:
            files_str = ", ".join(self._preflight.sensitive_warnings[:3])
            if len(self._preflight.sensitive_warnings) > 3:
                files_str += f" (+{len(self._preflight.sensitive_warnings) - 3} more)"
            add_check(f"Potential sensitive file(s) detected: <b>{files_str}</b>", False, warn=True)

        if self._preflight.large_file_warnings:
            files_str = ", ".join(self._preflight.large_file_warnings[:2])
            add_check(f"Large file(s) (>50 MB): <b>{files_str}</b>", False, warn=True)

        if not self._preflight.is_ready:
            err_lbl = QLabel(
                f"<span style='color: #ef4444;'><b>Blocked:</b> {self._preflight.blocker_reason}</span>"
            )
            err_lbl.setWordWrap(True)
            self.checks_layout.addWidget(err_lbl)
            if "dubious ownership" in self._preflight.blocker_reason.lower():
                diag = git_client.diagnose_git_failure(
                    self._preflight.blocker_reason, repo_path=self.repo_path
                )
                self._show_diagnosis_panel(diag)

        self._validate_input()

    def _refresh_changes_summary_label(self) -> None:
        if self._files is not None:
            changes_txt = f"<b>Selected:</b> {len(self._files)} file(s) chosen for commit"
        else:
            changes_txt = (
                f"<b>Changes:</b> {self._preflight.files_modified} modified, "
                f"{self._preflight.files_added} new, "
                f"{self._preflight.files_deleted} deleted"
            )
        if self._preflight.unpushed_count > 0:
            changes_txt += (
                f" | <span style='color: #f59e0b;'>● {self._preflight.unpushed_count} "
                "unpushed commit(s)</span>"
            )
        self.changes_info_label.setText(changes_txt)

    def _validate_input(self) -> None:
        """Enable or disable the commit button based on message and preflight."""
        has_msg = bool(self.message_input.text().strip())
        is_ready = getattr(self, "_preflight", None) and self._preflight.is_ready
        has_files = (self._files is None) or len(self._files) > 0
        self.commit_push_button.setEnabled(bool(has_msg and is_ready and has_files))

    def _start_commit_and_push(self) -> None:
        """Launch background worker for commit and push."""
        message = self.message_input.text().strip()
        if not message:
            return

        self.error_panel.setVisible(False)
        self.title_label.setText("Saving to GitHub...")
        self.title_label.setStyleSheet("")
        self.message_input.setEnabled(False)
        self.commit_push_button.setEnabled(False)
        self.cancel_button.setEnabled(False)
        self.progress_bar.setVisible(True)
        self.status_label.setVisible(True)
        self.status_label.setText("Preparing commit...")

        author_name = ""
        author_email = ""
        github_user_id: int | None = None
        if self._github_service is not None:
            gh_status = self._github_service.get_connection_status()
            if gh_status.is_connected and gh_status.username:
                author_name = gh_status.username
                github_user_id = gh_status.user_id
                author_email = (
                    f"{github_user_id}+{gh_status.username}@users.noreply.github.com"
                    if github_user_id
                    else f"{gh_status.username}@users.noreply.github.com"
                )

        self._thread = QThread(self)
        self._worker = CommitPushWorker(
            self.repo_path,
            message,
            files=self._files,
            version_tag=self.tag_input.text().strip(),
            author_name=author_name,
            author_email=author_email,
            github_user_id=github_user_id,
        )
        self._worker.moveToThread(self._thread)

        self._thread.started.connect(self._worker.run)
        self._worker.progress_status.connect(self.status_label.setText)
        self._worker.finished.connect(self._handle_worker_finished)

        self._thread.start()

    def _handle_worker_finished(self, success: bool, commit_hash: str, error_msg: str) -> None:
        """Handle background commit & push completion."""
        last_exc = getattr(self._worker, "last_exception", None) if self._worker else None
        if self._thread:
            self._thread.quit()
            self._thread.wait()

        self.progress_bar.setVisible(False)
        self._created_commit_hash = commit_hash

        if success:
            self._show_success_view(commit_hash)
            self.operation_completed.emit(self.repo_path, commit_hash, True)
        elif commit_hash:
            self._show_push_failure_view(commit_hash, last_exc or error_msg)
            self.operation_completed.emit(self.repo_path, commit_hash, False)
        else:
            self._show_commit_failure_view(last_exc or error_msg)

    def _show_diagnosis_panel(self, diagnosis: GitFailureDiagnosis) -> None:
        """Render plain-English headline, recovery buttons, and full redacted stderr."""
        self._last_diagnosis = diagnosis
        self.error_headline_label.setText(diagnosis.headline)
        self.error_details_edit.setPlainText(redact_secrets(diagnosis.details))
        self.copy_error_btn.setText("Copy Error Details")

        _clear_layout(self.error_recovery_row)

        def _handle_action(action: str) -> None:
            if action == "trust_folder":
                try:
                    git_client.add_safe_directory(self.repo_path)
                except Exception as exc:
                    self._show_commit_failure_view(exc)
                    return
                self._run_preflight()
                if self._preflight.is_ready and self.message_input.text().strip():
                    self._start_commit_and_push()
            elif action == "clear_lock":
                try:
                    git_client.clear_stale_index_lock(self.repo_path)
                except Exception as exc:
                    self._show_commit_failure_view(exc)
                    return
                self._start_commit_and_push()
            elif action == "skip_locked":
                all_fps = [fp for _st, fp in git_client.get_changed_files(self.repo_path)]
                updated = exclude_file_from_selection(self._files, all_fps, diagnosis.target_path)
                if not updated:
                    self.error_headline_label.setText("No remaining files to commit after skipping the locked file.")
                    return
                self._files = updated
                self._refresh_changes_summary_label()
                self._start_commit_and_push()
            elif action == "exclude_subfolder":
                all_fps = [fp for _st, fp in git_client.get_changed_files(self.repo_path)]
                updated = exclude_subfolder_from_selection(self._files, all_fps, diagnosis.target_path)
                if not updated:
                    self.error_headline_label.setText(
                        "No remaining files to commit after excluding the embedded subfolder."
                    )
                    return
                self._files = updated
                self._refresh_changes_summary_label()
                self._start_commit_and_push()
            elif action == "reconnect":
                self._on_reconnect_clicked()
            elif action == "pull_retry":
                self._update_and_retry_push()
            elif action == "retry":
                if self._created_commit_hash:
                    self._retry_push()
                else:
                    self._start_commit_and_push()

        GitErrorRecoveryDialog._populate_buttons(self.error_recovery_row, diagnosis, _handle_action)
        self.error_panel.setVisible(True)

    def _show_success_view(self, commit_hash: str) -> None:
        """Display clean push success screen with GitHub link."""
        self.error_panel.setVisible(False)
        self.title_label.setText("✓ Pushed Successfully")
        self.title_label.setStyleSheet("color: #22c55e;")

        self.checks_group.setVisible(False)
        self._msg_group.setVisible(False)

        short_sha = commit_hash[:7] if commit_hash else "HEAD"
        self.status_label.setVisible(True)
        self.status_label.setText(
            f"<b>Commit:</b> <code>{short_sha}</code><br>"
            f"<b>Destination:</b> {self._preflight.remote_owner_repo or 'GitHub'} ({self._preflight.branch})<br><br>"
            "Your changes have been safely committed and pushed to GitHub."
        )

        self.commit_push_button.setVisible(False)
        self.cancel_button.setText("Close")
        self.cancel_button.setEnabled(True)

        if self._preflight.is_github and self._preflight.remote_owner_repo:
            gh_btn = QPushButton("Open on GitHub", self)
            gh_btn.clicked.connect(lambda: self._open_github_commit(commit_hash))
            self.button_layout.insertWidget(1, gh_btn)

    def _show_push_failure_view(self, commit_hash: str, error_obj: BaseException | str) -> None:
        """Display push failure screen with intact local commit confirmation and redacted stderr."""
        self.title_label.setText("✗ Push Failed")
        self.title_label.setStyleSheet("color: #ef4444;")

        self.checks_group.setVisible(False)
        self._msg_group.setVisible(False)

        diagnosis = git_client.diagnose_git_failure(error_obj, repo_path=self.repo_path)
        short_sha = commit_hash[:7] if commit_hash else "HEAD"
        self.status_label.setVisible(True)
        self.status_label.setText(
            f"<span style='color: #22c55e;'>✓ Local commit created (<code>{short_sha}</code>)</span><br>"
            "<span style='color: #ef4444;'>✗ GitHub push failed — your work stays safely saved locally.</span>"
        )
        self._show_diagnosis_panel(diagnosis)

        self.commit_push_button.setText("Retry Push")
        self.commit_push_button.setEnabled(True)
        with contextlib.suppress(Exception):
            self.commit_push_button.clicked.disconnect()
        self.commit_push_button.clicked.connect(self._retry_push)

        self.cancel_button.setText("Close")
        self.cancel_button.setEnabled(True)

    def _update_and_retry_push(self) -> None:
        """Pull remote updates safely with rebase/autostash, then retry push."""
        self.commit_push_button.setEnabled(False)
        self.cancel_button.setEnabled(False)
        self.progress_bar.setVisible(True)
        self.error_panel.setVisible(False)
        self.status_label.setVisible(True)
        self.status_label.setText("Pulling remote updates and retrying push...")

        self._thread = QThread(self)
        self._worker = UpdatePullWorker(self.repo_path, push_after=True)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.finished.connect(self._handle_retry_finished)
        self._thread.start()

    def _on_reconnect_clicked(self) -> None:
        self.reconnect_github_requested.emit()
        self.reject()

    def _show_commit_failure_view(self, error_obj: BaseException | str) -> None:
        """Display guided recovery options and full redacted stderr on commit/stage failure."""
        self.title_label.setText("✗ Commit Failed")
        self.title_label.setStyleSheet("color: #ef4444;")
        diagnosis = git_client.diagnose_git_failure(
            error_obj,
            repo_path=self.repo_path,
            selected_files=self._files or (),
        )
        self.status_label.setVisible(False)
        self._show_diagnosis_panel(diagnosis)

        self.message_input.setEnabled(True)
        self.commit_push_button.setText("Commit && Push")
        self.commit_push_button.setEnabled(bool(self.message_input.text().strip()))
        self.cancel_button.setEnabled(True)

    def _retry_push(self) -> None:
        """Retry pushing the existing commit."""
        self.commit_push_button.setEnabled(False)
        self.cancel_button.setEnabled(False)
        self.progress_bar.setVisible(True)
        self.error_panel.setVisible(False)
        self.status_label.setVisible(True)
        self.status_label.setText("Retrying push to GitHub...")

        self._thread = QThread(self)
        self._worker = RetryPushWorker(self.repo_path)
        self._worker.moveToThread(self._thread)

        self._thread.started.connect(self._worker.run)
        self._worker.finished.connect(self._handle_retry_finished)
        self._thread.start()

    def _handle_retry_finished(self, success: bool, error_msg: str) -> None:
        """Handle push retry completion."""
        last_exc = getattr(self._worker, "last_exception", None) if self._worker else None
        if self._thread:
            self._thread.quit()
            self._thread.wait()

        self.progress_bar.setVisible(False)
        if success:
            self._show_success_view(self._created_commit_hash)
            self.operation_completed.emit(self.repo_path, self._created_commit_hash, True)
        else:
            self._show_push_failure_view(self._created_commit_hash, last_exc or error_msg)

    def _open_github_commit(self, commit_hash: str) -> None:
        """Open web browser to commit on GitHub."""
        owner_repo = self._preflight.remote_owner_repo
        if owner_repo:
            if commit_hash:
                url = f"https://github.com/{owner_repo}/commit/{commit_hash}"
            else:
                url = f"https://github.com/{owner_repo}"
            safe_open_external_url(url)
