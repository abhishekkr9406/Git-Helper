"""Risk Engine.

Pure decision logic: given a ChangeStateSummary, determines whether accumulated
changes represent meaningful work worth protecting / reminding about.

Zero dependencies on Git, OS, UI, or Qt. Receives data, returns a judgment.
Implements structural, Git-observable signals only (ADR-007):
  - Number of files changed
  - Lines added/removed
  - File extensions/types touched
  - Whether source-code files are involved

Supports both discrete ReminderSensitivity presets and continuous 0..100
slider sensitivity levels.
"""

from __future__ import annotations

from dataclasses import dataclass

from githelper.domain.models import (
    ChangeStateSummary,
    ReminderSensitivity,
    RiskAssessment,
    RiskLevel,
)

__all__ = [
    "SOURCE_CODE_EXTENSIONS",
    "RiskLevel",
    "RiskThresholds",
    "describe_sensitivity_level",
    "evaluate",
    "get_thresholds",
    "get_thresholds_for_level",
    "sensitivity_from_slider",
    "slider_from_sensitivity",
]

# ---------------------------------------------------------------------------
# Threshold Configuration
# ---------------------------------------------------------------------------

# Source-code file extensions that receive higher weight in risk scoring.
# Kept conservative — only common, hand-written source types.
SOURCE_CODE_EXTENSIONS: frozenset[str] = frozenset({
    ".py", ".js", ".ts", ".jsx", ".tsx",
    ".java", ".kt", ".scala",
    ".go", ".rs", ".c", ".cpp", ".h", ".hpp", ".cs",
    ".rb", ".swift", ".m", ".mm",
    ".sql", ".sh", ".bash", ".ps1",
    ".html", ".css", ".scss", ".less",
    ".vue", ".svelte",
})


@dataclass(frozen=True)
class RiskThresholds:
    """Threshold values for risk scoring."""

    files_low: int        # Files changed threshold for LOW risk.
    files_high: int       # Files changed threshold for HIGH risk.
    lines_low: int        # Lines changed threshold for LOW risk.
    lines_high: int       # Lines changed threshold for HIGH risk.
    source_code_weight: float  # Multiplier when source-code files are involved.


# Threshold tables per sensitivity preset.
_THRESHOLDS: dict[ReminderSensitivity, RiskThresholds] = {
    ReminderSensitivity.RELAXED: RiskThresholds(
        files_low=8,
        files_high=15,
        lines_low=100,
        lines_high=300,
        source_code_weight=1.3,
    ),
    ReminderSensitivity.BALANCED: RiskThresholds(
        files_low=5,
        files_high=10,
        lines_low=50,
        lines_high=150,
        source_code_weight=1.5,
    ),
    ReminderSensitivity.FREQUENT: RiskThresholds(
        files_low=2,
        files_high=5,
        lines_low=20,
        lines_high=60,
        source_code_weight=1.8,
    ),
}

# Slider anchor points on 0..100 scale: (level, RiskThresholds, display_lines, time_minutes)
_SLIDER_ANCHORS: tuple[tuple[int, RiskThresholds, int, int], ...] = (
    (
        0,
        RiskThresholds(files_low=10, files_high=20, lines_low=150, lines_high=360, source_code_weight=1.25),
        180,
        120,
    ),
    (
        25,
        _THRESHOLDS[ReminderSensitivity.RELAXED],
        150,
        90,
    ),
    (
        50,
        _THRESHOLDS[ReminderSensitivity.BALANCED],
        75,
        45,
    ),
    (
        75,
        RiskThresholds(files_low=3, files_high=7, lines_low=35, lines_high=100, source_code_weight=1.65),
        45,
        30,
    ),
    (
        100,
        _THRESHOLDS[ReminderSensitivity.FREQUENT],
        25,
        20,
    ),
)


def clamp_slider_level(level: int) -> int:
    """Clamp slider level into [0, 100]."""
    return max(0, min(100, int(level)))


def sensitivity_from_slider(level: int) -> ReminderSensitivity:
    """Map a 0..100 slider value to the nearest ReminderSensitivity preset."""
    lv = clamp_slider_level(level)
    if lv <= 33:
        return ReminderSensitivity.RELAXED
    if lv <= 66:
        return ReminderSensitivity.BALANCED
    return ReminderSensitivity.FREQUENT


