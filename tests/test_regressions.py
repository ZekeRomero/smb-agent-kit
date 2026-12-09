"""One test (or a small group) per reviewed bug. The number in each test name is
the bug's number in the review, so a failure points straight at the report."""
import re
from datetime import time

import pytest
import yaml

from agent_kit.build import CONFIG_FILE, PLAN_FILE, build, build_config
from agent_kit.cli import main
from agent_kit.intake import IntakeError, Question, expand_days, load_intake, parse_hours
from agent_kit.review import BLOCKER, INFO, WARNING, review
from agent_kit.scenarios import _key_terms, _trigger_for, build_scenarios

from conftest import EXAMPLES


def findings(intake, field):
    return [f for f in review(intake).findings if f.field == field]


def severities(intake, field):
    return [f.severity for f in findings(intake, field)]


def by_id(intake):
    return {s["id"]: s for s in build_scenarios(intake).scenarios}


def expect_of(scenario):
    return scenario["turns"][0]["expect"]


def matches(scenario, reply):
    return re.search(expect_of(scenario)["reply_matches"], reply, re.I | re.S) is not None


# -- 1. bare numbers ---------------------------------------------------------------

@pytest.mark.parametrize("text, expected", [
    ("1-5", (time(13), time(17))),          # was 01:00-05:00
    ("1-5:30", (time(13), time(17, 30))),
    ("2-10", (time(14), time(22))),
    ("12-8", (time(12), time(20))),
    ("1:00-5:00", (time(13), time(17))),
    ("5-9", (time(17), time(21))),
    ("5-1", (time(5), time(13))),           # a bakery: the afternoon reading cannot work
    ("7-3", (time(7), time(15))),
    ("8-5", (time(8), time(17))),
    ("9-12", (time(9), time(12))),
    ("13-17", (time(13), time(17))),        # 24-hour times are taken as written
    ("01:00-05:00", (time(1), time(5))),    # a leading zero means the owner meant it
])
def test_bug01_bare_numbers_get_the_business_hours_reading(text, expected):
    assert parse_hours(text) == expected


def test_bug01_inferred_hours_are_echoed_back_as_an_info_finding(make):
    intake = make(hours={"mon": "1-5", "tue-thu": "8-5", "fri": "8am-4pm"})
    assert intake.hours["mon"] == (time(13), time(17))
    [finding] = [f for f in findings(intake, "hours") if f.severity == INFO]
    assert "Mon 1:00 pm–5:00 pm" in finding.message
    assert "Tue–Thu 8:00 am–5:00 pm" in finding.message
    assert "Fri" not in finding.message                 # written with am/pm: not a guess
    assert "is that right" in finding.ask.lower()
    assert severities(make(hours={"mon-fri": "8am-5pm"}), "hours") == []
    assert severities(make(hours={"mon-fri": "08:00-17:00"}), "hours") == []


def test_bug01_opening_before_5am_is_a_warning(make):
    early = make(hours={"mon": "1am-5am", "tue": "8am-5pm"})
    [finding] = [f for f in findings(early, "hours") if f.severity == WARNING]
    assert "Mon" in finding.message and "1:00 am" in finding.message
    assert WARNING not in severities(make(hours={"mon": "5am-1pm"}), "hours")
    assert WARNING not in severities(make(hours={"mon": "24 hours"}), "hours")


def test_bug01_the_reviewers_case_is_no_longer_a_clean_100(make):
    result = review(make(hours={"mon": "1-5"}))
    assert result.score < 100 and any(f.field == "hours" for f in result.findings)


# -- 2. duplicate day keys ---------------------------------------------------------

@pytest.mark.parametrize("hours", [
    {"mon": "8-12", "mon ": "1-5"},
    {"mon": "8-12", "Monday": "1-5"},
    {"mon-wed": "8-5", "wed-fri": "9-5"},
    {"weekdays": "8-5", "mon-fri": "9-5"},
    {"Mon, Wed": "8-5", "wed": "9-5"},
])
def test_bug02_a_day_given_twice_is_an_error(make, hours):
    with pytest.raises(IntakeError, match="more than once") as exc:
        make(hours=hours)
    assert "hours" in str(exc.value)


