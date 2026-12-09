from datetime import time

import pytest
import yaml

from agent_kit.build import (CONFIG_FILE, PLAN_FILE, SCENARIOS_FILE, build, build_config,
                             write_outputs)

CONFIG_KEYS = {"name", "phone", "address", "timezone", "slot_minutes", "hours", "services",
               "faq", "escalate_when", "never_do", "tone"}


def test_config_uses_only_the_receptionist_schema(complete):
    config = build_config(complete)
    assert set(config) == CONFIG_KEYS
    assert config["name"] == "Front Range Auto Repair"
    assert config["slot_minutes"] == 60
    assert config["tone"] == "Friendly and brief."


def test_config_hours_are_24_hour_pairs_for_open_days_only(complete):
    hours = build_config(complete)["hours"]
    assert hours == {"mon": ["08:00", "17:00"], "tue": ["08:00", "17:00"],
                     "wed": ["08:00", "17:00"], "thu": ["08:00", "17:00"],
                     "fri": ["08:00", "16:00"]}


def test_config_maps_services_questions_and_rules(make):
    config = build_config(make(services=[{"name": "Oil change", "price": 69},
                                         {"name": "Towing"}]))
    assert config["services"] == [{"name": "Oil change", "price": "$69"}, {"name": "Towing"}]
    assert config["faq"] == [{"q": "Is there a shuttle?",
                              "a": "Yes, free within 5 miles of the shop."}]
    assert config["escalate_when"][0] == "The caller is upset or asks for a manager"
    assert config["never_do"] == ["Quote a price for a repair that has not been diagnosed"]


def test_config_leaves_out_empty_fields(make):
    config = build_config(make(common_questions=None, voice=None, services=None))
    assert not {"faq", "tone", "services"} & set(config)


def test_slot_length_defaults_to_an_hour(make):
    assert build_config(make(appointments={"offered": True}))["slot_minutes"] == 60


def test_no_appointments_turns_booking_off_in_the_config(make):
    # This used to expect an extra never_do line, which was only a prompt instruction:
    # the receptionist could still book. It is now the receptionist's own switch.
    config = build_config(make(appointments={"offered": False}))
    assert config["booking_enabled"] is False
    assert config["never_do"] == ["Quote a price for a repair that has not been diagnosed"]
    assert "booking_enabled" not in build_config(make(appointments={"offered": True}))


def test_config_file_round_trips_through_yaml(complete):
    result = build(complete)
    text = result.files()[CONFIG_FILE]
    assert text.startswith("#")
    assert "mon: ['08:00', '17:00']" in text
    loaded = yaml.safe_load(text)
    assert loaded == result.config
    assert isinstance(loaded["hours"]["mon"][0], str)   # not YAML base-60 integers
    assert isinstance(loaded["phone"], str)
    assert time.fromisoformat(loaded["hours"]["fri"][1]) == time(16)


def test_scenarios_file_round_trips_through_yaml(complete):
    result = build(complete)
    loaded = yaml.safe_load(result.files()[SCENARIOS_FILE])
    assert loaded == list(result.scenarios)


def test_write_outputs_creates_the_three_files(complete, tmp_path):
    out = tmp_path / "nested" / "out"
    paths = write_outputs(build(complete), out)
    assert [p.name for p in paths] == [CONFIG_FILE, SCENARIOS_FILE, PLAN_FILE]
    assert all(p.read_text() for p in paths)


def test_build_is_deterministic(complete):
    assert build(complete).files() == build(complete).files()


@pytest.mark.parametrize("name", ["Zoë's Café", "A: B & C #1"])
def test_awkward_business_names_survive_yaml(make, raw, name):
    raw["business"]["name"] = name
    result = build(make())
    assert yaml.safe_load(result.files()[CONFIG_FILE])["name"] == name
