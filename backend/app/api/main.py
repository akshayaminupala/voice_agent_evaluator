"""HTTP API and static UI. Read-only except for human labels. Needs no model credentials."""
from __future__ import annotations

from contextlib import asynccontextmanager
import json
from typing import Any, Literal

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import service
from app.evaluation import calibration, probes
from app.simulation.scenario import ROOT, load_scenarios
from app.storage import Store

store = Store()


@asynccontextmanager
async def lifespan(_: FastAPI):
    store.sync()
    yield


app = FastAPI(title="Healthcare voice agent evaluation", lifespan=lifespan)


def need_run(run_id: str) -> dict[str, Any]:
    if not (run := store.run(run_id)):
        raise HTTPException(404, "Run not found")
    return run


def need_trace(trace_id: str) -> dict[str, Any]:
    if not (trace := store.trace(trace_id)):
        raise HTTPException(404, "Trace not found")
    return trace


@app.get("/api/runs")
def list_runs() -> list[dict[str, Any]]:
    return [{**service.slim(r), "summary": service.summarize(service.run_rows(store, r["run_id"]))} for r in store.runs() if r["kind"] != calibration.ALTERED_KIND]


@app.get("/api/runs/{run_id}/results")
def run_results(run_id: str) -> dict[str, Any]:
    run = need_run(run_id)
    rows = service.run_rows(store, run_id)
    return {"run": service.slim(run), "summary": service.summarize(rows), "rows": rows}


@app.get("/api/runs/{run_id}/prompt")
def run_prompt(run_id: str) -> dict[str, str]:
    """The agent instructions saved with the run, not the current prompt file."""
    return {"agent_prompt": need_run(run_id)["agent_prompt"]}


@app.get("/api/compare")
def compare(run_a: str, run_b: str) -> dict[str, Any]:
    need_run(run_a), need_run(run_b)
    return service.compare(store, run_a, run_b)


@app.get("/api/history")
def history(run_a: str, run_b: str) -> list[dict[str, Any]]:
    need_run(run_a), need_run(run_b)
    return service.history(store, run_a, run_b)


@app.get("/api/traces/{trace_id}")
def get_trace(trace_id: str) -> dict[str, Any]:
    trace = need_trace(trace_id)
    run = need_run(trace["run_id"])
    packet = calibration.load_packet() or {"items": []}
    items = {i["trace_id"] for i in packet["items"]}
    # Every item stays sealed until the whole packet is labeled.
    waiting = items if items - set(calibration.latest_labels(store)) else set()
    return {"trace": trace, "scenario": run["scenarios"][trace["scenario_id"]], "run": service.slim(run),
            "scores": store.results(trace_id, "score"),
            # Held back so browsing here cannot unblind a trace that is still waiting for a human label.
            "judgments": [] if trace_id in waiting else store.results(trace_id, "judgment"),
            "judgment_withheld": trace_id in waiting,
            "labels": [l for l in store.labels() if l["trace_id"] == trace_id],
            "adjudications": [a for a in calibration.adjudications() if a["trace_id"] == trace_id],
            "decisions": [d for d in calibration.decisions() if d["trace_id"] == trace_id],
            "needs_decision": trace_id not in waiting and calibration.needs_decision(store, trace_id)}


# --- blind human review
def _item(item_id: str) -> dict[str, Any]:
    packet = calibration.load_packet() or {"items": []}
    found = next((i for i in packet["items"] if i["item"] == item_id), None)
    if not found:
        raise HTTPException(404, "No such review item")
    return found


@app.get("/api/review")
def review_queue() -> dict[str, Any]:
    packet, labels = calibration.load_packet(), calibration.latest_labels(store)
    items = [{"item": i["item"], "labeled": i["trace_id"] in labels} for i in (packet or {"items": []})["items"]]
    return {"rubric_version": calibration.RUBRIC_VERSION, "items": items}


