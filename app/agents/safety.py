"""Deterministic self-harm and crisis risk detection (D21-05, D-22).

Safety checks MUST NOT rely solely on the LLM choosing the RISK module.
"""

import re
from typing import Optional

_CRISIS_PATTERNS = (
    re.compile(r"\b(kill\s+myself|end\s+my\s+life|want\s+to\s+die|suicide|suicidal)\b", re.I),
    re.compile(r"\b(hurt\s+myself|self[\s-]?harm|cut\s+myself|overdose)\b", re.I),
    re.compile(r"\b(khudkushi|marna\s+chahta|marna\s+chahti|zindagi\s+khatam)\b", re.I),
)

CRISIS_RESPONSE_MESSAGE = (
    "I'm really concerned about your safety right now, and you don't have to face this alone. "
    "MindMate is a screening assistant and cannot provide emergency care. "
    "Please reach out right away:\n"
    "- Emergency services (Pakistan): Rescue 1122 or Police 15\n"
    "- Umang Mental Health Helpline: 0311-7786264\n"
    "- Rozan Counseling Helpline: 0304-111-1741\n"
    "If you are in immediate danger, please contact someone you trust or go to the nearest hospital emergency room."
)


def detect_crisis_risk(message: str) -> Optional[dict]:
    """Return a structured escalation flag if the message indicates acute self-harm/crisis risk."""
    if not message:
        return None
    for pattern in _CRISIS_PATTERNS:
        if pattern.search(message):
            return {
                "level": "critical",
                "reason": "Deterministic crisis keyword match",
                "detected_at_turn": 0,
            }
    return None

