"""The owner intake: a questionnaire written the way an owner talks.

This module only decides whether the file can be *understood*. A missing phone
number or an empty price list is not an error here; those are gaps for the
readiness review to raise with the owner. An error here means the file itself
needs fixing before anything else can be said about it.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from datetime import time
from pathlib import Path
from typing import Any

import yaml

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
DAY_NAMES = dict(zip(DAYS, ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday",
                            "Saturday", "Sunday"]))
SECTIONS = ("business", "hours", "appointments", "services", "common_questions",
            "never_do", "hand_off", "voice", "goals", "calls_per_day")
# The receptionist refuses slot lengths outside this range, so the intake does too.
MIN_SLOT_MINUTES, MAX_SLOT_MINUTES = 5, 480

Hours = dict[str, tuple[time, time]]


class IntakeError(ValueError):
    """The intake file cannot be read as written. The message says what to change."""


@dataclass(frozen=True)
class Business:
    name: str
    phone: str = ""
    address: str = ""
    timezone: str = ""
    industry: str = ""


@dataclass(frozen=True)
class Service:
    name: str
    price: str = ""


@dataclass(frozen=True)
class Question:
    question: str
    answer: str


@dataclass(frozen=True)
class HandOff:
    when: tuple[str, ...] = ()
    to: str = ""
    phone: str = ""
    after_hours: str = ""


@dataclass(frozen=True)
class Goal:
    metric: str
    today: str = ""
    target: str = ""


@dataclass(frozen=True)
class Intake:
    business: Business
    hours: Hours = field(default_factory=dict)
    appointments_offered: bool = False
    slot_minutes: int | None = None
    services: tuple[Service, ...] = ()
    common_questions: tuple[Question, ...] = ()
    never_do: tuple[str, ...] = ()
    hand_off: HandOff = HandOff()
    voice: str = ""
    goals: tuple[Goal, ...] = ()
    calls_per_day: int | None = None

    def closed_days(self) -> list[str]:
        return [day for day in DAYS if day not in self.hours]


# --------------------------------------------------------------------------
# Hours, as owners write them
# --------------------------------------------------------------------------

_CLOSED_WORDS = {"", "closed", "close", "off", "none", "n/a", "no"}
_SEPARATOR = re.compile(r"\s*(?:-|–|—|\bto\b|\buntil\b)\s*")
_CLOCK = re.compile(r"^(\d{1,2})(?::(\d{2}))?\s*(am|pm)?$")
_HOURS_HELP = "write it like '8am-5pm', '8:30am - 5pm', '08:00-17:00' or 'closed'"


@dataclass(frozen=True)
class _Clock:
    """A time as written, before deciding whether a bare '5' means 5am or 5pm."""

    hour: int
    minute: int
    meridiem: str | None

    def resolve(self, meridiem: str | None = None) -> time:
        meridiem = self.meridiem or meridiem
        if meridiem is None:
            return time(self.hour, self.minute)
        return time(self.hour % 12 + (12 if meridiem == "pm" else 0), self.minute)


def _parse_clock(text: str, where: str) -> _Clock:
    cleaned = text.strip().lower().replace(".", "")
    cleaned = {"noon": "12pm", "midnight": "12am"}.get(cleaned, cleaned)
    match = _CLOCK.match(cleaned)
    if not match:
        raise IntakeError(f"{where}: can't read {text!r} as a time; {_HOURS_HELP}")
    hour, minute, meridiem = int(match[1]), int(match[2] or 0), match[3]
    top = 12 if meridiem else 23
    if not (1 if meridiem else 0) <= hour <= top or minute > 59:
        raise IntakeError(f"{where}: {text!r} is not a real time; {_HOURS_HELP}")
    return _Clock(hour, minute, meridiem)


def _resolve_span(start: _Clock, end: _Clock) -> tuple[time, time]:
    """Fill in a missing am/pm the way a person would read it.

    "8-5" means 8am to 5pm and "1-5pm" means 1pm to 5pm, even though neither
    says so. Owners write hours like this all the time, and asking them to
    rewrite it would be a worse experience than guessing the only sane reading.
    """
    closes = end.resolve()
    if start.meridiem is None and end.meridiem and 1 <= start.hour <= 12:
        same_half = start.resolve(end.meridiem)
        opens = same_half if same_half < closes else start.resolve("am")
    else:
        opens = start.resolve()
    if end.meridiem is None and closes <= opens and closes.hour < 12:
        closes = closes.replace(hour=closes.hour + 12)
    return opens, closes


def parse_hours(value: Any, where: str = "hours") -> tuple[time, time] | None:
    """Turn one day's hours into (open, close), or None when closed."""
    if value is None or value is False:  # YAML reads a bare `off` or `no` as False
        return None
    if isinstance(value, (list, tuple)) and len(value) == 2:
        value = f"{value[0]}-{value[1]}"
    if not isinstance(value, str):
        raise IntakeError(f"{where}: expected opening hours, got {value!r}; {_HOURS_HELP}")
    if value.strip().lower() in _CLOSED_WORDS:
        return None
    parts = _SEPARATOR.split(value.strip())
    if len(parts) != 2:
        raise IntakeError(f"{where}: can't read {value!r} as opening hours; {_HOURS_HELP}")
    opens, closes = _resolve_span(*(_parse_clock(part, where) for part in parts))
    if opens >= closes:
        raise IntakeError(
            f"{where}: {value!r} closes before it opens. Hours that run past midnight "
            "are not supported; end the day at '11:59pm' instead"
        )
    return opens, closes


