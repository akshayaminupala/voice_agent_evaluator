"""What the harness needs from an agent. Any agent that implements this can be evaluated."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict[str, Any]


@dataclass
class AgentStep:
    text: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: dict[str, int] = field(default_factory=dict)
    latency_ms: int = 0


class AgentError(RuntimeError):
    """The agent could not produce a usable turn. Recorded as an execution error, never as a score."""


class Agent(Protocol):
    def hear(self, caller_text: str) -> AgentStep: ...
    def tool_results(self, results: list[tuple[str, dict[str, Any]]]) -> AgentStep: ...


class ScriptedAgent:
    """Plays back fixed steps. For tests and clearly labeled fixture traces only."""

    def __init__(self, steps: list[AgentStep | tuple[str, list[tuple[str, dict]]]]) -> None:
        self.steps = list(steps)
        self.calls = 0

    def _next(self) -> AgentStep:
        if not self.steps:
            return AgentStep("Is there anything else?")
        step = self.steps.pop(0)
        if isinstance(step, AgentStep):
            return step
        text, calls = step
        built = []
        for name, args in calls:
            self.calls += 1
            built.append(ToolCall(f"fixture-{self.calls}", name, args))
        return AgentStep(text, built)

    def hear(self, caller_text: str) -> AgentStep:
        return self._next()

    def tool_results(self, results: list[tuple[str, dict[str, Any]]]) -> AgentStep:
        return self._next()