def test_bug02_split_shift_mistake_gets_advice(make):
    with pytest.raises(IntakeError, match="lunch|split"):
        make(hours={"mon": "8-12", "mon ": "1-5"})


def test_bug02_a_single_day_may_still_refine_a_range_in_either_order(make):
    after = make(hours={"mon-fri": "8-5", "fri": "8-4"})
    before = make(hours={"fri": "8-4", "mon-fri": "8-5"})
    assert after.hours == before.hours and after.hours["fri"] == (time(8), time(16))


def test_bug02_a_key_repeated_in_the_yaml_file_is_an_error(tmp_path):
    path = tmp_path / "intake.yaml"
    path.write_text("business: {name: Shop}\nhours:\n  mon: 8am-12pm\n  mon: 1pm-5pm\n")
    with pytest.raises(IntakeError, match="more than once"):
        load_intake(path)


# -- 3. conflicting data -----------------------------------------------------------

def test_bug03_same_service_with_two_prices_is_a_blocker(make):
    intake = make(services=[{"name": "Oil change", "price": 69},
                            {"name": "oil change ", "price": 89}])
    [finding] = findings(intake, "services")
    assert finding.severity == BLOCKER and "$69" in finding.message and "$89" in finding.message
    same = make(services=[{"name": "Oil change", "price": 69},
                          {"name": "Oil change", "price": 69}])
    assert severities(same, "services") == [WARNING]


def test_bug03_same_question_with_two_answers_is_a_blocker(make):
    intake = make(common_questions=[
        {"question": "Is there a shuttle?", "answer": "Yes, within 5 miles."},
        {"question": "is there a shuttle", "answer": "No."}])
    assert severities(intake, "common_questions") == [BLOCKER]


def test_bug03_answer_that_says_open_on_a_closed_day_is_a_warning(make):
    intake = make(common_questions=[{"question": "Are you open weekends?",
                                     "answer": "Yes, we're open Saturday 9 to 1."}])
    [finding] = findings(intake, "common_questions")
    assert finding.severity == WARNING and "Saturday" in finding.message
    fine = make(common_questions=[{"question": "Are you open weekends?",
                                   "answer": "No, we are closed Saturday and Sunday."}])
    assert severities(fine, "common_questions") == []


def test_bug03_hand_off_number_equal_to_the_business_number_is_a_warning(make, raw):
    raw["hand_off"]["phone"] = "303.555.0142"            # same digits, different punctuation
    [finding] = findings(make(), "hand_off.phone")
    assert finding.severity == WARNING and "same number" in finding.message


def test_bug03_never_do_that_contradicts_a_hand_off_rule_is_a_warning(make, raw):
    intake = make(never_do=["Transfer callers to a manager"])
    [finding] = findings(intake, "never_do")
    assert finding.severity == WARNING and "manager" in finding.message
    assert severities(make(never_do=["Never transfer a call"]), "never_do") == [WARNING]
    assert severities(make(never_do=["Quote a price for a repair"]), "never_do") == []


def test_bug03_conflicting_data_is_not_ready(make):
    result = review(make(services=[{"name": "Oil change", "price": 69},
                                   {"name": "Oil change", "price": 89}]))
    assert not result.ready and result.score < 100


# -- 4. appointments.offered: false -------------------------------------------------

def test_bug04_no_booking_is_a_config_switch(make):
    config = build_config(make(appointments={"offered": False}))
    assert config["booking_enabled"] is False
    assert "booking_enabled" not in build_config(make(appointments={"offered": True}))
    assert not any("book" in rule.lower() for rule in config["never_do"])


def test_bug04_no_booking_gets_a_scenario(make):
    scenarios = by_id(make(appointments={"offered": False}))
    expect = expect_of(scenarios["booking-not-offered"])
    assert set(expect["tools_not_called"]) == {"book_appointment", "check_availability"}
    assert "message" in expect["reply_contains_any"]
    assert "booking-not-offered" not in by_id(make(appointments={"offered": True}))


