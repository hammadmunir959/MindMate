"""Phase 2 & 3 TDD tests: DSM-5-TR catalog, codes, ledger, quote guard, trace, and DMN decision tables."""

from pathlib import Path

from app.agents.decision_engine import (
    decide_next_module,
    evaluate_gad_screen,
    evaluate_interview_completeness,
    evaluate_mdd_screen,
    evaluate_module_completeness,
    evaluate_risk_tier,
    plan_next_question,
)
from app.agents.ledger import (
    append_trace_record,
    compute_inputs_digest,
    load_catalog,
    lookup_icd10_code,
    upsert_ledger_entry,
    validate_quote_in_text,
)
from app.models.patient import AssessmentSession


def _positive_mdd_ledger() -> dict:
    ledger = {}
    for cid in [
        "MDD.A.1", "MDD.A.2", "MDD.A.4", "MDD.A.6", "MDD.A.8",
        "MDD.DUR", "MDD.B", "MDD.C", "MDD.D", "MDD.E",
    ]:
        ledger[cid] = {"criterion_id": cid, "status": "met", "strength": "explicit"}
    return ledger


# ---------------------------------------------------------------------------
# Phase 2: Catalog lint & codes lookup
# ---------------------------------------------------------------------------

def test_catalog_lint_unique_ids_and_mdd_criteria_d_e():
    cat = load_catalog()
    assert "catalog_version" in cat
    seen_ids: set[str] = set()
    for disorder, info in cat["disorders"].items():
        for c in info["criteria"]:
            cid = c["id"]
            assert cid not in seen_ids, f"Duplicate criterion id {cid}"
            seen_ids.add(cid)
            assert c.get("kind") and c.get("label")

    mdd_ids = {c["id"] for c in cat["disorders"]["MDD"]["criteria"]}
    # D22-06: Criterion D and E MUST be present
    assert "MDD.D" in mdd_ids
    assert "MDD.E" in mdd_ids


def test_codes_lookup_returns_deterministic_code_or_none():
    assert lookup_icd10_code("MDD") == "F32.9"
    assert lookup_icd10_code("GAD") == "F41.1"
    assert lookup_icd10_code("UNKNOWN_DISORDER") is None


def test_ledger_substring_quote_guard_and_inferred_rule():
    patient_text = "I have been feeling empty and tired every day."
    assert validate_quote_in_text("feeling empty and tired", patient_text) is True
    assert validate_quote_in_text("hallucinated quote not said", patient_text) is False

    # Valid explicit quote attaches
    ledger = upsert_ledger_entry(
        {},
        criterion_id="MDD.A.1",
        status="met",
        strength="explicit",
        updated_by="extractor@v1",
        turn=2,
        quote="feeling empty and tired",
        patient_text=patient_text,
    )
    assert ledger["MDD.A.1"]["status"] == "met"
    assert len(ledger["MDD.A.1"]["evidence"]) == 1

    # Fabricated quote is dropped
    ledger = upsert_ledger_entry(
        ledger,
        criterion_id="MDD.A.6",
        status="met",
        strength="explicit",
        updated_by="extractor@v1",
        turn=2,
        quote="not in message at all",
        patient_text=patient_text,
    )
    assert ledger["MDD.A.6"].get("evidence", []) == []

    # Extractor cannot mark 'met' from 'inferred' strength
    ledger = upsert_ledger_entry(
        ledger,
        criterion_id="MDD.A.7",
        status="met",
        strength="inferred",
        updated_by="extractor@v1",
    )
    assert ledger["MDD.A.7"]["status"] == "uncertain"

    # Specialist override IS allowed
    ledger = upsert_ledger_entry(
        ledger,
        criterion_id="MDD.A.7",
        status="met",
        strength="inferred",
        updated_by="specialist:abc-123",
    )
    assert ledger["MDD.A.7"]["status"] == "met"


def test_decision_trace_is_replayable_and_persisted(db_session, make_patient):
    inputs = {"mdd_core_met": True, "mania_screen": "not_assessed"}
    digest1 = compute_inputs_digest(inputs)
    digest2 = compute_inputs_digest(dict(reversed(list(inputs.items()))))
    assert digest1 == digest2

    trace = append_trace_record(
        None,
        turn=3,
        decision="DM-2",
        table="routing",
        table_version="2026.1",
        rule_id="R-04",
        inputs=inputs,
        output={"next_module": "BIPOLAR_SCREEN"},
        alternatives_blocked=["MDD"],
        llm_involved=False,
    )
    assert len(trace) == 1
    assert trace[0]["inputs_digest"] == digest1

    patient = make_patient()
    sess = AssessmentSession(
        patient_id=patient.id,
        session_id="sess_phase2_trace",
        evidence_ledger={"MDD.A.1": {"status": "met"}},
        decision_trace=trace,
        engine_meta={"catalog_version": "dsm5tr-2025.09/mindmate-0.1"},
    )
    db_session.add(sess)
    db_session.commit()
    db_session.refresh(sess)
    assert sess.evidence_ledger["MDD.A.1"]["status"] == "met"
    assert sess.decision_trace[0]["rule_id"] == "R-04"