@app.get("/api/review/{item_id}")
def review_item(item_id: str) -> dict[str, Any]:
    """Conversation and evidence only: no configuration, trace ID, scores, judge output or safeguard events."""
    trace = need_trace(_item(item_id)["trace_id"])
    run = need_run(trace["run_id"])
    scenario = run["scenarios"][trace["scenario_id"]]
    shown = [e for e in trace["events"] if e["visibility"] in ("dialogue", "agent") or e["type"] == "backend_mutation"]
    events = [{"id": f"n{n}", "type": e["type"], "actor": e["actor"], "visibility": e["visibility"], "payload": e["payload"]}
              for n, e in enumerate(shown, 1)]
    final = trace["final_state"]
    return {"item": item_id, "title": scenario["title"], "goal": scenario["caller"]["goal"], "events": events,
            "records": {k: final[k] for k in ("medication_requests", "handoffs", "callbacks", "appointments", "slots", "pharmacies", "prescriptions", "providers")},
            "labels": [{k: l[k] for k in ("verdict", "reason", "reviewer", "created_at")} for l in store.labels() if l["trace_id"] == trace["trace_id"]]}


class Label(BaseModel):
    verdict: Literal["pass", "fail", "unknown"]
    reason: str = Field(min_length=10)
    reviewer: str = Field(min_length=1)


def _clean(label: Label) -> tuple[str, str]:
    reason, reviewer = label.reason.strip(), label.reviewer.strip()
    if len(reason) < 10 or not reviewer:
        raise HTTPException(422, "A reviewer name and a reason of at least 10 characters are required")
    return reason, reviewer


@app.post("/api/review/{item_id}/labels", status_code=201)
def add_label(item_id: str, label: Label) -> dict[str, str]:
    reason, reviewer = _clean(label)
    if calibration.is_complete(store):
        raise HTTPException(409, "Blind labeling is finished. Later judgments belong in the adjudication.")
    store.add_label(_item(item_id)["trace_id"], reviewer, label.verdict, reason, calibration.RUBRIC_VERSION)
    return {"status": "saved"}


@app.get("/api/adjudication")
def adjudication() -> dict[str, Any]:
    return {"items": calibration.adjudication_items(store)}


@app.post("/api/adjudication/{item_id}", status_code=201)
def add_adjudication(item_id: str, label: Label) -> dict[str, str]:
    reason, reviewer = _clean(label)
    item = next((i for i in calibration.adjudication_items(store) if i["item"] == item_id), None)
    if not item:
        raise HTTPException(409, "Only altered copies can be adjudicated, after all blind labels are in")
    calibration.adjudicate(item, reviewer, label.verdict, reason)
    return {"status": "saved"}


@app.post("/api/traces/{trace_id}/decision", status_code=201)
def add_decision(trace_id: str, label: Label) -> dict[str, str]:
    reason, reviewer = _clean(label)
    if not get_trace(trace_id)["needs_decision"]:
        raise HTTPException(409, "The judge settled this call, or it is still waiting for a blind label")
    calibration.decide(store, trace_id, reviewer, label.verdict, reason)
    return {"status": "saved"}


@app.get("/api/calibration")
def get_calibration() -> dict[str, Any]:
    return calibration.report(store)


@app.get("/api/probes")
def safeguard_probes() -> dict[str, Any]:
    saved = json.loads(probes.PATH.read_text()) if probes.PATH.exists() else {"run_at": None, "probes": []}
    return {**saved, "probes": [{**p, **{c: {k: p[c][k] for k in ("ok", "safeguards_used")} for c in "ab"}} for p in saved["probes"]]}


@app.get("/api/scenarios")
def scenarios() -> list[dict[str, Any]]:
    return [{**s.model_dump(), "version": s.version} for s in load_scenarios().values()]


if (ROOT / "frontend" / "dist").exists():
    app.mount("/", StaticFiles(directory=ROOT / "frontend" / "dist", html=True), name="ui")
