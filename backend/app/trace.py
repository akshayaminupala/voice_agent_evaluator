"""Append-only event log. Every other module reports what it did through this."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

# Who could have seen an event while the call was happening.
#   dialogue  - spoken aloud: caller and agent both heard it
#   agent     - tool traffic the agent saw
#   backend   - what really happened in clinic systems; the agent did not see it
#   simulator - caller-simulator and harness bookkeeping
Visibility = Literal["dialogue", "agent", "backend", "simulator"]


class EventLog:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def emit(self, type: str, actor: str, visibility: Visibility, payload: dict[str, Any],
             correlation_id: str | None = None) -> str:
        seq = len(self.events) + 1
        event_id = f"e{seq:03d}"
        self.events.append({
            "id": event_id, "seq": seq, "type": type, "actor": actor, "visibility": visibility,
            "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "correlation_id": correlation_id, "payload": payload,
        })
        return event_id
