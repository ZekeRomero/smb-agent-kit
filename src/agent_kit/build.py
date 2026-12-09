"""Build the launch files from an intake.

Three files come out, one per audience: `business.yaml` for the receptionist,
`scenarios.yaml` for the eval harness, and `DEPLOYMENT_PLAN.md` for the owner
and whoever runs the rollout. All three are derived from the same intake so
they cannot drift apart; to change one, change the intake and rebuild.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from .intake import Intake
from .plan import build_plan
from .review import DEFAULT_SLOT_MINUTES, Review, review, valid_timezone
from .scenarios import Scenario, build_scenarios

CONFIG_FILE = "business.yaml"
SCENARIOS_FILE = "scenarios.yaml"
PLAN_FILE = "DEPLOYMENT_PLAN.md"
# Fields the receptionist refuses to start without. A config missing one of these is
# never written, with or without --force: it would not load.
REQUIRED_CONFIG_FIELDS = {"name": "business.name", "phone": "business.phone"}


class BuildError(ValueError):
    """The launch files cannot be written. The message says why."""


@dataclass(frozen=True)
class BuildResult:
    config: dict[str, Any]
    scenarios: tuple[Scenario, ...]
    notes: tuple[str, ...]
    plan: str
    business_name: str
    config_notes: tuple[str, ...] = ()   # what was left out of the config, and why

    def missing_required(self) -> list[str]:
        """Intake fields the receptionist cannot start without that are still empty."""
        return [field for key, field in REQUIRED_CONFIG_FIELDS.items()
                if not self.config.get(key)]

    def files(self) -> dict[str, str]:
        """File name to file content, ready to write."""
        return {
            CONFIG_FILE: _config_yaml(self.config, self.config_notes),
            SCENARIOS_FILE: _scenarios_yaml(self.business_name, self.scenarios),
            PLAN_FILE: self.plan,
        }


def build_config(intake: Intake) -> dict[str, Any]:
    """The intake in the receptionist's config schema. Empty fields are left out.

    Only values the receptionist will accept are written. A timezone it would
    reject is left out (the review raises it), so the file always loads.
    """
    timezone = intake.business.timezone
    config: dict[str, Any] = {
        "name": intake.business.name,
        "phone": intake.business.phone,
        "address": intake.business.address,
        "timezone": timezone if valid_timezone(timezone) else "",
        "slot_minutes": intake.slot_minutes or DEFAULT_SLOT_MINUTES,
        "hours": {day: [f"{opens:%H:%M}", f"{closes:%H:%M}"]
                  for day, (opens, closes) in intake.hours.items()},
        "services": [{"name": s.name, "price": s.price} if s.price else {"name": s.name}
                     for s in intake.services],
        "faq": [{"q": q.question, "a": q.answer} for q in intake.common_questions],
        "escalate_when": list(intake.hand_off.when),
        "never_do": list(intake.never_do),
        "tone": intake.voice,
    }
    config = {key: value for key, value in config.items() if value not in ("", [], {})}
    if not intake.appointments_offered:
        # Written only when off: the receptionist's default is to take bookings.
        config["booking_enabled"] = False
    return config


def _config_notes(intake: Intake) -> tuple[str, ...]:
    timezone = intake.business.timezone
    if timezone and not valid_timezone(timezone):
        return (f"timezone left out: {timezone!r} is not a timezone name the receptionist "
                "accepts, so it will run on UTC until the intake is fixed.",)
    return ()


def build(intake: Intake, result: Review | None = None) -> BuildResult:
    """Derive every launch file from the intake."""
    result = result or review(intake)
    scenario_set = build_scenarios(intake)
    plan = build_plan(intake, result, len(scenario_set.scenarios), scenario_set.notes)
    return BuildResult(build_config(intake), tuple(scenario_set.scenarios),
                       tuple(scenario_set.notes), plan, intake.business.name,
                       _config_notes(intake))


def write_outputs(result: BuildResult, out_dir: str | Path) -> list[Path]:
    """Write the launch files into `out_dir`, creating it if needed.

    Raises BuildError, before touching the disk, if the config would be missing a
    field the receptionist requires, and if the folder or a file cannot be written.
    """
    missing = result.missing_required()
    if missing:
        raise BuildError(f"{', '.join(missing)} is required by the receptionist; "
                         f"{CONFIG_FILE} would not load without it")
    out = Path(out_dir)
    try:
        out.mkdir(parents=True, exist_ok=True)
        paths = []
        for name, content in result.files().items():
            path = out / name
            path.write_text(content, encoding="utf-8")
            paths.append(path)
    except OSError as exc:
        reason = ("it exists and is not a folder"
                  if isinstance(exc, (FileExistsError, NotADirectoryError))
                  else exc.strerror or str(exc))
        raise BuildError(f"cannot write to {out}: {reason}") from None
    return paths


# --------------------------------------------------------------------------
# YAML that reads like the hand-written examples in the sibling projects
# --------------------------------------------------------------------------

class _Inline(list):
    """A list written on one line, like `mon: ['08:00', '17:00']`."""


class _Dumper(yaml.SafeDumper):
    def increase_indent(self, flow: bool = False, indentless: bool = False) -> None:
        super().increase_indent(flow, False)  # indent list items under their key


_Dumper.add_representer(
    _Inline,
    lambda dumper, data: dumper.represent_sequence("tag:yaml.org,2002:seq", data,
                                                   flow_style=True),
)


def _dump(data: Any) -> str:
    return yaml.dump(data, Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=100)


def _inline_short_lists(value: Any) -> Any:
    """Put lists of plain values on one line; they are short tags, terms and tool names."""
    if isinstance(value, dict):
        return {key: _inline_short_lists(item) for key, item in value.items()}
    if isinstance(value, list):
        if all(not isinstance(item, (dict, list)) for item in value):
            return _Inline(value)
        return [_inline_short_lists(item) for item in value]
    return value


def _config_yaml(config: dict[str, Any], notes: tuple[str, ...] = ()) -> str:
    shaped = dict(config)
    if "hours" in shaped:
        shaped["hours"] = {day: _Inline(span) for day, span in shaped["hours"].items()}
    header = (f"# Receptionist config for {_comment(config['name'])}.\n"
              "# Built by agent-kit from the owner intake. Change the intake and rebuild\n"
              "# instead of editing this file, so the plan and scenarios stay in step.\n")
    header += "".join(f"# NOTE: {_comment(note)}\n" for note in notes)
    return header + _dump(shaped)


def _comment(text: str) -> str:
    """Text that is safe inside a one-line YAML comment."""
    return " ".join(str(text).split())


def _scenarios_yaml(business_name: str, scenarios: tuple[Scenario, ...]) -> str:
    header = (f"# Starter scenarios for {_comment(business_name)}, built by agent-kit from the\n"
              "# owner intake. Run them with agent-evals before each rollout phase.\n")
    if not scenarios:
        return header + "[]\n"
    blocks = [_dump([_inline_short_lists(scenario)]) for scenario in scenarios]
    return header + "\n" + "\n".join(blocks)
