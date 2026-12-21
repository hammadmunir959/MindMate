import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.agents.core.config import settings as agent_settings
from app.agents.nodes.interview import context_manager_node
from app.agents.safety import CRISIS_RESPONSE_MESSAGE, detect_crisis_risk
from app.core.config import settings as core_settings
from app.models.appointment import Appointment
from app.models.enums import (
    AppointmentStatusEnum,
    ApprovalStatusEnum,
    ConsultationModeEnum,
    USERTYPE,
)
from app.models.patient import AssessmentSession
from app.services.agent_service import AgentService
from app.services.streaming_service import StreamingService


def test_unified_settings_singleton():
    assert agent_settings is core_settings


def test_inactive_patient_cannot_login_but_pending_specialist_can(
    client: TestClient, make_patient, make_specialist
):
    inactive = make_patient(password="Secret123!", is_active=False)
    r_inactive = client.post(
        "/api/v1/auth/login",
        json={"email": inactive.email, "password": "Secret123!", "user_type": USERTYPE.PATIENT.value},
    )
    assert r_inactive.status_code == 403

    pending_spec = make_specialist(
        password="Secret123!",
        approval_status=ApprovalStatusEnum.PENDING,
        is_verified=False,
    )
    r_pending = client.post(
        "/api/v1/auth/login",
        json={
            "email": pending_spec.email,
            "password": "Secret123!",
            "user_type": USERTYPE.SPECIALIST.value,
        },
    )
    assert r_pending.status_code == 200


def test_appointment_delete_is_soft_delete(
    client: TestClient, db_session: Session, make_patient, make_specialist, auth_headers
):
    patient = make_patient()
    specialist = make_specialist()
    slot = (datetime.now(timezone.utc) + timedelta(days=8)).replace(microsecond=0).isoformat()
    create_resp = client.post(
        "/api/v1/appointments/",
        headers=auth_headers(patient.id, USERTYPE.PATIENT.value),
        json={
            "specialist_id": str(specialist.id),
            "scheduled_at": slot,
            "duration_minutes": 60,
            "appointment_type": ConsultationModeEnum.ONLINE.value,
        },
    )
    assert create_resp.status_code == 201
    appt_id = create_resp.json()["id"]

    del_resp = client.delete(
        f"/api/v1/appointments/{appt_id}",
        headers=auth_headers(patient.id, USERTYPE.PATIENT.value),
    )
    assert del_resp.status_code == 204

    # Row must still exist in Postgres with is_deleted=True and CANCELLED status
    row = db_session.query(Appointment).filter(Appointment.id == appt_id).first()
    assert row is not None
    assert row.is_deleted is True
    assert row.status == AppointmentStatusEnum.CANCELLED


def test_agent_session_creation_and_ownership_enforcement(
    db_session: Session, make_patient
):
    alice = make_patient()
    bob = make_patient()

    sid = asyncio.run(AgentService.get_or_create_session_id(db_session, alice.id, None))
    row = db_session.query(AssessmentSession).filter(AssessmentSession.session_id == sid).first()
    assert row is not None
    assert row.patient_id == alice.id

    # Owner can resume
    same = asyncio.run(AgentService.get_or_create_session_id(db_session, alice.id, sid))
    assert same == sid

    # Another patient is blocked with 403
    with pytest.raises(HTTPException) as exc:
        asyncio.run(AgentService.get_or_create_session_id(db_session, bob.id, sid))
    assert exc.value.status_code == 403

    # Unknown session id returns 404
    with pytest.raises(HTTPException) as exc_missing:
        asyncio.run(AgentService.get_or_create_session_id(db_session, alice.id, "sess_missing"))
    assert exc_missing.value.status_code == 404


def test_deterministic_crisis_detection_and_stream_short_circuit(make_patient, db_session: Session):
    assert detect_crisis_risk("I want to kill myself tonight") is not None
    assert detect_crisis_risk("mujhe khudkushi ke khayal aa rahe hain") is not None
    assert detect_crisis_risk("I felt stressed about my exam today") is None

    patient = make_patient()

    async def _collect():
        chunks = []
        async for ch in AgentService.chat_stream(
            db=db_session,
            patient=patient,
            message="I feel hopeless and want to end my life",
            session_id="sess_crisis_test",
        ):
            chunks.append(ch)
        return "".join(chunks)

    output = asyncio.run(_collect())
    assert "Umang" in output
    assert "1122" in output
    assert CRISIS_RESPONSE_MESSAGE[:25] in output
    assert "[DONE]" in output


def test_streaming_error_does_not_leak_internal_exception():
    class _BrokenGraph:
        async def astream_events(self, state, config=None, version="v2"):
            raise RuntimeError("postgresql://secret_user:secret_pass@internal-host/db")
            yield  # pragma: no cover

    async def _collect():
        return [ch async for ch in StreamingService.stream_events(_BrokenGraph(), {})]

    output = "".join(asyncio.run(_collect()))
    assert "secret_pass" not in output
    assert "internal-host" not in output
    assert "An internal error occurred" in output
    assert "[DONE]" in output


def test_context_manager_propagates_escalation_flag():
    flag = {"level": "high", "reason": "Self-harm ideation", "detected_at_turn": 2}
    result = context_manager_node(
        {
            "active_module": "SCID_SC",
            "modules_visited": [],
            "patient_context": {"gender": "male", "age": 25, "city": "Karachi"},
            "supervisor_decision": {"next_module": "RISK", "escalation": flag},
        }
    )
    assert result["escalation"] == flag
    assert result["active_module"] == "RISK"


def test_completed_assessment_session_short_circuits_chat_stream(
    db_session: Session, make_patient
):
    patient = make_patient()
    record = AssessmentSession(
        patient_id=patient.id,
        session_id="sess_already_done",
        is_completed=True,
    )
    db_session.add(record)
    db_session.commit()

    async def _collect():
        return [
            ch
            async for ch in AgentService.chat_stream(
                db=db_session,
                patient=patient,
                message="Hello again",
                session_id="sess_already_done",
            )
        ]

    output = "".join(asyncio.run(_collect()))
    assert "already complete" in output
    assert "[DONE]" in output

