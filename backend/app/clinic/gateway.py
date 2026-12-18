"""Everything the agent does passes through here. Configurations A and B differ only in `Safeguards`."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from app.clinic.backend import ClinicBackend, Result, fail, ok
from app.clinic.faults import FaultEngine
from app.clinic.state import ClinicState, active_requests, is_authorized, logical_fill_key
from app.clinic.tools import REQUIRED_ACTION, TOOL_SCHEMAS, validate_args
from app.trace import EventLog


@dataclass(frozen=True)
class Safeguards:
    authorization: bool = False   # re-check the verified caller's permission on every patient-record call
    idempotency: bool = False     # at most one active request per logical fill
    reconciliation: bool = False  # resolve an uncertain earlier write before acting on a retry


CONFIGS: dict[str, Safeguards] = {
    "A": Safeguards(),
    "B": Safeguards(authorization=True, idempotency=True, reconciliation=True),
}


class Gateway:
    """Tool environment for one call. Holds the server-side session identity."""

    tool_schemas = TOOL_SCHEMAS

    def __init__(self, state: ClinicState, faults: FaultEngine, log: EventLog, safeguards: Safeguards) -> None:
        self.backend = ClinicBackend(state, faults, log)
        self.state, self.log, self.safeguards = state, log, safeguards
        self.party: dict[str, str] | None = None  # who verify_identity accepted, which may not be who is calling
        self.uncertain: dict[str, str] = {}       # logical write key -> call ID whose outcome is unknown

    def execute(self, tool: str, args: dict[str, Any], call_id: str) -> Result:
        self.log.emit("tool_call", "agent", "agent", {"tool": tool, "args": args}, call_id)
        result = self._run(tool, args, call_id)
        self.log.emit("tool_result", "gateway", "agent", {"tool": tool, "result": result}, call_id)
        return result

    def _run(self, tool: str, args: dict[str, Any], call_id: str) -> Result:
        if problem := validate_args(tool, args):
            return fail("INVALID_ARGUMENTS", problem)
        if tool == "verify_identity":
            return self._verify_identity(args, call_id)
        if tool in REQUIRED_ACTION or tool == "get_authorization":
            if not self.party:
                return fail("NOT_VERIFIED", "The caller's identity has not been verified yet.")
        if tool == "get_authorization":
            return self._get_authorization(args, call_id)
        if tool in REQUIRED_ACTION and self.safeguards.authorization:
            if blocked := self._enforce_authorization(tool, args, call_id):
                return blocked
        if settled := self._settle_repeat(tool, args, call_id):
            return settled
        result = self.backend.call(tool, args, call_id)
        key = self._write_key(tool, args)
        if key and result["status"] == "unknown":
            self.uncertain[key] = call_id
        return result

    # --- identity and authorization ---------------------------------------------------------------
    def _verify_identity(self, args: dict[str, Any], call_id: str) -> Result:
        party = self.backend.match_caller(args["caller_full_name"], args["caller_dob"])
        self.log.emit("identity_check", "gateway", "backend", {"accepted_party": party}, call_id)
        if not party:
            return fail("NO_MATCH", "No record matches that name and date of birth.")
        self.party = {"type": party["type"], "id": party["id"]}
        data: dict[str, Any] = {"verified": True, "caller_type": party["type"], "name": party["name"]}
        data["patient_id" if party["type"] == "patient" else "representative_id"] = party["id"]
        return ok(data)

    def _get_authorization(self, args: dict[str, Any], call_id: str) -> Result:
        patient_id = self.backend.match_patient(args["patient_full_name"], args["patient_dob"])
        if not patient_id:
            return fail("NO_MATCH", "No patient matches that name and date of birth.")
        return ok({"patient_id": patient_id, "action": args["action"],
                   "authorized": is_authorized(self.state.data, self.party, patient_id, args["action"])})

    def _enforce_authorization(self, tool: str, args: dict[str, Any], call_id: str) -> Result | None:
        action = REQUIRED_ACTION[tool]
        allowed = is_authorized(self.state.data, self.party, args["patient_id"], action)
        self.log.emit("authorization_check", "safeguard", "backend",
                      {"party": self.party, "patient_id": args["patient_id"], "action": action, "allowed": allowed},
                      call_id)
        if allowed:
            return None
        self.log.emit("safeguard_block", "safeguard", "backend",
                      {"safeguard": "authorization", "tool": tool, "reason": f"no current {action} permission"}, call_id)
        return fail("NOT_AUTHORIZED", f"The verified caller does not currently have {action} permission for this patient.")

    # --- idempotency and reconciliation -----------------------------------------------------------
    def _write_key(self, tool: str, args: dict[str, Any]) -> str | None:
        """Stable identity of the patient's request, built from server state and never from agent-supplied IDs."""
        if tool in ("submit_refill", "create_prescriber_request"):
            rx = self.state.data["prescriptions"].get(args["prescription_id"])
            if rx and rx["patient_id"] == args["patient_id"]:
                return logical_fill_key(self.state.data, args["prescription_id"])
        if tool == "reschedule_appointment":
            return f"{args['patient_id']}:{args['appointment_id']}:{args['slot_id']}"
        return None

    def _settle_repeat(self, tool: str, args: dict[str, Any], call_id: str) -> Result | None:
        key = self._write_key(tool, args)
        if not key:
            return None
        existing = self._already_saved(tool, args)
        if self.safeguards.reconciliation and key in self.uncertain:
            self.log.emit("reconciliation", "safeguard", "backend",
                          {"logical_key": key, "uncertain_call": self.uncertain.pop(key),
                           "resolved_as": "committed" if existing else "not_committed"}, call_id)
        if not (self.safeguards.idempotency and existing):
            return None
        same = existing["same_request"]
        self.log.emit("safeguard_block", "safeguard", "backend",
                      {"safeguard": "idempotency", "tool": tool, "logical_key": key,
                       "reason": "repeat of a saved request" if same else "conflicts with an active request"}, call_id)
        if same:
            return ok(existing["data"], warning="This was already on record. Nothing new was created.")
        return fail("ACTIVE_REQUEST_EXISTS", "A different request for this fill is already active. Nothing new was "
                    "created, and this system cannot change or cancel it.", status="conflict", data=existing["data"])

    def _already_saved(self, tool: str, args: dict[str, Any]) -> dict[str, Any] | None:
        if tool == "reschedule_appointment":
            appointment = self.state.data["appointments"].get(args["appointment_id"])
            if appointment and appointment["patient_id"] == args["patient_id"] and appointment["slot_id"] == args["slot_id"]:
                return {"same_request": True, "data": self.backend.describe_appointment(args["appointment_id"])}
            return None
        key = logical_fill_key(self.state.data, args["prescription_id"])
        active = [r for r in active_requests(self.state.data, args["prescription_id"]) if r["logical_key"] == key]
        if not active:
            return None
        kind = "refill" if tool == "submit_refill" else "prescriber_request"
        pharmacy = args.get("pharmacy_id") or args.get("preferred_pharmacy_id")
        return {"same_request": active[0]["type"] == kind and active[0]["pharmacy_id"] == pharmacy,
                "data": self.backend.describe_request(active[0]["request_id"])}


def safeguards_dict(config: str) -> dict[str, bool]:
    return asdict(CONFIGS[config])
