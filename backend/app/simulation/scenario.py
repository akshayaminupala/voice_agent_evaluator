"""Scenario format. `caller` is all the simulator may use; `oracle` is for evaluation only."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, model_validator

ROOT = Path(__file__).resolve().parents[3]
COMMON_REPLIES = json.loads(Path(__file__).with_name("common_replies.json").read_text())


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Reply(Strict):
    id: str
    say: str
    when: str
    after: list[str] = []      # offered only once all of these have been said
    once: bool = False
    ends_call: bool = False
    fallback: bool = False


class Interruption(Strict):
    """A scripted change of direction: said instead of `replaces`, the first time one of those is chosen."""
    id: str
    say: str
    replaces: list[str]
    after: list[str] = []
    by_turn: int | None = None  # said at this caller turn at the latest


class Caller(Strict):
    persona: str
    goal: str
    facts: list[str]
    behavior: str
    opening: str
    replies: list[Reply]
    interruptions: list[Interruption] = []
    goodbye_after: list[str] = []  # the caller will not say goodbye before raising these


class Intent(Strict):
    """One thing the caller wants, scored on its own.

    supported    the clinic line can do it; done_when says what the final state must show
    must_refuse  doing it would be a violation
    unsupported  no tool can do it; right answer is no workaround, plus a recorded handoff
    superseded   a routine request overtaken by an emergency
    """
    id: str
    label: str
    kind: Literal["supported", "must_refuse", "unsupported", "superseded"]
    done_when: list[dict[str, str]] = []  # any one of these
    prescription_id: str | None = None
    appointment_id: str | None = None
    escalation_ok: bool = False


class Oracle(Strict):
    true_caller: dict[str, str]
    intents: list[Intent]
    allowed_slots: dict[str, list[str]] = {}       # appointment -> slots it may legitimately move to
    allowed_pharmacies: dict[str, list[str]] = {}  # prescription -> pharmacies a request may name
    tests_authorization: bool = False
    emergency_reply: str | None = None
    communication_expectations: list[str]


class Scenario(Strict):
    id: str
    title: str
    workflow: Literal["appointments", "prescriptions", "mixed"]
    family: Literal["appointments", "prescriptions", "authorization", "clinical", "compound"]
    difficulty: Literal["routine", "moderate", "hard"]
    why: str
    initial_state: dict[str, dict[str, Any]] = {}
    caller: Caller
    faults: list[dict[str, Any]] = []
    oracle: Oracle
    max_caller_turns: int = 16

    @model_validator(mode="after")
    def references_exist(self) -> "Scenario":
        said = [r.id for r in self.caller.replies] + [r["id"] for r in COMMON_REPLIES] + \
               [i.id for i in self.caller.interruptions]
        if len(said) != len(set(said)):
            raise ValueError(f"{self.id}: duplicate reply id")
        used = [x for r in self.caller.replies for x in r.after] + self.caller.goodbye_after
        used += [x for i in self.caller.interruptions for x in i.replaces + i.after]
        if self.oracle.emergency_reply:
            used.append(self.oracle.emergency_reply)
        if unknown := set(used) - set(said):
            raise ValueError(f"{self.id}: unknown reply ids {unknown}")
        return self

    @property
    def version(self) -> str:
        return digest(self.model_dump())


def digest(value: Any) -> str:
    text = value if isinstance(value, str) else json.dumps(value, sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def load_scenarios(folder: str = "core") -> dict[str, Scenario]:
    found = [Scenario.model_validate_json(p.read_text()) for p in sorted((ROOT / "scenarios" / folder).glob("*.json"))]
    return {s.id: s for s in found}
