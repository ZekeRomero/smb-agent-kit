from datetime import time

import pytest

from agent_kit.intake import IntakeError, expand_days, parse_hours


@pytest.mark.parametrize("text, expected", [
    ("8am-5pm", (time(8), time(17))),
    ("8:30am - 5pm", (time(8, 30), time(17))),
    ("08:00-17:00", (time(8), time(17))),
    ("8:00-17:00", (time(8), time(17))),
    ("9 AM to 5:30 PM", (time(9), time(17, 30))),
    ("9am–6pm", (time(9), time(18))),          # en dash, as pasted from a website
    ("8 a.m. - 4 p.m.", (time(8), time(16))),
    ("10am until 2pm", (time(10), time(14))),
    ("noon-8pm", (time(12), time(20))),
    ("12pm-5pm", (time(12), time(17))),
    ("12am-11:59pm", (time(0), time(23, 59))),
])
def test_reads_the_ways_owners_write_hours(text, expected):
    assert parse_hours(text) == expected


@pytest.mark.parametrize("text, expected", [
    ("8-5", (time(8), time(17))),        # nobody means 5am
    ("10-2", (time(10), time(14))),
    ("9-12", (time(9), time(12))),
    ("9-5pm", (time(9), time(17))),      # 9pm would be after closing, so 9am
    ("1-5pm", (time(13), time(17))),     # start shares the pm
    ("8am-5", (time(8), time(17))),
    ("8-11am", (time(8), time(11))),
])
def test_fills_in_a_missing_am_or_pm(text, expected):
    assert parse_hours(text) == expected


@pytest.mark.parametrize("value", ["closed", "Closed", " CLOSED ", "off", "", None, False])
def test_closed_days(value):
    # False is what YAML produces for a bare `off` or `no`.
    assert parse_hours(value) is None


def test_accepts_an_open_close_pair():
    assert parse_hours(["08:00", "17:00"]) == (time(8), time(17))


@pytest.mark.parametrize("text", ["whenever", "8am", "8am-5pm-9pm", "25:00-26:00",
                                  "8:75am-5pm", "13pm-5pm", "0am-5pm"])
def test_unreadable_hours_say_how_to_write_them(text):
    with pytest.raises(IntakeError) as exc:
        parse_hours(text, "hours.mon")
    assert "hours.mon" in str(exc.value)
    assert "8am-5pm" in str(exc.value)


def test_overnight_hours_are_rejected_with_a_workaround():
    with pytest.raises(IntakeError, match="past midnight") as exc:
        parse_hours("10pm-2am", "hours.fri")
    assert "11:59pm" in str(exc.value)


def test_non_text_hours_are_rejected():
    with pytest.raises(IntakeError, match="hours.mon"):
        parse_hours(True, "hours.mon")
    with pytest.raises(IntakeError):
        parse_hours(8, "hours.mon")


@pytest.mark.parametrize("key, expected", [
    ("mon", ["mon"]),
    ("Monday", ["mon"]),
    ("thurs", ["thu"]),
    ("mon-fri", ["mon", "tue", "wed", "thu", "fri"]),
    ("Monday to Wednesday", ["mon", "tue", "wed"]),
    ("weekdays", ["mon", "tue", "wed", "thu", "fri"]),
    ("weekends", ["sat", "sun"]),
    ("daily", ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]),
])
def test_day_keys(key, expected):
    assert expand_days(key) == expected


@pytest.mark.parametrize("key", ["funday", "fri-mon", "mon-wed-fri"])
def test_bad_day_keys(key):
    with pytest.raises(IntakeError, match="hours"):
        expand_days(key)
