"""Readiness review: what is still missing before this agent can take calls.

Each rule looks at one thing and, when it finds a gap, says what the gap costs
in plain English and what to ask the owner to close it. The review is the
agenda for the next conversation with the owner, not a lint report.
"""
from __future__ import annotations

import re
import zoneinfo
from dataclasses import dataclass
from datetime import time
from typing import Callable

from .intake import DAY_NAMES, DAYS, EARLIEST_USUAL_OPENING, END_OF_DAY, Intake
from .templates import TEMPLATE_MARK

BLOCKER, WARNING, INFO = "blocker", "warning", "info"
SEVERITIES = (BLOCKER, WARNING, INFO)
# A blocker alone should make the score look bad; a few warnings should not.
PENALTY = {BLOCKER: 25, WARNING: 7, INFO: 2}
LONG_SLOT_MINUTES = 120
DEFAULT_SLOT_MINUTES = 60
_TIMEZONE = re.compile(r"^(UTC|[A-Za-z_]+(/[A-Za-z0-9_+-]+)+)$")


@dataclass(frozen=True)
class Finding:
    severity: str
    field: str
    message: str
    ask: str


@dataclass(frozen=True)
class Review:
    findings: tuple[Finding, ...]

    def of(self, severity: str) -> list[Finding]:
        return [f for f in self.findings if f.severity == severity]

    @property
    def score(self) -> int:
        return max(0, 100 - sum(PENALTY[f.severity] for f in self.findings))

    @property
    def ready(self) -> bool:
        """Ready means nothing would make the agent wrong or stranded on day one."""
        return not self.of(BLOCKER)


Rule = Callable[[Intake], list[Finding]]


def _digits(text: str) -> int:
    return sum(ch.isdigit() for ch in text)


def _phone(intake: Intake) -> list[Finding]:
    phone = intake.business.phone
    if not phone:
        return [Finding(BLOCKER, "business.phone",
                        "No business phone number. Callers who get cut off during a "
                        "hand-off are told to call this number.",
                        "What number should callers use to reach the business directly?")]
    if _digits(phone) < 7:
        return [Finding(WARNING, "business.phone",
                        f"The phone number {phone!r} looks incomplete.",
                        "Can you confirm the full phone number, with area code?")]
    return []


def _address(intake: Intake) -> list[Finding]:
    if intake.business.address:
        return []
    return [Finding(WARNING, "business.address",
                    "No address. The agent cannot tell callers where to find you.",
                    "What address should we give callers? If you don't take walk-ins, "
                    "say so and we'll add that as an answer instead.")]


def valid_timezone(name: str) -> bool:
    """True if `name` is a 'Region/City' (or UTC) name the timezone database knows."""
    if not _TIMEZONE.match(name):
        return False
    try:
        zoneinfo.ZoneInfo(name)
    except Exception:
        # With no timezone database installed nothing resolves; fall back to the shape.
        return not zoneinfo.available_timezones()
    return True


def _timezone(intake: Intake) -> list[Finding]:
    timezone = intake.business.timezone
    if not timezone:
        return [Finding(WARNING, "business.timezone",
                        "No timezone, so the agent would assume UTC and get 'today' and "
                        "'open now' wrong.",
                        "What city are you in? We'll set the timezone from that "
                        "(for example America/Denver).")]
    if not valid_timezone(timezone):
        return [Finding(WARNING, "business.timezone",
                        f"{timezone!r} is not a timezone name the agent can use, so it is "
                        "left out of business.yaml and the agent would run on UTC and get "
                        "'today' and 'open now' wrong.",
                        "Use the 'Region/City' form, for example America/Denver.")]
    return []


def _hours(intake: Intake) -> list[Finding]:
    if intake.hours:
        return []
    findings = [Finding(BLOCKER, "hours",
                        "No opening hours. 'When are you open?' is the most common "
                        "call, and the agent would have no answer.",
                        "What are your hours for each day of the week?")]
    if intake.appointments_offered:
        findings.append(Finding(
            BLOCKER, "appointments",
            "Appointments are offered but there are no hours to book them in, so "
            "every booking request would fail.",
            "Which days and times can customers book?"))
    return findings


