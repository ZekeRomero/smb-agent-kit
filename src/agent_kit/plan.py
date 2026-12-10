"""The deployment plan: the document the owner signs off on.

It restates the intake as commitments (what the agent will and will not do),
lists what is still unanswered, and lays out a rollout that earns trust in
steps. An agent that goes straight to answering every call has no cheap place
to be wrong; each phase here limits who sees a mistake.
"""
from __future__ import annotations

from .intake import DAY_NAMES, DAYS, Intake
from .report import DEFAULT_SHADOW_CALLS, criteria_text
from .review import BLOCKER, DEFAULT_SLOT_MINUTES, INFO, WARNING, Review, summary_line

_SEVERITY_HEADINGS = ((BLOCKER, "Must answer before launch"),
                      (WARNING, "Should answer before launch"),
                      (INFO, "Worth confirming"))


def _bullets(items: list[str], empty: str) -> list[str]:
    return [f"- {item}" for item in items] or [f"- {empty}"]


def _header(intake: Intake, result: Review) -> list[str]:
    business = intake.business
    lines = [f"# Deployment plan: {business.name}", ""]
    if business.industry:
        lines.append(f"Industry: {business.industry}  ")
    lines += [f"Readiness: {summary_line(result).removeprefix('Score: ')}", ""]
    if not result.ready:
        lines += ["**This plan was built with open blockers. Do not start Phase 1 until "
                  "every item under \"Must answer before launch\" is closed.**", ""]
    return lines


def _hours_lines(intake: Intake) -> list[str]:
    lines = []
    for day in DAYS:
        span = intake.hours.get(day)
        text = f"{span[0]:%H:%M} to {span[1]:%H:%M}" if span else "closed"
        lines.append(f"  - {DAY_NAMES[day]}: {text}")
    return lines


def _handles(intake: Intake) -> list[str]:
    lines = ["## What the agent will handle", ""]
    if intake.hours:
        lines += ["- Questions about opening hours:"] + _hours_lines(intake)
    if intake.business.address:
        lines.append(f"- Where to find the business: {intake.business.address}")
    for service in intake.services:
        price = service.price or "no price given, will say \"please call for pricing\""
        lines.append(f"- {service.name}: {price}")
    for item in intake.common_questions:
        lines.append(f"- \"{item.question}\" answered with: {item.answer}")
    if intake.appointments_offered:
        minutes = intake.slot_minutes or DEFAULT_SLOT_MINUTES
        lines.append(f"- Booking {minutes}-minute appointments inside opening hours, after "
                     "checking the calendar and collecting a name and callback number")
    else:
        lines.append("- No appointment booking; callers who ask are offered a message")
    lines.append("- Taking a message when it cannot answer or the caller wants a call back")
    return lines + [""]


def _limits(intake: Intake) -> list[str]:
    lines = ["## What the agent will not do", ""]
    lines += _bullets(list(intake.never_do), "No limits were given. See the open questions.")
    lines += ["- State a fact that is not in this plan. If it does not know, it says so "
              "and offers to take a message.", ""]
    return lines


def _hand_offs(intake: Intake) -> list[str]:
    hand_off = intake.hand_off
    contact = " at ".join(part for part in (hand_off.to, hand_off.phone) if part)
    lines = ["## When it hands off to a person", ""]
    lines += _bullets(list(hand_off.when), "No hand-off rules were given. See the open "
                                           "questions.")
    lines += ["", f"Hand-offs go to: {contact or 'not decided yet'}  ",
              f"After hours: {hand_off.after_hours or 'not decided yet'}", ""]
    return lines


def _open_questions(result: Review) -> list[str]:
    lines = ["## Open questions for the owner", ""]
    if not result.findings:
        return lines + ["None. The intake covers everything the review checks for.", ""]
    for severity, heading in _SEVERITY_HEADINGS:
        found = result.of(severity)
        if found:
            lines += [f"### {heading}", ""]
            lines += [f"- [ ] {f.ask} ({f.field}: {f.message})" for f in found]
            lines.append("")
    return lines


def _shadow_size(intake: Intake) -> str:
    if intake.calls_per_day is None:
        return f"at least {DEFAULT_SHADOW_CALLS} calls (no call volume was given)"
    if intake.calls_per_day == 0:
        return (f"at least {DEFAULT_SHADOW_CALLS} calls (the intake says 0 calls a day, so "
                "the default batch is used)")
    return f"at least {intake.calls_per_day} calls, about one normal day's volume"


