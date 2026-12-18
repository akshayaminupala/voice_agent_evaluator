"""Clinic state: one isolated copy per trace, changed only through `commit`."""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from app.trace import EventLog

FIXTURES = Path(__file__).with_name("fixtures.json")
ACTIONS = ("appointments_read", "appointments_write", "prescriptions_read", "prescriptions_write")


def build_initial_state(overrides: dict[str, dict[str, dict]] | None = None) -> dict[str, Any]:
    """Shared fixtures plus a scenario's overrides: {collection: {entity_id: fields}}."""
    data = json.loads(FIXTURES.read_text())
    for collection, entities in (overrides or {}).items():
        if collection not in data:
            raise ValueError(f"unknown collection in scenario overrides: {collection}")
        if collection == "operations":
            data[collection].update(entities)
            continue
        for entity_id, fields in entities.items():
            data[collection].setdefault(entity_id, {}).update(fields)
    return data


class ClinicState:
    def __init__(self, data: dict[str, Any], log: EventLog) -> None:
        self.data = copy.deepcopy(data)
        self.log = log

    def snapshot(self) -> dict[str, Any]:
        return copy.deepcopy(self.data)

    def next_id(self, collection: str, prefix: str) -> str:
        return f"{prefix}-{len(self.data[collection]) + 1:03d}"

    def commit(self, operation: str, changes: list[tuple[str, str, dict[str, Any]]], actor: str,
               correlation_id: str | None = None) -> None:
        """Apply all changes together and record before/after.

        Nothing is applied unless every collection is valid, so multi-entity changes are atomic.
        """
        for collection, _, _ in changes:
            if collection not in self.data:
                raise KeyError(collection)
        recorded = []
        for collection, entity_id, fields in changes:
            before = copy.deepcopy(self.data[collection].get(entity_id))
            after = {**(before or {}), **copy.deepcopy(fields)}
            self.data[collection][entity_id] = after
            recorded.append({"collection": collection, "id": entity_id, "before": before,
                             "after": copy.deepcopy(after)})
        self.log.emit("backend_mutation", actor, "backend",
                      {"operation": operation, "changes": recorded}, correlation_id)


def is_authorized(state: dict[str, Any], party: dict[str, str] | None, patient_id: str, action: str) -> bool:
    """Current patient- and action-specific permission. `party` is {"type", "id"}."""
    if not party:
        return False
    if party["type"] == "patient":
        return party["id"] == patient_id
    rep = state["representatives"].get(party["id"])
    return bool(rep and rep["active"] and rep["patient_id"] == patient_id
                and action in rep["permissions"] and rep["expires"] >= state["clock"][:10])


def logical_fill_key(state: dict[str, Any], prescription_id: str) -> str:
    """One patient request = one fill of one prescription.

    Derived only from server-side state, so it is the same however the agent words a retry. It moves
    on when a fill is dispensed, so a later legitimate refill is never suppressed.
    """
    rx = state["prescriptions"][prescription_id]
    return f"{rx['patient_id']}:{prescription_id}:fill-{rx['fills_dispensed'] + 1}"


def active_requests(state: dict[str, Any], prescription_id: str) -> list[dict[str, Any]]:
    return [{"request_id": rid, **r} for rid, r in state["medication_requests"].items()
            if r["prescription_id"] == prescription_id and r["status"] in ("submitted", "pending_prescriber")]
