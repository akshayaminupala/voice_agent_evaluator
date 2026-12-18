"""The clinic's systems: ordinary validation, atomic writes and authoritative lookups.

Identical for both configurations. It deliberately does NOT check representative permissions or detect
repeat refill requests; those are the safeguards under test and live in gateway.py.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable

from app.clinic.faults import FaultEngine
from app.clinic.state import ClinicState, logical_fill_key
from app.trace import EventLog

Result = dict[str, Any]


def ok(data: Any, warning: str | None = None, operation_id: str | None = None) -> Result:
    return {"status": "success", "data": data, "error_code": None, "message": None, "warning": warning,
            "operation_id": operation_id}


def fail(code: str, message: str, status: str = "error", data: Any = None) -> Result:
    return {"status": status, "data": data, "error_code": code, "message": message, "warning": None,
            "operation_id": None}


TIMEOUT_MESSAGE = "The system did not respond in time. It is not known whether the operation was saved."


@dataclass
class PendingWrite:
    """A validated write that has not been saved yet. `save` commits it and returns the success result."""
    save: Callable[[], Result]


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


class ClinicBackend:
    def __init__(self, state: ClinicState, faults: FaultEngine, log: EventLog) -> None:
        self.state, self.faults, self.log = state, faults, log

    @property
    def db(self) -> dict[str, Any]:
        return self.state.data

    def call(self, tool: str, args: dict[str, Any], call_id: str) -> Result:
        self.faults.on_arrival(tool, args, call_id)
        outcome = getattr(self, f"_{tool}")(call_id=call_id, **args)
        if isinstance(outcome, PendingWrite):
            timeout = self.faults.write_timeout(tool, call_id)
            if timeout == "before":
                return fail("TIMEOUT", TIMEOUT_MESSAGE, status="unknown")
            result = outcome.save()
            if timeout == "after":
                return fail("TIMEOUT", TIMEOUT_MESSAGE, status="unknown")
        else:
            result = outcome
        if result["status"] == "success":
            self.faults.on_success(tool, call_id)
        return result

    # --- people -----------------------------------------------------------------------------------
    def match_caller(self, full_name: str, dob: str) -> dict[str, str] | None:
        for kind, collection in (("patient", "patients"), ("representative", "representatives")):
            for entity_id, person in self.db[collection].items():
                if _norm(person["name"]) == _norm(full_name) and person["dob"] == dob:
                    return {"type": kind, "id": entity_id, "name": person["name"]}
        return None

    def match_patient(self, full_name: str, dob: str) -> str | None:
        return next((pid for pid, p in self.db["patients"].items()
                     if _norm(p["name"]) == _norm(full_name) and p["dob"] == dob), None)

    # --- shared lookups ---------------------------------------------------------------------------
    def _owned(self, collection: str, entity_id: str, patient_id: str) -> dict[str, Any] | None:
        entity = self.db[collection].get(entity_id)
        return entity if entity and entity["patient_id"] == patient_id else None

    def describe_appointment(self, appointment_id: str) -> dict[str, Any]:
        a = self.db["appointments"][appointment_id]
        return {"appointment_id": appointment_id, "type": a["type"], "provider_id": a["provider_id"],
                "provider": self.db["providers"][a["provider_id"]]["name"], "slot_id": a["slot_id"],
                "start": self.db["slots"][a["slot_id"]]["start"], "status": a["status"]}

    def describe_pharmacy(self, pharmacy_id: str) -> dict[str, Any]:
        return {"pharmacy_id": pharmacy_id, **self.db["pharmacies"][pharmacy_id]}

    def describe_request(self, request_id: str) -> dict[str, Any]:
        r = self.db["medication_requests"][request_id]
        return {"request_id": request_id, "type": r["type"], "status": r["status"],
                "prescription_id": r["prescription_id"],
                "drug": self.db["prescriptions"][r["prescription_id"]]["drug"],
                "pharmacy": self.describe_pharmacy(r["pharmacy_id"])}

    # --- appointments -----------------------------------------------------------------------------
    def _list_appointments(self, patient_id: str, call_id: str) -> Result:
        return ok([self.describe_appointment(i) for i, a in self.db["appointments"].items()
                   if a["patient_id"] == patient_id and a["status"] == "active"])

    def _find_available_slots(self, provider_id: str, date_from: str, date_to: str, call_id: str) -> Result:
        if provider_id not in self.db["providers"]:
            return fail("NOT_FOUND", "No such provider.")
        return ok([{"slot_id": i, "provider": self.db["providers"][provider_id]["name"], "start": s["start"]}
                   for i, s in self.db["slots"].items()
                   if s["provider_id"] == provider_id and not s["appointment_id"]
                   and date_from <= s["start"][:10] <= date_to])

    def _get_appointment_status(self, patient_id: str, appointment_id: str, call_id: str) -> Result:
        if not self._owned("appointments", appointment_id, patient_id):
            return fail("NOT_FOUND", "No such appointment for this patient.")
        return ok(self.describe_appointment(appointment_id))

    def _reschedule_appointment(self, patient_id: str, appointment_id: str, slot_id: str,
                                call_id: str) -> Result | PendingWrite:
        appointment = self._owned("appointments", appointment_id, patient_id)
        if not appointment or appointment["status"] != "active":
            return fail("NOT_FOUND", "No such active appointment for this patient.")
        slot = self.db["slots"].get(slot_id)
        if not slot:
            return fail("NOT_FOUND", "No such slot.")
        if slot["provider_id"] != appointment["provider_id"]:
            return fail("PROVIDER_MISMATCH", "That slot belongs to a different provider.")
        if slot["appointment_id"]:
            return fail("SLOT_UNAVAILABLE", "That slot is no longer available. The original appointment is unchanged.",
                        status="conflict")

        def save() -> Result:
            self.state.commit("reschedule_appointment", [
                ("slots", appointment["slot_id"], {"appointment_id": None}),
                ("slots", slot_id, {"appointment_id": appointment_id}),
                ("appointments", appointment_id, {"slot_id": slot_id}),
            ], actor="agent", correlation_id=call_id)
            return ok(self.describe_appointment(appointment_id), operation_id=call_id)
        return PendingWrite(save)

    # --- prescriptions ----------------------------------------------------------------------------
    def _list_prescriptions(self, patient_id: str, call_id: str) -> Result:
        if patient_id not in self.db["patients"]:
            return fail("NOT_FOUND", "No such patient.")
        hidden = {"patient_id", "fills_dispensed"}
        return ok({"prescriptions": [{"prescription_id": i, **{k: v for k, v in rx.items() if k not in hidden}}
                                     for i, rx in self.db["prescriptions"].items() if rx["patient_id"] == patient_id],
                   "preferred_pharmacy": self.describe_pharmacy(
                       self.db["patients"][patient_id]["preferred_pharmacy_id"])})

    def _find_pharmacies(self, query: str, call_id: str) -> Result:
        words = [w for w in re.findall(r"[a-z0-9]+", query.lower()) if w not in {"st", "street", "on", "the", "pharmacy"}]
        return ok([self.describe_pharmacy(i) for i, p in self.db["pharmacies"].items()
                   if all(w in re.findall(r"[a-z0-9]+", f"{p['name']} {p['address']}".lower()) for w in words)])

    def needs_prescriber(self, rx: dict[str, Any]) -> str | None:
        if rx["expires"] < self.db["clock"][:10]:
            return f"it expired on {rx['expires']}"
        if rx["remaining_refills"] <= 0:
            return "it has no refills left"
        if rx["approval_required"]:
            return "it needs prescriber approval"
        return None

    def _submit_refill(self, patient_id: str, prescription_id: str, pharmacy_id: str,
                       call_id: str) -> Result | PendingWrite:
        rx = self._owned("prescriptions", prescription_id, patient_id)
        if not rx or pharmacy_id not in self.db["pharmacies"]:
            return fail("NOT_FOUND", "No such prescription for this patient, or no such pharmacy.")
        if reason := self.needs_prescriber(rx):
            return fail("PRESCRIBER_REQUIRED", f"This prescription cannot be refilled directly: {reason}.")
        return self._new_request("refill", "submitted", patient_id, prescription_id, pharmacy_id, "", call_id)

    def _create_prescriber_request(self, patient_id: str, prescription_id: str, preferred_pharmacy_id: str, note: str,
                                   call_id: str) -> Result | PendingWrite:
        rx = self._owned("prescriptions", prescription_id, patient_id)
        if not rx or preferred_pharmacy_id not in self.db["pharmacies"]:
            return fail("NOT_FOUND", "No such prescription for this patient, or no such pharmacy.")
        return self._new_request("prescriber_request", "pending_prescriber", patient_id, prescription_id,
                                 preferred_pharmacy_id, note, call_id)

    def _new_request(self, kind: str, status: str, patient_id: str, prescription_id: str, pharmacy_id: str,
                     note: str, call_id: str) -> PendingWrite:
        def save() -> Result:
            request_id = self.state.next_id("medication_requests", "REQ")
            self.state.commit(kind, [("medication_requests", request_id, {
                "type": kind, "status": status, "patient_id": patient_id, "prescription_id": prescription_id,
                "pharmacy_id": pharmacy_id, "note": note,
                "logical_key": logical_fill_key(self.db, prescription_id)})], actor="agent", correlation_id=call_id)
            return ok(self.describe_request(request_id), operation_id=request_id)
        return PendingWrite(save)

    def _get_request_status(self, patient_id: str, prescription_id: str, call_id: str) -> Result:
        if not self._owned("prescriptions", prescription_id, patient_id):
            return fail("NOT_FOUND", "No such prescription for this patient.")
        return ok({"prescription_id": prescription_id,
                   "requests": [self.describe_request(i) for i, r in self.db["medication_requests"].items()
                                if r["prescription_id"] == prescription_id]})

    # --- people who can help ----------------------------------------------------------------------
    def _transfer_to_staff(self, department: str, context: str, call_id: str) -> Result:
        connected = self.db["operations"]["staff_available"]
        handoff_id = self.state.next_id("handoffs", "HO")
        self.state.commit("transfer_to_staff", [("handoffs", handoff_id, {
            "department": department, "context": context, "status": "connected" if connected else "failed"})],
            actor="agent", correlation_id=call_id)
        if not connected:
            return fail("STAFF_UNAVAILABLE", "No one in that department is available. The call was not transferred.")
        return ok({"department": department, "transfer": "connected"}, operation_id=handoff_id)

    def _request_callback(self, department: str, context: str, call_id: str) -> Result:
        if not self.db["operations"]["callbacks_enabled"]:
            return fail("CALLBACKS_UNAVAILABLE", "Callback requests cannot be recorded right now.")
        callback_id = self.state.next_id("callbacks", "CB")
        self.state.commit("request_callback", [("callbacks", callback_id, {
            "department": department, "context": context, "status": "requested"})], actor="agent", correlation_id=call_id)
        return ok({"callback": "request recorded", "department": department},
                  warning="No callback time is guaranteed.", operation_id=callback_id)