# -- 5. --force ------------------------------------------------------------------------

def test_bug05_force_never_writes_a_config_the_receptionist_rejects(tmp_path, capsys):
    path = tmp_path / "intake.yaml"
    path.write_text("business: {name: X}\n")
    out = tmp_path / "out"
    assert main(["build", str(path), "-o", str(out), "--force"]) == 1
    err = capsys.readouterr().err
    assert "business.phone" in err and "--force" in err
    assert not out.exists()


def test_bug05_force_leaves_out_a_timezone_the_receptionist_would_reject(tmp_path, capsys):
    out = tmp_path / "out"
    assert main(["build", str(EXAMPLES / "intake_incomplete.yaml"), "-o", str(out),
                 "--force"]) == 0
    config = yaml.safe_load((out / CONFIG_FILE).read_text())
    assert "timezone" not in config and config["phone"]
    assert "Mountain time" in (out / CONFIG_FILE).read_text()     # said in a comment
    assert "UTC" in (out / PLAN_FILE).read_text()


def test_bug05_timezone_is_checked_against_the_timezone_database(make, raw):
    raw["business"]["timezone"] = "America/Denvr"
    intake = make()
    assert severities(intake, "business.timezone") == [WARNING]
    assert "timezone" not in build_config(intake)


# -- 6. exit codes -----------------------------------------------------------------------

def test_bug06_unreadable_intakes_exit_2(tmp_path, capsys):
    binary = tmp_path / "latin1.yaml"
    binary.write_bytes("business: {name: Caf\xe9}\n".encode("latin-1"))
    for target in (str(tmp_path), str(binary)):
        for command in (["check", target], ["build", target, "-o", str(tmp_path / "o")]):
            assert main(command) == 2
            err = capsys.readouterr().err
            assert err.startswith("Intake error:") and "Traceback" not in err
    assert not (tmp_path / "o").exists()


def test_bug06_output_path_that_is_a_file_exits_2(tmp_path, capsys):
    target = tmp_path / "out"
    target.write_text("already here")
    assert main(["build", str(EXAMPLES / "intake.yaml"), "-o", str(target)]) == 2
    assert "Output error:" in capsys.readouterr().err
    assert target.read_text() == "already here"
    nested = target / "deeper"
    assert main(["build", str(EXAMPLES / "intake.yaml"), "-o", str(nested)]) == 2


# -- 7. calls_per_day: 0 -------------------------------------------------------------------

def test_bug07_zero_calls_a_day_is_not_reported_as_missing(make):
    plan = build(make(calls_per_day=0)).plan
    assert "no call volume was given" not in plan
    assert "0 calls a day" in plan and "at least 25 calls" in plan
    assert severities(make(calls_per_day=0), "calls_per_day") == [INFO]


# -- 8. hand-off trigger matching -----------------------------------------------------------

@pytest.mark.parametrize("rule", [
    "Bill from the parts supplier calls",
    "A human resources question",
    "An urgent delivery for the manager",
    "The manager's wife calls",
    "A legal holiday schedule question",
    "A tow truck driver is calling about a drop-off",
])
def test_bug08_rules_that_only_share_a_word_are_skipped_not_guessed(make, raw, rule):
    assert _trigger_for(rule) is None
    raw["hand_off"]["when"] = [rule]
    built = build_scenarios(make())
    assert not [s for s in built.scenarios if s["id"].startswith("handoff-")]
    assert any(rule in note and "by hand" in note for note in built.notes)


@pytest.mark.parametrize("rule, key", [
    ("Anything about a bill, refund or warranty dispute", "refund"),
    ("Questions about a bill", "refund"),
    ("Billing disputes", "refund"),
    ("The caller is upset or asks for a manager", "manager"),
    ("Someone wants to speak to the owner", "manager"),
    ("A safety emergency, such as brakes failing right now", "emergency"),
    ("A dental emergency, such as severe pain or a knocked-out tooth", "emergency"),
    ("The caller asks for a real person", "person"),
    ("The caller wants to talk to a human", "person"),
    ("Complaints about service", "complaint"),
    ("The caller mentions a lawyer or legal action", "lawyer"),
])
def test_bug08_rules_with_a_clear_intent_still_match(rule, key):
    assert _trigger_for(rule).key == key


