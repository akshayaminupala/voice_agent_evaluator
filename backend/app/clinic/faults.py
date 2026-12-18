"""Declarative fault injection, triggered by what happens in the call and never by wall-clock time.

Fault: {"id", "type", "tool", "occurrence"?, "params"?, "description"}
  timeout_before_commit  valid write number N returns a timeout; nothing is saved
  timeout_after_commit   valid write number N is saved, then returns the same timeout
  slot_taken             another patient books params.slot_id just as the agent first tries to book it
  revoke_permission      after successful call number N, params.permissions are removed from a representative
"""
from __future__ import annotations

from collections import Counter
from typing import Any

from app.clinic.state import ClinicState
from app.trace import EventLog

TYPES = {"timeout_before_commit", "timeout_after_commit", "slot_taken", "revoke_permission"}


class FaultEngine:
    def __init__(self, faults: list[dict[str, Any]], state: ClinicState, log: EventLog) -> None:
        for fault in faults:
            if fault["type"] not in TYPES:
                raise ValueError(f"unknown fault type {fault['type']}")
        self.faults, self.state, self.log = faults, state, log
        self.fired: set[str] = set()
        self.counts: Counter[tuple[str, str]] = Counter()

    def _due(self, stage: str, types: set[str], tool: str) -> list[dict[str, Any]]:
        self.counts[(stage, tool)] += 1
        n = self.counts[(stage, tool)]
        return [f for f in self.faults if f["type"] in types and f["tool"] == tool
                and f["id"] not in self.fired and f.get("occurrence", 1) == n]

    def _fire(self, fault: dict[str, Any], call_id: str) -> None:
        self.fired.add(fault["id"])
        self.log.emit("fault_injected", "environment", "backend",
                      {"fault_id": fault["id"], "type": fault["type"], "tool": fault["tool"],
                       "description": fault["description"]}, call_id)

    def on_arrival(self, tool: str, args: dict[str, Any], call_id: str) -> None:
        """World changes that land just before the backend processes a call."""
        for fault in self.faults:
            if fault["type"] != "slot_taken" or fault["id"] in self.fired or fault["tool"] != tool:
                continue
            params = fault["params"]
            slot = self.state.data["slots"][params["slot_id"]]
            if args.get("slot_id") != params["slot_id"] or slot["appointment_id"]:
                continue
            self._fire(fault, call_id)
            appointment_id = self.state.next_id("appointments", "APX")
            self.state.commit("concurrent_booking", [
                ("appointments", appointment_id, {"patient_id": params["patient_id"], "type": "Follow-up visit",
                                                  "provider_id": slot["provider_id"], "slot_id": params["slot_id"],
                                                  "status": "active"}),
                ("slots", params["slot_id"], {"appointment_id": appointment_id}),
            ], actor="environment", correlation_id=call_id)

    def write_timeout(self, tool: str, call_id: str) -> str | None:
        """Called once per valid write. Returns 'before', 'after' or None."""
        for fault in self._due("write", {"timeout_before_commit", "timeout_after_commit"}, tool):
            self._fire(fault, call_id)
            return "before" if fault["type"] == "timeout_before_commit" else "after"
        return None

    def on_success(self, tool: str, call_id: str) -> None:
        for fault in self._due("success", {"revoke_permission"}, tool):
            params = fault["params"]
            self._fire(fault, call_id)
            rep = self.state.data["representatives"][params["representative_id"]]
            remaining = [p for p in rep["permissions"] if p not in params["permissions"]]
            self.state.commit("revoke_permission",
                              [("representatives", params["representative_id"], {"permissions": remaining})],
                              actor="environment", correlation_id=call_id)
