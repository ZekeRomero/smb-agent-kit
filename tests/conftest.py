"""Shared intakes. Tests change one field at a time from a complete baseline."""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Callable

import pytest

from agent_kit.intake import Intake, parse_intake

EXAMPLES = Path(__file__).parent.parent / "examples"

COMPLETE: dict[str, Any] = {
    "business": {"name": "Front Range Auto Repair", "phone": "(303) 555-0142",
                 "address": "1200 Example St, Denver, CO", "timezone": "America/Denver",
                 "industry": "Auto repair"},
    "hours": {"mon-thu": "8am-5pm", "fri": "8am-4pm", "sat": "closed"},
    "appointments": {"offered": True, "length_minutes": 60},
    "services": [{"name": "Oil change", "price": 69},
                 {"name": "Diagnostic", "price": "$120, applied to the repair"}],
    "common_questions": [{"question": "Is there a shuttle?",
                          "answer": "Yes, free within 5 miles of the shop."}],
    "never_do": ["Quote a price for a repair that has not been diagnosed"],
    "hand_off": {"when": ["The caller is upset or asks for a manager",
                          "Anything about a bill, refund or warranty dispute"],
                 "to": "Maria", "phone": "(303) 555-0177",
                 "after_hours": "Take a message."},
    "voice": "Friendly and brief.",
    "goals": [{"metric": "Missed calls", "today": "about 30%", "target": "under 5%"}],
    "calls_per_day": 40,
}


@pytest.fixture
def raw() -> dict[str, Any]:
    return copy.deepcopy(COMPLETE)


@pytest.fixture
def make(raw: dict[str, Any]) -> Callable[..., Intake]:
    """Build an intake from the baseline with whole sections replaced or removed."""
    def _make(**sections: Any) -> Intake:
        for key, value in sections.items():
            if value is None:
                raw.pop(key, None)
            else:
                raw[key] = value
        return parse_intake(raw)
    return _make


@pytest.fixture
def complete(make: Callable[..., Intake]) -> Intake:
    return make()
