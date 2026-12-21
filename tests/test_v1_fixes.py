from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.enums import AppointmentStatusEnum, ConsultationModeEnum, USERTYPE
from app.schemas.agent_schemas import ChatRequest
from app.schemas.appointment import AppointmentUpdate


def test_setup_superadmin_requires_registration_key(client: TestClient, monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_REGISTRATION_KEY", "super-secret-reg-key")

    r_missing = client.post("/api/v1/admins/setup-superadmin")
    assert r_missing.status_code == 403

    r_wrong = client.post(
        "/api/v1/admins/setup-superadmin",
        headers={"X-Admin-Registration-Key": "wrong-key"},
    )
    assert r_wrong.status_code == 403


def test_patient_cannot_reschedule_or_change_duration(
    client: TestClient, make_patient, make_specialist, auth_headers
):
    patient = make_patient()
    specialist = make_specialist()
    slot = (datetime.now(timezone.utc) + timedelta(days=9)).replace(microsecond=0).isoformat()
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

    new_slot = (datetime.now(timezone.utc) + timedelta(days=10)).replace(microsecond=0).isoformat()
    r_time = client.patch(
        f"/api/v1/appointments/{appt_id}",
        headers=auth_headers(patient.id, USERTYPE.PATIENT.value),
        json={"scheduled_at": new_slot},
    )
    assert r_time.status_code == 403

    r_dur = client.patch(
        f"/api/v1/appointments/{appt_id}",
        headers=auth_headers(patient.id, USERTYPE.PATIENT.value),
        json={"duration_minutes": 30},
    )
    assert r_dur.status_code == 403


def test_meeting_link_requires_https_url():
    with pytest.raises(ValidationError):
        AppointmentUpdate(meeting_link="javascript:alert(1)")
    with pytest.raises(ValidationError):
        AppointmentUpdate(meeting_link="http://insecure.example.com/room")

    ok = AppointmentUpdate(meeting_link="https://meet.jit.si/MindMate-123")
    assert ok.meeting_link == "https://meet.jit.si/MindMate-123"


def test_appointment_status_transitions_enforced(
    client: TestClient, make_patient, make_specialist, auth_headers
):
    patient = make_patient()
    specialist = make_specialist()
    slot = (datetime.now(timezone.utc) + timedelta(days=11)).replace(microsecond=0).isoformat()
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
    spec_headers = auth_headers(specialist.id, USERTYPE.SPECIALIST.value)

    # Cannot jump PENDING -> COMPLETED directly
    r_skip = client.patch(
        f"/api/v1/appointments/{appt_id}",
        headers=spec_headers,
        json={"status": AppointmentStatusEnum.COMPLETED.value},
    )
    assert r_skip.status_code == 400

    # PENDING -> CANCELLED works
    r_cancel = client.patch(
        f"/api/v1/appointments/{appt_id}",
        headers=spec_headers,
        json={"status": AppointmentStatusEnum.CANCELLED.value},
    )
    assert r_cancel.status_code == 200

    # Cannot revert CANCELLED -> APPROVED
    r_revert = client.patch(
        f"/api/v1/appointments/{appt_id}",
        headers=spec_headers,
        json={"status": AppointmentStatusEnum.APPROVED.value},
    )
    assert r_revert.status_code == 400


def test_verify_otp_endpoint_marks_verified_and_rejects_reuse(
    client: TestClient, db_session: Session, make_specialist
):
    spec = make_specialist(is_verified=False)
    spec.verification_otp = "123456"
    spec.otp_created_at = datetime.now(timezone.utc)
    db_session.commit()

    r_bad = client.post(
        "/api/v1/auth/verify-otp",
        json={"email": spec.email, "otp": "000000", "user_type": USERTYPE.SPECIALIST.value},
    )
    assert r_bad.status_code == 400

    r_ok = client.post(
        "/api/v1/auth/verify-otp",
        json={"email": spec.email, "otp": "123456", "user_type": USERTYPE.SPECIALIST.value},
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["is_verified"] is True

    db_session.refresh(spec)
    assert spec.is_verified is True
    assert spec.verification_otp is None

    # Reuse rejected
    r_reuse = client.post(
        "/api/v1/auth/verify-otp",
        json={"email": spec.email, "otp": "123456", "user_type": USERTYPE.SPECIALIST.value},
    )
    assert r_reuse.status_code == 400


def test_verify_otp_rejects_expired_otp(
    client: TestClient, db_session: Session, make_patient
):
    patient = make_patient(is_verified=False)
    patient.verification_otp = "654321"
    patient.otp_created_at = datetime.now(timezone.utc) - timedelta(minutes=30)
    db_session.commit()

    resp = client.post(
        "/api/v1/auth/verify-otp",
        json={"email": patient.email, "otp": "654321", "user_type": USERTYPE.PATIENT.value},
    )
    assert resp.status_code == 400
    assert "expired" in resp.json()["detail"].lower()


def test_chat_request_message_length_bounds():
    with pytest.raises(ValidationError):
        ChatRequest(message="")
    with pytest.raises(ValidationError):
        ChatRequest(message="x" * 4001)
    assert ChatRequest(message="Hello").message == "Hello"

