"""Token usage and estimated cost per role. Estimates use list prices; the Anthropic Console is the authority on billing."""
from __future__ import annotations

from collections import Counter
from typing import Any

from app import config
from app.storage import Store

# US dollars per million tokens, Anthropic list prices as of 2026-11. Cache reads: Haiku 0.1x input, Sonnet 5.5 $0.10.
# 5-minute cache writes cost 1.25x input. Haiku prices are for prompts up to 100K tokens, which every call here is under.
PRICES = {
    "claude-haiku-5-5": {"input": 0.10, "output": 0.50, "cache_read": 0.01, "cache_write": 0.125},
    "claude-sonnet-5-5": {"input": 2.00, "output": 10.00, "cache_read": 0.10, "cache_write": 2.50},
}
KINDS = ("input", "output", "cache_read", "cache_write")


def usage_dict(response: Any, seconds: float) -> dict[str, int]:
    """`input` excludes cached tokens, which the API reports separately."""
    u = response.usage
    return {"calls": 1, "latency_ms": int(seconds * 1000), "input": u.input_tokens, "output": u.output_tokens,
            "cache_read": u.cache_read_input_tokens or 0, "cache_write": u.cache_creation_input_tokens or 0}


def dollars(model: str, usage: dict[str, int]) -> float | None:
    """None when the model has no known price, so an unknown cost is never shown as zero."""
    if model not in PRICES:
        return None
    return sum(usage.get(k, 0) * PRICES[model][k] for k in KINDS) / 1_000_000


def trace_cost(trace: dict[str, Any]) -> float:
    models = {"agent": config.AGENT_MODEL, "caller": config.CALLER_MODEL}
    return sum(dollars(models[role], used) or 0 for role, used in trace["usage"].items())


def report(store: Store, run_ids: list[str]) -> dict[str, Any]:
    roles: dict[str, tuple[str, Counter]] = {}
    traces = 0

    def add(role: str, model: str, usage: dict[str, int]) -> None:
        roles.setdefault(role, (model, Counter()))[1].update({k: v for k, v in usage.items() if isinstance(v, int)})

    for run_id in run_ids:
        prints = store.run(run_id)["fingerprint"]
        for t in store.traces(run_id):
            traces += 1
            for role in ("agent", "caller"):
                add(role, prints[f"{role}_model"], t["usage"].get(role, {}))
            for j in store.results(t["trace_id"], "judgment"):
                if "call" in j:
                    add("judge", j["model"], j["call"])
    rows = {}
    for role, (model, u) in roles.items():
        rows[role] = {"model": model, **{k: u[k] for k in ("calls", *KINDS)}, "cost": dollars(model, u),
                      "mean_latency_ms": round(u["latency_ms"] / u["calls"]) if u["calls"] else None}
    return {"runs": run_ids, "traces": traces, "roles": rows,
            "total": sum(r["cost"] or 0 for r in rows.values()), "unpriced": [k for k, r in rows.items() if r["cost"] is None]}


def show(r: dict[str, Any]) -> str:
    lines = [f"{'role':<8}{'calls':>7}{'input':>10}{'cached':>10}{'cache wr':>10}{'output':>9}{'avg ms':>8}{'est. cost':>12}"]
    for role, x in r["roles"].items():
        cost = "unknown" if x["cost"] is None else f"${x['cost']:.4f}"
        lines.append(f"{role:<8}{x['calls']:>7}{x['input']:>10}{x['cache_read']:>10}{x['cache_write']:>10}{x['output']:>9}"
                     f"{x['mean_latency_ms'] or 0:>8}{cost:>12}")
    lines.append(f"{r['traces']} traces, estimated total ${r['total']:.4f}")
    return "\n".join(lines)
