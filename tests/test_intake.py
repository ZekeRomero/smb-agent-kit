from datetime import time

import pytest

from agent_kit.intake import IntakeError, load_intake, parse_intake

from conftest import EXAMPLES


def test_complete_intake_parses(complete):
    assert complete.business.name == "Front Range Auto Repair"
    assert complete.hours["mon"] == (time(8), time(17))
    assert complete.hours["fri"] == (time(8), time(16))
    assert complete.appointments_offered and complete.slot_minutes == 60
    assert complete.hand_off.to == "Maria"
    assert complete.goals[0].target == "under 5%"
    assert complete.calls_per_day == 40


def test_closed_and_unlisted_days_are_both_closed(complete):
    assert "sat" not in complete.hours and "sun" not in complete.hours
    assert complete.closed_days() == ["sat", "sun"]


def test_a_later_line_overrides_a_range(make):
    intake = make(hours={"mon-fri": "8-5", "fri": "8-4", "wed": "closed"})
    assert intake.hours["fri"] == (time(8), time(16))
    assert "wed" not in intake.hours
    assert list(intake.hours) == ["mon", "tue", "thu", "fri"]


def test_bare_number_prices_are_read_as_dollars(make):
    intake = make(services=[{"name": "A", "price": 69}, {"name": "B", "price": 49.5},
                            {"name": "C", "price": "Free"}, {"name": "D"}, "E"])
    assert [s.price for s in intake.services] == ["$69", "$49.50", "Free", "", ""]
    assert intake.services[4].name == "E"


def test_a_single_line_is_accepted_where_a_list_is_expected(make):
    assert make(never_do="Give medical advice").never_do == ("Give medical advice",)


def test_only_the_business_name_is_required():
    intake = parse_intake({"business": {"name": "Tiny Shop"}})
    assert intake.hours == {} and intake.services == () and not intake.appointments_offered


@pytest.mark.parametrize("raw, fragment", [
    (None, "starting with 'business:'"),
    (["business"], "starting with 'business:'"),
    ({}, "business.name is required"),
    ({"business": {"name": ""}}, "business.name is required"),
    ({"business": "Tiny Shop"}, "business: expected fields"),
    ({"business": {"name": "X", "fone": "1"}}, "Did you mean 'phone'?"),
    ({"business": {"name": "X"}, "hour": {}}, "Did you mean 'hours'?"),
    ({"business": {"name": "X"}, "zzz": 1}, "Allowed fields"),
    ({"business": {"name": ["X"]}}, "business.name: expected a line of text"),
])
def test_structural_errors_name_the_field_and_the_fix(raw, fragment):
    with pytest.raises(IntakeError) as exc:
        parse_intake(raw)
    assert fragment in str(exc.value)


@pytest.mark.parametrize("section, value, fragment", [
    ("hours", "9 to 5", "one line per day"),
    ("hours", {"mon": "sometimes"}, "hours.mon"),
    ("hours", {"someday": "8-5"}, "'someday' is not a day"),
    ("appointments", {"offered": "sometimes"}, "appointments.offered: write true or false"),
    ("appointments", {"offered": True, "length_minutes": 0}, "between 5 and 480"),
    ("appointments", {"offered": True, "length_minutes": "an hour"}, "length_minutes"),
    ("appointments", {"offered": True, "length_minutes": 600}, "between 5 and 480"),
    ("services", "Oil change", "services: expected a list"),
    ("services", [{"price": 5}], "services[1]: every service needs a name"),
    ("services", [{"name": "A", "price": True}], "services[1].price"),
    ("services", [{"name": "A", "cost": 5}], "services[1]: unknown field 'cost'"),
    ("common_questions", [{"question": "Parking?"}], "common_questions[1]: needs both"),
    ("hand_off", {"who": "Maria"}, "hand_off: unknown field 'who'"),
    ("hand_off", {"when": [{"a": 1}]}, "hand_off.when[1]"),
    ("goals", [{"target": "5%"}], "goals[1]: needs a 'metric'"),
    ("calls_per_day", "lots", "calls_per_day: write a rough whole number"),
    ("calls_per_day", -3, "calls_per_day"),
])
def test_field_errors_name_the_field_and_the_fix(make, section, value, fragment):
    with pytest.raises(IntakeError) as exc:
        make(**{section: value})
    assert fragment in str(exc.value)


def test_load_reports_a_missing_file(tmp_path):
    with pytest.raises(IntakeError, match="not found"):
        load_intake(tmp_path / "nope.yaml")


def test_load_reports_broken_yaml(tmp_path):
    path = tmp_path / "bad.yaml"
    path.write_text("business: [unclosed")
    with pytest.raises(IntakeError, match="not valid YAML"):
        load_intake(path)


@pytest.mark.parametrize("name", ["intake.yaml", "intake_incomplete.yaml"])
def test_shipped_examples_load(name):
    assert load_intake(EXAMPLES / name).business.name