def _slot_length(intake: Intake) -> list[Finding]:
    if not intake.appointments_offered:
        return []
    if intake.slot_minutes is None:
        return [Finding(INFO, "appointments.length_minutes",
                        f"No appointment length given; {DEFAULT_SLOT_MINUTES} minutes "
                        "will be used.",
                        "How long should we block out for a typical appointment?")]
    if intake.slot_minutes > LONG_SLOT_MINUTES:
        return [Finding(WARNING, "appointments.length_minutes",
                        f"Every appointment is {intake.slot_minutes} minutes, which "
                        "leaves very few bookable slots in a day.",
                        "Is that right for every service, or only the longest one?")]
    return []


def _services(intake: Intake) -> list[Finding]:
    if not intake.services:
        return [Finding(WARNING, "services",
                        "No services listed. The agent cannot say what you do or what "
                        "it costs.",
                        "What are the five things callers ask for most, and what does "
                        "each cost?")]
    unpriced = [s.name for s in intake.services if not s.price]
    if not unpriced:
        return []
    return [Finding(WARNING, "services",
                    f"No price for: {', '.join(unpriced)}. The agent will say 'please "
                    "call for pricing', which sends the caller back to your staff.",
                    "Can you give a price, a starting price or a range for each? "
                    "'Varies, free estimate' is a fine answer.")]


def _common_questions(intake: Intake) -> list[Finding]:
    if intake.common_questions:
        return []
    return [Finding(WARNING, "common_questions",
                    "No common questions. Anything beyond hours and prices will get "
                    "'I'm not sure, can I take a message?'.",
                    "What do callers ask that your front desk answers from memory? "
                    "Parking, payment, insurance, walk-ins?")]


def _never_do(intake: Intake) -> list[Finding]:
    if intake.never_do:
        return []
    return [Finding(WARNING, "never_do",
                    "No hard limits. The agent has nothing telling it what it must "
                    "never promise on your behalf.",
                    "What should the receptionist never say or promise? Think quotes, "
                    "deadlines, diagnoses and discounts.")]


def _hand_off_rules(intake: Intake) -> list[Finding]:
    if intake.hand_off.when:
        return []
    return [Finding(WARNING, "hand_off.when",
                    "No hand-off rules. The agent will not know which calls need a "
                    "person.",
                    "Which calls should always go to a person? Complaints, billing, "
                    "emergencies?")]


def _hand_off_contact(intake: Intake) -> list[Finding]:
    hand_off = intake.hand_off
    if not hand_off.to and not hand_off.phone:
        return [Finding(BLOCKER, "hand_off.to",
                        "No one is named to receive hand-offs. An upset caller or an "
                        "emergency would have nowhere to go.",
                        "Who takes the calls the agent can't handle, and what number "
                        "reaches them?")]
    if not hand_off.phone:
        return [Finding(WARNING, "hand_off.phone",
                        f"No direct number for {hand_off.to}. Hand-offs would ring the "
                        "main line, which the agent is answering.",
                        f"What number reaches {hand_off.to} directly?")]
    if not hand_off.to:
        return [Finding(WARNING, "hand_off.to",
                        "There is a hand-off number but no name, so the agent cannot "
                        "tell callers who will pick up.",
                        f"Who answers {hand_off.phone}?")]
    return []


def _after_hours(intake: Intake) -> list[Finding]:
    if intake.hand_off.after_hours:
        return []
    return [Finding(INFO, "hand_off.after_hours",
                    "Nothing says what happens to hand-offs when you're closed.",
                    "After hours, should the agent take a message, or is there a "
                    "number for real emergencies?")]


def _voice(intake: Intake) -> list[Finding]:
    if intake.voice:
        return []
    return [Finding(INFO, "voice",
                    "No voice described; the agent will default to friendly and brief.",
                    "How does your best front-desk person sound on the phone?")]


