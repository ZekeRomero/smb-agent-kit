from agent_kit.build import build
from agent_kit.intake import load_intake

from conftest import EXAMPLES


def plan_for(intake) -> str:
    return build(intake).plan


def section(plan: str, heading: str) -> str:
    """The text under one `## ` heading."""
    body = plan.split(f"## {heading}\n", 1)[1]
    return body.split("\n## ", 1)[0]


def test_plan_has_every_section_in_order(complete):
    plan = plan_for(complete)
    headings = [line for line in plan.splitlines() if line.startswith("## ")]
    assert headings == [
        "## What the agent will handle", "## What the agent will not do",
        "## When it hands off to a person", "## Open questions for the owner",
        "## Rollout", "## Success metrics", "## Test scenarios",
    ]
    assert plan.startswith("# Deployment plan: Front Range Auto Repair\n")
    assert "Readiness: 100/100 - READY" in plan


def test_handles_section_lists_hours_services_questions_and_booking(complete):
    text = section(plan_for(complete), "What the agent will handle")
    assert "  - Monday: 08:00 to 17:00" in text and "  - Sunday: closed" in text
    assert "- Oil change: $69" in text
    assert '"Is there a shuttle?" answered with: Yes, free within 5 miles' in text
    assert "Booking 60-minute appointments" in text


def test_handles_section_says_when_there_is_no_booking(make):
    text = section(plan_for(make(appointments={"offered": False})),
                   "What the agent will handle")
    assert "No appointment booking" in text and "Booking 60-minute" not in text


def test_unpriced_service_is_called_out(make):
    text = section(plan_for(make(services=[{"name": "Towing"}])),
                   "What the agent will handle")
    assert "- Towing: no price given" in text


def test_limits_and_hand_offs_come_from_the_owner(complete):
    plan = plan_for(complete)
    assert "- Quote a price for a repair that has not been diagnosed" in \
        section(plan, "What the agent will not do")
    hand_offs = section(plan, "When it hands off to a person")
    assert "- Anything about a bill, refund or warranty dispute" in hand_offs
    assert "Hand-offs go to: Maria at (303) 555-0177" in hand_offs
    assert "After hours: Take a message." in hand_offs


def test_missing_hand_off_contact_is_shown_as_undecided(make):
    hand_offs = section(plan_for(make(hand_off=None)), "When it hands off to a person")
    assert "Hand-offs go to: not decided yet" in hand_offs
    assert "No hand-off rules were given" in hand_offs


def test_open_questions_are_empty_for_a_complete_intake(complete):
    assert "None." in section(plan_for(complete), "Open questions for the owner")


def test_open_questions_group_findings_by_severity():
    plan = plan_for(load_intake(EXAMPLES / "intake_incomplete.yaml"))
    questions = section(plan, "Open questions for the owner")
    assert questions.index("### Must answer before launch") < \
        questions.index("### Should answer before launch") < \
        questions.index("### Worth confirming")
    assert "- [ ] Who takes the calls the agent can't handle" in questions
    assert "(hand_off.to: " in questions
    assert "built with open blockers" in plan


def test_rollout_has_four_phases_each_with_an_exit(complete):
    rollout = section(plan_for(complete), "Rollout")
    for phase in ("Phase 0: Before any calls", "Phase 1: Shadow mode",
                  "Phase 2: After hours only", "Phase 3: Full hours"):
        assert f"### {phase}" in rollout
    assert rollout.count("Exit when:") == 3 and "Roll back to Phase 2 if:" in rollout
    assert rollout.count("- [ ]") >= 12


def test_rollout_is_sized_from_the_intake(complete, make):
    rollout = section(plan_for(complete), "Rollout")
    assert "at least 40 calls, about one normal day's volume" in rollout
    assert "Maria reads every transcript" in rollout
    scenario_count = len(build(complete).scenarios)
    assert f"All {scenario_count} scenarios" in rollout
    unsized = section(plan_for(make(calls_per_day=None, hand_off=None)), "Rollout")
    assert "at least 25 calls (no call volume was given)" in unsized
    assert "the owner reads every transcript" in unsized


def test_metrics_table_comes_from_goals(complete):
    metrics = section(plan_for(complete), "Success metrics")
    assert "| Metric | Today | Target |" in metrics
    assert "| Missed calls | about 30% | under 5% |" in metrics
    assert "about 40 a day" in metrics


def test_metrics_table_marks_gaps_and_escapes_pipes(make):
    metrics = section(plan_for(make(goals=[{"metric": "Calls | texts", "today": "10"}])),
                      "Success metrics")
    assert "| Calls / texts | 10 | not given |" in metrics


def test_no_goals_is_said_plainly_instead_of_an_empty_table(make):
    metrics = section(plan_for(make(goals=None)), "Success metrics")
    assert "No goals were given" in metrics and "| Metric |" not in metrics


def test_plan_lists_what_the_scenarios_do_not_cover(make, raw):
    raw["hand_off"]["when"].append("A tow truck driver is calling about a drop-off")
    tests = section(plan_for(make()), "Test scenarios")
    assert "Not covered, to write by hand:" in tests
    assert "tow truck driver" in tests
