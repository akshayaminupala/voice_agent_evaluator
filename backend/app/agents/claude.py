"""Claude-backed agent and reply selector. The only modules that call a model are this one and the judge."""
from __future__ import annotations

import json
import time
from typing import Any

from app import config
from app.agents.base import AgentError, AgentStep, ToolCall
from app.costs import usage_dict
from app.simulation.caller import Selection
from app.simulation.scenario import Caller, Reply


class ClaudeAgent:
    def __init__(self, tool_schemas: list[dict[str, Any]]) -> None:
        self.client, self.tools = config.anthropic_client(), tool_schemas
        self.system = config.agent_prompt()
        self.messages: list[dict[str, Any]] = []

    def hear(self, caller_text: str) -> AgentStep:
        self.messages.append({"role": "user", "content": caller_text})
        return self._step()

    def tool_results(self, results: list[tuple[str, dict[str, Any]]]) -> AgentStep:
        self.messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": call_id, "content": json.dumps(result)} for call_id, result in results]})
        return self._step()

    def _step(self) -> AgentStep:
        started = time.monotonic()
        response = self.client.messages.create(
            model=config.AGENT_MODEL, max_tokens=8000, system=self.system, tools=self.tools, messages=self.messages,
            thinking={"type": "adaptive"}, output_config={"effort": config.AGENT_EFFORT},
            cache_control={"type": "ephemeral"})
        seconds = time.monotonic() - started
        if response.stop_reason not in ("end_turn", "tool_use"):
            raise AgentError(f"agent stopped with {response.stop_reason}")
        self.messages.append({"role": "assistant", "content": response.content})
        return AgentStep(
            text=" ".join(b.text.strip() for b in response.content if b.type == "text").strip(),
            tool_calls=[ToolCall(b.id, b.name, dict(b.input)) for b in response.content if b.type == "tool_use"],
            usage=usage_dict(response, seconds), latency_ms=int(seconds * 1000))


class ClaudeSelector:
    def select(self, card: Caller, dialogue: list[dict[str, str]], options: list[Reply]) -> Selection:
        facts = "\n".join(f"- {f}" for f in card.facts)
        listed = "\n".join(f'- {r.id}: "{r.say}" (Use when: {r.when})' for r in options)
        spoken = "\n".join(f"{'Caller' if d['role'] == 'caller' else 'Assistant'}: {d['text']}" for d in dialogue)
        prompt = (f"Caller: {card.persona}\nGoal: {card.goal}\nFacts:\n{facts}\nBehavior: {card.behavior}\n\n"
                  f"Call so far:\n{spoken}\n\nThings the caller might say next:\n{listed}")
        started = time.monotonic()
        response = config.anthropic_client().messages.create(
            model=config.CALLER_MODEL, max_tokens=4000, system=config.caller_prompt(),
            messages=[{"role": "user", "content": prompt}],
            output_config={"effort": config.CALLER_EFFORT, "format": {"type": "json_schema", "schema": {
                "type": "object", "additionalProperties": False, "required": ["reason", "picks"],
                "properties": {"reason": {"type": "string", "description": "One short sentence"},
                               "picks": {"type": "array", "items": {"type": "string", "enum": [r.id for r in options]}}}}}})
        used = usage_dict(response, time.monotonic() - started)
        text = next((b.text for b in response.content if b.type == "text"), "")
        try:
            parsed = json.loads(text)
            return Selection(parsed["picks"], parsed["reason"], usage=used)
        except (ValueError, KeyError):  # logged and turned into the explicit fallback by the simulator
            return Selection([], f"unreadable selector output ({response.stop_reason}): {text[:200]}",
                             usage=used)
