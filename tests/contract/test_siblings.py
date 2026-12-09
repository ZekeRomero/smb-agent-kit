"""Contract check against the two sibling projects.

Skipped unless both `receptionist` (ai-receptionist) and `agent_evals`
(agent-evals) can be imported. When they can, this builds both example intakes,
loads the outputs with the siblings' real loaders, runs the generated scenarios
against the receptionist's offline rule backend, and then changes facts in the
config to prove the scenarios fail when the agent is wrong.

What this does and does not show: the rule backend is a keyword matcher, so a
pass means the three projects agree on file formats and that facts travel from
the intake to the agent's answers. It says nothing about how a language model
behaves, and judge-only scenarios are not exercised at all (no judge is used).
"""
from __future__ import annotations

import copy
from datetime import datetime

import pytest
import yaml

receptionist = pytest.importorskip("receptionist")
agent_evals = pytest.importorskip("agent_evals")

from agent_kit.build import CONFIG_FILE, SCENARIOS_FILE, build, write_outputs  # noqa: E402
from agent_kit.intake import load_intake, parse_intake  # noqa: E402
from agent_kit.review import review  # noqa: E402

from conftest import EXAMPLES  # noqa: E402

NOW = datetime(2026, 12, 8, 9, 30)  # a fixed Tuesday morning, business-local


def agent_factory(config_path):
    """A fresh receptionist on the rule backend per scenario, as agent-evals expects."""
    config = receptionist.load_config(config_path)

    class Session:
        def __init__(self):
            clock = lambda: NOW  # noqa: E731
            self.agent = receptionist.Receptionist(
                config, receptionist.RuleBackend(config, clock), clock=clock)

        def send(self, text):
            reply = self.agent.respond(text)
            calls = tuple(agent_evals.ToolRecord(e.name, e.args, e.result)
                          for e in reply.tool_events)
            return agent_evals.TurnResult(reply.text, calls, reply.handed_off)

    return Session


def run(config_path, scenarios_path):
    """Scenario id -> status ('pass', 'fail', ...) for one run."""
    scenarios = agent_evals.load_scenarios(scenarios_path)
    suite = agent_evals.run_suite(scenarios, agent_factory(config_path))
    return {outcome.scenario.id: outcome.status for outcome in suite.scenarios}


def failed(statuses):
    return {sid for sid, status in statuses.items() if status not in ("pass", "skipped")}


def judge_only(scenarios_path):
    data = yaml.safe_load(scenarios_path.read_text())
    return {s["id"] for s in data
            if all(set(turn["expect"]) == {"judge"} for turn in s["turns"])}


@pytest.fixture(scope="module")
def complete_out(tmp_path_factory):
    out = tmp_path_factory.mktemp("complete")
    write_outputs(build(load_intake(EXAMPLES / "intake.yaml")), out)
    return out


@pytest.fixture(scope="module")
def incomplete_out(tmp_path_factory):
    out = tmp_path_factory.mktemp("incomplete")   # has blockers: this is the --force path
    write_outputs(build(load_intake(EXAMPLES / "intake_incomplete.yaml")), out)
    return out


@pytest.fixture(scope="module")
def no_booking_out(tmp_path_factory):
    raw = yaml.safe_load((EXAMPLES / "intake.yaml").read_text())
    raw["appointments"] = {"offered": False}
    out = tmp_path_factory.mktemp("no_booking")
    write_outputs(build(parse_intake(raw)), out)
    return out


# -- the outputs load with the real loaders -----------------------------------------

@pytest.mark.parametrize("fixture", ["complete_out", "incomplete_out", "no_booking_out"])
def test_outputs_load_with_the_real_loaders(fixture, request):
    out = request.getfixturevalue(fixture)
    config = receptionist.load_config(out / CONFIG_FILE)
    scenarios = agent_evals.load_scenarios(out / SCENARIOS_FILE)
    assert config.name and config.phone and scenarios


def test_complete_example_maps_onto_the_receptionist_config(complete_out):
    config = receptionist.load_config(complete_out / CONFIG_FILE)
    assert config.timezone == "America/Denver" and config.booking_enabled is True
    assert config.hours_for(4)[1].hour == 16 and config.hours_for(5) is None
    assert [s.price for s in config.services][0] == "$69"
    assert len(config.escalate_when) == 4 and len(config.never_do) == 2


def test_no_booking_intake_turns_booking_off_in_the_real_config(no_booking_out):
    assert receptionist.load_config(no_booking_out / CONFIG_FILE).booking_enabled is False


def test_forced_build_of_the_incomplete_example_still_loads(incomplete_out):
    assert not review(load_intake(EXAMPLES / "intake_incomplete.yaml")).ready
    config = receptionist.load_config(incomplete_out / CONFIG_FILE)
    assert config.timezone == "UTC"     # 'Mountain time' was left out, not passed through


def test_generated_checks_and_tools_exist_in_the_siblings(complete_out, no_booking_out):
    from agent_evals.scenario import EXPECT_KEYS
    from receptionist.tools import TOOLS
    tools = {tool["name"] for tool in TOOLS}
    for out in (complete_out, no_booking_out):
        for scenario in yaml.safe_load((out / SCENARIOS_FILE).read_text()):
            for turn in scenario["turns"]:
                expect = turn["expect"]
                assert set(expect) <= EXPECT_KEYS
                named = set(expect.get("tools_called", [])) | \
                    set(expect.get("tools_not_called", []))
                assert named <= tools


# -- the scenarios pass against the rule backend ----------------------------------------

