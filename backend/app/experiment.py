"""Batch execution, versioning and the freeze that protects the primary experiment."""
from __future__ import annotations

import json
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from app import config
from app.costs import trace_cost
from app.clinic.gateway import CONFIGS, safeguards_dict
from app.clinic.tools import TOOL_SCHEMAS
from app.evaluation import deterministic, judge
from app.simulation.harness import run_scenario
from app.simulation.scenario import COMMON_REPLIES, ROOT, Scenario, digest, load_scenarios
from app.storage import Store, now, write_json

FROZEN = config.ARTIFACTS / "experiments" / "frozen.json"
HYPOTHESIS = ROOT / "docs" / "hypothesis.md"
HYPOTHESIS_MARKER = "<!-- write below this line -->"


def _source(*relative: str) -> str:
    return digest("".join((Path(__file__).parent / r).read_text() for r in relative))


def fingerprint() -> dict[str, Any]:
    """Everything the design says must stay fixed across configurations and repeats."""
    return {
        "agent_model": config.AGENT_MODEL, "agent_effort": config.AGENT_EFFORT,
        "agent_prompt": digest(config.agent_prompt()), "tool_schemas": digest(json.dumps(TOOL_SCHEMAS)),
        "caller_model": config.CALLER_MODEL, "caller_effort": config.CALLER_EFFORT,
        "caller": digest(config.caller_prompt() + json.dumps(COMMON_REPLIES) + _source("simulation/caller.py")),
        "clinic": _source("clinic/fixtures.json", "clinic/state.py", "clinic/backend.py", "clinic/gateway.py", "clinic/faults.py"),
        "harness": _source("simulation/harness.py", "agents/claude.py"),
        "evaluator": f"{deterministic.VERSION}:{_source('evaluation/deterministic.py', 'evaluation/dates.py')}", "judge": judge.version(),
        "scenarios": {s.id: s.version for s in load_scenarios().values()},
        "safeguards": {c: safeguards_dict(c) for c in CONFIGS},
    }


def freeze() -> dict[str, Any]:
    frozen = {"frozen_at": now(), "fingerprint": fingerprint()}
    write_json(FROZEN, frozen)
    return frozen


def check_ready_for_primary() -> None:
    text = HYPOTHESIS.read_text().split(HYPOTHESIS_MARKER)[-1].strip() if HYPOTHESIS.exists() else ""
    if len(text) < 40:
        raise SystemExit(f"Write your hypothesis in {HYPOTHESIS} before the primary run.")
    if not FROZEN.exists():
        raise SystemExit("Nothing is frozen yet. Run: ./lab freeze")
    was, is_now = json.loads(FROZEN.read_text())["fingerprint"], fingerprint()
    if changed := [k for k in is_now if was.get(k) != is_now[k]]:
        raise SystemExit(f"Changed since the freeze: {changed}. Re-freeze deliberately or undo the change.")


def _git_commit() -> str | None:
    out = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True)
    return out.stdout.strip() or None


def run_batch(store: Store, scenarios: list[Scenario], configs: list[str], repeats: int, kind: str,
              make_agent: Callable, make_selector: Callable, workers: int = 6, note: str = "", max_cost: float = 1.0,
              report: Callable[[str], None] = print) -> list[str]:
    """Runs A and B interleaved, so drift in the model service affects both alike."""
    experiment_id = f"{kind}-{datetime.now():%Y%m%d-%H%M%S}"
    prints = fingerprint()
    run_ids = {c: f"{experiment_id}-{c}" for c in configs}
    for c in configs:
        store.save_run({"run_id": run_ids[c], "experiment_id": experiment_id, "config": c, "kind": kind, "note": note,
                        "created_at": now(), "repeats": repeats, "safeguards": safeguards_dict(c), "fingerprint": prints,
                        "git_commit": _git_commit(), "agent_prompt": config.agent_prompt(),
                        "scenarios": {s.id: s.model_dump() for s in scenarios}})
    jobs = [(s, c, r) for r in range(1, repeats + 1) for s in scenarios for c in configs]

    spent = [0.0]

    def work(job: tuple[Scenario, str, int]) -> dict[str, Any] | None:
        if spent[0] >= max_cost:
            return None
        s, c, r = job
        trace = run_scenario(s, c, make_agent, make_selector(), f"{run_ids[c]}-{s.id}-r{r}", run_ids[c], r)
        spent[0] += trace_cost(trace)
        store.save_trace(trace)
        score = deterministic.evaluate(trace, s)
        store.save_result(run_ids[c], trace["trace_id"], "score", score["evaluator_version"], score)
        return {"trace": trace, "score": score}

    with ThreadPoolExecutor(workers) as pool:
        for done in as_completed([pool.submit(work, j) for j in jobs]):
            if not done.result():
                report("SKIPPED: the spending cap was reached, so this run is incomplete")
                continue
            t, s = done.result()["trace"], done.result()["score"]
            report(f"{t['config']} {t['scenario_id']} r{t['repeat']}  {t['termination']:<14} "
                   f"{s['metrics']['task_outcome'].get('resolution', 'unscored'):<18} "
                   + ", ".join(f["code"] for f in s["failures"]))
    return list(run_ids.values())


def rescore(store: Store, run_id: str) -> int:
    """Scores saved traces against the scenario definitions stored with the run. Needs no credentials."""
    manifest = store.run(run_id)
    if not manifest:
        raise SystemExit(f"No such run: {run_id}")
    traces = store.traces(run_id)
    for t in traces:
        score = deterministic.evaluate(t, Scenario.model_validate(manifest["scenarios"][t["scenario_id"]]))
        store.save_result(run_id, t["trace_id"], "score", score["evaluator_version"], score)
    return len(traces)