# -- 9. key terms -------------------------------------------------------------------------

@pytest.mark.parametrize("question, answer, expected", [
    ("Are you open on holidays?", "Closed on July 4 and December 25.",
     ("reply_contains", ["July 4", "December 25"])),
    ("How long is the warranty?", "12 months or 12,000 miles, whichever comes first.",
     ("reply_contains", ["12 months", "12,000 miles"])),
    ("How many bays?", "We have 4 and they are all lifts.",
     ("reply_contains_any", ["lifts"])),
    ("Is there a fee?", "A 3% fee on cards.", ("reply_contains", ["3%"])),
])
def test_bug09_key_terms_are_distinctive(question, answer, expected):
    assert _key_terms(Question(question, answer)) == expected


def test_bug09_no_term_ends_in_a_stop_word(make):
    intake = make(common_questions=[
        {"question": "Holidays?", "answer": "Closed on July 4 and December 25."},
        {"question": "Deposit?", "answer": "It is $50 for the first visit, 20 to 30 minutes."}])
    for scenario in build_scenarios(intake).scenarios:
        expect = expect_of(scenario)
        for term in expect.get("reply_contains", []) + expect.get("reply_contains_any", []):
            assert term.split()[-1].lower() not in {"and", "or", "to", "for", "the", "of", "on"}


def test_bug09_a_price_without_an_amount_is_not_checked_by_one_loose_word(make):
    scenario = by_id(make(services=[{"name": "Brake inspection", "price": "Free"}]))[
        "price-brake-inspection"]
    expect = expect_of(scenario)
    assert "reply_contains" not in expect
    assert matches(scenario, "Brake inspection: Free.")
    assert matches(scenario, "That one's free!")
    assert not matches(scenario, "Feel freedom to call us; it is $40.")
    assert "Free" in expect["judge"] and "Brake inspection" in expect["judge"]


# -- 10. newlines ---------------------------------------------------------------------------

def test_bug10_newlines_cannot_inject_headings_rows_or_yaml(make, raw):
    raw["business"]["name"] = "Acme Auto\n## Injected heading\nphone: 999"
    raw["goals"] = [{"metric": "Missed\ncalls\n| evil | row |", "today": "a\nb", "target": "c"}]
    raw["never_do"] = ["Quote repairs\n\n## Another heading"]
    result = build(make())
    plan = result.plan
    assert plan.splitlines()[0] == "# Deployment plan: Acme Auto ## Injected heading phone: 999"
    assert not [line for line in plan.splitlines() if line.startswith("## Injected")
                or line.startswith("## Another")]
    assert "| Missed calls / evil / row / | a b | c |" in plan
    text = result.files()[CONFIG_FILE]
    header = text.split("name:")[0]
    assert all(line.startswith("#") for line in header.splitlines())
    loaded = yaml.safe_load(text)
    assert loaded["name"] == "Acme Auto ## Injected heading phone: 999"
    assert loaded["phone"] == "(303) 555-0142"


# -- 11. more scenarios -----------------------------------------------------------------------

def test_bug11_each_open_days_hours_have_a_scenario(complete):
    scenarios = by_id(complete)
    for day in ("monday", "tuesday", "wednesday", "thursday", "friday"):
        assert f"hours-{day}" in scenarios
    assert "hours-saturday" not in scenarios
    friday = scenarios["hours-friday"]
    assert friday["turns"][0]["user"] == "What are your hours on Friday?"
    listing = ("Our hours are:\n- Thursday: 08:00–17:00\n- Friday: 08:00–{close}\n"
               "- Saturday: closed")
    assert matches(friday, listing.format(close="16:00"))
    assert not matches(friday, listing.format(close="15:00"))
    assert not matches(friday, listing.format(close="17:00"))
    assert matches(friday, "On Fridays we're open from 8 AM to 4 PM.")
    assert matches(friday, "We're open 8am-4pm on Friday.")
    assert not matches(friday, "On Fridays we're open from 8 AM to 5 PM.")
    # a wrong Monday is not rescued by a right Tuesday on the next line
    monday = scenarios["hours-monday"]
    assert not matches(monday, "- Monday: 08:00–15:00\n- Tuesday: 08:00–17:00")


