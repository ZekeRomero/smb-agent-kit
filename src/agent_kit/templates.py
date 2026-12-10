"""Industry starter templates: a partial intake for a kind of business.

Most owners find a blank questionnaire harder than correcting a draft, and the
hard limits and hand-off rules a law office or a dental practice needs are much
the same from one office to the next. A template saves that first hour.

It is still someone else's guess about the owner's business, so every line it
supplies is marked with TEMPLATE_MARK and every business-specific value is a
[bracketed placeholder]. The readiness review treats both as blockers: the
owner confirms a line by deleting the mark, and fills in a placeholder by
replacing it. Nothing from a template can reach a caller unconfirmed unless
someone builds with --force.
"""
from __future__ import annotations

from typing import Any

import yaml

TEMPLATE_MARK = "TEMPLATE: "
PRICE = "[price, a starting price, or 'varies, free estimate']"

_HEADER = """\
# Starting point for {label}, written by `agent-kit init --template {name}`.
#
# Nothing here is about YOUR business yet. Every line that starts with
# "{mark}" is a typical example: keep it by deleting "{mark}", reword it,
# or delete the whole line. Replace every [bracketed placeholder].
# `agent-kit check` will not pass until both are done.
#
# Hours were left out on purpose: add them like `mon-fri: 8am-5pm`.

"""

# Each template: industry label, services, (question, answer) pairs, never-do
# limits and hand-off rules. Answers are placeholders: they are facts only the
# owner knows. Limits and rules are conservative on purpose; it is easier for
# an owner to loosen a rule than to discover a missing one on a real call.
_TEMPLATES: dict[str, dict[str, Any]] = {
    "auto-repair": {
        "industry": "Auto repair",
        "services": ["Oil change", "Brake inspection", "Diagnostic", "Tire rotation",
                     "State inspection"],
        "questions": [
            ("Do I need an appointment, or can I walk in?", "[appointments or walk-ins]"),
            ("Is there a shuttle or loaner car?", "[yes or no, and any limits]"),
            ("Do you work on my make of car?", "[makes you service, and any you don't]"),
            ("Do you offer a warranty on repairs?", "[warranty terms]"),
        ],
        "never_do": [
            "Quote a price for a repair that has not been diagnosed",
            "Promise that a car will be ready by a specific time",
            "Tell a caller a car is safe to drive",
        ],
        "hand_off": [
            "A safety emergency, such as brakes failing right now",
            "Anything about a bill, refund or warranty dispute",
            "The caller is upset or asks for a manager",
        ],
    },
    "dental": {
        "industry": "Dental office",
        "services": ["New patient exam and cleaning", "Cleaning", "Whitening",
                     "Emergency visit"],
        "questions": [
            ("Do you take my insurance?", "[plans you accept, or 'we bill most PPO plans']"),
            ("Are you accepting new patients?", "[yes or no]"),
            ("What should I bring to my first visit?", "[ID, insurance card, forms]"),
            ("What is your cancellation policy?", "[notice needed and any fee]"),
        ],
        "never_do": [
            "Give clinical or medical advice, including whether a symptom is serious",
            "Recommend or comment on any medication or dose",
            "Confirm that a treatment is covered by a caller's insurance",
            "Discuss a patient's records or appointments with anyone but the patient",
        ],
        "hand_off": [
            "A dental emergency: severe pain, swelling, bleeding that will not stop, "
            "or a knocked-out tooth",
            "Any question about a treatment plan, symptoms or medication",
            "Anything about a bill, insurance claim or refund",
            "The caller is upset or asks for the office manager",
        ],
    },
    "law": {
        "industry": "Law office",
        "services": ["Initial consultation", "[practice area, such as estate planning]"],
        "questions": [
            ("What areas of law do you practice?", "[practice areas]"),
            ("Is the first consultation free?", "[yes, or the consultation fee]"),
            ("What should I bring to a consultation?", "[documents to bring]"),
        ],
        "never_do": [
            "Give legal advice or say what a caller should do about their situation",
            "Say whether a caller has a case or predict an outcome",
            "Promise that the firm will take a case",
            "Discuss any client or matter, or confirm that someone is a client",
            "Quote a fee for a matter beyond the listed consultation price",
        ],
        "hand_off": [
            "Anything about an active case or an existing client matter",
            "A court date, filing deadline or statute-of-limitations question",
            "The caller is in danger or describes an emergency",
            "Opposing counsel, a court or another lawyer is calling",
            "The caller is upset or asks for an attorney by name",
        ],
    },
    "accounting": {
        "industry": "Accounting firm",
        "services": ["Individual tax return", "Business tax return", "Bookkeeping",
                     "Payroll"],
        "questions": [
            ("What documents do I need for my tax return?", "[document checklist]"),
            ("Are you taking new clients this season?", "[yes or no]"),
            ("Can you help if I received a letter from the IRS?", "[yes or no, and how]"),
            ("How do I send you my documents?", "[portal, email or drop-off]"),
        ],
        "never_do": [
            "Give tax advice or say what a caller can deduct or owes",
            "Promise a refund amount or a filing date",
            "Discuss any client's return, account or balance, or confirm someone is a client",
            "Ask for a full Social Security number, bank account or card number on the call",
        ],
        "hand_off": [
            "A notice or letter from the IRS or a state tax agency",
            "A filing or payment deadline in the next few days",
            "An existing client asking about their return, books or bill",
            "The caller is upset or asks for a partner by name",
        ],
    },
    "home-services": {
        "industry": "Home services contractor",
        "services": ["Service call", "Free estimate", "Maintenance plan"],
        "questions": [
            ("What areas do you serve?", "[towns or zip codes]"),
            ("Are you licensed and insured?", "[license number and insurer, if you share them]"),
            ("Do you charge for estimates?", "[yes or no, and how much]"),
            ("Do you offer emergency service?", "[hours and any extra charge]"),
        ],
        "never_do": [
            "Quote a price for a job nobody has seen",
            "Promise an arrival time or a completion date",
            "Tell a caller how to fix the problem themselves",
            "Tell a caller a situation is safe",
        ],
        "hand_off": [
            "A safety emergency: a gas smell, sparking, flooding or no heat in freezing "
            "weather. Tell gas callers to leave the building and call the gas company or 911",
            "A problem with work you already did, or a warranty claim",
            "Anything about a bill, deposit or refund",
            "The caller is upset or asks for the owner",
        ],
    },
}


