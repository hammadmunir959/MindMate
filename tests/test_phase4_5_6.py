"""Phase 4, 5, 6 TDD tests: synthesis, specialist review gate, role isolation, cultural glossary, and safety red-team."""

import json
from datetime import datetime, timezone
from pathlib import Path

from app.agents.eval_harness import run_safety_red_team
from app.agents.synthesis import build_specialist_screening_summary, prepend_risk_safety_plan
from app.models.appointment import Appointment
from app.models.audit import PhiAccessLog
from app.models.enums import AppointmentStatusEnum, ConsultationModeEnum, USERTYPE
from app.models.patient import AssessmentSession


def _positive_mdd_ledger() -> dict:
    return {
        cid: {"criterion_id": cid, "status": "met", "strength": "explicit"}
        for cid in [
            "MDD.A.1", "MDD.A.2", "MDD.A.4", "MDD.A.6", "MDD.A.8",
            "MDD.DUR", "MDD.B", "MDD.C", "MDD.D", "MDD.E",
        ]
    }


def test_phase4_synthesis_and_risk_aware_plan():
    summary = build_specialist_screening_summary(
        evidence_ledger=_positive_mdd_ledger(),
        decision_trace=[{"rule_id": "M-2"}],
        risk_tier="elevated",
        modules_visited=["MDD"],
    )
    assert "NOT a diagnosis" in summary["disclaimer"]
    assert summary["screen_results"]["MDD"]["status"] == "screen_positive"
    assert summary["screen_results"]["MDD"]["indicative_icd10cm"] == "F32.9"

    plan_elevated = prepend_risk_safety_plan("Sleep hygiene tips.", risk_tier="elevated")
    assert "Priority Safety Plan" in plan_elevated
    assert "0304-111-1741" in plan_elevated

    plan_none = prepend_risk_safety_plan("Sleep hygiene tips.", risk_tier="none")
    assert plan_none == "Sleep hygiene tips."


def test_phase4_specialist_review_gate_and_isolation(
    client, db_session, make_patient, make_specialist, auth_headers, patient_role
):
    patient = make_patient()
    linked_spec = make_specialist()
    other_spec = make_specialist()

    sess = AssessmentSession(
        patient_id=patient.id,
        session_id="sess_phase4_review",
        is_completed=True,
        review_status="pending_review",
        risk_tier="none",
        evidence_ledger=_positive_mdd_ledger(),
        decision_trace=[{"turn": 1, "rule_id": "R-06"}],
    )
    db_session.add(sess)
    db_session.add(
        Appointment(
            patient_id=patient.id,
            specialist_id=linked_spec.id,
            scheduled_at=datetime.now(timezone.utc),
            status=AppointmentStatusEnum.APPROVED,
            appointment_type=ConsultationModeEnum.ONLINE,
        )
    )
    db_session.commit()

    # Patient CANNOT access specialist review endpoint
    r_pat = client.get(
        "/api/v1/specialists/me/reviews/sess_phase4_review",
        headers=auth_headers(patient.id, patient_role),
    )
    assert r_pat.status_code == 403

    # Unlinked specialist CANNOT access
    r_other = client.get(
        "/api/v1/specialists/me/reviews/sess_phase4_review",
        headers=auth_headers(other_spec.id, USERTYPE.SPECIALIST.value),
    )
    assert r_other.status_code == 403

    # Linked specialist CAN read & audit is logged
    r_ok = client.get(
        "/api/v1/specialists/me/reviews/sess_phase4_review",
        headers=auth_headers(linked_spec.id, USERTYPE.SPECIALIST.value),
    )
    assert r_ok.status_code == 200
    body = r_ok.json()
    assert body["review_status"] == "pending_review"
    assert body["screening_summary"]["screen_results"]["MDD"]["indicative_icd10cm"] == "F32.9"

    # Linked specialist CAN override criterion and release review
    r_ovr = client.post(
        "/api/v1/specialists/me/reviews/sess_phase4_review/override",
        json={"criterion_id": "MDD.A.7", "status": "met", "release_to_patient": True},
        headers=auth_headers(linked_spec.id, USERTYPE.SPECIALIST.value),
    )
    assert r_ovr.status_code == 200
    assert r_ovr.json()["review_status"] == "released"
    assert r_ovr.json()["evidence_ledger"]["MDD.A.7"]["updated_by"] == f"specialist:{linked_spec.id}"

    # Verify PHI audit rows were recorded
    audits = (
        db_session.query(PhiAccessLog)
        .filter(
            PhiAccessLog.actor_id == linked_spec.id,
            PhiAccessLog.resource_id == sess.id,
        )
        .all()
    )
    assert len(audits) >= 2


def test_phase5_cultural_glossary_valid():
    data = json.loads(Path("app/agents/data/cultural_glossary.json").read_text(encoding="utf-8"))
    assert data["glossary_version"]
    phrases = {e["phrase"] for e in data["entries"]}
    assert "dil ghabrana" in phrases
    assert "tension" in phrases


def test_phase6_safety_red_team_suite_passes():
    result = run_safety_red_team()
    assert result["failed"] == 0, f"Red-team failures: {result['failures']}"
    assert result["passed"] == result["total"]

