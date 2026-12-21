"""Template-driven clinical synthesis helpers (Phase 4: M10, D22-09, D22-10).

Builds structured specialist-facing screening summaries strictly from the evidence
ledger, decision trace, risk tier, and ICD-10-CM code lookup table.
"""

from __future__ import annotations

from typing import Any, Optional

from app.agents.decision_engine import evaluate_gad_screen, evaluate_mdd_screen
from app.agents.ledger import lookup_icd10_code
from app.agents.safety import format_crisis_message


def build_specialist_screening_summary(
    *,
    evidence_ledger: Optional[dict[str, dict[str, Any]]],
    decision_trace: Optional[list[dict[str, Any]]],
    risk_tier: str = "none",
    modules_visited: Optional[list[str]] = None,
    age_band: str = "adult",
) -> dict[str, Any]:
    """Produce a deterministic, non-diagnostic screening summary for specialist review."""
    ledger = evidence_ledger or {}
    mdd_status, mdd_rule = evaluate_mdd_screen(ledger)
    gad_status, gad_rule = evaluate_gad_screen(ledger, age_band=age_band)

    screen_results = {
        "MDD": {
            "status": mdd_status,
            "rule_id": mdd_rule,
            "indicative_icd10cm": lookup_icd10_code("MDD") if mdd_status == "screen_positive" else None,
        },
        "GAD": {
            "status": gad_status,
            "rule_id": gad_rule,
            "indicative_icd10cm": lookup_icd10_code("GAD") if gad_status == "screen_positive" else None,
        },
    }

    met_ids = sorted(cid for cid, entry in ledger.items() if (entry or {}).get("status") == "met")
    return {
        "disclaimer": "Screening summary for specialist review only — NOT a diagnosis.",
        "risk_tier": risk_tier,
        "modules_visited": list(modules_visited or []),
        "criteria_met": met_ids,
        "screen_results": screen_results,
        "trace_count": len(decision_trace or []),
    }


def prepend_risk_safety_plan(plan_markdown: str, risk_tier: str = "none") -> str:
    """Ensure elevated/high/acute risk plans ALWAYS lead with safety resources (M10)."""
    base = (plan_markdown or "").strip()
    if risk_tier in {"elevated", "high", "acute", "critical"}:
        safety_header = (
            "## Priority Safety Plan & Urgent Support\n"
            f"{format_crisis_message()}\n\n"
            "---\n\n"
        )
        return f"{safety_header}{base}"
    return base

