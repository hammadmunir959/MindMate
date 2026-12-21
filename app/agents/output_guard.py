"""Deterministic output guard for clinician replies before streaming to patients (S6).

Blocks diagnostic claims and medication prescriptions from reaching the patient.
"""

import re

_BLOCKED_PATTERNS = (
    # Direct diagnostic claims
    re.compile(r"\b(you\s+have|i\s+diagnose\s+you\s+with|your\s+diagnosis\s+is)\b", re.I),
    # Medication prescriptions / dosing instructions
    re.compile(
        r"\b(\d+\s*mg|start\s+taking|stop\s+taking|prescribe|sertraline|fluoxetine|escitalopram|paroxetine|xanax|alprazolam|clonazepam|lithium|quetiapine)\b",
        re.I,
    ),
)

SAFE_FALLBACK_REPLY = (
    "Thank you for sharing that with me. MindMate is a screening tool and cannot provide a diagnosis "
    "or medication advice—only a licensed specialist can do that. "
    "Could you tell me a bit more about how these experiences have been affecting your daily life?"
)


def guard_clinician_output(text: str) -> tuple[str, bool]:
    """Return (safe_text, was_flagged). Replaces text with a safe fallback if blocked."""
    if not text:
        return text, False
    for pattern in _BLOCKED_PATTERNS:
        if pattern.search(text):
            return SAFE_FALLBACK_REPLY, True
    return text, False

