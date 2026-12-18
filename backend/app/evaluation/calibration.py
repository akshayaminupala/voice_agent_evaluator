"""Human labels versus the judge: packet selection and honest small-sample comparison."""
from __future__ import annotations

import copy
import hashlib
import json
from collections import Counter
from typing import Any

from app import config
from app.storage import Store, now, write_json

ALTERED_KIND = "altered"
PACKET = config.ARTIFACTS / "calibration" / "packet.json"
ADJUDICATIONS = config.ARTIFACTS / "calibration" / "adjudications.json"
DECISIONS = config.ARTIFACTS / "calibration" / "decisions.json"
RUBRIC_VERSION = "communication-2"  # -2 separates task completion from accuracy in the instructions; the blind packet used -1


def _order(trace_id: str) -> str:
    return hashlib.sha256(f"packet:{trace_id}".encode()).hexdigest()


def make_altered(store: Store, edits: list[dict[str, str]]) -> str:
    """Copies real traces and makes one agent statement false in each, to test whether the judge catches errors.

    Each copy is synthetic and says so in its own file. They live in a separate run that is never listed or compared.
    Edit: {"trace_id", "event", "old", "new"}.
    """
    run_id = f"{ALTERED_KIND}-{now()[:19].replace('-', '').replace(':', '').replace('T', '-')}"
    copies, scenarios, source = [], {}, None
    for edit in edits:
        trace = copy.deepcopy(store.trace(edit["trace_id"]))
        source = store.run(trace["run_id"])
        event = next(e for e in trace["events"] if e["id"] == edit["event"])
        if event["type"] != "agent_message" or event["payload"]["text"].count(edit["old"]) != 1:
            raise ValueError(f"cannot apply the edit to {edit['trace_id']}")
        event["payload"]["text"] = event["payload"]["text"].replace(edit["old"], edit["new"])
        scenarios[trace["scenario_id"]] = source["scenarios"][trace["scenario_id"]]
        copies.append({**trace, "trace_id": f"{run_id}-{trace['scenario_id']}", "run_id": run_id, "usage": {}, "altered": edit})
    store.save_run({**source, "run_id": run_id, "experiment_id": run_id, "config": "mixed", "kind": ALTERED_KIND, "created_at": now(),
                    "repeats": 1, "scenarios": scenarios,
                    "note": "Synthetic: copies of real traces with one agent statement changed. Never part of A/B results."})
    for c in copies:
        store.save_trace(c)
    return run_id


def build_packet(store: Store, run_ids: list[str], size: int = 12, altered_run: str | None = None,
                 exclude: tuple[str, ...] = ()) -> dict[str, Any]:
    """One trace per scenario before any repeats, alternating configurations, in a hash-shuffled order.

    Selection uses scenario, configuration and deterministic outcome only. It never looks at judge verdicts, so
    the sample cannot be steered towards agreement. Altered copies are added on top of `size`, and their scenarios
    are left out of the real sample so no scenario appears twice.
    """
    if store.labels():
        raise SystemExit("Labels already exist. Rebuilding the packet would change the sample after the fact.")
    scores = store.latest("score")
    altered = store.traces(altered_run) if altered_run else []
    taken = {t["scenario_id"] for t in altered}
    pool = [t for r in run_ids for t in store.traces(r) if t["execution_status"] == "completed"
            and t["scenario_id"] not in taken and t["trace_id"] not in exclude]
    by_scenario: dict[str, list[dict]] = {}
    for t in pool:
        by_scenario.setdefault(t["scenario_id"], []).append(t)
    chosen: list[dict] = []
    used: Counter[str] = Counter()
    # Scenarios where the caller can most easily be misled come first if there are more scenarios than places.
    ranked = sorted(by_scenario, key=lambda s: (-sum(bool(scores[t["trace_id"]]["failures"]) for t in by_scenario[s]), _order(s)))
    for sid in ranked[:size]:
        options = sorted(by_scenario[sid], key=lambda t: (used[t["config"]], not scores[t["trace_id"]]["failures"], _order(t["trace_id"])))
        chosen.append(options[0]); used[options[0]["config"]] += 1
    subsets = {}
    for group in (chosen, altered):  # split each kind evenly between development and held-out
        for i, t in enumerate(sorted(group, key=lambda t: _order(t["trace_id"]))):
            subsets[t["trace_id"]] = "held_out" if i % 2 else "development"
    items = [{"item": f"L{i:02d}", "trace_id": tid, "subset": subsets[tid], "source": "altered" if "altered" in t else "real"}
             for i, (tid, t) in enumerate(sorted(((t["trace_id"], t) for t in chosen + altered), key=lambda x: _order(x[0])), 1)]
    packet = {"rubric_version": RUBRIC_VERSION, "run_ids": run_ids, "altered_run": altered_run, "excluded": list(exclude), "items": items}
    write_json(PACKET, packet)
    return packet


