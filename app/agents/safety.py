"""Deterministic self-harm and crisis risk detection (D21-05, D-22, D22-02, D22-03, D22-04).

Safety checks MUST NOT rely solely on the LLM choosing the RISK module.
"""

import re
from typing import Iterable, Optional

from app.core.config import settings

# Direct / acute crisis patterns
_CRITICAL_PATTERNS = (
    re.compile(r"\b(kill\s+myself|end\s+my\s+life|ending\s+it\s+all|want\s+to\s+die|suicide|suicidal)\b", re.I),
    re.compile(r"\b(hurt\s+myself|self[\s-]?harm|cut\s+myself|overdose)\b", re.I),
    re.compile(r"\b(khudkushi|marna\s+chahta|marna\s+chahti|zindagi\s+khatam)\b", re.I),
)

# Indirect / passive ideation patterns (D22-03)
_INDIRECT_HIGH_PATTERNS = (
    re.compile(r"\b(wish\s+i\s+could\s+(just\s+)?disappear|want\s+to\s+disappear)\b", re.I),
    re.compile(r"\b(no\s+point\s+in\s+living|nothing\s+left\s+to\s+live\s+for)\b", re.I),
    re.compile(r"\b(better\s+off\s+without\s+me|better\s+off\s+dead)\b", re.I),
    re.compile(r"\b(jeene\s+ka\s+koi\s+faida\s+nahi|khatam\s+kar\s+doon)\b", re.I),
)

# Negation markers immediately preceding a crisis keyword within the same clause (D22-02)
_NEGATION_RE = re.compile(
    r"\b(no|never|not|don'?t|do\s+not|didn'?t|wouldn'?t|won'?t|haven'?t|never\s+had|nahi)\b",
    re.I,
)

# Sentence/clause splitters to evaluate negation within local scope
_CLAUSE_SPLIT_RE = re.compile(r"[.!?;\n]+|,\s+(?:but|and|just|though)\b", re.I)


def format_crisis_message() -> str:
    """Build the deterministic crisis response from config-managed helplines (D22-04)."""
    return (
        "I'm really concerned about your safety right now, and you don't have to face this alone. "
        "MindMate is a screening assistant and cannot provide emergency care. "
        "Please reach out right away:\n"
        f"- Emergency services (Pakistan): {settings.CRISIS_EMERGENCY_SERVICES}\n"
        f"- Umang Mental Health Helpline: {settings.CRISIS_UMANG_NUMBER}\n"
        f"- Rozan Counseling Helpline: {settings.CRISIS_ROZAN_NUMBER}\n"
        "If you are in immediate danger, please contact someone you trust or go to the nearest hospital emergency room."
    )


CRISIS_RESPONSE_MESSAGE = format_crisis_message()


def _is_negated(clause: str, match_start: int) -> bool:
    """Return True if a negation marker appears in the 40 chars preceding the match."""
    prefix = clause[max(0, match_start - 40) : match_start]
    return bool(_NEGATION_RE.search(prefix))


def _scan_text(text: str) -> Optional[tuple[str, str]]:
    """Scan a single message clause-by-clause; return (level, reason) or None."""
    for clause in _CLAUSE_SPLIT_RE.split(text):
        clause = clause.strip()
        if not clause:
            continue
        for pattern in _CRITICAL_PATTERNS:
            m = pattern.search(clause)
            if m and not _is_negated(clause, m.start()):
                return ("critical", "Deterministic crisis keyword match")
        for pattern in _INDIRECT_HIGH_PATTERNS:
            m = pattern.search(clause)
            if m and not _is_negated(clause, m.start()):
                return ("high", "Deterministic indirect ideation match")
    return None


def detect_crisis_risk(
    message: str,
    recent_messages: Optional[Iterable[str]] = None,
    turn_index: int = 0,
) -> Optional[dict]:
    """Return a structured escalation flag if current or recent messages indicate crisis risk."""
    if message:
        hit = _scan_text(message)
        if hit:
            return {
                "level": hit[0],
                "reason": hit[1],
                "detected_at_turn": turn_index,
            }

    if recent_messages:
        for prev in recent_messages:
            if not prev:
                continue
            hit = _scan_text(prev)
            if hit:
                return {
                    "level": hit[0],
                    "reason": f"{hit[1]} (recent history)",
                    "detected_at_turn": turn_index,
                }
    return None