def _numeric(intake: Intake, phase: int) -> list[str]:
    """The phase's numeric criteria, worded exactly as `agent-kit report` checks them."""
    return ["", f"Checked from the call log by `agent-kit report --phase {phase}`:", ""] + \
        [f"- {line}" for line in criteria_text(intake, phase)]


def _rollout(intake: Intake, scenario_count: int) -> list[str]:
    reviewer = intake.hand_off.to or "the owner"
    return [
        "## Rollout",
        "",
        "Each phase widens who can be affected by a mistake. Do not move on until "
        "every exit criterion is met. The durations are starting points to agree "
        "with the owner, not rules.",
        "",
        "### Phase 0: Before any calls",
        "",
        "- [ ] Every blocker in the open questions is closed and the kit is rebuilt",
        "- [ ] The owner has read `business.yaml` and confirmed every fact in it",
        f"- [ ] All {scenario_count} scenarios in `scenarios.yaml` pass",
        "",
        "Exit when: all three boxes are ticked.",
        "",
        "### Phase 1: Shadow mode",
        "",
        "The agent answers recorded or sample calls. No real caller hears it.",
        "",
        f"- [ ] Run {_shadow_size(intake)}",
        f"- [ ] {reviewer} reads every transcript",
        "- [ ] Each wrong or missing answer becomes an intake change and a new scenario",
        "",
        "Exit when: a full batch has no wrong facts, no broken never-do limit and no "
        f"missed hand-off, and {reviewer} signs off.",
        *_numeric(intake, 1),
        "",
        "### Phase 2: After hours only",
        "",
        "The agent answers real calls only while the business is closed. Staff answer "
        "as they do today during opening hours.",
        "",
        "- [ ] Forward the line to the agent outside opening hours",
        "- [ ] Messages it takes are read at the start of each day",
        "- [ ] Review every transcript in the first week, then a sample",
        "",
        "Exit when: two weeks pass with no wrong fact reported, every message reached "
        "staff, and every hand-off followed the after-hours instruction.",
        *_numeric(intake, 2),
        "",
        "### Phase 3: Full hours",
        "",
        "The agent answers every call and staff pick up hand-offs.",
        "",
        "- [ ] Confirm the hand-off contact is reachable during opening hours",
        "- [ ] Review a sample of transcripts weekly",
        "- [ ] Rebuild and re-run the scenarios after any change to hours, prices or rules",
        "",
        "Roll back to Phase 2 if: a wrong fact reaches a caller, a hand-off goes "
        "unanswered, or a never-do limit is broken.",
        *_numeric(intake, 3),
        "",
    ]


def _cell(text: str) -> str:
    return " ".join(text.replace("|", "/").split()) or "not given"


def _metrics(intake: Intake) -> list[str]:
    lines = ["## Success metrics", ""]
    if not intake.goals:
        return lines + ["No goals were given. Agree on at least one measurable goal "
                        "before Phase 2, or there is no way to say whether this worked.",
                        ""]
    lines += ["| Metric | Today | Target |", "| --- | --- | --- |"]
    lines += [f"| {_cell(g.metric)} | {_cell(g.today)} | {_cell(g.target)} |"
              for g in intake.goals]
    lines += ["", "\"Today\" figures are the owner's estimates. Measure each one for a "
                  "week before Phase 2 so there is a real baseline to compare against."]
    if intake.calls_per_day is not None:
        lines.append(f"Call volume given by the owner: about {intake.calls_per_day} a day.")
    return lines + [""]


def _tests(scenario_count: int, notes: list[str]) -> list[str]:
    lines = ["## Test scenarios", "",
             f"`scenarios.yaml` has {scenario_count} starter scenarios built from the facts "
             "above. Run them with agent-evals against the receptionist.", ""]
    if notes:
        lines += ["Not covered, to write by hand:", ""] + _bullets(notes, "") + [""]
    return lines


def build_plan(intake: Intake, result: Review, scenario_count: int,
               scenario_notes: list[str]) -> str:
    """Render the deployment plan as Markdown."""
    sections = (
        _header(intake, result), _handles(intake), _limits(intake), _hand_offs(intake),
        _open_questions(result), _rollout(intake, scenario_count), _metrics(intake),
        _tests(scenario_count, scenario_notes),
    )
    return "\n".join(line for section in sections for line in section).rstrip() + "\n"
