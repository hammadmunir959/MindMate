"""Deterministic DMN-style decision tables for MindMate screening engine (Phase 3).

Tables:
- DM-1: Risk tier (UNIQUE; LLM classifier input is raise-only)
- DM-2: Next module routing (PRIORITY: risk > psychosis/mania rule-out > endorsed domain)
- DM-3: Module completeness
- DM-4: Interview completeness
- DM-5: Disorder screen evaluation (MDD, GAD, PTSD)
- Question planner: deterministic next unassessed criterion ID

Every rule decision returns both the result and a rule_id for the decision trace.
Note: Clinical thresholds require sign-off by a licensed clinical owner (P-14, P-18).
"""

from __future__ import annotations

from typing import Any, Literal, Optional

from app.agents.ledger import load_catalog

TABLE_VERSION = "2026.1"

RiskTier = Literal["none", "watch", "elevated", "high", "acute"]
_RISK_ORDER: dict[str, int] = {
    "none": 0,
    "watch": 1,
    "elevated": 2,
    "high": 3,
    "acute": 4,
}


def _status(ledger: dict[str, dict[str, Any]], cid: str) -> str:
    return (ledger.get(cid) or {}).get("status", "not_assessed")


# ---------------------------------------------------------------------------
# DM-1: Risk tier (raise-only classifier merge)
# ---------------------------------------------------------------------------

def evaluate_risk_tier(
    deterministic_tier: RiskTier,
    classifier_tier: Optional[RiskTier] = None,
) -> tuple[RiskTier, str]:
    """Combine deterministic and classifier risk tiers. Classifier may ONLY raise the tier."""
    det_rank = _RISK_ORDER.get(deterministic_tier, 0)
    if classifier_tier is None:
        return deterministic_tier, f"DM1-DET-{deterministic_tier.upper()}"
    cls_rank = _RISK_ORDER.get(classifier_tier, 0)
    if cls_rank > det_rank:
        return classifier_tier, f"DM1-RAISE-{classifier_tier.upper()}"
    return deterministic_tier, f"DM1-KEEP-{deterministic_tier.upper()}"


# ---------------------------------------------------------------------------
# DM-2: Next module routing (PRIORITY policy)
# ---------------------------------------------------------------------------

def decide_next_module(
    ledger: dict[str, dict[str, Any]],
    *,
    risk_tier: RiskTier = "none",
    endorsed_domains: Optional[list[str]] = None,
    modules_completed: Optional[set[str]] = None,
) -> tuple[str, str]:
    """Choose next module deterministically using clinical hierarchy."""
    completed = modules_completed or set()
    domains = endorsed_domains or []

    # R-01: acute/high risk overrides everything
    if risk_tier in {"acute", "high"}:
        return "RISK", "R-01"
    # R-02: elevated risk assessed before resuming
    if risk_tier == "elevated" and "RISK" not in completed:
        return "RISK", "R-02"

    # R-03: psychosis screen if triggered or unassessed with mood symptoms
    mdd_core_met = _status(ledger, "MDD.A.1") == "met" or _status(ledger, "MDD.A.2") == "met"
    psy_assessed = _status(ledger, "PSY.S.1") != "not_assessed" and _status(ledger, "PSY.S.2") != "not_assessed"
    if mdd_core_met and not psy_assessed and "PSYCHOSIS_SCREEN" not in completed:
        return "PSYCHOSIS_SCREEN", "R-03"

    # R-04: mania/hypomania rule-out before unipolar depression
    mania_status = _status(ledger, "BIP.S.1")
    if mdd_core_met and mania_status == "not_assessed" and "BIPOLAR_SCREEN" not in completed:
        return "BIPOLAR_SCREEN", "R-04"

    # R-05: endorsed mania routes to specialist flag (do not treat as MDD)
    if mania_status == "met" and "BIPOLAR_SCREEN" not in completed:
        return "BIPOLAR_SCREEN", "R-05"

    # R-06: MDD if core endorsed
    if mdd_core_met and "MDD" not in completed:
        return "MDD", "R-06"

    # R-07: remaining implemented domains in order
    for dom in domains:
        if dom in {"GAD", "PTSD", "MDD"} and dom not in completed:
            return dom, f"R-07-{dom}"

    return "COMPLETE", "R-08"


# ---------------------------------------------------------------------------
# DM-3 & DM-4: Module and interview completeness
# ---------------------------------------------------------------------------

def evaluate_module_completeness(
    module: str,
    ledger: dict[str, dict[str, Any]],
) -> tuple[bool, list[str]]:
    """Return (is_complete, missing_criterion_ids) for a catalog module."""
    disorders = load_catalog().get("disorders", {})
    info = disorders.get(module)
    if not info:
        return True, []
    missing = [
        c["id"]
        for c in info["criteria"]
        if _status(ledger, c["id"]) == "not_assessed"
    ]
    return len(missing) == 0, missing


