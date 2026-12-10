"""The post-launch report over the receptionist's call log.

`fixtures/calls.jsonl` is real output of `receptionist.calllog.CallLog`: eight
calls run through the receptionist's rule backend with the example config,
Mon 7 to Wed 9 December 2026, business-local time. Its contents:

  Mon 09:05 hours question          Mon 10:40 price question
  Mon 11:15 refund -> hand-off      Mon 19:30 booking (after hours)
  Tue 07:10 shuttle (after hours)   Tue 13:00 manager -> hand-off
  Tue 14:20 message taken           Wed 22:45 diesel question (after hours)
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import EXAMPLES

from agent_kit.cli import main
from agent_kit.intake import load_intake
from agent_kit.report import (
    ReportError,
    compute,
    goal_rows,
    load_calls,
    phase_checks,
    to_json,
    to_markdown,
)

FIXTURE = Path(__file__).parent / "fixtures" / "calls.jsonl"


@pytest.fixture
def intake():
    return load_intake(EXAMPLES / "intake.yaml")


@pytest.fixture
def stats(intake):
    return compute(intake, load_calls(FIXTURE))


def _record(**fields):
    base = {"business": "X", "started": "2026-12-07T09:00:00-07:00",
            "ended": "2026-12-07T09:02:00-07:00", "turns": 1, "tool_calls": [],
            "bookings": 0, "messages": 0, "handed_off": False, "handoff_kind": None,
            "handoff_reason": None}
    return {**base, **fields}


def test_counts_from_the_real_call_log(stats):
    assert stats.calls == 8
    assert stats.bookings == 1
    assert stats.messages == 1
    assert stats.handed_off == 2
    assert stats.fail_safe == 0
    assert stats.tool_errors == 0
    assert stats.days == 3


def test_rates_follow_their_definitions(stats):
    assert stats.handoff_rate == pytest.approx(2 / 8)
    # contained: no hand-off and no message -> 8 - 2 hand-offs - 1 message
    assert stats.containment_rate == pytest.approx(5 / 8)
    # one call tried to book (availability or booking tool) and it booked
    assert stats.booking_attempts == 1
    assert stats.booking_conversion == pytest.approx(1.0)


def test_hand_off_reasons_are_counted(stats):
    assert stats.handoff_reasons == {"I want a refund for my last visit.": 1,
                                     "Can I speak to a manager?": 1}


def test_after_hours_uses_the_intake_hours_for_that_weekday(stats):
    # Mon 19:30, Tue 07:10 and Wed 22:45 are outside 8am-5pm
    assert stats.after_hours == 3
    assert stats.by_hour[19] == 1 and stats.by_hour[9] == 1


def test_a_closed_day_counts_as_after_hours(intake):
    saturday = _record(started="2026-12-12T11:00:00-07:00")
    assert compute(intake, [saturday]).after_hours == 1


def test_empty_log_gives_no_rates(intake):
    stats = compute(intake, [])
    assert stats.calls == 0 and stats.handoff_rate is None
    assert "No calls" in to_markdown(intake, stats, None)


def test_fail_safe_and_tool_errors_are_counted(intake):
    records = [_record(handed_off=True, handoff_kind="fail_safe"),
               _record(tool_calls=[{"tool": "book_appointment", "ok": False, "error": "x"},
                                   {"tool": "take_message", "ok": False, "skipped": True}])]
    stats = compute(intake, records)
    assert stats.fail_safe == 1 and stats.tool_errors == 1 and stats.tool_error_calls == 1


def test_records_with_an_unreadable_time_are_counted_but_not_placed(intake):
    stats = compute(intake, [_record(started="yesterday")])
    assert stats.calls == 1 and stats.untimed == 1 and sum(stats.by_hour.values()) == 0


def test_load_calls_reports_the_bad_line(tmp_path):
    path = tmp_path / "calls.jsonl"
    path.write_text(json.dumps(_record()) + "\nnot json\n", encoding="utf-8")
    with pytest.raises(ReportError, match="line 2"):
        load_calls(path)


def test_load_calls_missing_file(tmp_path):
    with pytest.raises(ReportError, match="cannot read"):
        load_calls(tmp_path / "nope.jsonl")


def test_goals_table_fills_what_call_logs_can_measure(intake, stats):
    rows = {row["metric"]: row for row in goal_rows(intake, stats)}
    assert rows["Missed calls"]["measured"] == "not measurable from call logs"
    assert "not measurable" in rows["Time staff spend answering routine questions"]["measured"]


def test_goals_table_compares_a_percentage_target(make, stats):
    intake = make(goals=[{"metric": "Hand-off rate", "today": "?", "target": "under 30%"},
                         {"metric": "Calls contained", "target": "at least 80%"}])
    rows = goal_rows(intake, compute(intake, load_calls(FIXTURE)))
    assert rows[0]["measured"] == "25%" and rows[0]["status"] == "met"
    assert rows[1]["measured"] == "62%" and rows[1]["status"] == "not met"


def test_shadow_phase_needs_a_full_batch(intake, stats):
    checks = phase_checks(intake, stats, 1)
    batch = next(c for c in checks if c.name.startswith("Calls run"))
    assert batch.status == "not met" and "40" in batch.name
    assert any(c.status == "needs a person" for c in checks)


def test_after_hours_phase_fails_when_calls_arrive_in_opening_hours(intake, stats):
    checks = {c.name: c for c in phase_checks(intake, stats, 2)}
    opening = next(c for name, c in checks.items() if "opening hours" in name)
    assert opening.status == "not met"   # five fixture calls came in during opening hours


def test_full_hours_phase_reports_the_rollback_rule(intake):
    stats = compute(intake, [_record(handed_off=True, handoff_kind="fail_safe")] * 3
                    + [_record()] * 7)
    checks = phase_checks(intake, stats, 3)
    assert any("Rollback" in c.name and c.status == "not met" for c in checks)


def test_unknown_phase_is_refused(intake, stats):
    with pytest.raises(ReportError, match="phase"):
        phase_checks(intake, stats, 7)


def test_markdown_defines_every_metric(intake, stats):
    text = to_markdown(intake, stats, 2)
    for term in ("Hand-off rate", "Containment rate", "Booking conversion",
                 "After-hours calls", "## Definitions", "Phase 2"):
        assert term in text


def test_json_is_machine_readable(intake, stats):
    data = json.loads(to_json(intake, stats, 1))
    assert data["metrics"]["calls"] == 8
    assert data["metrics"]["handoff_rate"] == pytest.approx(0.25)
    assert data["phase"]["number"] == 1 and data["phase"]["checks"]
    assert data["goals"][0]["metric"] == "Missed calls"


def test_cli_report_writes_markdown_and_json(tmp_path, capsys):
    code = main(["report", "--intake", str(EXAMPLES / "intake.yaml"), "--calls",
                 str(FIXTURE), "--phase", "1", "-o", str(tmp_path)])
    assert code == 0
    assert (tmp_path / "CALL_REPORT.md").read_text(encoding="utf-8").startswith("# Call report")
    json.loads((tmp_path / "call_report.json").read_text(encoding="utf-8"))
    assert "wrote" in capsys.readouterr().out


def test_cli_report_bad_log_exits_2(tmp_path, capsys):
    bad = tmp_path / "calls.jsonl"
    bad.write_text("{oops\n", encoding="utf-8")
    code = main(["report", "--intake", str(EXAMPLES / "intake.yaml"), "--calls", str(bad),
                 "-o", str(tmp_path)])
    assert code == 2 and "line 1" in capsys.readouterr().err


def test_plan_lists_the_numeric_criteria_the_report_checks(intake):
    from agent_kit.build import build
    plan = build(intake).plan
    assert "agent-kit report --phase 1" in plan
    assert "at least 40 calls" in plan