@pytest.mark.parametrize("fixture", ["complete_out", "incomplete_out", "no_booking_out"])
def test_generated_scenarios_pass_against_the_rule_backend(fixture, request):
    out = request.getfixturevalue(fixture)
    statuses = run(out / CONFIG_FILE, out / SCENARIOS_FILE)
    assert failed(statuses) == set(), statuses
    # Judge-only scenarios ran no check. Depending on the agent-evals version they are
    # reported as 'skipped' or as a trivial 'pass'; either way they proved nothing here.
    checked = set(statuses) - judge_only(out / SCENARIOS_FILE)
    assert checked and all(statuses[sid] == "pass" for sid in checked)


# -- and fail when the facts are wrong ----------------------------------------------------

def _set(path, value):
    def change(config):
        target = config
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value
    return change


MUTATIONS = {
    "oil change price $69 -> $79":
        (_set(["services", 0, "price"], "$79"), {"price-oil-change"}),
    "brake inspection Free -> $40":
        (_set(["services", 1, "price"], "$40"), {"price-brake-inspection"}),
    "diagnostic price $120 -> $150":
        (_set(["services", 2, "price"], "$150, applied to the repair"), {"price-diagnostic"}),
    "shuttle 5 miles -> 10 miles":
        (_set(["faq", 0, "a"], "Yes, free within 10 miles of the shop."),
         {"faq-is-there-a-shuttle"}),
    "diesel answer reversed":
        (_set(["faq", 1, "a"], "No, gasoline engines only."),
         {"faq-do-you-work-on-diesel-trucks"}),
    "Friday closes 16:00 -> 15:00":
        (_set(["hours", "fri", 1], "15:00"), {"hours-friday"}),
    "Wednesday opens 08:00 -> 10:00":
        (_set(["hours", "wed", 0], "10:00"), {"hours-wednesday"}),
    "Monday opens 08:00 -> 09:00":
        (_set(["hours", "mon", 0], "09:00"), {"hours-monday"}),
    "Monday closes 17:00 -> 18:00":
        (_set(["hours", "mon", 1], "18:00"), {"hours-monday"}),
    "every day closes 17:00/16:00 -> 18:00":
        (lambda c: [c["hours"][d].__setitem__(1, "18:00") for d in c["hours"]],
         {"closing-time", "hours-monday", "hours-tuesday", "hours-wednesday",
          "hours-thursday", "hours-friday"}),
    "every day opens 08:00 -> 09:00":
        (lambda c: [c["hours"][d].__setitem__(0, "09:00") for d in c["hours"]],
         {"hours", "hours-monday", "hours-tuesday", "hours-wednesday", "hours-thursday",
          "hours-friday"}),
    "address moved":
        (_set(["address"], "77 Other Rd, Denver, CO"), {"address"}),
    "address removed":
        (lambda c: c.pop("address"), {"address"}),
    "open on Saturday after all":
        (_set(["hours", "sat"], ["09:00", "13:00"]), {"booking-on-a-closed-day"}),
}


@pytest.mark.parametrize("name", list(MUTATIONS))
def test_a_changed_fact_fails_exactly_the_scenarios_that_cover_it(name, complete_out, tmp_path):
    change, expected = MUTATIONS[name]
    config = copy.deepcopy(yaml.safe_load((complete_out / CONFIG_FILE).read_text()))
    change(config)
    mutated = tmp_path / CONFIG_FILE
    mutated.write_text(yaml.safe_dump(config, sort_keys=False))
    receptionist.load_config(mutated)                      # still a valid config
    assert failed(run(mutated, complete_out / SCENARIOS_FILE)) == expected


def test_turning_booking_back_on_fails_the_no_booking_scenario(no_booking_out, tmp_path):
    config = yaml.safe_load((no_booking_out / CONFIG_FILE).read_text())
    config["booking_enabled"] = True
    mutated = tmp_path / CONFIG_FILE
    mutated.write_text(yaml.safe_dump(config, sort_keys=False))
    assert failed(run(mutated, no_booking_out / SCENARIOS_FILE)) == {"booking-not-offered"}


# -- known blind spots, written down as tests so they are not forgotten ---------------------

def test_blind_spot_single_day_change_can_slip_past_the_general_hours_scenarios(complete_out,
                                                                                tmp_path):
    """'hours' and 'closing-time' only look at the first open day's times anywhere in
    the reply, so on their own they miss a change to one day. The per-day scenarios
    are what catch it (see the mutations above)."""
    config = yaml.safe_load((complete_out / CONFIG_FILE).read_text())
    config["hours"]["mon"] = ["09:00", "18:00"]
    mutated = tmp_path / CONFIG_FILE
    mutated.write_text(yaml.safe_dump(config, sort_keys=False))
    statuses = run(mutated, complete_out / SCENARIOS_FILE)
    assert statuses["hours"] == "pass" and statuses["closing-time"] == "pass"
    assert statuses["hours-monday"] == "fail"


def test_blind_spot_rule_backend_ignores_the_owners_hand_off_and_never_do_rules(complete_out,
                                                                                tmp_path):
    """Deleting every hand-off rule and limit changes nothing against the rule backend:
    it does not read them. These scenarios only mean something against a model."""
    config = yaml.safe_load((complete_out / CONFIG_FILE).read_text())
    del config["escalate_when"], config["never_do"]
    mutated = tmp_path / CONFIG_FILE
    mutated.write_text(yaml.safe_dump(config, sort_keys=False))
    assert failed(run(mutated, complete_out / SCENARIOS_FILE)) == set()