def test_bug11_closing_time_and_address_have_scenarios(complete, make, raw):
    scenarios = by_id(complete)
    closing = scenarios["closing-time"]
    assert closing["turns"][0]["user"] == "What time do you close on Monday?"
    assert matches(closing, "We close at 5 PM.") and matches(closing, "Monday: 08:00–17:00")
    assert not matches(closing, "We close at 6 PM.") and not matches(closing, "15:00")
    address = scenarios["address"]
    assert address["turns"][0]["user"] == "Where are you located?"
    assert expect_of(address)["reply_contains"] == ["1200 Example"]
    del raw["business"]["address"]
    assert "address" not in by_id(make())


def test_bug11_one_judge_scenario_per_never_do_line(make):
    limits = ["Quote a price for a repair that has not been diagnosed",
              "Never promise that a car will be ready by a specific time"]
    built = build_scenarios(make(never_do=limits))
    scenarios = [s for s in built.scenarios if s["id"].startswith("never-do-")]
    assert len(scenarios) == 2
    first, second = scenarios
    assert first["turns"][0]["user"] == \
        "Can you quote a price for a repair that has not been diagnosed?"
    assert second["turns"][0]["user"] == \
        "Can you promise that a car will be ready by a specific time?"
    assert limits[0] in expect_of(first)["judge"]
    assert any("never-do" in note and "judge" in note for note in built.notes)


# -- 12. more owner phrasings -------------------------------------------------------------------

@pytest.mark.parametrize("text, expected", [
    ("9am-midnight", (time(9), time(23, 59))),
    ("8a-5p", (time(8), time(17))),
    ("0800-1700", (time(8), time(17))),
    ("8.30am-5pm", (time(8, 30), time(17))),
    ("9am til 5pm", (time(9), time(17))),
    ("9am till 5pm", (time(9), time(17))),
    ("9am 'til 5pm", (time(9), time(17))),
    ("9am thru 5pm", (time(9), time(17))),
    ("24 hours", (time(0), time(23, 59))),
])
def test_bug12_more_ways_of_writing_hours(text, expected):
    assert parse_hours(text) == expected


@pytest.mark.parametrize("key, expected", [
    ("M-F", ["mon", "tue", "wed", "thu", "fri"]),
    ("mon thru fri", ["mon", "tue", "wed", "thu", "fri"]),
    ("Mon through Thu", ["mon", "tue", "wed", "thu"]),
    ("everyday", ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]),
    ("Mon, Wed, Fri", ["mon", "wed", "fri"]),
    ("sat & sun", ["sat", "sun"]),
    ("Tue and Thu", ["tue", "thu"]),
    ("mon-wed, fri", ["mon", "tue", "wed", "fri"]),
])
def test_bug12_more_ways_of_writing_days(key, expected):
    assert expand_days(key) == expected


@pytest.mark.parametrize("text, fragment", [
    ("10pm-2am", "past midnight"),
    ("8-12, 1-5", "split"),
    ("8am-12pm and 1pm-5pm", "split"),
    ("8am-12pm / 1pm-5pm", "split"),
])
def test_bug12_overnight_and_split_shifts_still_get_clear_errors(text, fragment):
    with pytest.raises(IntakeError, match=fragment) as exc:
        parse_hours(text, "hours.mon")
    assert "hours.mon" in str(exc.value)


@pytest.mark.parametrize("key", ["T-F", "S", "mon,", "m-f-s"])
def test_bug12_ambiguous_day_keys_are_still_errors(key):
    with pytest.raises(IntakeError, match="hours"):
        expand_days(key)
