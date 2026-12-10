"""The post-launch report: what the receptionist's call log says about the rollout.

The deployment plan promises numeric exit criteria for each phase; this module
is where they are defined and checked, so the plan and the report cannot
disagree about what "ready for the next phase" means.

It reads the JSON-lines file the receptionist writes with `CallLog` (one
object per call: `started`, `ended`, `turns`, `tool_calls`, `bookings`,
`messages`, `handed_off`, `handoff_kind`, `handoff_reason`). It does not import
the receptionist: the file format is the contract, and the contract tests
check it against real output.

A call log only knows about calls the agent answered. Anything that needs the
phone system (missed calls) or a person (whether an answer was true) is
reported as not measurable rather than guessed.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from .intake import DAYS, Goal, Intake

DEFAULT_SHADOW_CALLS = 25
AFTER_HOURS_PHASE_DAYS = 14
# Above this share of calls, a failure is a pattern rather than bad luck, and on
# real callers a pattern is a reason to step back a phase.
MAX_FAILURE_RATE = 0.02
BOOKING_TOOLS = {"check_availability", "book_appointment"}
MET, NOT_MET, MANUAL = "met", "not met", "needs a person"
NOT_MEASURABLE = "not measurable from call logs"


class ReportError(ValueError):
    """The call log cannot be read or the report cannot be made. The message says why."""


# --------------------------------------------------------------------------
# Reading the log
# --------------------------------------------------------------------------

def load_calls(path: str | Path) -> list[dict[str, Any]]:
    """Every call record in a CallLog file; a line that is not one is an error, not a skip.

    Skipping a bad line would quietly change every rate in the report.
    """
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ReportError(f"cannot read call log {path}: "
                          f"{getattr(exc, 'strerror', None) or exc}") from None
    records = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError:
            record = None
        if not isinstance(record, dict):
            raise ReportError(f"{path}, line {number}: not a JSON call record")
        records.append(record)
    return records


def _count(record: dict[str, Any], key: str) -> int:
    value = record.get(key, 0)
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _tools(record: dict[str, Any]) -> list[dict[str, Any]]:
    return [call for call in record.get("tool_calls") or [] if isinstance(call, dict)]


def _started(record: dict[str, Any]) -> datetime | None:
    """The call's start in business-local wall time, as the receptionist recorded it."""
    try:
        return datetime.fromisoformat(str(record.get("started")))
    except ValueError:
        return None


# --------------------------------------------------------------------------
# Metrics
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class CallStats:
    calls: int
    days: int
    bookings: int
    calls_with_booking: int
    booking_attempts: int
    messages: int
    handed_off: int
    fail_safe: int
    contained: int
    tool_errors: int
    tool_error_calls: int
    after_hours: int
    untimed: int
    by_hour: dict[int, int] = field(default_factory=dict)
    after_hours_by_hour: dict[int, int] = field(default_factory=dict)
    handoff_reasons: dict[str, int] = field(default_factory=dict)

    def _rate(self, part: int) -> float | None:
        return part / self.calls if self.calls else None

    @property
    def handoff_rate(self) -> float | None:
        return self._rate(self.handed_off)

    @property
    def containment_rate(self) -> float | None:
        return self._rate(self.contained)

    @property
    def fail_safe_rate(self) -> float | None:
        return self._rate(self.fail_safe)

    @property
    def tool_error_rate(self) -> float | None:
        return self._rate(self.tool_error_calls)

    @property
    def booking_conversion(self) -> float | None:
        return self.calls_with_booking / self.booking_attempts if self.booking_attempts else None

    @property
    def per_day(self) -> float | None:
        return self.calls / self.days if self.days else None


def _is_after_hours(intake: Intake, moment: datetime) -> bool:
    span = intake.hours.get(DAYS[moment.weekday()])
    if span is None:
        return True
    return not span[0] <= moment.time() < span[1]


def _tool_errors(record: dict[str, Any]) -> int:
    return sum(1 for call in _tools(record) if not call.get("ok") and not call.get("skipped"))


