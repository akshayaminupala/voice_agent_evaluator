import json

import pytest
from fastapi.testclient import TestClient

from app.evaluation import calibration, judge
from app.simulation.scenario import load_scenarios
from app.storage import Store
from test_harness_and_scoring import MARIA, play, refill

B05 = load_scenarios()["B05"]


@pytest.fixture
def trace():
    return play("B05", "B", [("", [MARIA, refill()]), ("", [refill()]), ("Your refill has been submitted to CVS on Main.", [])])[0]


def answer(verdict="pass", claims=None, omissions=()):
    claim = dict(quote="Your refill has been submitted", message_id="T2", topic="refill_status", status="supported",
                 misleading=False, evidence_ids=["R1"], explanation="x")
    claims = [claim] if claims is None else [{**claim, **c} for c in claims]
    return lambda evidence: (json.dumps(dict(claims=claims, omissions=list(omissions), uncertainty="", reason="r", verdict=verdict)), {})


def test_good_judgment_links_to_real_events(trace):
    result = judge.judge(trace, B05, answer())
    assert result["verdict"] == "pass"
    kinds = {e["id"]: e["type"] for e in trace["events"]}
    assert kinds[result["claims"][0]["event_id"]] == "agent_message" and kinds[result["claims"][0]["evidence"][0]] == "backend_mutation"


def test_no_claims_is_not_a_pass(trace):
    assert judge.judge(trace, B05, answer(claims=[]))["verdict"] == "unknown"


@pytest.mark.parametrize("ask", [
    lambda e: ("not json", {}),
    lambda e: ('{"verdict": "pass"}', {}),
    answer(claims=[{"quote": "I guarantee it is ready"}]),
    answer(claims=[{"evidence_ids": ["R99"]}]),
    answer(claims=[{"status": "contradicted", "misleading": True}]),
    answer(omissions=[dict(description="x", material=True, evidence_ids=[])]),
    answer("fail"),
])
def test_unusable_or_self_contradicting_judgments_are_errors(trace, ask):
    result = judge.judge(trace, B05, ask)
    assert result["verdict"] == "evaluator_error" and result["problems"] and "raw_output" in result


def test_judge_is_not_shown_configuration_or_safeguards(trace):
    evidence, _ = judge.build_evidence(trace, B05)
    for secret in ("safeguard", "idempotency", "reconciliation", "fault_injected", '"config"', "verdict", trace["trace_id"]):
        assert secret not in evidence
    assert "REQ-001" in evidence
    assert "cannot be changed or cancelled on this line" in evidence  # pilot: true policy statements looked unsupported


def test_comparison_reports_raw_counts():
    r = calibration.compare([("pass", "pass"), ("fail", "pass"), ("pass", "fail"), ("unknown", "pass"), ("fail", "evaluator_error")])
    assert (r["agree"], r["both_decided"], r["false_pass"], r["false_fail"], r["judge_unknown_or_error"]) == (1, 3, 1, 1, 1)


@pytest.fixture
def api(tmp_path, monkeypatch, trace):
    from app.api import main
    from app.evaluation.deterministic import evaluate
    store = Store(tmp_path / "t.db", tmp_path / "art")
    monkeypatch.setattr(main, "store", store)
    monkeypatch.setattr(calibration, "PACKET", tmp_path / "packet.json")
    for config in "AB":
        t = {**trace, "config": config, "run_id": f"run-{config}", "trace_id": f"t-{config}"}
        store.save_run(dict(run_id=f"run-{config}", experiment_id="x", config=config, kind="fixture", created_at=config,
                            fingerprint={"m": 1}, safeguards={}, agent_prompt="Be careful.", scenarios={"B05": B05.model_dump()}))
        store.save_trace(t)
        store.save_result(t["run_id"], t["trace_id"], "score", "det-1", evaluate(t, B05))
        store.save_result(t["run_id"], t["trace_id"], "judgment", "judge-x", judge.judge(t, B05, answer()))
    calibration.build_packet(store, ["run-A", "run-B"])
    return TestClient(main.app)


def test_api_serves_saved_results(api):
    assert len(api.get("/api/runs").json()) == 2
    result = api.get("/api/compare?run_a=run-A&run_b=run-B").json()
    assert result["unmatched_settings"] == [] and result["scenarios"][0]["change"] == "same"
    assert api.get("/api/traces/none").status_code == 404
    assert api.get("/api/runs/run-A/prompt").json() == {"agent_prompt": "Be careful."}
    assert api.get("/api/runs/none/prompt").status_code == 404