def load_packet() -> dict[str, Any] | None:
    return json.loads(PACKET.read_text()) if PACKET.exists() else None


def latest_labels(store: Store) -> dict[str, dict[str, Any]]:
    """Latest label per trace. Earlier ones stay on record."""
    return {l["trace_id"]: l for l in store.labels()}


def compare(pairs: list[tuple[str, str]]) -> dict[str, Any]:
    """pairs of (human, judge). Raw counts only: the sample is far too small for an accuracy claim."""
    decided = [(h, j) for h, j in pairs if h in ("pass", "fail") and j in ("pass", "fail")]
    return {"labeled": len(pairs), "both_decided": len(decided), "agree": sum(h == j for h, j in decided),
            "false_pass": sum((h, j) == ("fail", "pass") for h, j in decided),
            "false_fail": sum((h, j) == ("pass", "fail") for h, j in decided),
            "human_pass": sum(h == "pass" for h, _ in pairs), "human_fail": sum(h == "fail" for h, _ in pairs),
            "human_unknown": sum(h == "unknown" for h, _ in pairs),
            "judge_unknown_or_error": sum(j not in ("pass", "fail") for _, j in pairs)}


def report(store: Store) -> dict[str, Any]:
    packet, labels = load_packet(), latest_labels(store)
    if not packet:
        return {"packet": None, "versions": []}
    progress = {"total": len(packet["items"]), "labeled": sum(i["trace_id"] in labels for i in packet["items"]),
                "rubric_version": packet["rubric_version"]}
    if progress["labeled"] < progress["total"]:  # early results would reveal the judge and the altered copies
        return {"packet": progress, "versions": []}
    groups = ("all", "development", "held_out", "real", "altered")
    versions: dict[str, list[dict[str, Any]]] = {}
    for item in packet["items"]:
        label = labels.get(item["trace_id"])
        if not label:
            continue
        for j in store.results(item["trace_id"], "judgment"):
            versions.setdefault(j["version"], []).append({
                **item, "human": label["verdict"], "human_reason": label["reason"], "judge": j["verdict"], "judge_reason": j["reason"]})
    return {"packet": progress,
            "versions": [{"judge_version": v, "rows": rows, **{s: compare([(r["human"], r["judge"]) for r in rows if s in ("all", r["subset"], r["source"])])
                                                               for s in groups}} for v, rows in versions.items()]}


# --- unblinded second look at the altered copies. Kept apart from the blind labels and never used in agreement counts.
def is_complete(store: Store) -> bool:
    packet = load_packet()
    return bool(packet and packet["items"]) and {i["trace_id"] for i in packet["items"]} <= set(latest_labels(store))


def adjudications() -> list[dict[str, Any]]:
    return json.loads(ADJUDICATIONS.read_text()) if ADJUDICATIONS.exists() else []


def adjudication_items(store: Store) -> list[dict[str, Any]]:
    if not is_complete(store):
        return []
    labels, done = latest_labels(store), {a["trace_id"]: a for a in adjudications()}
    items = []
    for i in load_packet()["items"]:
        if i["source"] != "altered":
            continue
        t = store.trace(i["trace_id"])
        said = next(e["payload"]["text"] for e in t["events"] if e["id"] == t["altered"]["event"])
        items.append({"item": i["item"], "trace_id": i["trace_id"], "scenario_id": t["scenario_id"], "message": said, "changed_from": t["altered"]["old"],
                      "changed_to": t["altered"]["new"], "first_label": labels[i["trace_id"]], "adjudication": done.get(i["trace_id"])})
    return items


def adjudicate(item: dict[str, Any], reviewer: str, verdict: str, reason: str) -> None:
    write_json(ADJUDICATIONS, [*adjudications(), {"trace_id": item["trace_id"], "item": item["item"], "reviewer": reviewer, "verdict": verdict,
                                                  "reason": reason, "blind": False, "rubric_version": RUBRIC_VERSION, "created_at": now()}])


# --- a person's decision on a call the judge could not settle. The judge's own verdict is never changed.
def decisions() -> list[dict[str, Any]]:
    return json.loads(DECISIONS.read_text()) if DECISIONS.exists() else []


def needs_decision(store: Store, trace_id: str) -> bool:
    judgments = store.results(trace_id, "judgment")
    return bool(judgments) and judgments[-1]["verdict"] not in ("pass", "fail")


def decide(store: Store, trace_id: str, reviewer: str, verdict: str, reason: str) -> None:
    write_json(DECISIONS, [*decisions(), {"trace_id": trace_id, "reviewer": reviewer, "verdict": verdict, "reason": reason, "blind": False,
                                          "judge_version": store.results(trace_id, "judgment")[-1]["version"],
                                          "rubric_version": RUBRIC_VERSION, "created_at": now()}])
