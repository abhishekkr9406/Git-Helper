"""Time Engine.

Pure decision logic: given elapsed time since last commit and last reminder,
determines whether now is an appropriate moment to interrupt the user.

Zero dependencies on Git, OS, UI, or Qt. Wall-clock time is injected as a
parameter — never read internally — so this module is fully testable without
mocking time.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time

from githelper.domain.models import (
    ReminderSensitivity,
    TimeDecision,
)

# ---------------------------------------------------------------------------
# Time Threshold Configuration
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TimeThresholds:
    """Per-preset time intervals for the Time Engine (in minutes)."""

    min_time_before_first_reminder: float
    cooldown_after_dismiss: float
    cooldown_after_snooze_15: float
    cooldown_after_snooze_60: float
    cooldown_after_snooze_until_launch: float


_THRESHOLDS: dict[ReminderSensitivity, TimeThresholds] = {
    ReminderSensitivity.RELAXED: TimeThresholds(
        min_time_before_first_reminder=90.0,
        cooldown_after_dismiss=45.0,
        cooldown_after_snooze_15=15.0,
        cooldown_after_snooze_60=60.0,
        cooldown_after_snooze_until_launch=float("inf"),
    ),
    ReminderSensitivity.BALANCED: TimeThresholds(
        min_time_before_first_reminder=45.0,
        cooldown_after_dismiss=20.0,
        cooldown_after_snooze_15=15.0,
        cooldown_after_snooze_60=60.0,
        cooldown_after_snooze_until_launch=float("inf"),
    ),
    ReminderSensitivity.FREQUENT: TimeThresholds(
        min_time_before_first_reminder=20.0,
        cooldown_after_dismiss=10.0,
        cooldown_after_snooze_15=15.0,
        cooldown_after_snooze_60=60.0,
        cooldown_after_snooze_until_launch=float("inf"),
    ),
}

_TIME_SLIDER_ANCHORS: tuple[tuple[int, float, float], ...] = (
    (0, 120.0, 60.0),
    (25, 90.0, 45.0),
    (50, 45.0, 20.0),
    (75, 30.0, 15.0),
    (100, 20.0, 10.0),
)


def get_thresholds(sensitivity: ReminderSensitivity) -> TimeThresholds:
    """Return the threshold configuration for the given sensitivity preset."""
    return _THRESHOLDS[sensitivity]


def get_thresholds_for_level(level: int) -> TimeThresholds:
    """Interpolate TimeThresholds for a continuous 0..100 slider level."""
    lv = max(0, min(100, int(level)))
    for idx in range(len(_TIME_SLIDER_ANCHORS) - 1):
        lv_a, first_a, cool_a = _TIME_SLIDER_ANCHORS[idx]
        lv_b, first_b, cool_b = _TIME_SLIDER_ANCHORS[idx + 1]
        if lv <= lv_b:
            t = 0.0 if lv_b == lv_a else (lv - lv_a) / (lv_b - lv_a)
            return TimeThresholds(
                min_time_before_first_reminder=round(first_a + (first_b - first_a) * t, 1),
                cooldown_after_dismiss=round(cool_a + (cool_b - cool_a) * t, 1),
                cooldown_after_snooze_15=15.0,
                cooldown_after_snooze_60=60.0,
                cooldown_after_snooze_until_launch=float("inf"),
            )
    return _THRESHOLDS[ReminderSensitivity.FREQUENT]


# ---------------------------------------------------------------------------
# Time Evaluation
# ---------------------------------------------------------------------------


def evaluate(
    now: datetime,
    last_commit_time: datetime | None,
    last_reminder_time: datetime | None,
    snooze_until: datetime | None,
    sensitivity: ReminderSensitivity = ReminderSensitivity.BALANCED,
    quiet_hours_enabled: bool = False,
    quiet_hours_start: str = "22:00",
    quiet_hours_end: str = "08:00",
    sensitivity_level: int | None = None,
) -> TimeDecision:
    """Evaluate whether now is an appropriate time to show a reminder."""
    thresholds = (
        get_thresholds_for_level(sensitivity_level)
        if sensitivity_level is not None
        else get_thresholds(sensitivity)
    )

    if quiet_hours_enabled and is_in_quiet_hours(now, quiet_hours_start, quiet_hours_end):
        return TimeDecision(
            should_remind=False,
            cooldown_remaining_seconds=0.0,
            minutes_since_last_commit=_minutes_since(now, last_commit_time),
            reason="Quiet hours active",
            in_quiet_hours=True,
        )

    if snooze_until is not None and now < snooze_until:
        remaining = (snooze_until - now).total_seconds()
        return TimeDecision(
            should_remind=False,
            cooldown_remaining_seconds=remaining,
            minutes_since_last_commit=_minutes_since(now, last_commit_time),
            reason="Snoozed",
            in_quiet_hours=False,
        )

    minutes_since_commit = _minutes_since(now, last_commit_time)
    if minutes_since_commit < thresholds.min_time_before_first_reminder:
        remaining = (
            thresholds.min_time_before_first_reminder - minutes_since_commit
        ) * 60.0
        return TimeDecision(
            should_remind=False,
            cooldown_remaining_seconds=max(0.0, remaining),
            minutes_since_last_commit=minutes_since_commit,
            reason="Too soon after last commit",
            in_quiet_hours=False,
        )

    if last_reminder_time is not None:
        minutes_since_reminder = _minutes_since(now, last_reminder_time)
        cooldown = thresholds.cooldown_after_dismiss
        if minutes_since_reminder < cooldown:
            remaining = (cooldown - minutes_since_reminder) * 60.0
            return TimeDecision(
                should_remind=False,
                cooldown_remaining_seconds=max(0.0, remaining),
                minutes_since_last_commit=minutes_since_commit,
                reason="Cooldown after previous reminder",
                in_quiet_hours=False,
            )

    time_desc = _format_duration(minutes_since_commit)
    return TimeDecision(
        should_remind=True,
        cooldown_remaining_seconds=0.0,
        minutes_since_last_commit=minutes_since_commit,
        reason=f"~{time_desc} of work since last commit",
        in_quiet_hours=False,
    )


# ---------------------------------------------------------------------------
# Internal Helpers & Quiet Hours
# ---------------------------------------------------------------------------


def _minutes_since(now: datetime, reference: datetime | None) -> float:
    """Calculate minutes elapsed since reference time."""
    if reference is None:
        return float("inf")
    delta = (now - reference).total_seconds()
    return max(0.0, delta / 60.0)


def is_in_quiet_hours(now: datetime, start_str: str, end_str: str) -> bool:
    """Check whether `now` falls within the quiet hours window.

    Handles overnight wrap-around (e.g., 22:00 to 08:00) correctly.
    Equal start and end (e.g., 00:00 to 00:00) represents a zero-length window
    and NEVER silently blocks reminders all day.
    """
    try:
        start = time.fromisoformat(start_str.strip())
        end = time.fromisoformat(end_str.strip())
    except ValueError:
        return False

    if start == end:
        return False

    current_time = now.time()
    if start < end:
        return start <= current_time < end
    return current_time >= start or current_time < end


def _in_quiet_hours(now: datetime, start_str: str, end_str: str) -> bool:
    """Backward-compatible alias for is_in_quiet_hours."""
    return is_in_quiet_hours(now, start_str, end_str)


def _format_duration(minutes: float) -> str:
    """Format a duration in minutes into a human-readable string."""
    if minutes == float("inf"):
        return "a long time"
    if minutes < 60:
        return f"{int(minutes)} min"
    hours = minutes / 60.0
    if hours == int(hours):
        return f"{int(hours)} hrs" if hours != 1 else "1 hr"
    return f"{hours:.1f} hrs"
