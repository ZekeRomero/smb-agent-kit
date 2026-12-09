"""Readiness review: what is still missing before this agent can take calls.

Each rule looks at one thing and, when it finds a gap, says what the gap costs
in plain English and what to ask the owner to close it. The review is the
agenda for the next conversation with the owner, not a lint report.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

from .intake import Intake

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


def _timezone(intake: Intake) -> list[Finding]:
    timezone = intake.business.timezone
    if not timezone:
        return [Finding(WARNING, "business.timezone",
                        "No timezone, so the agent would assume UTC and get 'today' and "
                        "'open now' wrong.",
                        "What city are you in? We'll set the timezone from that "
                        "(for example America/Denver).")]
    if not _TIMEZONE.match(timezone):
        return [Finding(WARNING, "business.timezone",
                        f"{timezone!r} is not a standard timezone name, so the agent "
                        "may get the current time wrong.",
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
    if intake.calls_per_day is not None:
        return []
    return [Finding(INFO, "calls_per_day",
                    "No call volume, so the rollout plan cannot size its test phases.",
                    "Roughly how many calls do you get on a normal day?")]


RULES: tuple[Rule, ...] = (
    _phone, _address, _timezone, _hours, _slot_length, _services, _common_questions,
    _never_do, _hand_off_rules, _hand_off_contact, _after_hours, _voice, _goals,
    _call_volume,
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