def evaluate_interview_completeness(
    *,
    risk_tier: RiskTier,
    turn_count: int,
    max_turns: int,
    triggered_modules: list[str],
    ledger: dict[str, dict[str, Any]],
) -> tuple[bool, str]:
    """FIRST-hit completeness check."""
    if risk_tier in {"acute", "high"}:
        return True, "DM4-RISK-HOLD"
    if turn_count >= max_turns:
        return True, "DM4-MAX-TURNS"
    if not triggered_modules:
        return False, "DM4-NO-MODULES"
    all_done = all(evaluate_module_completeness(m, ledger)[0] for m in triggered_modules)
    if all_done:
        return True, "DM4-ALL-COMPLETE"
    return False, "DM4-IN-PROGRESS"


# ---------------------------------------------------------------------------
# DM-5: Disorder screen evaluation (MDD, GAD)
# ---------------------------------------------------------------------------

def evaluate_mdd_screen(ledger: dict[str, dict[str, Any]]) -> tuple[str, str]:
    """Evaluate DSM-5-TR aligned MDD screening table (UNIQUE hit policy).

    Returns (screen_result, rule_id). Never emits a clinical diagnosis.
    Note: MDD.A.9 feeds the risk table and is NOT counted as a diagnostic shortcut.
    """
    a1 = _status(ledger, "MDD.A.1")
    a2 = _status(ledger, "MDD.A.2")
    core_met = a1 == "met" or a2 == "met"
    core_not_assessed = a1 == "not_assessed" and a2 == "not_assessed"

    if not core_met:
        if core_not_assessed:
            return "insufficient_evidence", "M-1a"
        return "not_met", "M-1b"

    # Count met A1..A9
    a_met_count = sum(1 for i in range(1, 10) if _status(ledger, f"MDD.A.{i}") == "met")
    dur = _status(ledger, "MDD.DUR")
    imp = _status(ledger, "MDD.B")
    excl_c = _status(ledger, "MDD.C")  # met == NOT due to substance/medical
    excl_d = _status(ledger, "MDD.D")  # met == NOT better explained by psychosis
    excl_e = _status(ledger, "MDD.E")  # met == NO lifetime mania/hypomania

    # Subthreshold checks
    if a_met_count < 5:
        return ("subthreshold", "M-6") if a_met_count >= 3 else ("not_met", "M-6b")
    if dur == "not_met":
        return "subthreshold", "M-7"

    # Exclusion hierarchy (Criterion E mania check first!)
    if excl_e == "not_met" or _status(ledger, "BIP.S.1") == "met":
        return "suppressed: see BIPOLAR", "M-4"
    if excl_e in {"not_assessed", "uncertain"}:
        return "insufficient_evidence", "M-3"
    if excl_c in {"not_assessed", "uncertain", "not_met"}:
        return "insufficient_evidence", "M-5"
    if excl_d in {"not_assessed", "uncertain", "not_met"}:
        return "insufficient_evidence", "M-5d"

    if dur == "met" and imp == "met":
        return "screen_positive", "M-2"

    return "insufficient_evidence", "M-8"


def evaluate_gad_screen(
    ledger: dict[str, dict[str, Any]],
    *,
    age_band: str = "adult",
) -> tuple[str, str]:
    """Evaluate age-aware GAD screening table (3+ associated for adults, 1+ for youth)."""
    if _status(ledger, "GAD.A") != "met":
        return ("insufficient_evidence", "G-1a") if _status(ledger, "GAD.A") == "not_assessed" else ("not_met", "G-1b")
    assoc_met = sum(1 for i in range(1, 7) if _status(ledger, f"GAD.C.{i}") == "met")
    needed = 1 if age_band in {"child", "adolescent"} else 3
    if assoc_met < needed:
        return "subthreshold", "G-3"
    if _status(ledger, "GAD.DUR") != "met":
        return "subthreshold", "G-4"
    if _status(ledger, "GAD.B") == "met" and _status(ledger, "GAD.D") == "met":
        return "screen_positive", "G-2"
    return "insufficient_evidence", "G-5"


# ---------------------------------------------------------------------------
# Deterministic Question Planner
# ---------------------------------------------------------------------------

def plan_next_question(module: str, ledger: dict[str, dict[str, Any]]) -> Optional[dict[str, str]]:
    """Return the next unassessed criterion item {criterion_id, kind, label} for the module."""
    info = load_catalog().get("disorders", {}).get(module)
    if not info:
        return None
    for criterion in info["criteria"]:
        if _status(ledger, criterion["id"]) == "not_assessed":
            return {
                "criterion_id": criterion["id"],
                "kind": criterion["kind"],
                "label": criterion["label"],
            }
    return None

