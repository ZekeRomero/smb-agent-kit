import pytest

from agent_kit.intake import load_intake
from agent_kit.review import BLOCKER, INFO, WARNING, review, summary_line, to_text

from conftest import EXAMPLES


def found(intake, field):
    """The severities raised against one field."""
    return [f.severity for f in review(intake).findings if f.field == field]


def test_a_complete_intake_is_ready_with_a_full_score(complete):
    result = review(complete)
    assert result.findings == ()
    assert result.ready and result.score == 100


def test_missing_phone_is_a_blocker(make, raw):
    del raw["business"]["phone"]
    assert found(make(), "business.phone") == [BLOCKER]


def test_short_phone_is_a_warning(make, raw):
    raw["business"]["phone"] = "555-01"
    assert found(make(), "business.phone") == [WARNING]


def test_missing_address_is_a_warning(make, raw):
    del raw["business"]["address"]
    assert found(make(), "business.address") == [WARNING]


@pytest.mark.parametrize("timezone, expected", [
    ("", [WARNING]), ("Mountain time", [WARNING]), ("MST", [WARNING]),
    ("America/Denver", []), ("America/Argentina/Buenos_Aires", []), ("UTC", []),
])
def test_timezone_must_be_a_region_city_name(make, raw, timezone, expected):
    raw["business"]["timezone"] = timezone
    assert found(make(), "business.timezone") == expected


def test_no_hours_is_a_blocker(make):
    assert found(make(hours=None, appointments=None), "hours") == [BLOCKER]


def test_all_days_closed_counts_as_no_hours(make):
    assert found(make(hours={"mon-sun": "closed"}), "hours") == [BLOCKER]


def test_appointments_without_hours_is_its_own_blocker(make):
    assert found(make(hours=None), "appointments") == [BLOCKER]
    assert found(make(hours=None, appointments={"offered": False}), "appointments") == []


def test_missing_slot_length_is_info_only_when_booking(make):
    assert found(make(appointments={"offered": True}),
                 "appointments.length_minutes") == [INFO]
    assert found(make(appointments={"offered": False}),
                 "appointments.length_minutes") == []


def test_very_long_slot_is_a_warning(make):
    assert found(make(appointments={"offered": True, "length_minutes": 240}),
                 "appointments.length_minutes") == [WARNING]
    assert found(make(appointments={"offered": True, "length_minutes": 120}),
                 "appointments.length_minutes") == []


def test_no_services_is_a_warning(make):
    assert found(make(services=None), "services") == [WARNING]


def test_unpriced_services_are_named_in_one_warning(make):
    intake = make(services=[{"name": "Cleaning"}, {"name": "Exam", "price": 80},
                            {"name": "Whitening"}])
    (finding,) = [f for f in review(intake).findings if f.field == "services"]
    assert finding.severity == WARNING
    assert "Cleaning, Whitening" in finding.message and "Exam" not in finding.message
    assert "call for pricing" in finding.message


@pytest.mark.parametrize("section, field", [
    ("common_questions", "common_questions"), ("never_do", "never_do"), ("goals", "goals"),
])
def test_missing_sections_are_warnings(make, section, field):
    assert found(make(**{section: None}), field) == [WARNING]


def test_goal_without_a_target_is_a_warning(make):
    intake = make(goals=[{"metric": "Missed calls", "today": "30%"}])
    (finding,) = [f for f in review(intake).findings if f.field == "goals"]
    assert finding.severity == WARNING and "Missed calls" in finding.message


def test_no_hand_off_rules_is_a_warning(make, raw):
    del raw["hand_off"]["when"]
    assert found(make(), "hand_off.when") == [WARNING]


def test_no_hand_off_contact_is_a_blocker(make, raw):
    raw["hand_off"] = {"when": ["Refunds"]}
    assert found(make(), "hand_off.to") == [BLOCKER]


def test_hand_off_name_without_a_number_is_a_warning(make, raw):
    del raw["hand_off"]["phone"]
    assert found(make(), "hand_off.phone") == [WARNING]


def test_hand_off_number_without_a_name_is_a_warning(make, raw):
    del raw["hand_off"]["to"]
    assert found(make(), "hand_off.to") == [WARNING]


def test_missing_after_hours_voice_and_volume_are_info(make, raw):
    del raw["hand_off"]["after_hours"]
    intake = make(voice=None, calls_per_day=None)
    for field in ("hand_off.after_hours", "voice", "calls_per_day"):
        assert found(intake, field) == [INFO]


def test_score_subtracts_by_severity_and_never_goes_below_zero(make):
    one_warning = review(make(goals=None))
    assert one_warning.score == 93 and one_warning.ready
    empty = review(make(hours=None, services=None, common_questions=None, never_do=None,
                        hand_off=None, goals=None, voice=None, calls_per_day=None,
                        business={"name": "Empty"}))
    assert empty.score == 0 and not empty.ready


def test_any_blocker_means_not_ready(make):
    result = review(make(hours=None))
    assert not result.ready and result.of(BLOCKER)


def test_findings_are_ordered_most_serious_first():
    result = review(load_intake(EXAMPLES / "intake_incomplete.yaml"))
    order = [f.severity for f in result.findings]
    assert order == sorted(order, key=[BLOCKER, WARNING, INFO].index)


def test_every_finding_has_a_message_and_a_question(make):
    result = review(make(hours=None, services=None, hand_off=None, goals=None,
                         business={"name": "Empty"}))
    assert result.findings
    for finding in result.findings:
        assert finding.message and finding.ask and finding.field


def test_incomplete_example_is_caught():
    result = review(load_intake(EXAMPLES / "intake_incomplete.yaml"))
    fields = {f.field for f in result.findings}
    assert not result.ready
    assert {"hand_off.to", "services", "goals", "business.timezone"} <= fields


def test_text_report_shows_summary_and_each_finding(make):
    result = review(make(goals=None, hours=None))
    text = to_text("Front Range Auto Repair", result)
    assert text.splitlines()[0] == "Readiness review: Front Range Auto Repair"
    assert "NOT READY (2 blockers, 1 warning)" in summary_line(result)
    assert "BLOCKER  hours" in text and "WARNING  goals" in text and "  Ask: " in text
