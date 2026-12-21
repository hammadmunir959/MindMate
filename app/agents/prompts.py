"""Prompt loading, module map, and small formatting helpers for MindMate agents (CQ-10, CQ-11, CQ-16)."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable

from langchain_core.messages import BaseMessage

PROMPTS_DIR = Path(__file__).parent / "prompts"

# Pakistan Standard Time (UTC+5)
PKT_OFFSET = timezone(timedelta(hours=5))

MODULE_PROMPT_FILES: dict[str, str] = {
    "ONBOARDING": "onboarding_prompt.md",
    "SCID_SC": "scid_sc_prompt.md",
    "MDD": "mdd_prompt.md",
    "BIPOLAR": "bipolar_prompt.md",
    "GAD": "gad_prompt.md",
    "PTSD": "ptsd_prompt.md",
    "PANIC": "panic_prompt.md",
    "SOCIAL_ANXIETY": "social_anxiety_prompt.md",
    "OCD": "ocd_prompt.md",
    "ADHD": "adhd_prompt.md",
    "SUBSTANCE_USE": "substance_use_prompt.md",
    "EATING": "eating_prompt.md",
    "RISK": "risk_escalation_prompt.md",
}


def load_prompt(filename: str) -> str:
    """Read a prompt file from agents/prompts or return a clear placeholder."""
    path = PROMPTS_DIR / filename
    return path.read_text(encoding="utf-8") if path.exists() else f"[PROMPT NOT FOUND: {filename}]"


def load_base_prompt() -> str:
    return load_prompt("base_system_prompt.md")


def load_dsm_criteria() -> str:
    return load_prompt("dsm_criteria.json")


def pk_now() -> datetime:
    """Return the current datetime in Pakistan Standard Time (UTC+5)."""
    return datetime.now(PKT_OFFSET)


def format_pk_temporal_context() -> str:
    """Format current PKT time for LLM temporal grounding."""
    return pk_now().strftime("Current Date: %Y-%m-%d, Day: %A, Time: %I:%M %p PKT")


def format_transcript(messages: Iterable[BaseMessage]) -> str:
    """Format LangChain messages as a readable Patient/Clinician transcript."""
    return "\n".join(
        f"{'Patient' if m.type == 'human' else 'Clinician'}: {m.content}" for m in messages
    )

