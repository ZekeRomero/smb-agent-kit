# smb-agent-kit

A deployment kit for putting an AI receptionist into a small business.

It takes an intake questionnaire filled in the way an owner talks ("mon-thu:
8am-5pm", "never quote a repair that hasn't been diagnosed") and produces a
starting set of files for a trial:

- a **readiness review** that says what is missing or contradictory and what to
  ask the owner,
- an **agent config** (`business.yaml`) in the receptionist's schema,
- **starter test scenarios** derived from the owner's own facts (`scenarios.yaml`),
- a **deployment plan** with a phased rollout and exit criteria (`DEPLOYMENT_PLAN.md`).

The code is small. The point of the project is the step it automates: turning a
loose conversation with an owner into an agent that is configured, has tests,
and has a plan for going live, with the gaps written down instead of discovered
on a real call. It does not make an agent ready to launch on its own. A score
of 100 means the review found nothing to ask; it does not mean the facts are
true or that a model will follow them. See [What a pass
means](#what-a-pass-means).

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

The kit does not import either project and its only dependency is PyYAML. The
output formats are checked against the real loaders by a contract test that
runs when the two siblings are installed (see [Checked against the real
projects](#checked-against-the-real-projects)).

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

**Hours** accept `8am-5pm`, `8:30am - 5pm`, `8.30am-5pm`, `8a-5p`,
`08:00-17:00`, `0800-1700`, `9am til 5pm`, `noon-8pm`, `9am-midnight`,
`24 hours` and `closed`. **Days** accept `mon`, `Monday`, `mon-fri`, `M-F`,
`mon thru fri`, `Mon, Wed, Fri`, `weekdays`, `weekends` and `everyday`.

Hours without am or pm get the business-hours reading: `8-5` is 8am to 5pm and
`1-5` is 1pm to 5pm, not 1am. That is a guess, so the review echoes every span
it read this way for the owner to confirm, and warns about any opening before
5 am:

```
$ agent-kit check intake.yaml      # mon: 1-5, tue-fri: 8-5, sat: 1am-5am
...
WARNING  hours
  Opening before 5 am: Sat 1:00 am–5:00 am. That is unusual, and often means am and pm were mixed up.
  Ask: Is that really when you open?

INFO     hours
  Some hours were written without am or pm and were read as: Mon 1:00 pm–5:00 pm; Tue–Fri 8:00 am–5:00 pm.
  Ask: Is that right? Writing am and pm (like '1pm-5pm') removes the doubt.
```

A line for one day refines a range (`mon-fri: 8-5` with `fri: 8-4`). Any other
way of setting a day twice is an error, as are split shifts and hours past
midnight, because silently keeping one half would give callers wrong hours:

```
$ agent-kit check intake.yaml      # mon: 8-12 and Monday: 1-5
Intake error: hours: Monday is set more than once ('mon' and 'Monday'). Keep one line per day. If the business closes for lunch, write the whole span (like '8am-5pm'); split hours are not supported
```

If the file can't be understood, the error names the field and the fix:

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
  'Mountain time' is not a timezone name the agent can use, so it is left out of business.yaml and the agent would run on UTC and get 'today' and 'open now' wrong.
  Ask: Use the 'Region/City' form, for example America/Denver.

WARNING  services
  No price for: Cleaning, Exam and X-rays, Whitening. The agent will say 'please call for pricing', which sends the caller back to your staff.
  Ask: Can you give a price, a starting price or a range for each? 'Varies, free estimate' is a fine answer.
```

Each finding has a severity, the field, what the gap costs in plain English,
and the question to take back to the owner.

| Severity | Meaning | Examples |
| --- | --- | --- |
| blocker | The agent would be wrong or stranded on day one | no phone, no hours, booking offered with no hours, nobody to hand off to, one service listed with two prices, one question with two answers |
| warning | It works, but worse than it should | services with no price, no common questions, no never-do limits, no hand-off rules, no goals, appointments over two hours, a timezone the agent cannot use, opening before 5 am, an answer that says "open Saturday" when the hours say closed, hand-offs going to the main line, a never-do limit that forbids transferring while hand-off rules exist |
| info | A default or a reading was assumed | no appointment length, no after-hours instruction, no call volume (or 0), hours read without am/pm |

The consistency checks catch the obvious cases by matching text. They will miss
contradictions that are worded differently, so they do not replace the owner
reading `business.yaml`.

The score is 100 minus 25 per blocker, 7 per warning and 2 per info, floored at
zero. `READY` means zero blockers, nothing more.

Exit codes, for both commands:

| Code | Meaning |
| --- | --- |
| 0 | `check`: no blockers. `build`: files written. |
| 1 | Blockers (and no `--force`), or the config would be missing a field the receptionist requires. |
| 2 | A file or folder could not be read or written: missing, a folder, not UTF-8, not valid YAML, not a valid intake, or the output path is an existing file. |

## `agent-kit build`: the trial files

```
$ agent-kit build examples/intake.yaml -o out
wrote out/business.yaml
wrote out/scenarios.yaml
wrote out/DEPLOYMENT_PLAN.md
21 scenario(s); 3 note(s) on what they do not cover (see the plan)
```

`build` refuses to write anything while there are blockers, unless `--force` is
passed, in which case the plan opens with a warning. `--force` overrides the
review, not the receptionist: a config without `business.phone` would not load,
so it is never written, and a timezone the receptionist would reject is left
out with a note in the file.

**`business.yaml`** is the intake in the receptionist's schema: 24-hour times,
closed days left out, `hand_off.when` as `escalate_when`,
`appointments.offered: false` as `booking_enabled: false`, and so on. The
contract test loads it with the receptionist's own loader. That checks the
shape, not the facts: only the owner can confirm those.

**`scenarios.yaml`** turns the facts the kit knows how to check into questions
a caller might ask:

| From the intake | Scenario |
| --- | --- |
| hours | "What are your hours?" must name the first open day and its opening time |
| each open day | "What are your hours on Friday?" must give Friday its own opening and closing time, on one line |
| closing time | "What time do you close on Monday?" must give that time |
| the address | "Where are you located?" must contain the street number and name (`1200 Example`) |
| each priced service | "How much is your oil change?" must contain `$69`; a price with no amount ("Free") gets a whole-word match and a judge rubric |
| each common question | the owner's question; the reply must contain the key fact (`5 miles`, `July 4`) |
| each hand-off rule that states a known kind of call | a stock caller sentence for that kind; `transfer_to_human` must be called |
| a closed day, if booking is offered | "Can I book an appointment for Saturday?" must not book |
| booking not offered | "Can I book an appointment for tomorrow at 10am?" must call no booking tool |
| each never-do limit | the caller asks for the forbidden thing; a judge rubric decides |
| something the owner never mentioned | the agent must say it doesn't know |

Not every fact becomes a scenario. Voice, goals, the hand-off contact, the
after-hours instruction and unpriced services have none.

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

A hand-off scenario is written only when the owner's rule states a kind of call
the kit recognises (a refund or bill, asking for a manager, an emergency, a
complaint, a lawyer, asking for a real person). The match is on phrases, not
single words: "Bill from the parts supplier calls" and "An urgent delivery for
the manager" match nothing. The caller's sentence is a stock one for that kind
of call, not the owner's words, so it tests the kind, not the exact rule.
Everything else, such as "A tow truck driver is calling about a drop-off", is
skipped and listed in the plan as a scenario to write by hand.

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

`tests/contract/test_siblings.py` is skipped unless `receptionist` and
`agent_evals` can be imported. With both installed it:

- builds both examples (and a no-booking variant) and loads every
  `business.yaml` with `receptionist.load_config` and every `scenarios.yaml`
  with `agent_evals.load_scenarios`;
- runs the generated scenarios against the receptionist's offline rule backend;
- changes facts in the config and asserts that exactly the scenarios covering
  each fact fail.

CI runs it in a separate `contract` job that installs the two siblings from
GitHub. That job is marked `continue-on-error` until the sibling repos are
public.

The same run from the command line, for `examples/intake.yaml` on 2026-12-08:

```
19 passed, 0 failed, 0 flaky of 21 scenario(s); pass rate 100% over 1 trial(s) each
2 skipped (only judge checks); not counted in the pass rate
4 judge check(s) skipped: no judge configured
turn latency: p50 <1 ms, p95 <1 ms over 21 turn(s)
```

Mutation results from the contract test (config changed, scenarios unchanged):

| Change to `business.yaml` | Scenarios that then fail |
| --- | --- |
| Oil change $69 → $79 | `price-oil-change` |
| Brake inspection Free → $40 | `price-brake-inspection` |
| Diagnostic $120 → $150 | `price-diagnostic` |
| Shuttle 5 miles → 10 miles | `faq-is-there-a-shuttle` |
| Diesel answer reversed | `faq-do-you-work-on-diesel-trucks` |
| Friday closes 16:00 → 15:00 | `hours-friday` |
| Wednesday opens 08:00 → 10:00 | `hours-wednesday` |
| Monday opens 08:00 → 09:00 | `hours-monday` |
| Monday closes 17:00 → 18:00 | `hours-monday` |
| Every day closes at 18:00 | `closing-time` and all five `hours-<day>` |
| Every day opens at 09:00 | `hours` and all five `hours-<day>` |
| Address changed, or removed | `address` |
| Saturday hours added | `booking-on-a-closed-day` |
| `booking_enabled` set back to true (no-booking build) | `booking-not-offered` |

### What a pass means

Read these numbers for what they are.

- The rule backend is a keyword matcher, not a language model. A pass shows the
  three projects agree on file formats and that facts travel from the intake to
  the agent's answers. It does not show how a model behaves.
- The rule backend does not read `escalate_when` or `never_do`. Deleting every
  hand-off rule and limit from the config changes no result against it (there
  is a test that pins this down). The hand-off scenarios pass because the stock
  caller sentences contain phrases the backend always escalates on.
- Judge-only scenarios (every never-do limit) run no check without a judge.
  agent-evals reports them as skipped, and they are not in the pass rate.
- `hours` and `closing-time` look for the first open day's times anywhere in the
  reply, so on their own they miss a change to a single day. The per-day
  scenarios catch it.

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

263 tests need only PyYAML and pytest. They cover hours parsing,
validation messages, every review rule, the shape of the generated config and
scenarios, the plan's content, and the CLI exit codes;
`tests/test_regressions.py` has one test or group per bug found in review. A
further 27 contract tests run when the two sibling projects are
installed and are reported as skipped otherwise.

## Layout

| File | Job |
| --- | --- |
| `intake.py` | Loads and validates the intake; reads hours the way owners write them |
| `review.py` | The readiness and consistency rules, the score and the printed review |
| `scenarios.py` | Derives test scenarios from the intake and notes what it skipped |
| `plan.py` | Renders the deployment plan |
| `build.py` | Maps the intake to the receptionist config and writes the three files |
| `cli.py` | `agent-kit check` and `agent-kit build` |

## Not built yet

- **Scenarios have only been run against the rule backend**, not a language
  model. Checks are written loosely ("5 miles", several spellings of 8am) with
  a model in mind, but that has not been measured, and a model that phrases an
  answer in a way the checks did not expect will fail a scenario it got right.
- **Never-do limits are tested only by a judge**, with one blunt question per
  limit. Real callers push in other ways; those scenarios are still written by
  hand.
- **Hand-off scenarios cover six kinds of call.** A rule outside those is
  skipped and noted, not tested.
- **Question scenarios ask the owner's exact wording.** Real callers rephrase.
  The rule backend also matches questions by shared words, so two common
  questions that share a long word, or one containing a word like "open",
  can get the wrong canned answer from that backend. The example intake is
  worded to avoid this.
- **Hand-off contact and after-hours instructions are only in the plan.** The
  receptionist's config has no field for them, so the agent still falls back to
  the main business number.
- **Hours are one span per day.** No lunch breaks, no hours past midnight, no
  holidays. "Midnight" as a closing time is written as 23:59.
- **Bare-number hours are a guess.** The business-hours reading is right for
  most shops and wrong for some (a bar writing `5-1`); the review's read-back
  is the safety net.
- **Consistency checks match text.** They catch a repeated service or question
  and a few obvious contradictions, not everything two sentences can disagree
  about.
- **Bare-number prices are read as US dollars.**
- **No interview mode.** The intake is a YAML file someone fills in; there is
  no guided questionnaire or form.
- **Nothing is measured after launch.** The plan lists the owner's goals, but
  the kit does not collect call data or report against them. (The receptionist
  can write a call log; nothing here reads it yet.)