_DAY_ALIASES = {alias: day for day, name in DAY_NAMES.items()
                for alias in (day, name.lower(), name.lower() + "s")}
_DAY_ALIASES.update({"tues": "tue", "weds": "wed", "thur": "thu", "thurs": "thu"})
_DAY_GROUPS = {"weekdays": DAYS[:5], "weekends": DAYS[5:], "daily": DAYS, "every day": DAYS}


def _one_day(text: str, key: Any) -> str:
    try:
        return _DAY_ALIASES[text.strip()]
    except KeyError:
        raise IntakeError(
            f"hours: {key!r} is not a day. Use {', '.join(DAYS)}, a range like "
            "'mon-fri', or 'weekdays' / 'weekends'"
        ) from None


def expand_days(key: Any) -> list[str]:
    """The days a key such as 'mon', 'Monday', 'mon-fri' or 'weekdays' covers."""
    text = str(key).strip().lower()
    if text in _DAY_GROUPS:
        return list(_DAY_GROUPS[text])
    parts = _SEPARATOR.split(text)
    if len(parts) == 1:
        return [_one_day(text, key)]
    if len(parts) != 2:
        raise IntakeError(f"hours: can't read {key!r} as a range of days; use 'mon-fri'")
    first, last = (DAYS.index(_one_day(part, key)) for part in parts)
    if first > last:
        raise IntakeError(f"hours: {key!r} runs backwards; list those days separately")
    return DAYS[first:last + 1]


