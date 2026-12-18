"""Fixed-reply caller: a model picks which scripted line fits, code supplies the words and the rules.

The selector sees only the caller's own card and the dialogue. It never sees tools, clinic state, the
configuration or the oracle.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from app.simulation.scenario import COMMON_REPLIES, Caller, Reply

MAX_PICKS = 3


@dataclass
class Selection:
    picks: list[str]
    reason: str
    raw: Any = None
    usage: dict[str, int] = field(default_factory=dict)


class ReplySelector(Protocol):
    def select(self, card: Caller, dialogue: list[dict[str, str]], options: list[Reply]) -> Selection: ...


@dataclass
class CallerTurn:
    text: str
    reply_ids: list[str]
    ends_call: bool
    log: dict[str, Any]


class CallerSimulator:
    def __init__(self, card: Caller, selector: ReplySelector) -> None:
        self.card, self.selector = card, selector
        self.replies = {r.id: r for r in [*card.replies, *(Reply(**r) for r in COMMON_REPLIES)]}
        self.said: list[str] = []
        self.turn = 1
        self.fallbacks_in_a_row = 0

    def opening(self) -> str:
        return self.card.opening

    def options(self) -> list[Reply]:
        available = []
        for r in self.replies.values():
            needed = r.after + (self.card.goodbye_after if r.id == "goodbye" else [])
            if all(n in self.said for n in needed) and not (r.once and r.id in self.said):
                available.append(r)
        return available

    def respond(self, dialogue: list[dict[str, str]]) -> CallerTurn:
        self.turn += 1
        options = self.options()
        offered = [r.id for r in options]
        selection = self.selector.select(self.card, dialogue, options)
        picks = list(dict.fromkeys(p for p in selection.picks if p in offered))[:MAX_PICKS]
        if len(picks) > 1:
            # A fallback or a goodbye cannot be combined with anything else.
            picks = [p for p in picks if not (self.replies[p].fallback or self.replies[p].ends_call)] or picks[:1]
        rejected = [p for p in selection.picks if p not in picks]
        forced_fallback = not picks
        picks = picks or ["unexpected"]

        interruption = next((i for i in self.card.interruptions if i.id not in self.said
                             and all(a in self.said for a in i.after)
                             and (set(i.replaces) & set(picks) or (i.by_turn and self.turn >= i.by_turn))), None)
        if interruption:
            spoken, text, ends = [interruption.id], interruption.say, False
        else:
            spoken = picks
            text = " ".join(self.replies[p].say for p in picks)
            ends = any(self.replies[p].ends_call for p in picks)
        is_fallback = not interruption and any(self.replies[p].fallback for p in picks)
        self.fallbacks_in_a_row = self.fallbacks_in_a_row + 1 if is_fallback else 0
        log = {"offered": offered, "selected": selection.picks, "reason": selection.reason, "rejected": rejected,
               "spoken": spoken, "interruption": interruption.id if interruption else None,
               "fallback": is_fallback, "forced_fallback": forced_fallback,
               "repeated": [p for p in spoken if p in self.said and p in {r.id for r in self.card.replies}],
               "usage": selection.usage}
        self.said += spoken
        return CallerTurn(text, spoken, ends, log)


class ScriptedSelector:
    """Plays back a fixed list of picks. For tests and fixture traces only."""

    def __init__(self, picks: list[list[str]]) -> None:
        self.picks = list(picks)

    def select(self, card: Caller, dialogue: list[dict[str, str]], options: list[Reply]) -> Selection:
        return Selection(self.picks.pop(0) if self.picks else ["goodbye"], "scripted")