def compute(intake: Intake, records: list[dict[str, Any]]) -> CallStats:
    """Every metric in the report, from the intake's hours and the call records."""
    moments = [_started(record) for record in records]
    timed = [moment for moment in moments if moment is not None]
    after = [moment for moment in timed if _is_after_hours(intake, moment)]
    handed = [record for record in records if record.get("handed_off")]
    errors = [_tool_errors(record) for record in records]
    return CallStats(
        calls=len(records),
        days=len({moment.date() for moment in timed}),
        bookings=sum(_count(record, "bookings") for record in records),
        calls_with_booking=sum(1 for record in records if _count(record, "bookings")),
        booking_attempts=sum(1 for record in records
                             if any(c.get("tool") in BOOKING_TOOLS for c in _tools(record))),
        messages=sum(_count(record, "messages") for record in records),
        handed_off=len(handed),
        fail_safe=sum(1 for record in handed if record.get("handoff_kind") == "fail_safe"),
        contained=sum(1 for record in records
                      if not record.get("handed_off") and not _count(record, "messages")),
        tool_errors=sum(errors),
        tool_error_calls=sum(1 for count in errors if count),
        after_hours=len(after),
        untimed=len(records) - len(timed),
        by_hour=dict(sorted(Counter(moment.hour for moment in timed).items())),
        after_hours_by_hour=dict(sorted(Counter(moment.hour for moment in after).items())),
        handoff_reasons=dict(Counter(str(record.get("handoff_reason") or "no reason given")
                                     for record in handed).most_common()),
    )


def _pct(value: float | None) -> str:
    return "n/a (no calls)" if value is None else f"{value:.0%}"


# --------------------------------------------------------------------------
# The owner's goals
# --------------------------------------------------------------------------

# Goal wording -> (metric key, how to show it). First match wins, so the
# not-measurable ones come first: "missed calls" must not match "calls".
_GOAL_METRICS: tuple[tuple[re.Pattern[str], str | None], ...] = (
    (re.compile(r"missed|unanswered|abandon|voicemail", re.I), None),
    (re.compile(r"\bstaff|\btime\b|revenue|sales|review|satisf|no.?show", re.I), None),
    (re.compile(r"hand.?off|transfer|escalat", re.I), "handoff_rate"),
    (re.compile(r"contain|deflect|resolved|self.?serv", re.I), "containment_rate"),
    (re.compile(r"conversion", re.I), "booking_conversion"),
    (re.compile(r"booking|appointment", re.I), "bookings"),
    (re.compile(r"message", re.I), "messages"),
    (re.compile(r"after.?hours", re.I), "after_hours"),
)
_RATES = {"handoff_rate", "containment_rate", "booking_conversion"}
_TARGET = re.compile(r"(under|below|less than|fewer than|at most|<|over|above|more than|"
                     r"at least|>)\s*(\d+(?:\.\d+)?)\s*(%?)", re.I)


def _measure(stats: CallStats, key: str) -> tuple[str, float | None]:
    if key in _RATES:
        value = getattr(stats, key)
        return _pct(value), value
    count = getattr(stats, key)
    return f"{count} ({stats.days} day(s) of calls)", None


def _target_status(target: str, value: float | None) -> str:
    """Compare a percentage target like 'under 5%' with a measured rate."""
    match = _TARGET.search(target)
    if value is None or not match or not match[3]:
        return "compare by hand"
    limit = float(match[2]) / 100
    upper = match[1].lower() in {"under", "below", "less than", "fewer than", "at most", "<"}
    return MET if (value <= limit if upper else value >= limit) else NOT_MET


def _goal_row(goal: Goal, stats: CallStats) -> dict[str, str]:
    key = next((key for pattern, key in _GOAL_METRICS if pattern.search(goal.metric)), None)
    if key is None:
        return {"metric": goal.metric, "today": goal.today, "target": goal.target,
                "measured": NOT_MEASURABLE, "status": "measure another way"}
    shown, value = _measure(stats, key)
    return {"metric": goal.metric, "today": goal.today, "target": goal.target,
            "measured": shown, "status": _target_status(goal.target, value)}


def goal_rows(intake: Intake, stats: CallStats) -> list[dict[str, str]]:
    """The owner's goals with the measured value filled in where the log can give one."""
    return [_goal_row(goal, stats) for goal in intake.goals]


# --------------------------------------------------------------------------
# Phase exit criteria (also printed in the deployment plan)
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Check:
    name: str
    status: str
    detail: str = ""


def shadow_batch(intake: Intake) -> int:
    """One normal day's calls, or a default batch when the owner gave no (or zero) volume."""
    return intake.calls_per_day or DEFAULT_SHADOW_CALLS


