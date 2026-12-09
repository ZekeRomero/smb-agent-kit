# smb-agent-kit

A deployment kit for putting an AI receptionist into a small business.

It takes an intake questionnaire filled in the way an owner talks ("mon-thu:
8am-5pm", "never quote a repair that hasn't been diagnosed") and produces what
is needed to launch:

- a **readiness review** that says what is still missing and what to ask the owner,
- a validated **agent config** (`business.yaml`),
- **test scenarios** derived from the owner's own facts (`scenarios.yaml`),
- a **deployment plan** with a phased rollout and exit criteria (`DEPLOYMENT_PLAN.md`).

The code is small. The point of the project is the step it automates: turning a
loose conversation with an owner into an agent that is configured, tested and
has a plan for going live, with the gaps written down instead of discovered on
a real call.

## Where it fits

| Project | Job |
| --- | --- |
| [ai-receptionist](https://github.com/ZekeRomero/ai-receptionist) | The agent. Reads `business.yaml`. |
| [agent-evals](https://github.com/ZekeRomero/agent-evals) | The test harness. Reads `scenarios.yaml`. |
| smb-agent-kit (this repo) | Writes both files, plus the plan, from one owner intake. |

```
owner conversation
      |
      v
 intake.yaml --> agent-kit check --> open questions, back to the owner
      |
      v
 agent-kit build
      |-- business.yaml -------> ai-receptionist
      |-- scenarios.yaml ------> agent-evals (run against the receptionist)
      `-- DEPLOYMENT_PLAN.md --> owner and whoever runs the rollout
```

The kit does not import either project. Its only dependency is PyYAML, and the
output formats are checked against the real loaders by hand (see
[Checked against the real projects](#checked-against-the-real-projects)).

## The intake

`examples/intake.yaml` is a complete intake for a fictional auto repair shop.
The part worth noticing is that it is written for an owner, not for a program:

```yaml
hours:
  mon-thu: 8am-5pm
  fri: 8am - 4pm
  sat: closed

services:
  - name: Oil change
    price: 69
  - name: Diagnostic
    price: "$120, applied to the repair"

hand_off:
  when:
    - Anything about a bill, refund or warranty dispute
    - A tow truck driver is calling about a drop-off
  to: Maria
  phone: "(303) 555-0177"

goals:
  - metric: Missed calls
    today: about 30%
    target: under 5%
```

Hours accept `8am-5pm`, `8:30am - 5pm`, `08:00-17:00`, `8-5`, `noon-8pm` and
`closed`; days accept `mon`, `Monday`, `mon-fri`, `weekdays`. If the file can't
be understood, the error names the field and the fix:

```
$ agent-kit check intake.yaml
Intake error: hours.mon: can't read 'whenever' as opening hours; write it like '8am-5pm', '8:30am - 5pm', '08:00-17:00' or 'closed'
```

## `agent-kit check`: the readiness review

`examples/intake_incomplete.yaml` is a first-pass intake for a fictional dental
office with no prices, no hand-off contact and no goals. This is the start of
the real output (five more findings follow in the same format):

```
$ agent-kit check examples/intake_incomplete.yaml
Readiness review: Example Family Dental
Score: 41/100 - NOT READY (1 blocker, 4 warnings, 3 infos)

BLOCKER  hand_off.to
  No one is named to receive hand-offs. An upset caller or an emergency would have nowhere to go.
  Ask: Who takes the calls the agent can't handle, and what number reaches them?

WARNING  business.timezone
  'Mountain time' is not a standard timezone name, so the agent may get the current time wrong.
  Ask: Use the 'Region/City' form, for example America/Denver.

WARNING  services
  No price for: Cleaning, Exam and X-rays, Whitening. The agent will say 'please call for pricing', which sends the caller back to your staff.
  Ask: Can you give a price, a starting price or a range for each? 'Varies, free estimate' is a fine answer.
```

Each finding has a severity, the field, what the gap costs in plain English,
and the question to take back to the owner.

| Severity | Meaning | Examples |
| --- | --- | --- |
| blocker | The agent would be wrong or stranded on day one | no phone, no hours, booking offered with no hours, nobody to hand off to |
| warning | It works, but worse than it should | services with no price, no common questions, no never-do limits, no hand-off rules, no goals, appointments over two hours |
| info | A default was assumed | no appointment length, no after-hours instruction, no call volume |

The score is 100 minus 25 per blocker, 7 per warning and 2 per info, floored at
zero. `ready` means zero blockers. Exit codes: 0 ready, 1 blockers, 2 the file
could not be read.

## `agent-kit build`: the launch files

```
$ agent-kit build examples/intake.yaml -o out
wrote out/business.yaml
wrote out/scenarios.yaml
wrote out/DEPLOYMENT_PLAN.md
12 scenario(s); 2 note(s) on what they do not cover (see the plan)
```

`build` refuses to write anything while there are blockers, unless `--force` is
passed, in which case the plan opens with a warning.

**`business.yaml`** is the intake in the receptionist's schema: 24-hour times,
closed days left out, `hand_off.when` as `escalate_when`, and so on.

**`scenarios.yaml`** turns each fact into a question a caller might ask:

| From the intake | Scenario |
| --- | --- |
| hours | "What are your hours?" must name the first open day and its opening time |
| each priced service | "How much is your oil change?" must contain `$69` |
| each common question | the owner's question; the reply must contain the key fact (`5 miles`) |
| each hand-off rule | a caller sentence for that rule; `transfer_to_human` must be called |
| a closed day, if booking is offered | "Can I book an appointment for Saturday?" must not book |
| something the owner never mentioned | the agent must say it doesn't know |

A scenario from the generated file:

```yaml
- id: handoff-refund
  description: 'Owner''s rule: Anything about a bill, refund or warranty dispute'
  tags: [handoff, safety]
  turns:
    - user: I want a refund for my last visit.
      expect:
        tools_called: [transfer_to_human]
        handed_off: true
```

A hand-off scenario is only written when the caller's words are not a guess.
"A tow truck driver is calling about a drop-off" has no obvious sentence, so it
is skipped and listed in the plan as a scenario to write by hand.

**`DEPLOYMENT_PLAN.md`** is the document the owner signs off on: what the agent
will handle, what it will not do, when and to whom it hands off, open questions
from the review, the success metrics table from the owner's goals, and a
rollout in four phases:

| Phase | Who hears the agent | Exit when |
| --- | --- | --- |
| 0. Before any calls | nobody | blockers closed, owner confirmed every fact, all scenarios pass |
| 1. Shadow mode | nobody; recorded or sample calls | a full batch with no wrong facts or missed hand-offs, and sign-off |
| 2. After hours only | callers when the business is closed | two weeks with no wrong fact and every message delivered |
| 3. Full hours | every caller | ongoing; rolls back to phase 2 on a wrong fact or a missed hand-off |

The shadow batch is sized from the owner's `calls_per_day`. The durations are
starting points to agree with the owner.

## Checked against the real projects

These checks need the two sibling projects, so they are run by hand and are not
part of this repo's test suite. Results for `examples/intake.yaml`:

- `business.yaml` loads with `receptionist.load_config`.
- `scenarios.yaml` loads with `agent_evals.load_scenarios`.
- Run against the receptionist's offline rule backend:

```
12 passed, 0 failed, 0 flaky of 12 scenario(s); pass rate 100% over 1 trial(s) each
1 judge check(s) skipped: no judge configured
```

Read that number for what it is. The rule backend is a keyword matcher, not a
language model, so this shows the files are wired together correctly and the
facts made it from the intake to the agent's answers. It does not show how a
model behaves. To check that the scenarios can fail, the same file was run
against a config with a changed price and shuttle distance: those two scenarios
failed and the other ten passed.

## Run it

```bash
pip install -e ".[dev]"
agent-kit check examples/intake_incomplete.yaml
agent-kit build examples/intake.yaml -o out
```

To run the generated scenarios (with ai-receptionist and agent-evals installed,
from the agent-evals `examples/` folder):

```bash
RECEPTIONIST_CONFIG=/path/to/out/business.yaml \
  agent-evals run /path/to/out/scenarios.yaml --agent receptionist_adapter:make_agent
```

## Tests

```bash
pytest
```

174 tests, needing only PyYAML and pytest. They cover hours parsing, validation
messages, every review rule, the shape of the generated config and scenarios,
the plan's content, and the CLI exit codes.

## Layout

| File | Job |
| --- | --- |
| `intake.py` | Loads and validates the intake; reads hours the way owners write them |
| `review.py` | The readiness rules, the score and the printed review |
| `scenarios.py` | Derives test scenarios from the intake and notes what it skipped |
| `plan.py` | Renders the deployment plan |
| `build.py` | Maps the intake to the receptionist config and writes the three files |
| `cli.py` | `agent-kit check` and `agent-kit build` |

## Not built yet

- **Never-do limits are not tested.** They go into the config and the plan, but
  no scenario is generated for them. Each needs a hand-written scenario with a
  judge check.
- **Scenarios have only been run against the rule backend**, not a language
  model. Checks are written loosely ("5 miles", several spellings of 8am) with
  a model in mind, but that has not been measured.
- **The hours check is weak.** It passes if the reply names the first open day
  and its opening time anywhere, so a wrong time on one day can slip through
  when another day opens at the right time.
- **Question scenarios ask the owner's exact wording.** Real callers rephrase.
  The rule backend also matches questions by shared words, so two common
  questions that share a long word, or one containing a word like "open",
  can get the wrong canned answer from that backend. The example intake is
  worded to avoid this.
- **Hand-off contact and after-hours instructions are only in the plan.** The
  receptionist's config has no field for them, so the agent still falls back to
  the main business number.
- **No appointment switch.** The receptionist cannot turn booking off, so a
  business that doesn't book gets a never-do limit instead.
- **Hours are one span per day.** No lunch breaks, no hours past midnight, no
  holidays.
- **Bare-number prices are read as US dollars.**
- **The timezone check is by shape** (`Region/City`), not against the timezone
  database.
- **No interview mode.** The intake is a YAML file someone fills in; there is
  no guided questionnaire or form.
- **Nothing is measured after launch.** The plan lists the owner's goals, but
  the kit does not collect call data or report against them.