def _parse_hours_section(raw: Any) -> Hours:
    """Later lines win, so 'mon-fri: 8-5' followed by 'fri: 8-4' does what it says."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise IntakeError("hours: expected one line per day, like 'mon: 8am-5pm'")
    hours: Hours = {}
    for key, value in raw.items():
        span = parse_hours(value, f"hours.{key}")
        for day in expand_days(key):
            hours.pop(day, None)
            if span:
                hours[day] = span
    return {day: hours[day] for day in DAYS if day in hours}


# --------------------------------------------------------------------------
# Everything else
# --------------------------------------------------------------------------

def _text(value: Any, where: str) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        raise IntakeError(f"{where}: expected a line of text, got {type(value).__name__}")
    return str(value).strip()


def _text_list(value: Any, where: str) -> tuple[str, ...]:
    """A list of lines. A single line on its own is accepted as a list of one."""
    if value is None:
        return ()
    items = value if isinstance(value, list) else [value]
    lines = (_text(item, f"{where}[{n}]") for n, item in enumerate(items, 1))
    return tuple(line for line in lines if line)


def _mapping(value: Any, where: str, allowed: tuple[str, ...]) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise IntakeError(f"{where}: expected fields ({', '.join(allowed)}), got {value!r}")
    for key in value:
        if key not in allowed:
            raise IntakeError(f"{where}: unknown field {key!r}.{_suggest(key, allowed)}")
    return value


def _suggest(key: Any, allowed: tuple[str, ...]) -> str:
    close = difflib.get_close_matches(str(key), allowed, n=1)
    return (f" Did you mean {close[0]!r}?" if close
            else f" Allowed fields: {', '.join(allowed)}")


def _entries(value: Any, where: str) -> list[Any]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise IntakeError(f"{where}: expected a list with one '- ' entry per item")
    return value


def _price(value: Any, where: str) -> str:
    """Prices stay text because owners say things like 'Free' or '$120, applied to the repair'."""
    if isinstance(value, bool):
        raise IntakeError(f"{where}: expected a price like 69 or '$69', got {value!r}")
    if isinstance(value, int):
        return f"${value}"
    if isinstance(value, float):
        return f"${value:.2f}"
    return _text(value, where)


def _parse_business(raw: Any) -> Business:
    fields = _mapping(raw, "business", ("name", "phone", "address", "timezone", "industry"))
    values = {key: _text(fields.get(key), f"business.{key}") for key in
              ("name", "phone", "address", "timezone", "industry")}
    if not values["name"]:
        raise IntakeError("business.name is required: add the name callers know the "
                          "business by")
    return Business(**values)


def _parse_appointments(raw: Any) -> tuple[bool, int | None]:
    fields = _mapping(raw, "appointments", ("offered", "length_minutes"))
    offered = fields.get("offered", False)
    if not isinstance(offered, bool):
        raise IntakeError(f"appointments.offered: write true or false, got {offered!r}")
    length = fields.get("length_minutes")
    if length is None:
        return offered, None
    if isinstance(length, bool) or not isinstance(length, int) \
            or not MIN_SLOT_MINUTES <= length <= MAX_SLOT_MINUTES:
        raise IntakeError(
            f"appointments.length_minutes: write a whole number of minutes between "
            f"{MIN_SLOT_MINUTES} and {MAX_SLOT_MINUTES}, got {length!r}"
        )
    return offered, length


def _parse_services(raw: Any) -> tuple[Service, ...]:
    services = []
    for number, item in enumerate(_entries(raw, "services"), 1):
        where = f"services[{number}]"
        if isinstance(item, str):
            item = {"name": item}
        fields = _mapping(item, where, ("name", "price"))
        name = _text(fields.get("name"), f"{where}.name")
        if not name:
            raise IntakeError(f"{where}: every service needs a name")
        services.append(Service(name, _price(fields.get("price"), f"{where}.price")))
    return tuple(services)


def _parse_questions(raw: Any) -> tuple[Question, ...]:
    questions = []
    for number, item in enumerate(_entries(raw, "common_questions"), 1):
        where = f"common_questions[{number}]"
        fields = _mapping(item, where, ("question", "answer"))
        question = _text(fields.get("question"), f"{where}.question")
        answer = _text(fields.get("answer"), f"{where}.answer")
        if not question or not answer:
            raise IntakeError(f"{where}: needs both a 'question' and the 'answer' the "
                              "receptionist should give")
        questions.append(Question(question, answer))
    return tuple(questions)


def _parse_hand_off(raw: Any) -> HandOff:
    fields = _mapping(raw, "hand_off", ("when", "to", "phone", "after_hours"))
    return HandOff(
        when=_text_list(fields.get("when"), "hand_off.when"),
        to=_text(fields.get("to"), "hand_off.to"),
        phone=_text(fields.get("phone"), "hand_off.phone"),
        after_hours=_text(fields.get("after_hours"), "hand_off.after_hours"),
    )


def _parse_goals(raw: Any) -> tuple[Goal, ...]:
    goals = []
    for number, item in enumerate(_entries(raw, "goals"), 1):
        where = f"goals[{number}]"
        fields = _mapping(item, where, ("metric", "today", "target"))
        metric = _text(fields.get("metric"), f"{where}.metric")
        if not metric:
            raise IntakeError(f"{where}: needs a 'metric', such as 'Missed calls'")
        goals.append(Goal(metric, _text(fields.get("today"), f"{where}.today"),
                          _text(fields.get("target"), f"{where}.target")))
    return tuple(goals)


def _parse_calls_per_day(raw: Any) -> int | None:
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0:
        raise IntakeError(f"calls_per_day: write a rough whole number like 40, got {raw!r}")
    return raw


def parse_intake(raw: Any) -> Intake:
    """Validate a raw mapping and turn it into an Intake."""
    if not isinstance(raw, dict):
        raise IntakeError("the intake must be a set of sections, starting with 'business:'")
    for key in raw:
        if key not in SECTIONS:
            raise IntakeError(f"unknown section {key!r}.{_suggest(key, SECTIONS)}")
    offered, slot_minutes = _parse_appointments(raw.get("appointments"))
    return Intake(
        business=_parse_business(raw.get("business")),
        hours=_parse_hours_section(raw.get("hours")),
        appointments_offered=offered,
        slot_minutes=slot_minutes,
        services=_parse_services(raw.get("services")),
        common_questions=_parse_questions(raw.get("common_questions")),
        never_do=_text_list(raw.get("never_do"), "never_do"),
        hand_off=_parse_hand_off(raw.get("hand_off")),
        voice=_text(raw.get("voice"), "voice"),
        goals=_parse_goals(raw.get("goals")),
        calls_per_day=_parse_calls_per_day(raw.get("calls_per_day")),
    )


def load_intake(path: str | Path) -> Intake:
    """Load and validate an intake from a YAML file."""
    try:
        raw = yaml.safe_load(Path(path).read_text())
    except FileNotFoundError:
        raise IntakeError(f"intake file not found: {path}") from None
    except yaml.YAMLError as exc:
        raise IntakeError(f"{path} is not valid YAML: {exc}") from None
    return parse_intake(raw)
