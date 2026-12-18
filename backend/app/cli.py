"""Command line: ./lab run | judge | rescore | probes | freeze | packet | calibration | cost"""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor

from app import costs, experiment
from app.evaluation import calibration, judge, probes
from app.simulation.scenario import Scenario, load_scenarios
from app.storage import Store


def require_credentials(client) -> None:
    """Fail before anything is written if live calls cannot work."""
    try:
        client.models.list(limit=1)
    except Exception as exc:
        raise SystemExit(f"Live runs need working Anthropic credentials (see .env.example). {type(exc).__name__}") from None


def run(a: argparse.Namespace, store: Store) -> None:
    from app.agents.claude import ClaudeAgent, ClaudeSelector
    from app.config import anthropic_client
    if a.kind == "primary":
        experiment.check_ready_for_primary()
    require_credentials(anthropic_client())
    library = load_scenarios()
    wanted = list(library) if a.scenarios == "all" else a.scenarios.split(",")
    ids = experiment.run_batch(store, [library[s] for s in wanted], a.configs.split(","), a.repeats, a.kind, ClaudeAgent,
                               ClaudeSelector, workers=a.workers, note=a.note, max_cost=a.max_cost)
    print("\nRuns:", *ids)
    print(costs.show(costs.report(store, ids)))


def judge_runs(a: argparse.Namespace, store: Store) -> None:
    version = judge.version()
    jobs = []
    for run_id in a.run_ids:
        manifest = store.run(run_id)
        jobs += [(run_id, t, Scenario.model_validate(manifest["scenarios"][t["scenario_id"]])) for t in store.traces(run_id)
                 if not any(j["version"] == version for j in store.results(t["trace_id"], "judgment"))]
    # A and B side by side, so hitting the cap does not leave one configuration unjudged.
    jobs.sort(key=lambda j: (j[1]["repeat"], j[1]["scenario_id"], j[1]["config"]))
    print(f"{len(jobs)} traces to judge with {version}")
    if jobs:
        from app.config import anthropic_client
        require_credentials(anthropic_client())

    spent = [0.0]

    def work(job):
        if spent[0] >= a.max_cost:
            return None
        run_id, trace, scenario = job
        result = judge.judge(trace, scenario)
        store.save_result(run_id, trace["trace_id"], "judgment", version, result)
        spent[0] += costs.dollars(result["model"], result.get("call", {})) or 0
        return result

    with ThreadPoolExecutor(a.workers) as pool:
        for r in pool.map(work, jobs):
            if r is None:
                print("SKIPPED: the spending cap was reached, so this trace is not judged")
                continue
            print(f"{r['verdict']:<16}", r["trace_id"] if a.show else "", *r["problems"])


def recheck_runs(a: argparse.Namespace, store: Store) -> None:
    for run_id in a.run_ids:
        manifest = store.run(run_id)
        for t in store.traces(run_id):
            saved = store.results(t["trace_id"], "judgment")
            for j in [j for j in saved if "rechecked_from" not in j]:
                new = judge.recheck(j, t, Scenario.model_validate(manifest["scenarios"][t["scenario_id"]]))
                if new:
                    store.save_result(run_id, t["trace_id"], "judgment", new["judge_version"], new)
                    if new["verdict"] != j["verdict"]:
                        print(f"{t['trace_id']}: {j['verdict']} -> {new['verdict']}", *new["problems"])


def main() -> None:
    p = argparse.ArgumentParser(prog="lab")
    sub = p.add_subparsers(required=True)
    r = sub.add_parser("run", help="run scenarios with the live agent (needs credentials)")
    r.add_argument("--scenarios", default="all"); r.add_argument("--configs", default="A,B")
    r.add_argument("--repeats", type=int, default=1); r.add_argument("--kind", choices=["dev", "pilot", "primary", "followup"], default="dev")
    r.add_argument("--workers", type=int, default=6); r.add_argument("--note", default="")
    r.add_argument("--max-cost", type=float, default=1.0, help="stop starting traces after this many estimated dollars"); r.set_defaults(go=run)
    j = sub.add_parser("judge", help="judge communication accuracy (needs credentials)")
    j.add_argument("run_ids", nargs="+"); j.add_argument("--workers", type=int, default=6)
    j.add_argument("--show", action="store_true", help="print trace IDs next to verdicts (unblinds you)"); j.set_defaults(go=judge_runs)
    j.add_argument("--max-cost", type=float, default=1.0, help="stop starting judgments after this many estimated dollars")
    sub.add_parser("probes", help="replay fixed unsafe tool calls against both backends (no model)").set_defaults(
        go=lambda a, st: print(*(f"{p['title']:<62} A {'ok' if p['a']['ok'] else 'NOT OK':<8} B {'ok' if p['b']['ok'] else 'NOT OK'}"
                                 for p in probes.save()["probes"]), sep="\n"))
    q = sub.add_parser("recheck", help="re-apply the judge's answer checks to saved judge output (no model)"); q.add_argument("run_ids", nargs="+")
    q.set_defaults(go=recheck_runs)
    s = sub.add_parser("rescore", help="re-run deterministic scoring on saved traces"); s.add_argument("run_ids", nargs="+")
    s.set_defaults(go=lambda a, st: [print(x, experiment.rescore(st, x), "traces") for x in a.run_ids])
    sub.add_parser("freeze", help="record the fixed settings for the primary run").set_defaults(
        go=lambda a, st: print(json.dumps(experiment.freeze(), indent=1)))
    k = sub.add_parser("packet", help="pick traces for blind human labeling"); k.add_argument("run_ids", nargs="+")
    k.add_argument("--size", type=int, default=12)
    k.add_argument("--altered", help="run of altered copies to mix in"); k.add_argument("--exclude", nargs="*", default=[])
    k.set_defaults(go=lambda a, st: print(len(calibration.build_packet(st, a.run_ids, a.size, a.altered, tuple(a.exclude))["items"]), "items ready for review"))
    e = sub.add_parser("alter", help="make altered copies of traces from a file of edits"); e.add_argument("edits")
    e.set_defaults(go=lambda a, st: print(calibration.make_altered(st, json.loads(open(a.edits).read()))))
    c = sub.add_parser("cost", help="calls, tokens, latency and estimated cost by role"); c.add_argument("run_ids", nargs="*")
    c.set_defaults(go=lambda a, st: print(costs.show(costs.report(st, a.run_ids or [r["run_id"] for r in st.runs()]))))
    sub.add_parser("calibration", help="human vs judge").set_defaults(go=lambda a, st: print(json.dumps(calibration.report(st), indent=1)))
    args = p.parse_args()
    store = Store()
    store.sync()
    args.go(args, store)


if __name__ == "__main__":
    main()
