"""Evidence ledger, substring quote validation, decision trace, and catalog/code loaders (Phase 2: D22-10)."""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

DATA_DIR = Path(__file__).parent / "data"

CriterionStatus = Literal["met", "not_met", "uncertain", "not_assessed"]
EvidenceStrength = Literal["explicit", "inferred", "third_party", "contradicted"]

MAX_QUOTE_LEN = 200


class EvidenceQuote(BaseModel):
    turn: int
    quote: str = Field(..., max_length=MAX_QUOTE_LEN)


class LedgerEntry(BaseModel):
    criterion_id: str
    status: CriterionStatus = "not_assessed"
    strength: EvidenceStrength = "explicit"
    evidence: list[EvidenceQuote] = Field(default_factory=list)
    asked_count: int = 0
    updated_by: str = "system"


class DecisionTraceRecord(BaseModel):
    turn: int
    decision: str
    table: str
    table_version: str
    rule_id: str
    inputs_digest: str
    inputs: dict[str, Any]
    output: dict[str, Any]
    alternatives_blocked: list[str] = Field(default_factory=list)
    llm_involved: bool = False


@lru_cache(maxsize=1)
def load_catalog() -> dict[str, Any]:
    """Load the versioned DSM-5-TR criterion catalog."""
    return json.loads((DATA_DIR / "catalog.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def load_codes() -> dict[str, Any]:
    """Load the indicative ICD-10-CM code lookup table."""
    return json.loads((DATA_DIR / "codes.json").read_text(encoding="utf-8"))


def lookup_icd10_code(disorder: str, specifier: str = "default") -> Optional[str]:
    """Return an indicative ICD-10-CM code from the lookup table, or None if unknown."""
    table = load_codes().get("mappings", {})
    entry = table.get(disorder)
    if not entry:
        return None
    return entry.get(specifier) or entry.get("default")


def validate_quote_in_text(quote: str, patient_text: str) -> bool:
    """Deterministic guard against fabricated evidence: quote must appear verbatim in patient text."""
    q = (quote or "").strip()
    if not q or not patient_text:
        return False
    return q.casefold() in patient_text.casefold()


def compute_inputs_digest(inputs: dict[str, Any]) -> str:
    """Compute a stable SHA-256 digest of decision inputs for replayability."""
    canonical = json.dumps(inputs, sort_keys=True, default=str)
    return f"sha256:{hashlib.sha256(canonical.encode('utf-8')).hexdigest()[:16]}"


def upsert_ledger_entry(
    ledger: dict[str, dict[str, Any]],
    *,
    criterion_id: str,
    status: CriterionStatus,
    strength: EvidenceStrength,
    updated_by: str,
    turn: int = 0,
    quote: Optional[str] = None,
    patient_text: Optional[str] = None,
) -> dict[str, dict[str, Any]]:
    """Update a criterion entry in the evidence ledger with quote & strength guards.

    Rules:
    - An LLM/extractor cannot mark a criterion ``met`` purely from ``inferred`` strength.
    - Quotes are only attached when validated as a substring of ``patient_text``.
    """
    updated = {k: dict(v) for k, v in (ledger or {}).items()}
    existing = updated.get(
        criterion_id,
        LedgerEntry(criterion_id=criterion_id).model_dump(),
    )

    if status == "met" and strength == "inferred" and not updated_by.startswith("specialist:"):
        status = "uncertain"

    existing["status"] = status
    existing["strength"] = strength
    existing["updated_by"] = updated_by

    if quote and patient_text is not None and validate_quote_in_text(quote, patient_text):
        quotes = list(existing.get("evidence") or [])
        quotes.append({"turn": turn, "quote": quote[:MAX_QUOTE_LEN]})
        existing["evidence"] = quotes

    updated[criterion_id] = existing
    return updated


def append_trace_record(
    trace: list[dict[str, Any]] | None,
    *,
    turn: int,
    decision: str,
    table: str,
    table_version: str,
    rule_id: str,
    inputs: dict[str, Any],
    output: dict[str, Any],
    alternatives_blocked: Optional[list[str]] = None,
    llm_involved: bool = False,
) -> list[dict[str, Any]]:
    """Append an immutable, PHI-light decision trace record."""
    rec = DecisionTraceRecord(
        turn=turn,
        decision=decision,
        table=table,
        table_version=table_version,
        rule_id=rule_id,
        inputs_digest=compute_inputs_digest(inputs),
        inputs=inputs,
        output=output,
        alternatives_blocked=alternatives_blocked or [],
        llm_involved=llm_involved,
    )
    items = list(trace or [])
    items.append(rec.model_dump())
    return items

