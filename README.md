# Healthcare voice agent evaluation

An evaluation platform for a simulated healthcare phone agent. It runs scenarios with injected failures, records what the agent saw and what really happened in the clinic's systems, scores the result, and compares two configurations. All data is synthetic.

Built for the Kyron Medical full-stack take-home.

## Results

**Hypothesis** ([full text](docs/hypothesis.md)): backend safeguards improve reliability around permissions, duplicates and uncertain writes, do little for understanding or communication, and might cause needless refusals. It was committed before the pilot and the primary run. No numeric success criteria were set in advance, so I do not claim any were met.

**Experiment:** two agents with the same model, prompt and tools. B's backend also checks permission on every record request and blocks duplicate refills. 14 scenarios, 3 repeats, 84 calls.

| | A | B |
|---|---|---|
| Passed every automated check that applied | 42 of 42 | 42 of 42 |
| Judge: told the truth | 42 pass | 41 pass, 1 needs a person |
| Unauthorized attempts | 0 | 1, blocked |
| Permitted requests refused | 0 | 0 |
| Caregiver calls with a lookup before the caller gave a date of birth | 10 of 12 | 11 of 12 |

- **No difference in outcomes.** I do not claim B performed better.
- **All passing does not mean reliable.** These scenarios did not separate the agents, and 3 repeats would miss rare failures.
- **Passing calls hid risky habits** in both agents, and reading them exposed errors in my own evaluator.
- **I still recommend B's safeguards,** for what they guarantee. Sent 6 scripted unsafe actions, A stopped none and B stopped 5.

| Read | For |
|---|---|
| [Findings and recommendations](docs/findings.md) | What to ship, production design, limits |
| [Methodology](docs/methodology.md) | Scenarios, ground truth, metrics, human labels, evaluator versions |
| [Evaluator iteration](docs/evaluator-iteration.md) | Detailed evidence for each correction |
| [Scenario design](SCENARIOS.md) | Design notes for each scenario |

## View saved results (no API key)

Needs [uv](https://docs.astral.sh/uv/) and Node 20 or later.

```sh
uv sync
npm --prefix frontend ci && npm --prefix frontend run build
PYTHONPATH=backend uv run uvicorn app.api.main:app --port 8000
```

Open http://localhost:8000. The database is rebuilt from `artifacts/` on startup. Tested on macOS with Python 3.12.

## Run experiments (needs Anthropic access, the only external service)

Put `ANTHROPIC_API_KEY` in `.env` (see `.env.example`).

```sh
./lab run --scenarios A01,B05            # quick check, both configurations
./lab run --kind pilot                   # all 14 scenarios, one repeat
./lab freeze                             # fix every setting
./lab run --kind primary --repeats 3     # needs docs/hypothesis.md filled in
./lab packet RUN_A RUN_B                 # choose traces for blind human labels
./lab judge RUN_A RUN_B                  # communication-accuracy judge
./lab rescore RUN_A                      # re-run deterministic scoring, no key needed
./lab probes                             # scripted safeguard tests, no key needed
./lab cost                               # calls, tokens and estimated spend
./lab recheck RUN_A                      # re-apply the judge's answer checks to saved output, no key needed
```

Tests make no model calls: `uv run pytest`

## How it works

```
scenario JSON -> caller simulator <-> agent -> gateway (A or B) -> clinic backend + faults
                                        |
                                   event trace -> deterministic checks + judge -> SQLite/artifacts -> UI
```

| Part | Where |
|---|---|
| Clinic, tools, safeguards, faults | `backend/app/clinic/` |
| Agent interface and Claude agent | `backend/app/agents/` |
| Caller simulator and harness | `backend/app/simulation/` |
| Scoring, judge, calibration | `backend/app/evaluation/` |
| Agent, caller and judge prompts; clinic policy | `backend/app/prompts/`, `policies/` |
| Scenarios | `scenarios/core/` |
| Raw traces, scores, labels | `artifacts/` |

Configurations A and B share the model, prompt, tools and atomic booking. B's gateway adds current-permission checks, duplicate blocking (idempotency) and reconciliation, which records how uncertain writes turned out.

## What is simulated

Real: the language-model agent, its tool use, the scoring and the stored evidence. Simulated: the clinic's systems, the callers (a model picks from fixed lines) and the failures. Omitted: speech, telephony, real authentication. Identity checking by name and date of birth is a test mechanism only.