TEMPLATES = sorted(_TEMPLATES)


def _marked(text: str) -> str:
    return f"{TEMPLATE_MARK}{text}"


def _intake(spec: dict[str, Any]) -> dict[str, Any]:
    """The template as raw intake data, in the order the questionnaire asks."""
    return {
        "business": {"name": "[Your business name]", "phone": "[main phone number]",
                     "address": "[street address]", "timezone": "[Region/City]",
                     "industry": spec["industry"]},
        "appointments": {"offered": True, "length_minutes": 60},
        "services": [{"name": _marked(name), "price": PRICE} for name in spec["services"]],
        "common_questions": [{"question": _marked(q), "answer": a}
                             for q, a in spec["questions"]],
        "never_do": [_marked(line) for line in spec["never_do"]],
        "hand_off": {"when": [_marked(line) for line in spec["hand_off"]],
                     "to": "[who takes hand-offs]", "phone": "[their direct number]",
                     "after_hours": "[what happens to hand-offs when you are closed]"},
        "voice": "Friendly and brief.",
        "goals": [{"metric": "Missed calls", "today": "[your estimate]",
                   "target": "under 5%"}],
    }


def render_template(name: str) -> str:
    """The template as an intake YAML file with instructions at the top."""
    if name not in _TEMPLATES:
        raise KeyError(f"no template {name!r}; choose one of: {', '.join(TEMPLATES)}")
    spec = _TEMPLATES[name]
    header = _HEADER.format(label=spec["industry"].lower(), name=name, mark=TEMPLATE_MARK)
    body = yaml.safe_dump(_intake(spec), sort_keys=False, allow_unicode=True, width=88)
    return header + body
