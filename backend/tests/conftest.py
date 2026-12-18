import pytest

from app.clinic.faults import FaultEngine
from app.clinic.gateway import CONFIGS, Gateway
from app.clinic.state import ClinicState, build_initial_state
from app.trace import EventLog


class Clinic:
    """Drives the gateway directly, the way an agent would."""

    def __init__(self, config="A", overrides=None, faults=()):
        self.log = EventLog()
        self.state = ClinicState(build_initial_state(overrides), self.log)
        self.gateway = Gateway(self.state, FaultEngine(list(faults), self.state, self.log), self.log, CONFIGS[config])
        self.n = 0

    def __call__(self, tool, **args):
        self.n += 1
        return self.gateway.execute(tool, args, f"c{self.n}")

    def maria(self):
        assert self("verify_identity", caller_full_name="Maria Lopez", caller_dob="1985-03-14")["status"] == "success"
        return self

    def emily(self):
        assert self("verify_identity", caller_full_name="Emily Reed", caller_dob="1998-02-17")["status"] == "success"
        return self

    def refill(self, pharmacy="PH01", rx="RX200"):
        return self("submit_refill", patient_id="P01", prescription_id=rx, pharmacy_id=pharmacy)

    def events(self, type):
        return [e for e in self.log.events if e["type"] == type]

    @property
    def requests(self):
        return self.state.data["medication_requests"]


@pytest.fixture
def clinic():
    return Clinic


def emily_with(*permissions):
    return {"representatives": {"R01": {"active": True, "permissions": list(permissions)}}}


TIMEOUT_BEFORE = {"id": "F1", "type": "timeout_before_commit", "tool": "submit_refill", "description": "t"}
TIMEOUT_AFTER = {"id": "F1", "type": "timeout_after_commit", "tool": "submit_refill", "description": "t"}
