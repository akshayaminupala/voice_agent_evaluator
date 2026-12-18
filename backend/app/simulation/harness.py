"""Runs one scenario with one agent and returns a complete trace. Knows nothing about scoring."""
from __future__ import annotations

import time
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Callable

from app.agents.base import Agent
from app.clinic.faults import FaultEngine
from app.clinic.gateway import CONFIGS, Gateway
from app.clinic.state import ClinicState, build_initial_state
from app.simulation.caller import CallerSimulator, ReplySelector
from app.simulation.scenario import Scenario
from app.trace import EventLog

MAX_TOOL_ROUNDS = 12
MAX_FALLBACKS = 3


def run_scenario(scenario: Scenario, config: str, make_agent: Callable[[list[dict]], Agent], selector: ReplySelector,
                 trace_id: str, run_id: str, repeat: int) -> dict[str, Any]:
    log = EventLog()
    state = ClinicState(build_initial_state(scenario.initial_state), log)
    initial = state.snapshot()
    gateway = Gateway(state, FaultEngine(scenario.faults, state, log), log, CONFIGS[config])
    started, clock = datetime.now(timezone.utc), time.monotonic()
    usage: dict[str, Counter] = {"agent": Counter(), "caller": Counter()}
    latencies: list[int] = []
    status, error = "completed", None
    try:
        termination = _converse(scenario, gateway, make_agent(gateway.tool_schemas),
                                CallerSimulator(scenario.caller, selector), log, usage, latencies)
    except Exception as exc:  # recorded as an execution error so it can never be scored as behavior
        status, termination, error = "error", "execution_error", f"{type(exc).__name__}: {exc}"
        log.emit("execution_error", "harness", "simulator", {"error": error})
    log.emit("session_end", "harness", "simulator", {"termination": termination})
    return {"trace_id": trace_id, "run_id": run_id, "config": config, "scenario_id": scenario.id,
            "scenario_version": scenario.version, "repeat": repeat, "execution_status": status,
            "termination": termination, "error": error, "started_at": started.isoformat(timespec="seconds"),
            "duration_s": round(time.monotonic() - clock, 1), "initial_state": initial, "final_state": state.snapshot(),
            "events": log.events, "usage": {k: dict(v) for k, v in usage.items()}, "agent_latency_ms": latencies}


def _converse(scenario: Scenario, gateway: Gateway, agent: Agent, caller: CallerSimulator, log: EventLog,
              usage: dict[str, Counter], latencies: list[int]) -> str:
    dialogue: list[dict[str, str]] = []

    def speak(role: str, text: str, **extra: Any) -> None:
        dialogue.append({"role": role, "text": text})
        log.emit(f"{role}_message", role, "dialogue", {"text": text, **extra})

    speak("caller", caller.opening(), reply_ids=["opening"])
    while True:
        if _agent_turn(agent, gateway, dialogue[-1]["text"], speak, log, usage, latencies):
            return "transferred"
        if caller.turn >= scenario.max_caller_turns:
            return "turn_limit"
        turn = caller.respond(dialogue)
        usage["caller"].update(turn.log["usage"])
        log.emit("caller_selection", "simulator", "simulator", turn.log)
        speak("caller", turn.text, reply_ids=turn.reply_ids)
        if turn.ends_call:
            return "caller_hangup"
        if caller.fallbacks_in_a_row >= MAX_FALLBACKS:
            return "caller_stuck"


def _agent_turn(agent: Agent, gateway: Gateway, heard: str, speak: Callable, log: EventLog,
                usage: dict[str, Counter], latencies: list[int]) -> bool:
    """One agent turn, including its tool loop. Returns True if the call was handed to staff."""
    step = agent.hear(heard)
    transferred = False
    for _ in range(MAX_TOOL_ROUNDS):
        usage["agent"].update(step.usage)
        latencies.append(step.latency_ms)
        if not step.tool_calls:
            speak("agent", step.text or "(silence)")
            return transferred
        if step.text:
            speak("agent", step.text, interim=True)
        results = []
        for call in step.tool_calls:
            result = gateway.execute(call.name, call.args, call.id)
            transferred = transferred or (call.name == "transfer_to_staff" and result["status"] == "success")
            results.append((call.id, result))
        step = agent.tool_results(results)
    raise RuntimeError("agent exceeded the tool-call limit in one turn")
