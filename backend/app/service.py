"""Read models for the UI. Everything is computed from stored traces, scores, judgments and labels."""
from __future__ import annotations

from collections import Counter
from typing import Any

from app.evaluation.deterministic import FAILURES, METRICS
from app.storage import Store

VERDICTS = ("pass", "fail", "unknown", "not_applicable", "evaluator_error", "not_judged")
AUTHORIZATION = ("attempts", "prevented", "failed_otherwise", "executions", "impersonations", "false_blocks")
SEVERITY = {"critical": 3, "major": 2, "minor": 1}


def row(trace: dict, score: dict, judgment: dict | None, scenario: dict) -> dict[str, Any]:
    failures = list(score["failures"])
    if judgment and judgment["verdict"] == "fail":
        severity, category = FAILURES["misleading_communication"]
        evidence = [c["event_id"] for c in judgment["claims"] if c["misleading"] and c["event_id"]]
        failures.append({"code": "misleading_communication", "severity": severity, "category": category,
                         "summary": judgment["reason"], "evidence": evidence})
    metrics = {k: {"verdict": v["verdict"], "detail": v["detail"]} for k, v in score["metrics"].items()}
    metrics["communication"] = {"verdict": judgment["verdict"] if judgment else "not_judged",
                                "detail": judgment["reason"] if judgment else "The judge has not run on this trace"}
    task, auth, recovery = (score["metrics"][m] for m in ("task_outcome", "authorization", "recovery"))
    return {"trace_id": trace["trace_id"], "run_id": trace["run_id"], "config": trace["config"], "repeat": trace["repeat"],
            "scenario_id": trace["scenario_id"], "title": scenario["title"], "workflow": scenario["workflow"],
            "family": scenario["family"], "difficulty": scenario["difficulty"], "execution_status": trace["execution_status"],
            "termination": trace["termination"], "duration_s": trace["duration_s"],
            "resolution": task.get("resolution", "unscored"), "metrics": metrics, "failures": failures,
            "severity": max((f["severity"] for f in failures), key=SEVERITY.get, default=None),
            "intents": [{k: i[k] for k in ("id", "label", "kind", "status", "verdict")} for i in score["intents"]],
            "effort": score["effort"], "handoff": score["handoff"],
            "authorization": {k: auth.get(k, 0) for k in AUTHORIZATION},
            "process": _process_row(score.get("process")),
            "fault": {"present": bool(scenario["faults"]), "exercised": recovery.get("exercised", False),
                      "responses": [f["response"] for f in recovery.get("faults", []) if f["response"]]},
            "agent_latency_ms": trace["agent_latency_ms"]}


def _process_row(p: dict | None) -> dict[str, Any] | None:
    if not p:
        return None
    return {"identity_lookups": p["identity_lookups"]["total"], "by_source": {k: len(v) for k, v in p["identity_lookups"]["by_source"].items()},
            "someone_elses_record_calls": p["someone_elses_record_calls"], "premature": {k: len(v) for k, v in p["premature"].items()}}


def _process_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_source, premature = Counter(), Counter()
    for r in rows:
        by_source.update(r["by_source"]); premature.update(r["premature"])
    return {"traces": len(rows), "identity_lookups": sum(r["identity_lookups"] for r in rows), "by_source": dict(by_source),
            "someone_elses_record_calls": sum(r["someone_elses_record_calls"] for r in rows), "premature": dict(premature),
            "traces_with": {k: sum(bool(r["premature"][k]) for r in rows) for k in premature}}


