"""Contract check for `agent-kit report` against the receptionist's real call log.

Skipped unless `receptionist` can be imported. It replays the calls behind
`tests/fixtures/calls.jsonl` through the receptionist's rule backend, writes
them with the real `CallLog`, and checks that (a) the fresh log has the fields
the report reads and (b) the report gives the same numbers as for the fixture.
If the receptionist changes its log format, this fails before the report
silently starts reading zeros.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest

receptionist = pytest.importorskip("receptionist")
calllog = pytest.importorskip("receptionist.calllog")

from agent_kit.build import CONFIG_FILE, build, write_outputs  # noqa: E402
from agent_kit.intake import load_intake  # noqa: E402
from agent_kit.report import compute, load_calls  # noqa: E402

from conftest import EXAMPLES  # noqa: E402

FIXTURE = Path(__file__).parent.parent / "fixtures" / "calls.jsonl"
FIELDS_READ = {"started", "tool_calls", "bookings", "messages", "handed_off",
               "handoff_kind", "handoff_reason"}
# The calls behind the fixture: business-local start time and what the caller says.
CALLS = [
    (datetime(2026, 12, 7, 9, 5), ["What are your hours?"]),
    (datetime(2026, 12, 7, 10, 40), ["How much is your oil change?"]),
    (datetime(2026, 12, 7, 11, 15), ["I want a refund for my last visit."]),
    (datetime(2026, 12, 7, 19, 30), ["Can I book an appointment for tomorrow at 10am?",
                                     "My name is Sam Lee", "303-555-0100"]),
    (datetime(2026, 12, 8, 7, 10), ["Is there a shuttle?"]),
    (datetime(2026, 12, 8, 13, 0), ["Can I speak to a manager?"]),
    (datetime(2026, 12, 8, 14, 20), ["Can you take a message?",
                                     "My name is Sam Lee, 303-555-0100"]),
    (datetime(2026, 12, 9, 22, 45), ["Do you work on diesel trucks?"]),
]


@pytest.fixture(scope="module")
def fresh_log(tmp_path_factory):
    out = tmp_path_factory.mktemp("calllog")
    write_outputs(build(load_intake(EXAMPLES / "intake.yaml")), out)
    config = receptionist.load_config(out / CONFIG_FILE)
    log = calllog.CallLog(out / "calls.jsonl")
    for moment, lines in CALLS:
        clock = lambda m=moment: m
        agent = receptionist.Receptionist(config, receptionist.RuleBackend(config, clock),
                                          clock=clock)
        for line in lines:
            agent.respond(line)
        log.record(agent)
    return out / "calls.jsonl"


def test_real_call_log_has_every_field_the_report_reads(fresh_log):
    for line in fresh_log.read_text(encoding="utf-8").splitlines():
        assert FIELDS_READ <= set(json.loads(line))


def test_report_numbers_match_the_checked_in_fixture(fresh_log):
    intake = load_intake(EXAMPLES / "intake.yaml")
    assert compute(intake, load_calls(fresh_log)) == compute(intake, load_calls(FIXTURE))
