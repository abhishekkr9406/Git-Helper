"""Cross-module event definitions and event bus.

Shared vocabulary of events and Qt Signal routing between backend services
and UI components on the main thread (Doc 07 §4).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, Signal

if TYPE_CHECKING:
    from pathlib import Path

    from githelper.domain.models import (
        ChangeStateSummary,
        ReminderDecision,
    )


@dataclass(frozen=True)
class RepoStateChangedEvent:
    """Emitted when repository uncommitted change state is detected."""

    repo_path: Path
    summary: ChangeStateSummary


@dataclass(frozen=True)
class ReminderTriggeredEvent:
    """Emitted when Risk and Time engines agree a reminder should be shown."""

    repo_path: Path
    decision: ReminderDecision
    summary: ChangeStateSummary


@dataclass(frozen=True)
class CommitCompletedEvent:
    """Emitted after a commit or push operation completes."""

    repo_path: Path
    new_hash: str
    success: bool
    error_message: str = ""


class EventBus(QObject):
    """Qt-native Signal dispatcher ensuring thread-safe event routing to the GUI thread."""

    # Repository & change detection
    repo_state_changed = Signal(object, object)  # (repo_path: Path, summary: ChangeStateSummary)
    repo_status_changed = Signal(object, object)  # (repo_path: Path, status: RepoStatus)

    # Reminders
    reminder_triggered = Signal(object, object, object)  # (repo_path: Path, decision: ReminderDecision, summary: ChangeStateSummary)

    # Crash recovery
    recovery_detected = Signal(object)  # (metadata: SnapshotMetadata)

    # Settings
    settings_changed = Signal(object)  # (settings: AppSettings)

    # System & Lifecycle
    system_sleep_detected = Signal()
    system_shutdown_detected = Signal(str)  # (reason: str)
    commit_completed = Signal(object, str, bool, str)  # (repo_path: Path, hash: str, success: bool, error: str)
