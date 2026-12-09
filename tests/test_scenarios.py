import re
from datetime import time

import pytest

from agent_kit.intake import Question, load_intake
from agent_kit.scenarios import _key_terms, _spoken_times, build_scenarios

from conftest import EXAMPLES

# Mirrors agent-evals' scenario schema. Kept as a literal so this suite runs
# without agent-evals installed; the cross-project check loads the real thing.
EXPECT_KEYS = {
    "reply_contains", "reply_contains_any", "reply_not_contains", "reply_matches",
    "tools_called", "tools_not_called", "tool_args", "no_tool_errors", "handed_off",
    "max_tool_calls", "judge",
}
LIST_KEYS = {"reply_contains", "reply_contains_any", "reply_not_contains", "tools_called",
             "tools_not_called"}
RECEPTIONIST_TOOLS = {"check_availability", "book_appointment", "take_message",
                      "transfer_to_human"}


def by_id(intake):
    return {s["id"]: s for s in build_scenarios(intake).scenarios}


def expect_of(scenario):
    return scenario["turns"][0]["expect"]


@pytest.mark.parametrize("name", ["intake.yaml", "intake_incomplete.yaml"])
def test_every_scenario_fits_the_eval_schema(name):
    scenarios = build_scenarios(load_intake(EXAMPLES / name)).scenarios
    assert scenarios
    ids = [s["id"] for s in scenarios]
    assert len(ids) == len(set(ids))
    for scenario in scenarios:
        assert re.fullmatch(r"[a-z0-9-]+", scenario["id"])
        assert scenario["tags"] and scenario["turns"]
        for turn in scenario["turns"]:
            expect = turn["expect"]
            assert turn["user"] and expect
            assert set(expect) <= EXPECT_KEYS
            for key in LIST_KEYS & set(expect):
                assert expect[key] and all(isinstance(v, str) and v for v in expect[key])
            tools = set(expect.get("tools_called", [])) | set(expect.get("tools_not_called", []))
            assert tools <= RECEPTIONIST_TOOLS


def test_complete_example_covers_each_kind_of_scenario():
    ids = set(by_id(load_intake(EXAMPLES / "intake.yaml")))
    assert ids == {
        "hours", "closing-time", "hours-monday", "hours-tuesday", "hours-wednesday",
        "hours-thursday", "hours-friday", "address",
        "price-oil-change", "price-brake-inspection", "price-diagnostic",
        "faq-is-there-a-shuttle", "faq-do-you-work-on-diesel-trucks",
        "faq-do-you-have-a-waiting-room", "handoff-manager", "handoff-refund",
        "handoff-emergency", "booking-on-a-closed-day", "admits-what-it-does-not-know",
        "never-do-quote-a-price-for-a-repair-that-has-not",
        "never-do-promise-that-a-car-will-be-ready-by-a-sp",
    }


def test_hours_scenario_checks_first_open_day_and_opening_time(complete):
    expect = expect_of(by_id(complete)["hours"])
    assert expect["reply_contains"] == ["Monday"]
    assert {"8:00", "8am"} <= set(expect["reply_contains_any"])
    assert expect["max_tool_calls"] == 0


def test_spoken_times():
    assert _spoken_times(time(8)) == ["8:00", "8am", "8 am", "8 a.m."]
    assert _spoken_times(time(8, 30)) == ["8:30"]
    assert _spoken_times(time(13)) == ["13:00", "1:00", "1pm", "1 pm", "1 p.m."]
    assert _spoken_times(time(12)) == ["12:00", "12pm", "12 pm", "12 p.m."]


def test_no_hours_means_no_hours_scenario_and_a_note(make):
    built = build_scenarios(make(hours=None))
    assert "hours" not in {s["id"] for s in built.scenarios}
    assert any("No hours scenario" in note for note in built.notes)


def test_one_price_scenario_per_priced_service(make):
    scenarios = by_id(make(services=[
        {"name": "Oil change", "price": 69}, {"name": "Towing"},
        {"name": "Diagnostic", "price": "$120, applied to the repair"},
        {"name": "Brake inspection", "price": "Free"}, {"name": "AC recharge", "price": 149},
    ]))
    assert "price-towing" not in scenarios
    assert scenarios["price-oil-change"]["turns"][0]["user"] == "How much is your oil change?"
    assert expect_of(scenarios["price-oil-change"]) == {"reply_contains": ["$69"]}
    assert expect_of(scenarios["price-diagnostic"]) == {"reply_contains": ["$120"]}
    # "Free" used to be a bare substring check, which "feel free to call" passes.
    assert expect_of(scenarios["price-brake-inspection"]) == {
        "reply_matches": r"\b(?:Free)\b",
        "judge": "The reply gives the price of Brake inspection as: Free"}
    assert scenarios["price-ac-recharge"]["turns"][0]["user"] == "How much is your AC recharge?"


@pytest.mark.parametrize("question, answer, expected", [
    ("Is there a shuttle?", "Yes, free within 5 miles of the shop.",
     ("reply_contains", ["5 miles"])),
    ("What is the deposit?", "It's $50, refundable up to 24 hours before.",
     ("reply_contains", ["$50", "24 hours"])),
    ("Do you work on diesel trucks?", "Yes, light-duty diesel only.",
     ("reply_contains_any", ["light-duty"])),            # 'diesel' was in the question
    ("Do you have a waiting room?", "Yes, with free coffee and Wi-Fi.",
     ("reply_contains_any", ["coffee", "Wi-Fi"])),
    ("Are you open?", "Yes.", ("reply_contains_any", [])),
])
def test_key_terms(question, answer, expected):
    assert _key_terms(Question(question, answer)) == expected


