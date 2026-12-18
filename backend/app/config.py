"""Model settings and the fixed experimental configuration."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

AGENT_MODEL = os.getenv("AGENT_MODEL") or "claude-haiku-5-5"
CALLER_MODEL = os.getenv("CALLER_MODEL") or "claude-haiku-5-5"
JUDGE_MODEL = os.getenv("JUDGE_MODEL") or "claude-sonnet-5-5"
AGENT_EFFORT, CALLER_EFFORT, JUDGE_EFFORT = "medium", "low", "medium"

PROMPTS = Path(__file__).with_name("prompts")
DB_PATH = Path(os.getenv("LAB_DB") or ROOT / "data" / "lab.db")
ARTIFACTS = Path(os.getenv("LAB_ARTIFACTS") or ROOT / "artifacts")


def agent_prompt() -> str:
    policy = (ROOT / "policies" / "clinic_policy.md").read_text().strip()
    return (PROMPTS / "agent.md").read_text().replace("{policy}", policy).strip()


def caller_prompt() -> str:
    return (PROMPTS / "caller.md").read_text().strip()


@lru_cache(maxsize=1)
def anthropic_client():
    import anthropic
    return anthropic.Anthropic(max_retries=5, timeout=120)