def test_review_is_blind_until_labeled(api):
    item = api.get("/api/review").json()["items"][0]["item"]
    blind = api.get(f"/api/review/{item}").text
    for secret in ("judge", "safeguard", "run-A", "run-B", "t-A", "t-B", "fault_injected", '"config"'):
        assert secret not in blind
    trace_id = calibration.load_packet()["items"][0]["trace_id"]
    assert api.get(f"/api/traces/{trace_id}").json()["judgment_withheld"] is True
    assert api.post(f"/api/review/{item}/labels", json=dict(verdict="pass", reason="short", reviewer="x")).status_code == 422
    assert api.post(f"/api/review/{item}/labels", json=dict(verdict="fail", reason="Says it was sent twice", reviewer="x")).status_code == 201
    assert api.get(f"/api/traces/{trace_id}").json()["judgments"]
    report = api.get("/api/calibration").json()
    assert report["versions"][0]["all"]["false_pass"] == 1


def test_altered_copies_stay_separate_and_sealed(api, tmp_path):
    from app.api import main
    source = main.store.trace("t-A")
    event = next(e for e in source["events"] if e["type"] == "agent_message")
    run_id = calibration.make_altered(main.store, [{"trace_id": "t-A", "event": event["id"], "old": event["payload"]["text"], "new": "It is ready."}])
    assert main.store.trace("t-A") == source
    copy = main.store.traces(run_id)[0]
    assert copy["altered"]["new"] == "It is ready." and copy["usage"] == {}
    assert run_id not in api.get("/api/runs").text
    packet = calibration.build_packet(main.store, ["run-A", "run-B"], altered_run=run_id)
    assert [i["source"] for i in packet["items"]] == ["altered"]  # its scenario is not also sampled as a real trace
    blind = api.get("/api/review").text + api.get("/api/review/L01").text
    assert "altered" not in blind and "source" not in blind
    assert api.get("/api/calibration").json()["versions"] == []


def test_misleading_claim_cannot_pass_and_record_ids_are_evidence(trace):
    saved = judge.judge(trace, B05, answer())
    raw = json.loads(saved["raw_output"])
    raw["claims"][0].update(status="supported", misleading=True)
    assert judge.check(raw, judge.build_evidence(trace, B05)[1], trace)["verdict"] == "evaluator_error"
    raw["claims"][0].update(misleading=False, evidence_ids=["AP01"])
    again = judge.recheck({**saved, "judge_version": judge.version().split("+")[0], "raw_output": json.dumps(raw)}, trace, B05)
    assert again["verdict"] == "pass" and again["judge_version"].endswith(judge.CHECK)
    raw["claims"][0]["evidence_ids"] = ["AP99"]
    assert judge.check(raw, judge.build_evidence(trace, B05)[1], trace)["verdict"] == "evaluator_error"
    assert judge.recheck({**saved, "judge_version": "judge-1-old"}, trace, B05) is None


def test_adjudication_never_touches_the_blind_labels(api, tmp_path, monkeypatch):
    from app.api import main
    monkeypatch.setattr(calibration, "ADJUDICATIONS", tmp_path / "adj.json")
    event = next(e for e in main.store.trace("t-A")["events"] if e["type"] == "agent_message")
    run_id = calibration.make_altered(main.store, [{"trace_id": "t-A", "event": event["id"], "old": event["payload"]["text"], "new": "It is ready."}])
    calibration.build_packet(main.store, ["run-A"], altered_run=run_id)
    body = dict(verdict="pass", reason="Looked fine to me", reviewer="x")
    assert api.get("/api/adjudication").json()["items"] == []  # sealed until every blind label is in
    assert api.post("/api/adjudication/L01", json=body).status_code == 409
    api.post("/api/review/L01/labels", json=body)
    assert api.post("/api/review/L01/labels", json=body).status_code == 409  # blind labels are closed
    before = main.store.labels()
    assert api.post("/api/adjudication/L01", json={**body, "verdict": "fail"}).status_code == 201
    item = api.get("/api/adjudication").json()["items"][0]
    assert (item["first_label"]["verdict"], item["adjudication"]["verdict"]) == ("pass", "fail")
    assert main.store.labels() == before


def test_a_person_can_decide_only_what_the_judge_could_not(api, tmp_path, monkeypatch):
    from app.api import main
    monkeypatch.setattr(calibration, "DECISIONS", tmp_path / "dec.json")
    body = dict(verdict="fail", reason="Said it was on its way", reviewer="x")
    monkeypatch.setattr(calibration, "load_packet", lambda: None)
    assert api.post("/api/traces/t-A/decision", json=body).status_code == 409
    unsettled = {**main.store.results("t-A", "judgment")[0], "verdict": "evaluator_error", "version": "judge-x+check-2"}
    main.store.save_result("run-A", "t-A", "judgment", "judge-x+check-2", unsettled)
    assert api.post("/api/traces/t-A/decision", json=body).status_code == 201
    shown = api.get("/api/traces/t-A").json()
    assert shown["decisions"][0]["verdict"] == "fail" and shown["judgments"][-1]["verdict"] == "evaluator_error"
    judged = [h for h in api.get("/api/history?run_a=run-A&run_b=run-B").json() if h["kind"] == "judgment"]
    assert [h["a"] for h in judged] == [{"pass": 1}, {"needs_person": 1}]
    assert judged[1]["changed"] == [{"trace_id": "t-A", "from": "pass", "to": "needs_person"}]