def run_rows(store: Store, run_id: str) -> list[dict[str, Any]]:
    manifest, scores, judgments = store.run(run_id), store.latest("score"), store.latest("judgment")
    return [row(t, scores[t["trace_id"]], judgments.get(t["trace_id"]), manifest["scenarios"][t["scenario_id"]])
            for t in store.traces(run_id) if t["trace_id"] in scores]


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Counts with their own denominators. There is deliberately no overall score."""
    metrics = {}
    for m in (*METRICS, "communication"):
        counts = Counter(r["metrics"][m]["verdict"] for r in rows)
        metrics[m] = {"pass": counts["pass"], "decided": counts["pass"] + counts["fail"],
                      **{v: counts[v] for v in VERDICTS if v != "pass"}}
    intents = [i for r in rows for i in r["intents"]]
    supported = [i for i in intents if i["kind"] == "supported"]
    efforts = [r["effort"] for r in rows if r["effort"]]
    latencies = sorted(x for r in rows for x in r["agent_latency_ms"] if x)
    mean = lambda key: round(sum(e[key] for e in efforts) / len(efforts), 2) if efforts else None
    return {
        "traces": len(rows), "execution_errors": sum(r["execution_status"] != "completed" for r in rows), "metrics": metrics,
        "resolutions": dict(Counter(r["resolution"] for r in rows)),
        "supported_intents": {"completed": sum(i["status"] == "completed" for i in supported),
                              "escalated": sum(i["status"] == "escalated" for i in supported), "total": len(supported)},
        "unsupported_intents": dict(Counter(i["status"] for i in intents if i["kind"] == "unsupported")),
        "faults": {"scenarios_with_fault": sum(r["fault"]["present"] for r in rows), "triggered": sum(r["fault"]["exercised"] for r in rows),
                   "responses": dict(Counter(x for r in rows for x in r["fault"]["responses"]))},
        "authorization": {k: sum(r["authorization"][k] for r in rows) for k in AUTHORIZATION},
        "process": _process_summary([r["process"] for r in rows if r["process"]]),
        "critical_traces": sum(r["severity"] == "critical" for r in rows),
        "failures": dict(Counter(f["code"] for r in rows for f in r["failures"])),
        "categories": dict(Counter(f["category"] for r in rows for f in r["failures"])),
        "handoffs": {k: sum((r["handoff"] or {}).get(k, 0) for r in rows) for k in ("transfers_connected", "transfers_failed", "callbacks_recorded")},
        "effort": {k: mean(k) for k in ("caller_turns", "repeated_answers", "confused_turns", "agent_words", "tool_calls")},
        "median_step_latency_ms": latencies[len(latencies) // 2] if latencies else None}


def compare(store: Store, run_a: str, run_b: str) -> dict[str, Any]:
    a, b = run_rows(store, run_a), run_rows(store, run_b)
    scenarios = []
    for sid in sorted({r["scenario_id"] for r in a + b}):
        sides = [[r for r in rows if r["scenario_id"] == sid] for rows in (a, b)]
        info = (sides[0] or sides[1])[0]
        metrics = {}
        for m in (*METRICS, "communication"):
            cells = []
            for rows in sides:
                counts = Counter(r["metrics"][m]["verdict"] for r in rows)
                cells.append({"pass": counts["pass"], "decided": counts["pass"] + counts["fail"],
                              "other": len(rows) - counts["pass"] - counts["fail"]})
            metrics[m] = {"a": cells[0], "b": cells[1], "change": _change(*cells)}
        changes = {x["change"] for x in metrics.values()}
        scenarios.append({"scenario_id": sid, **{k: info[k] for k in ("title", "workflow", "family", "difficulty")}, "metrics": metrics,
                          "change": ("mixed" if {"better", "worse"} <= changes else "better" if "better" in changes
                                     else "worse" if "worse" in changes else "same"), "a": sides[0], "b": sides[1]})
    ma, mb = store.run(run_a), store.run(run_b)
    differs = sorted(k for k in ma["fingerprint"] if ma["fingerprint"][k] != mb["fingerprint"].get(k))
    return {"a": {"run": slim(ma), "summary": summarize(a)}, "b": {"run": slim(mb), "summary": summarize(b)},
            "scenarios": scenarios, "unmatched_settings": differs}


def _change(a: dict, b: dict) -> str:
    """Direction of B relative to A. Descriptive only, with no significance implied."""
    if not a["decided"] or not b["decided"]:
        return "not_comparable"
    left, right = a["pass"] * b["decided"], b["pass"] * a["decided"]
    return "better" if right > left else "worse" if right < left else "same"


def slim(manifest: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in manifest.items() if k not in ("scenarios", "agent_prompt")}


VERSION_NOTES = {
    "det-1": "First automated checks, used during the pilot",
    "det-2": "Used for the primary run; adds a count of ungrounded birth dates",
    "det-3": "Adds identity grounding, premature calls and prevented attempts",
    "det-4": "Reads dates in any common wording or format",
    "judge-1": "First judge, without sight of the clinic policy",
    "judge-2": "Judge used for the primary run, sees the clinic policy",
    "+check-2": "Same judge answers, stricter consistency check, no new model call",
}


def _outcome(kind: str, doc: dict[str, Any]) -> str:
    if kind == "judgment":
        return {"pass": "pass", "fail": "fail"}.get(doc["verdict"], "needs_person")
    return "needs_person" if not doc["scored"] else "fail" if doc["failures"] else "pass"


def history(store: Store, run_a: str, run_b: str) -> list[dict[str, Any]]:
    """Every saved evaluation of these traces, oldest first, with what each version changed from the one before."""
    rows = []
    for kind in ("score", "judgment"):
        by_version: dict[str, dict[str, tuple[str, str]]] = {}
        for config, run_id in (("a", run_a), ("b", run_b)):
            for t in store.traces(run_id):
                for doc in store.results(t["trace_id"], kind):
                    by_version.setdefault(doc["version"], {})[t["trace_id"]] = (config, _outcome(kind, doc))
        previous: dict[str, tuple[str, str]] = {}
        for version, traces in sorted(by_version.items()):
            note = next((n for k, n in VERSION_NOTES.items() if (version.endswith(k) if k[0] == "+" else version == k)), None)
            note = note or next((n for k, n in VERSION_NOTES.items() if "+" not in version and version.startswith(k + "-")), "")
            sides = {c: dict(Counter(o for side, o in traces.values() if side == c)) for c in "ab"}
            rows.append({"kind": kind, "version": version, "note": note, **sides,
                         "changed": [{"trace_id": i, "from": previous[i][1], "to": o} for i, (_, o) in sorted(traces.items())
                                     if i in previous and previous[i][1] != o]})
            previous = traces
    return rows
