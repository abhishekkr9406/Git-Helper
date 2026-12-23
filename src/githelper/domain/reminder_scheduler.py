"""Reminder Scheduler.

Combines Risk Engine and Time Engine output, and evaluates user-defined custom
reminder triggers through the same quiet-hours and anti-spam gate.

Zero dependencies on Git, OS, UI, or Qt.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import TYPE_CHECKING

from githelper.domain import time_engine
from githelper.domain.models import (
    AppSettings,
    ChangeStateSummary,
    CustomReminderTrigger,
    CustomTriggerType,
    ReminderDecision,
    RiskAssessment,
    RiskLevel,
    TimeDecision,
)

if TYPE_CHECKING:
    from pathlib import Path


def evaluate(risk: RiskAssessment, time_dec: TimeDecision) -> ReminderDecision:
    """Combine Risk and Time engine outputs to make a final reminder decision."""
    should_show = risk.is_reminder_worthy and time_dec.should_remind

    if should_show:
        factors_str = " · ".join(risk.contributing_factors)
        time_str = time_dec.reason.replace("~", "").replace(" of work since last commit", "")
        reason_text = f"{factors_str} · ~{time_str} of work"
    else:
        if risk.level == RiskLevel.NONE:
            reason_text = "No meaningful uncommitted work."
        elif not risk.is_reminder_worthy:
            reason_text = f"Risk too low ({risk.level.name})."
        elif not time_dec.should_remind:
            reason_text = f"Time gate blocked: {time_dec.reason}."
        else:
            reason_text = "Not showing."

    return ReminderDecision(
        should_show=should_show,
        reason_text=reason_text,
        risk_assessment=risk,
        time_decision=time_dec,
    )


def evaluate_custom_triggers(
    triggers: list[CustomReminderTrigger],
    now: datetime,
    repo_summaries: dict[Path, ChangeStateSummary],
    settings: AppSettings,
    file_count_cooldown_minutes: int = 30,
) -> list[tuple[CustomReminderTrigger, Path | None, str]]:
    """Evaluate enabled custom triggers against current repo state and quiet hours.

    Returns a list of `(trigger, matching_repo_path, rendered_message)` for
    triggers that should fire now. Respects monitoring_paused, quiet hours,
    and per-trigger anti-spam cooldowns.
    """
    if settings.monitoring_paused:
        return []

    if settings.quiet_hours_enabled and time_engine.is_in_quiet_hours(
        now, settings.quiet_hours_start, settings.quiet_hours_end
    ):
        return []

    dirty_repos = [
        (path, summary)
        for path, summary in repo_summaries.items()
        if not summary.is_clean and summary.files_changed > 0
    ]

    fired: list[tuple[CustomReminderTrigger, Path | None, str]] = []
    for trig in triggers:
        if not trig.enabled:
            continue

        if trig.trigger_type == CustomTriggerType.INTERVAL_UNSAVED:
            if not dirty_repos:
                continue
            interval_mins = max(1, trig.threshold_value)
            if trig.last_triggered_at is not None:
                elapsed = (now - trig.last_triggered_at).total_seconds() / 60.0
                if elapsed < interval_mins:
                    continue
            target_path, target_summary = max(dirty_repos, key=lambda item: item[1].files_changed)
            msg = trig.message.strip() or (
                f"{target_path.name} has {target_summary.files_changed} unsaved file(s)."
            )
            fired.append((trig, target_path, msg))

        elif trig.trigger_type == CustomTriggerType.FILE_COUNT:
            threshold = max(1, trig.threshold_value)
            matching = [
                (path, summary)
                for path, summary in dirty_repos
                if summary.files_changed >= threshold
            ]
            if not matching:
                continue
            if trig.last_triggered_at is not None:
                elapsed = (now - trig.last_triggered_at).total_seconds() / 60.0
                if elapsed < file_count_cooldown_minutes:
                    continue
            target_path, target_summary = max(matching, key=lambda item: item[1].files_changed)
            msg = trig.message.strip() or (
                f"{target_path.name} reached {target_summary.files_changed} changed files (limit {threshold})."
            )
            fired.append((trig, target_path, msg))

        elif trig.trigger_type == CustomTriggerType.DAILY_TIME:
            try:
                target_t = time.fromisoformat(trig.time_of_day.strip())
            except ValueError:
                continue

            local_now = now.astimezone() if now.tzinfo is not None else now
            local_target_dt = datetime.combine(local_now.date(), target_t, tzinfo=local_now.tzinfo)
            window_end = local_target_dt + timedelta(minutes=5)
            if not (local_target_dt <= local_now < window_end):
                continue

            if trig.last_triggered_at is not None:
                last_local = (
                    trig.last_triggered_at.astimezone(local_now.tzinfo)
                    if trig.last_triggered_at.tzinfo is not None
                    else trig.last_triggered_at
                )
                if last_local.date() == local_now.date():
                    continue

            daily_target: Path | None = dirty_repos[0][0] if dirty_repos else None
            if dirty_repos:
                default_msg = (
                    f"Daily check: {len(dirty_repos)} repository(s) have uncommitted changes."
                )
            else:
                default_msg = "Daily check: All monitored repositories are up to date."
            msg = trig.message.strip() or default_msg
            fired.append((trig, daily_target, msg))

    return fired