def _goals(intake: Intake) -> list[Finding]:
    if not intake.goals:
        return [Finding(WARNING, "goals",
                        "No goals, so there is no way to tell whether the rollout "
                        "worked.",
                        "What would make this worth it in three months? Fewer missed "
                        "calls, fewer interruptions, more bookings?")]
    vague = [g.metric for g in intake.goals if not g.target]
    if not vague:
        return []
    return [Finding(WARNING, "goals",
                    f"No target for: {', '.join(vague)}. Without a number there is "
                    "nothing to measure against.",
                    "Where is each of these today, and where do you want it?")]


def _call_volume(intake: Intake) -> list[Finding]:
    if intake.calls_per_day == 0:
        return [Finding(INFO, "calls_per_day",
                        "The intake says 0 calls a day, so the rollout plan sizes its test "
                        "phase with the default batch.",
                        "Is 0 right (a new line, perhaps), or is the real number missing?")]
    if intake.calls_per_day is not None:
        return []
    return [Finding(INFO, "calls_per_day",
                    "No call volume, so the rollout plan cannot size its test phases.",
                    "Roughly how many calls do you get on a normal day?")]


def _clock(moment: time) -> str:
    return f"{moment.hour % 12 or 12}:{moment.minute:02d} {'am' if moment.hour < 12 else 'pm'}"


def _day_runs(intake: Intake, days: list[str]) -> list[str]:
    """'Mon 1:00 pm–5:00 pm', 'Tue–Thu 8:00 am–5:00 pm': neighbouring days with the same
    hours are written as one run."""
    runs: list[list[str]] = []
    for day in days:
        previous = runs[-1][-1] if runs else None
        if previous and DAYS.index(day) == DAYS.index(previous) + 1 \
                and intake.hours[day] == intake.hours[previous]:
            runs[-1].append(day)
        else:
            runs.append([day])
    out = []
    for run in runs:
        opens, closes = intake.hours[run[0]]
        label = DAY_NAMES[run[0]][:3] + (f"–{DAY_NAMES[run[-1]][:3]}" if len(run) > 1 else "")
        out.append(f"{label} {_clock(opens)}–{_clock(closes)}")
    return out


def _hours_read_back(intake: Intake) -> list[Finding]:
    """Hours written as bare numbers were guessed at, so say the guess out loud."""
    inferred = [day for day in intake.inferred_hours if day in intake.hours]
    if not inferred:
        return []
    return [Finding(INFO, "hours",
                    "Some hours were written without am or pm and were read as: "
                    + "; ".join(_day_runs(intake, inferred)) + ".",
                    "Is that right? Writing am and pm (like '1pm-5pm') removes the doubt.")]


def _early_opening(intake: Intake) -> list[Finding]:
    early = [day for day, (opens, closes) in intake.hours.items()
             if opens < EARLIEST_USUAL_OPENING and (opens, closes) != (time(0), END_OF_DAY)]
    if not early:
        return []
    return [Finding(WARNING, "hours",
                    "Opening before 5 am: " + "; ".join(_day_runs(intake, early)) + ". "
                    "That is unusual, and often means am and pm were mixed up.",
                    "Is that really when you open?")]