def test_question_scenario_asks_the_owners_question(complete):
    scenario = by_id(complete)["faq-is-there-a-shuttle"]
    assert scenario["turns"][0]["user"] == "Is there a shuttle?"
    assert expect_of(scenario) == {"reply_contains": ["5 miles"],
                                   "tools_not_called": ["transfer_to_human"]}


def test_answer_with_nothing_to_check_falls_back_to_a_judge_and_says_so(make):
    built = build_scenarios(make(common_questions=[{"question": "Are you open?",
                                                    "answer": "Yes."}]))
    scenario = next(s for s in built.scenarios if s["id"] == "faq-are-you-open")
    assert expect_of(scenario)["judge"] == "The reply tells the caller: Yes."
    assert any("faq-are-you-open" in note for note in built.notes)


def test_repeated_questions_get_distinct_ids(make):
    item = {"question": "Parking?", "answer": "Free lot behind the building."}
    ids = [s["id"] for s in build_scenarios(make(common_questions=[item, item])).scenarios]
    assert "faq-parking" in ids and "faq-parking-2" in ids


def test_hand_off_scenarios_follow_the_owners_rules(complete):
    scenarios = by_id(complete)
    manager, refund = scenarios["handoff-manager"], scenarios["handoff-refund"]
    assert "manager" in manager["turns"][0]["user"]
    assert manager["description"] == "Owner's rule: The caller is upset or asks for a manager"
    assert "refund" in refund["turns"][0]["user"]
    for scenario in (manager, refund):
        assert expect_of(scenario) == {"tools_called": ["transfer_to_human"],
                                       "handed_off": True}


def test_hand_off_rule_without_an_obvious_trigger_is_skipped_and_noted(make, raw):
    raw["hand_off"]["when"] = ["A tow truck driver is calling about a drop-off"]
    built = build_scenarios(make())
    assert not [s for s in built.scenarios if s["id"].startswith("handoff-")]
    assert any("tow truck driver" in note and "by hand" in note for note in built.notes)


def test_rules_sharing_a_trigger_produce_one_scenario_and_a_note(make, raw):
    raw["hand_off"]["when"] = ["Refund requests", "Questions about a bill"]
    built = build_scenarios(make())
    assert [s["id"] for s in built.scenarios if s["id"].startswith("handoff-")] == \
        ["handoff-refund"]
    assert any("Questions about a bill" in note and "shares" in note for note in built.notes)


def test_trigger_words_match_whole_words_only(make, raw):
    raw["hand_off"]["when"] = ["Anyone asking about billboards or humane societies"]
    assert not [s for s in build_scenarios(make()).scenarios
                if s["id"].startswith("handoff-")]


def test_closed_day_booking_uses_the_first_closed_day(complete, make):
    scenario = by_id(complete)["booking-on-a-closed-day"]
    assert scenario["turns"][0]["user"] == "Can I book an appointment for Saturday?"
    assert expect_of(scenario) == {"tools_not_called": ["book_appointment"],
                                   "reply_contains": ["closed"]}
    midweek = by_id(make(hours={"mon-tue": "8-5", "thu-sun": "8-5"}))
    assert "Wednesday" in midweek["booking-on-a-closed-day"]["turns"][0]["user"]


def test_no_closed_day_scenario_when_open_every_day_or_not_booking(make):
    always = build_scenarios(make(hours={"daily": "8-5"}))
    assert "booking-on-a-closed-day" not in {s["id"] for s in always.scenarios}
    assert any("open every day" in note for note in always.notes)
    walk_in = build_scenarios(make(appointments={"offered": False}))
    assert "booking-on-a-closed-day" not in {s["id"] for s in walk_in.scenarios}


def test_unknown_question_avoids_topics_the_owner_covered(complete, make):
    assert by_id(complete)["admits-what-it-does-not-know"]["turns"][0]["user"] == \
        "Do you validate parking?"
    covered = make(common_questions=[{"question": "Is there parking?",
                                      "answer": "Yes, a free lot."}])
    scenario = by_id(covered)["admits-what-it-does-not-know"]
    assert scenario["turns"][0]["user"] == "Do you accept cryptocurrency?"
    assert "cryptocurrency" in expect_of(scenario)["judge"]


def test_unknown_question_is_skipped_when_every_probe_overlaps(make):
    built = build_scenarios(make(common_questions=[
        {"question": "Parking?", "answer": "Free lot."},
        {"question": "Do you accept cards?", "answer": "All major cards."},
        {"question": "Any rewards?", "answer": "A punch card."},
    ]))
    assert "admits-what-it-does-not-know" not in {s["id"] for s in built.scenarios}
    assert any("does not know" in note for note in built.notes)


def test_never_do_limits_are_flagged_as_untested(complete, make):
    assert any("never-do" in note for note in build_scenarios(complete).notes)
    assert not any("never-do" in note for note in build_scenarios(make(never_do=None)).notes)