def criteria_text(intake: Intake, phase: int) -> list[str]:
    """The numeric exit criteria for a phase, as the plan states them."""
    limit = f"{MAX_FAILURE_RATE:.0%}"
    return {
        1: [f"Calls run: at least {shadow_batch(intake)} calls",
            "Tool errors: 0", "Fail-safe hand-offs: 0"],
        2: [f"Days covered: at least {AFTER_HOURS_PHASE_DAYS} days with calls",
            "Calls during opening hours: 0 (the line is forwarded only when closed)",
            f"Fail-safe hand-offs: at most {limit} of calls",
            f"Calls with a tool error: at most {limit} of calls"],
        3: [f"Rollback rule: fail-safe hand-offs above {limit} of calls, or calls with a "
            f"tool error above {limit} of calls, means going back to Phase 2"],
    }.get(phase, [])


def _at_most(value: float | None, limit: float) -> str:
    return MANUAL if value is None else (MET if value <= limit else NOT_MET)


def phase_checks(intake: Intake, stats: CallStats, phase: int) -> list[Check]:
    """Check one phase's numeric exit criteria; add what only a person can judge."""
    texts = criteria_text(intake, phase)
    if not texts:
        raise ReportError(f"phase {phase} has no call-log criteria; use 1, 2 or 3 "
                          "(phase 0 happens before any calls)")
    if phase == 1:
        statuses = [MET if stats.calls >= shadow_batch(intake) else NOT_MET,
                    MET if stats.tool_errors == 0 else NOT_MET,
                    MET if stats.fail_safe == 0 else NOT_MET]
        details = [f"{stats.calls} calls", f"{stats.tool_errors} errors",
                   f"{stats.fail_safe} fail-safe"]
        manual = "Transcript review: no wrong fact, no broken limit, no missed hand-off"
    elif phase == 2:
        in_hours = stats.calls - stats.after_hours - stats.untimed
        statuses = [MET if stats.days >= AFTER_HOURS_PHASE_DAYS else NOT_MET,
                    MET if in_hours == 0 else NOT_MET,
                    _at_most(stats.fail_safe_rate, MAX_FAILURE_RATE),
                    _at_most(stats.tool_error_rate, MAX_FAILURE_RATE)]
        details = [f"{stats.days} days", f"{in_hours} calls", _pct(stats.fail_safe_rate),
                   _pct(stats.tool_error_rate)]
        manual = "Every message taken reached staff the next morning"
    else:
        worst = max(stats.fail_safe_rate or 0, stats.tool_error_rate or 0)
        statuses = [MANUAL if stats.calls == 0 else
                    (NOT_MET if worst > MAX_FAILURE_RATE else MET)]
        details = [f"fail-safe {_pct(stats.fail_safe_rate)}, "
                   f"tool errors {_pct(stats.tool_error_rate)}"]
        manual = "Weekly transcript sample: no wrong fact reached a caller"
    checks = [Check(text, status, detail) for text, status, detail in
              zip(texts, statuses, details)]
    return checks + [Check(manual, MANUAL, "not in the call log")]


# --------------------------------------------------------------------------
# Output
# --------------------------------------------------------------------------

DEFINITIONS = (
    ("Calls", "lines in the call log: calls the agent answered. Calls that never reached "
              "the agent are not in it."),
    ("Hand-off rate", "calls with `handed_off: true` divided by calls."),
    ("Fail-safe hand-offs", "hand-offs with `handoff_kind: fail_safe`: the agent could not "
                            "finish a turn and passed the caller on."),
    ("Containment rate", "calls with no hand-off and no message taken, divided by calls: "
                         "calls that needed nothing from staff afterwards."),
    ("Booking conversion", "calls with at least one booking, divided by calls in which the "
                           "agent checked availability or tried to book."),
    ("Messages taken", "sum of `messages` over all calls."),
    ("After-hours calls", "calls whose `started` time (business-local) falls outside that "
                          "weekday's opening hours in the intake, closed days included."),
    ("Calls with a tool error", "calls with at least one tool call that returned an error "
                                "(skipped tool calls are not errors)."),
)