def _fold(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", text.lower()).split())


def _service_conflicts(intake: Intake) -> list[Finding]:
    by_name: dict[str, list] = {}
    for service in intake.services:
        by_name.setdefault(_fold(service.name), []).append(service)
    findings = []
    for group in by_name.values():
        if len(group) < 2:
            continue
        prices = list(dict.fromkeys(s.price or "no price" for s in group))
        if len(prices) > 1:
            findings.append(Finding(
                BLOCKER, "services",
                f"{group[0].name} is listed {len(group)} times with different prices "
                f"({', '.join(prices)}). The agent would quote one of them, and it may be "
                "the wrong one.",
                f"What is the one price for {group[0].name}? If they are different "
                "services, give them different names."))
        else:
            findings.append(Finding(
                WARNING, "services", f"{group[0].name} is listed {len(group)} times.",
                "Is that a copy-paste slip, or are these different services that need "
                "different names?"))
    return findings


def _question_conflicts(intake: Intake) -> list[Finding]:
    by_question: dict[str, list] = {}
    for item in intake.common_questions:
        by_question.setdefault(_fold(item.question), []).append(item)
    findings = []
    for group in by_question.values():
        if len(group) < 2:
            continue
        answers = list(dict.fromkeys(_fold(q.answer) for q in group))
        if len(answers) > 1:
            findings.append(Finding(
                BLOCKER, "common_questions",
                f"{group[0].question!r} is answered {len(group)} times with different "
                "answers. The agent would give one of them, and it may be the wrong one.",
                "Which answer is right?"))
        else:
            findings.append(Finding(
                WARNING, "common_questions",
                f"{group[0].question!r} is listed {len(group)} times.",
                "Can the repeat be removed?"))
    return findings


_SAYS_OPEN = re.compile(r"\bopen\b|\d")
_SAYS_CLOSED = re.compile(r"\b(closed|not open|aren'?t open|isn'?t open|except|no)\b", re.I)


def _closed_day_answers(intake: Intake) -> list[Finding]:
    """An answer that talks about being open on a day the hours mark as closed."""
    if not intake.hours:
        return []
    findings = []
    for item in intake.common_questions:
        if _SAYS_CLOSED.search(item.answer) or not _SAYS_OPEN.search(item.answer.lower()):
            continue
        named = [DAY_NAMES[day] for day in intake.closed_days()
                 if re.search(rf"\b{DAY_NAMES[day]}s?\b", item.answer, re.I)]
        if named:
            days = " and ".join(named)
            findings.append(Finding(
                WARNING, "common_questions",
                f"The answer to {item.question!r} talks about {days}, but the hours say "
                f"you are closed on {days}. A caller could be told both.",
                f"Are you open on {days}? Fix whichever of the hours or the answer is "
                "out of date."))
    return findings


def _hand_off_same_number(intake: Intake) -> list[Finding]:
    main = re.sub(r"\D", "", intake.business.phone)
    direct = re.sub(r"\D", "", intake.hand_off.phone)
    if len(direct) < 7 or main != direct:
        return []
    return [Finding(WARNING, "hand_off.phone",
                    f"Hand-offs go to {intake.hand_off.phone}, the same number as the main "
                    "line the agent answers, so a transferred caller would reach the agent "
                    "again.",
                    "Is there a direct line, a mobile or an extension that reaches "
                    f"{intake.hand_off.to or 'a person'}?")]


_HAND_OFF_VERB = re.compile(
    r"\b(transfer\w*|escalat\w+|hand(?:s|ing)?\s+(?:\w+\s+)?(?:off|over)|connect\w*|"
    r"put\s+(?:\w+\s+){0,2}through|pass\s+(?:\w+\s+){0,2}(?:on\s+)?to)\b", re.I)
_RULE_FILLER = {"caller", "callers", "call", "calls", "calling", "anything", "about", "asks",
                "never", "with", "that", "from", "this", "such", "when", "they", "them",
                "their", "anyone", "someone", "have", "transfer", "transfers", "right"}


def _rule_words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{4,}", text.lower())} - _RULE_FILLER


def _never_do_vs_hand_off(intake: Intake) -> list[Finding]:
    """A limit that forbids handing off, next to a rule that requires it.

    Only the obvious case is caught: a never-do line that talks about transferring
    or escalating while hand-off rules exist. Subtler contradictions need a person.
    """
    if not intake.hand_off.when:
        return []
    findings = []
    for limit in intake.never_do:
        if not _HAND_OFF_VERB.search(limit):
            continue
        clash = next((rule for rule in intake.hand_off.when
                      if _rule_words(rule) & _rule_words(limit)), None)
        against = (f"the hand-off rule {clash!r}" if clash
                   else f"the {len(intake.hand_off.when)} hand-off rule(s)")
        findings.append(Finding(
            WARNING, "never_do",
            f"The limit {limit!r} looks like it contradicts {against}. The agent cannot "
            "follow both.",
            "Which one wins? Reword the limit so it says exactly which calls must not "
            "be handed off."))
    return findings


def _text_fields(intake: Intake) -> list[tuple[str, str]]:
    """Every line of owner text with the field it came from, for whole-intake checks."""
    business = intake.business
    hand_off = intake.hand_off
    fields = [("business.name", business.name), ("business.phone", business.phone),
              ("business.address", business.address), ("business.timezone", business.timezone),
              ("hand_off.to", hand_off.to), ("hand_off.phone", hand_off.phone),
              ("hand_off.after_hours", hand_off.after_hours), ("voice", intake.voice)]
    fields += [(f"services[{n}]", f"{s.name} {s.price}")
               for n, s in enumerate(intake.services, 1)]
    fields += [(f"common_questions[{n}]", f"{q.question} {q.answer}")
               for n, q in enumerate(intake.common_questions, 1)]
    fields += [(f"never_do[{n}]", line) for n, line in enumerate(intake.never_do, 1)]
    fields += [(f"hand_off.when[{n}]", line) for n, line in enumerate(intake.hand_off.when, 1)]
    fields += [(f"goals[{n}]", f"{g.metric} {g.today} {g.target}")
               for n, g in enumerate(intake.goals, 1)]
    return [(name, text) for name, text in fields if text]


def _unconfirmed_template(intake: Intake) -> list[Finding]:
    """Template lines are a stranger's guess about this business until the owner says so."""
    marked = [name for name, text in _text_fields(intake) if TEMPLATE_MARK.strip() in text]
    if not marked:
        return []
    count = f"{len(marked)} line{'' if len(marked) == 1 else 's'}"
    return [Finding(BLOCKER, "template",
                    f"{count} still come from an industry template and have not been "
                    f"confirmed: {', '.join(marked)}. They describe a typical business, "
                    "not this one.",
                    f"Go through each line with the owner: keep it by deleting "
                    f"'{TEMPLATE_MARK.strip()}', reword it, or delete it.")]


_PLACEHOLDER = re.compile(r"\[[^\]]+\]")


def _placeholders(intake: Intake) -> list[Finding]:
    """A [bracketed placeholder] left in would be read out to callers word for word."""
    found = [name for name, text in _text_fields(intake) if _PLACEHOLDER.search(text)]
    if not found:
        return []
    return [Finding(BLOCKER, "placeholders",
                    f"Placeholder text in square brackets is still in: {', '.join(found)}. "
                    "The agent would say it to callers as written.",
                    "What should each placeholder say? Replace it with the real answer, "
                    "or delete the line.")]


RULES: tuple[Rule, ...] = (
    _unconfirmed_template, _placeholders, _phone, _address, _timezone, _hours, _hours_read_back, _early_opening, _slot_length,
    _services, _service_conflicts, _common_questions, _question_conflicts,
    _closed_day_answers, _never_do, _never_do_vs_hand_off, _hand_off_rules,
    _hand_off_contact, _hand_off_same_number, _after_hours, _voice, _goals, _call_volume,
)


def review(intake: Intake) -> Review:
    """Run every rule and return the findings, most serious first."""
    findings = [finding for rule in RULES for finding in rule(intake)]
    findings.sort(key=lambda f: SEVERITIES.index(f.severity))  # stable within a severity
    return Review(tuple(findings))


def summary_line(result: Review) -> str:
    counts = ", ".join(
        f"{len(found)} {severity}{'' if len(found) == 1 else 's'}"
        for severity in SEVERITIES if (found := result.of(severity))
    ) or "no findings"
    status = "READY" if result.ready else "NOT READY"
    return f"Score: {result.score}/100 - {status} ({counts})"


def to_text(business_name: str, result: Review) -> str:
    """The review as the CLI prints it."""
    lines = [f"Readiness review: {business_name}", summary_line(result)]
    for finding in result.findings:
        lines += ["", f"{finding.severity.upper():<8} {finding.field}",
                  f"  {finding.message}", f"  Ask: {finding.ask}"]
    return "\n".join(lines)