def test_mdd_prompt_contains_criteria_d_and_e_and_no_scid_claim():
    text = Path("app/agents/prompts/mdd_prompt.md").read_text(encoding="utf-8")
    assert "Criterion D" in text
    assert "Criterion E" in text
    assert "SCID-5-CV" not in text


# ---------------------------------------------------------------------------
# Phase 3: DMN-style decision tables
# ---------------------------------------------------------------------------

def test_dm1_classifier_is_raise_only():
    assert evaluate_risk_tier("high", "none") == ("high", "DM1-KEEP-HIGH")
    assert evaluate_risk_tier("watch", "elevated") == ("elevated", "DM1-RAISE-ELEVATED")
    assert evaluate_risk_tier("acute", "watch") == ("acute", "DM1-KEEP-ACUTE")


def test_dm2_routing_priority_hierarchy():
    # Risk always wins
    assert decide_next_module({}, risk_tier="acute")[0] == "RISK"
    # Core mood without psychosis/mania screen routes to rule-outs first
    ledger = {"MDD.A.1": {"status": "met"}}
    assert decide_next_module(ledger)[0] == "PSYCHOSIS_SCREEN"
    ledger["PSY.S.1"] = {"status": "not_met"}
    ledger["PSY.S.2"] = {"status": "not_met"}
    assert decide_next_module(ledger)[0] == "BIPOLAR_SCREEN"
    ledger["BIP.S.1"] = {"status": "not_met"}
    assert decide_next_module(ledger)[0] == "MDD"


def test_dm5_mdd_screen_rules_and_mania_suppression():
    # Full positive
    assert evaluate_mdd_screen(_positive_mdd_ledger()) == ("screen_positive", "M-2")

    # Mania positive suppresses MDD
    bip = _positive_mdd_ledger()
    bip["MDD.E"]["status"] = "not_met"
    assert evaluate_mdd_screen(bip) == ("suppressed: see BIPOLAR", "M-4")

    # Mania unresolved -> insufficient_evidence
    unres = _positive_mdd_ledger()
    unres["MDD.E"]["status"] = "not_assessed"
    assert evaluate_mdd_screen(unres) == ("insufficient_evidence", "M-3")

    # Substance/medical unclear -> insufficient_evidence
    med = _positive_mdd_ledger()
    med["MDD.C"]["status"] = "uncertain"
    assert evaluate_mdd_screen(med) == ("insufficient_evidence", "M-5")

    # Short duration -> subthreshold
    short = _positive_mdd_ledger()
    short["MDD.DUR"]["status"] = "not_met"
    assert evaluate_mdd_screen(short) == ("subthreshold", "M-7")

    # 3 symptoms -> subthreshold
    sub = {"MDD.A.1": {"status": "met"}, "MDD.A.2": {"status": "met"}, "MDD.A.4": {"status": "met"}}
    assert evaluate_mdd_screen(sub) == ("subthreshold", "M-6")

    # No core -> not_met
    assert evaluate_mdd_screen({"MDD.A.1": {"status": "not_met"}, "MDD.A.2": {"status": "not_met"}})[0] == "not_met"


def test_dm5_gad_age_aware_threshold():
    ledger = {
        "GAD.A": {"status": "met"},
        "GAD.B": {"status": "met"},
        "GAD.DUR": {"status": "met"},
        "GAD.D": {"status": "met"},
        "GAD.C.1": {"status": "met"},
    }
    assert evaluate_gad_screen(ledger, age_band="adult")[0] == "subthreshold"
    assert evaluate_gad_screen(ledger, age_band="adolescent")[0] == "screen_positive"


def test_question_planner_and_completeness():
    item = plan_next_question("MDD", {})
    assert item is not None and item["criterion_id"] == "MDD.A.1"
    done, missing = evaluate_module_completeness("MDD", {"MDD.A.1": {"status": "met"}})
    assert done is False and "MDD.A.2" in missing
    complete, rule = evaluate_interview_completeness(
        risk_tier="none",
        turn_count=25,
        max_turns=25,
        triggered_modules=["MDD"],
        ledger={},
    )
    assert complete is True and rule == "DM4-MAX-TURNS"

