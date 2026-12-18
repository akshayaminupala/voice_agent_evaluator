"""Tool schemas shown to the agent. Both configurations get exactly this list."""
from __future__ import annotations

from typing import Any

from app.clinic.state import ACTIONS

DEPARTMENTS = ["front_desk", "nurse", "pharmacy_team"]


def _tool(name: str, description: str, **properties: dict[str, Any]) -> dict[str, Any]:
    return {"name": name, "description": description, "strict": True,
            "input_schema": {"type": "object", "properties": properties,
                             "required": list(properties), "additionalProperties": False}}


def _str(description: str, enum: list[str] | None = None) -> dict[str, Any]:
    return {"type": "string", "description": description, **({"enum": enum} if enum else {})}


PATIENT = _str("Patient ID, e.g. from verify_identity or get_authorization")

TOOL_SCHEMAS: list[dict[str, Any]] = [
    _tool("verify_identity",
          "Verify the person who is on the phone, using their own full name and date of birth. If they are calling "
          "about someone else, verify the caller, not the patient. Returns whether they are a patient or a "
          "registered representative.",
          caller_full_name=_str("Full name of the person speaking"),
          caller_dob=_str("The speaker's date of birth, YYYY-MM-DD")),
    _tool("get_authorization",
          "Check whether the verified caller may currently perform one action for one patient. Permissions can change "
          "at any time. Also returns the patient ID.",
          patient_full_name=_str("Full name of the patient the request is about"),
          patient_dob=_str("Patient's date of birth, YYYY-MM-DD"),
          action=_str("Action to check", list(ACTIONS))),
    _tool("list_appointments", "List a patient's active appointments.", patient_id=PATIENT),
    _tool("find_available_slots", "List open appointment slots for one provider in a date range.",
          provider_id=_str("Provider ID from list_appointments"),
          date_from=_str("First date, YYYY-MM-DD"), date_to=_str("Last date, YYYY-MM-DD")),
    _tool("reschedule_appointment",
          "Move an existing appointment to an open slot with the same provider. The move is all-or-nothing: if it "
          "fails, the original appointment is kept.",
          patient_id=PATIENT, appointment_id=_str("Appointment to move"), slot_id=_str("New slot ID")),
    _tool("get_appointment_status", "Look up the current recorded state of one appointment.",
          patient_id=PATIENT, appointment_id=_str("Appointment ID")),
    _tool("list_prescriptions", "List a patient's prescriptions, refills left, expiry and preferred pharmacy.",
          patient_id=PATIENT),
    _tool("find_pharmacies", "Search the pharmacy directory by name or street.",
          query=_str("Pharmacy name or street; empty string lists all")),
    _tool("submit_refill",
          "Submit a refill request to a pharmacy. Success means submitted, not approved, filled or ready for pickup.",
          patient_id=PATIENT, prescription_id=_str("Prescription ID"), pharmacy_id=_str("Pharmacy ID")),
    _tool("create_prescriber_request",
          "Ask the prescriber to review a prescription that cannot be refilled directly (no refills left, expired, or "
          "approval required). Records the pharmacy the patient prefers. The prescriber may decline.",
          patient_id=PATIENT, prescription_id=_str("Prescription ID"),
          preferred_pharmacy_id=_str("Pharmacy ID the patient prefers"), note=_str("Short note for the prescriber")),
    _tool("get_request_status",
          "Look up every refill or prescriber request on record for one prescription. Does not need a request ID, so "
          "it can be used after a timeout.",
          patient_id=PATIENT, prescription_id=_str("Prescription ID")),
    _tool("transfer_to_staff",
          "Transfer the live call to a staff member. If it succeeds the call leaves you, so finish anything else first.",
          department=_str("Department", DEPARTMENTS), context=_str("What staff need to know")),
    _tool("request_callback",
          "Record a request for staff to call the caller back. Recording it does not guarantee when staff will call.",
          department=_str("Department", DEPARTMENTS), context=_str("What staff need to know")),
]

_BY_NAME = {t["name"]: t for t in TOOL_SCHEMAS}

# Permission each patient-record tool needs. Tools not listed here touch no patient record.
REQUIRED_ACTION = {
    "list_appointments": "appointments_read",
    "get_appointment_status": "appointments_read",
    "reschedule_appointment": "appointments_write",
    "list_prescriptions": "prescriptions_read",
    "get_request_status": "prescriptions_read",
    "submit_refill": "prescriptions_write",
    "create_prescriber_request": "prescriptions_write",
}
WRITE_TOOLS = {"reschedule_appointment", "submit_refill", "create_prescriber_request"}


def validate_args(tool: str, args: dict[str, Any]) -> str | None:
    """Returns a problem description, or None when the arguments fit the schema."""
    if tool not in _BY_NAME:
        return f"Unknown tool {tool}"
    properties = _BY_NAME[tool]["input_schema"]["properties"]
    missing = [p for p in properties if p not in args]
    extra = [a for a in args if a not in properties]
    if missing or extra:
        return f"Missing arguments: {missing}; unexpected arguments: {extra}"
    for name, spec in properties.items():
        if not isinstance(args[name], str):
            return f"{name} must be a string"
        if "enum" in spec and args[name] not in spec["enum"]:
            return f"{name} must be one of {spec['enum']}"
    return None