def slider_from_sensitivity(sensitivity: ReminderSensitivity) -> int:
    """Map a ReminderSensitivity preset to its canonical 0..100 slider position."""
    if sensitivity == ReminderSensitivity.RELAXED:
        return 0
    if sensitivity == ReminderSensitivity.FREQUENT:
        return 100
    return 50


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def get_thresholds_for_level(level: int) -> RiskThresholds:
    """Interpolate RiskThresholds for a continuous 0..100 slider level."""
    lv = clamp_slider_level(level)
    for idx in range(len(_SLIDER_ANCHORS) - 1):
        lv_a, th_a, _, _ = _SLIDER_ANCHORS[idx]
        lv_b, th_b, _, _ = _SLIDER_ANCHORS[idx + 1]
        if lv <= lv_b:
            t = 0.0 if lv_b == lv_a else (lv - lv_a) / (lv_b - lv_a)
            return RiskThresholds(
                files_low=max(1, round(_lerp(th_a.files_low, th_b.files_low, t))),
                files_high=max(2, round(_lerp(th_a.files_high, th_b.files_high, t))),
                lines_low=max(5, round(_lerp(th_a.lines_low, th_b.lines_low, t))),
                lines_high=max(10, round(_lerp(th_a.lines_high, th_b.lines_high, t))),
                source_code_weight=round(_lerp(th_a.source_code_weight, th_b.source_code_weight, t), 2),
            )
    return _SLIDER_ANCHORS[-1][1]


def describe_sensitivity_level(level: int) -> tuple[str, int, int]:
    """Return (label, approx_lines_threshold, time_threshold_minutes) for UI readout."""
    lv = clamp_slider_level(level)
    if lv <= 15:
        label = "Very Relaxed"
    elif lv <= 33:
        label = "Relaxed"
    elif lv <= 44:
        label = "Custom (Relaxed)"
    elif lv <= 56:
        label = "Balanced"
    elif lv <= 74:
        label = "Custom (Active)"
    elif lv <= 89:
        label = "Frequent"
    else:
        label = "Very Frequent"

    approx_lines = 75
    time_mins = 45
    for idx in range(len(_SLIDER_ANCHORS) - 1):
        lv_a, _, lines_a, time_a = _SLIDER_ANCHORS[idx]
        lv_b, _, lines_b, time_b = _SLIDER_ANCHORS[idx + 1]
        if lv <= lv_b:
            t = 0.0 if lv_b == lv_a else (lv - lv_a) / (lv_b - lv_a)
            approx_lines = max(10, round(_lerp(lines_a, lines_b, t)))
            time_mins = max(10, round(_lerp(time_a, time_b, t)))
            break

    return label, approx_lines, time_mins


def get_thresholds(sensitivity: ReminderSensitivity) -> RiskThresholds:
    """Return the threshold configuration for the given sensitivity preset."""
    return _THRESHOLDS[sensitivity]


# ---------------------------------------------------------------------------
# Risk Scoring
# ---------------------------------------------------------------------------


def evaluate(
    change_state: ChangeStateSummary,
    sensitivity: ReminderSensitivity = ReminderSensitivity.BALANCED,
    sensitivity_level: int | None = None,
) -> RiskAssessment:
    """Evaluate the risk level of a repository's current uncommitted state.

    This is a pure function: same inputs always produce the same output.
    No I/O, no side effects, no wall-clock dependency.
    """
    if change_state.is_clean:
        return RiskAssessment(
            level=RiskLevel.NONE,
            score=0.0,
            contributing_factors=(),
            is_reminder_worthy=False,
        )

    thresholds = (
        get_thresholds_for_level(sensitivity_level)
        if sensitivity_level is not None
        else get_thresholds(sensitivity)
    )
    factors: list[str] = []

    file_score = _score_dimension(
        value=change_state.files_changed,
        low_threshold=thresholds.files_low,
        high_threshold=thresholds.files_high,
    )
    if change_state.files_changed >= thresholds.files_low:
        factors.append(f"{change_state.files_changed} files changed")

    total_lines = change_state.lines_added + change_state.lines_removed
    line_score = _score_dimension(
        value=total_lines,
        low_threshold=thresholds.lines_low,
        high_threshold=thresholds.lines_high,
    )
    if total_lines >= thresholds.lines_low:
        factors.append(f"~{total_lines} lines changed")

    base_score = (file_score * 0.5) + (line_score * 0.5)

    if change_state.has_source_code:
        base_score = min(1.0, base_score * thresholds.source_code_weight)
        factors.append("source code files modified")

    if base_score >= 0.7:
        level = RiskLevel.HIGH
    elif base_score >= 0.35:
        level = RiskLevel.MEDIUM
    elif base_score > 0.0:
        level = RiskLevel.LOW
    else:
        level = RiskLevel.NONE

    is_reminder_worthy = level == RiskLevel.HIGH

    return RiskAssessment(
        level=level,
        score=round(base_score, 4),
        contributing_factors=tuple(factors),
        is_reminder_worthy=is_reminder_worthy,
    )


def _score_dimension(value: int, low_threshold: int, high_threshold: int) -> float:
    """Score a single dimension (e.g., file count) on a 0.0-1.0 scale."""
    if value <= 0:
        return 0.0
    if value >= high_threshold:
        return 1.0
    return value / high_threshold
