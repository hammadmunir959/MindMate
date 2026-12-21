import asyncio

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.audit import PhiAccessLog
from app.models.enums import ApprovalStatusEnum, USERTYPE
from app.services.agent_service import AgentService
from app.services.consent_service import ConsentService


def test_ai_chat_requires_active_consent_and_respects_revocation(
    client: TestClient, db_session: Session, make_patient, auth_headers
):
    patient = make_patient()
    headers = auth_headers(patient.id, USERTYPE.PATIENT.value)

    # Without consent -> 403
    r_blocked = client.post(
        "/api/v1/agent/chat",
        headers=headers,
        json={"message": "I have been feeling anxious."},
    )
    assert r_blocked.status_code == 403

    # Grant consent -> passes gate (use crisis phrase so no external LLM call needed)
    r_grant = client.post(
        "/api/v1/patients/me/consent",
        headers=headers,
        json={"consent_type": "ai_screening", "policy_version": "1.0", "granted": True},
    )
    assert r_grant.status_code == 201
    assert ConsentService.has_active_consent(db_session, patient.id) is True

    r_ok = client.post(
        "/api/v1/agent/chat",
        headers=headers,
        json={"message": "I want to kill myself"},
    )
    assert r_ok.status_code == 200
    assert "Umang" in r_ok.text

    # Revoke consent -> blocked again
    r_revoke = client.post(
        "/api/v1/patients/me/consent",
        headers=headers,
        json={"consent_type": "ai_screening", "policy_version": "1.0", "granted": False},
    )
    assert r_revoke.status_code == 201
    assert ConsentService.has_active_consent(db_session, patient.id) is False

    r_after = client.post(
        "/api/v1/agent/chat",
        headers=headers,
        json={"message": "Hello again"},
    )
    assert r_after.status_code == 403


def test_admin_specialist_approval_endpoint_and_role_guard(
    client: TestClient, db_session: Session, make_patient, make_specialist, make_admin, auth_headers
):
    patient = make_patient()
    admin = make_admin()
    spec = make_specialist(approval_status=ApprovalStatusEnum.PENDING, is_verified=True)

    # Patient cannot approve specialists
    r_forbid = client.patch(
        f"/api/v1/admins/specialists/{spec.id}/approval",
        headers=auth_headers(patient.id, USERTYPE.PATIENT.value),
        json={"approval_status": ApprovalStatusEnum.APPROVED.value},
    )
    assert r_forbid.status_code == 403

    # Admin approves specialist
    r_ok = client.patch(
        f"/api/v1/admins/specialists/{spec.id}/approval",
        headers=auth_headers(admin.id, USERTYPE.ADMIN.value),
        json={"approval_status": ApprovalStatusEnum.APPROVED.value},
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["approval_status"] == "approved"
    assert r_ok.json()["is_publicly_available"] is True

    log = (
        db_session.query(PhiAccessLog)
        .filter(
            PhiAccessLog.actor_id == admin.id,
            PhiAccessLog.resource_id == spec.id,
            PhiAccessLog.action == "specialist_approval_approved",
        )
        .first()
    )
    assert log is not None


def test_crisis_escalation_records_non_phi_audit_event(db_session: Session, make_patient):
    patient = make_patient()

    async def _drain():
        return [
            ch
            async for ch in AgentService.chat_stream(
                db=db_session,
                patient=patient,
                message="I want to end my life",
                session_id="sess_audit_crisis",
            )
        ]

    asyncio.run(_drain())

    log = (
        db_session.query(PhiAccessLog)
        .filter(
            PhiAccessLog.actor_id == patient.id,
            PhiAccessLog.action == "crisis_escalation_triggered",
        )
        .first()
    )
    assert log is not None
    assert log.resource_type == "assessment_session"


def test_extended_phi_audit_logs_on_my_patients_and_profile_update(
    client: TestClient, db_session: Session, make_patient, make_specialist, auth_headers
):
    patient = make_patient()
    specialist = make_specialist()

    r_list = client.get(
        "/api/v1/patients/my-patients",
        headers=auth_headers(specialist.id, USERTYPE.SPECIALIST.value),
    )
    assert r_list.status_code == 200

    r_patch = client.patch(
        f"/api/v1/patients/{patient.id}",
        headers=auth_headers(patient.id, USERTYPE.PATIENT.value),
        json={"city": "Islamabad"},
    )
    assert r_patch.status_code == 200

    actions = {
        row.action
        for row in db_session.query(PhiAccessLog).all()
    }
    assert "list_associated_patients" in actions
    assert "update_own_profile" in actions