def _metric_rows(stats: CallStats) -> list[tuple[str, str]]:
    return [
        ("Calls", f"{stats.calls} over {stats.days} day(s)"),
        ("Bookings", f"{stats.bookings} (in {stats.calls_with_booking} call(s))"),
        ("Booking conversion", _pct(stats.booking_conversion)
         + f" ({stats.calls_with_booking} of {stats.booking_attempts})"),
        ("Messages taken", str(stats.messages)),
        ("Hand-off rate", f"{_pct(stats.handoff_rate)} ({stats.handed_off})"),
        ("Fail-safe hand-offs", str(stats.fail_safe)),
        ("Containment rate", f"{_pct(stats.containment_rate)} ({stats.contained})"),
        ("Calls with a tool error", f"{stats.tool_error_calls} ({stats.tool_errors} errors)"),
        ("After-hours calls", f"{stats.after_hours} of {stats.calls}"),
    ]


def _cell(text: str) -> str:
    return " ".join(str(text).replace("|", "/").split()) or "not given"


def _table(header: tuple[str, ...], rows: list[tuple[str, ...]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + " --- |" * len(header)]
    return lines + ["| " + " | ".join(_cell(c) for c in row) + " |" for row in rows]


def _hour_lines(stats: CallStats) -> list[str]:
    if not stats.by_hour:
        return ["No call times to show."]
    rows = [(f"{hour:02d}:00", str(count), str(stats.after_hours_by_hour.get(hour, 0)))
            for hour, count in stats.by_hour.items()]
    lines = _table(("Hour", "Calls", "After hours"), rows)
    if stats.untimed:
        lines += ["", f"{stats.untimed} call(s) had no readable start time."]
    return lines


def _phase_lines(intake: Intake, stats: CallStats, phase: int | None) -> list[str]:
    if phase is None:
        return ["Pass `--phase N` to check a rollout phase's exit criteria."]
    checks = phase_checks(intake, stats, phase)
    verdict = ("met" if all(c.status == MET for c in checks if c.status != MANUAL)
               else "not met")
    lines = [f"Phase {phase} numeric criteria: **{verdict}**. Items marked \"{MANUAL}\" "
             "are not in the call log and must be signed off separately.", ""]
    return lines + _table(("Criterion", "Status", "Measured"),
                          [(c.name, c.status, c.detail) for c in checks])


def to_markdown(intake: Intake, stats: CallStats, phase: int | None) -> str:
    """The report as the owner reads it."""
    lines = [f"# Call report: {intake.business.name}", ""]
    if not stats.calls:
        lines += ["No calls in the log yet.", ""]
    lines += ["## Summary", ""] + _table(("Metric", "Value"), _metric_rows(stats)) + [""]
    if stats.handoff_reasons:
        lines += ["## Hand-off reasons", ""]
        lines += _table(("Reason", "Calls"),
                        [(reason, str(n)) for reason, n in stats.handoff_reasons.items()])
        lines.append("")
    lines += ["## Calls by hour (business-local)", ""] + _hour_lines(stats) + [""]
    rows = goal_rows(intake, stats)
    lines += ["## Owner's goals", ""]
    lines += (_table(("Metric", "Today", "Target", "Measured", "Status"),
                     [tuple(row.values()) for row in rows]) if rows
              else ["No goals in the intake."])
    lines += ["", "## Rollout phase", ""] + _phase_lines(intake, stats, phase) + [""]
    lines += ["## Definitions", ""] + [f"- **{name}**: {text}" for name, text in DEFINITIONS]
    return "\n".join(lines) + "\n"


def to_json(intake: Intake, stats: CallStats, phase: int | None) -> str:
    """The same report for a dashboard or another script."""
    metrics = {key: getattr(stats, key) for key in
               ("calls", "days", "bookings", "calls_with_booking", "booking_attempts",
                "messages", "handed_off", "fail_safe", "contained", "tool_errors",
                "tool_error_calls", "after_hours", "untimed", "handoff_rate",
                "containment_rate", "booking_conversion", "fail_safe_rate",
                "tool_error_rate")}
    metrics["by_hour"] = {f"{h:02d}": n for h, n in stats.by_hour.items()}
    metrics["handoff_reasons"] = stats.handoff_reasons
    data: dict[str, Any] = {"business": intake.business.name, "metrics": metrics,
                            "goals": goal_rows(intake, stats), "phase": None}
    if phase is not None:
        data["phase"] = {"number": phase, "checks": [
            {"criterion": c.name, "status": c.status, "measured": c.detail}
            for c in phase_checks(intake, stats, phase)]}
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"
