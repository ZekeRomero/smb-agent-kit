"""Industry starter templates and the review rules that catch unedited template text."""
from __future__ import annotations

import pytest
import yaml

from agent_kit.cli import main
from agent_kit.intake import load_intake, parse_intake
from agent_kit.review import BLOCKER, WARNING, review
from agent_kit.templates import TEMPLATE_MARK, TEMPLATES, render_template

ALL = sorted(TEMPLATES)


def test_the_five_target_industries_have_templates():
    assert set(ALL) == {"auto-repair", "dental", "law", "accounting", "home-services"}


@pytest.mark.parametrize("name", ALL)
def test_every_template_parses_as_an_intake(name):
    intake = parse_intake(yaml.safe_load(render_template(name)))
    assert intake.services and intake.common_questions
    assert intake.never_do and intake.hand_off.when


@pytest.mark.parametrize("name", ALL)
def test_every_template_line_is_marked_as_a_starting_point(name):
    intake = parse_intake(yaml.safe_load(render_template(name)))
    lines = ([s.name for s in intake.services] + [q.question for q in intake.common_questions]
             + list(intake.never_do) + list(intake.hand_off.when))
    assert all(line.startswith(TEMPLATE_MARK) for line in lines)


@pytest.mark.parametrize("name", ALL)
def test_a_fresh_template_is_not_ready(name):
    result = review(parse_intake(yaml.safe_load(render_template(name))))
    assert not result.ready
    assert any(f.field == "template" for f in result.of(BLOCKER))


def _lines(name: str) -> str:
    intake = parse_intake(yaml.safe_load(render_template(name)))
    return " ".join(list(intake.never_do) + list(intake.hand_off.when)).lower()


def test_law_template_forbids_legal_advice_and_hands_off_active_cases():
    text = _lines("law")
    assert "legal advice" in text
    assert "active case" in text or "existing case" in text


def test_dental_template_forbids_clinical_advice_and_hands_off_emergencies():
    text = _lines("dental")
    assert "clinical" in text or "medical advice" in text
    assert "emergenc" in text


def test_accounting_template_forbids_tax_advice():
    assert "tax advice" in _lines("accounting")


def test_home_services_template_hands_off_safety_emergencies():
    text = _lines("home-services")
    assert "gas" in text and "emergenc" in text


def test_unknown_template_name_lists_the_choices():
    with pytest.raises(KeyError, match="dental"):
        render_template("bakery")


def test_review_flags_unedited_template_lines_as_a_blocker(make):
    intake = make(never_do=[f"{TEMPLATE_MARK}Give legal advice"])
    found = [f for f in review(intake).of(BLOCKER) if f.field == "template"]
    assert found and "1 line" in found[0].message


def test_review_flags_placeholders_that_would_be_read_to_callers(make):
    intake = make(common_questions=[{"question": "Do you take walk-ins?",
                                     "answer": "[yes or no, and when]"}])
    found = [f for f in review(intake).of(BLOCKER) if f.field == "placeholders"]
    assert found and "common_questions" in found[0].message


def test_confirmed_lines_without_the_mark_are_not_flagged(complete):
    fields = {f.field for f in review(complete).findings}
    assert "template" not in fields and "placeholders" not in fields


def test_template_rule_is_not_a_warning_only(make):
    intake = make(services=[{"name": f"{TEMPLATE_MARK}Cleaning", "price": 99}])
    assert not [f for f in review(intake).of(WARNING) if f.field == "template"]


def test_init_writes_a_template_intake(tmp_path, capsys):
    out = tmp_path / "intake.yaml"
    assert main(["init", "--template", "dental", "-o", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    assert "starting point" in text.lower()
    assert load_intake(out).business.industry
    assert "wrote" in capsys.readouterr().out


def test_init_refuses_to_overwrite_an_existing_file(tmp_path, capsys):
    out = tmp_path / "intake.yaml"
    out.write_text("business: {name: Mine}\n", encoding="utf-8")
    assert main(["init", "--template", "law", "-o", str(out)]) == 2
    assert out.read_text(encoding="utf-8") == "business: {name: Mine}\n"
    assert "--force" in capsys.readouterr().err


def test_init_lists_templates_without_a_name(capsys):
    assert main(["init", "--list"]) == 0
    printed = capsys.readouterr().out
    assert all(name in printed for name in ALL)


def test_check_on_a_fresh_template_exits_blocked(tmp_path):
    out = tmp_path / "intake.yaml"
    main(["init", "--template", "accounting", "-o", str(out)])
    assert main(["check", str(out)]) == 1
