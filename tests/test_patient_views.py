from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.appointment import Appointment
from app.models.enums import AppointmentStatusEnum, ConsultationModeEnum, USERTYPE


def test_patient_can_view_own_full_profile(client: TestClient, make_patient, auth_headers):
    patient = make_patient()
    headers = auth_headers(patient.id, USERTYPE.PATIENT.value)

    resp = client.get("/api/v1/patients/me", headers=headers)

    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == str(patient.id)
    assert body["email"] == patient.email
    assert body["phone"] == patient.phone
    assert body["date_of_birth"] == str(patient.date_of_birth)


def test_patient_cannot_view_other_patient(client: TestClient, make_patient, auth_headers):
    alice = make_patient(first_name="Alice")
    bob = make_patient(first_name="Bob")

    resp = client.get(
        f"/api/v1/patients/{bob.id}",
        headers=auth_headers(alice.id, USERTYPE.PATIENT.value),
    )

    assert resp.status_code == 403


def test_unassociated_specialist_cannot_view_patient(
    client: TestClient, make_patient, make_specialist, auth_headers
):
    patient = make_patient()
    specialist = make_specialist()

    resp = client.get(
        f"/api/v1/patients/{patient.id}",
        headers=auth_headers(specialist.id, USERTYPE.SPECIALIST.value),
    )

    assert resp.status_code == 403


def test_associated_specialist_gets_limited_view_only(
    client: TestClient, db_session: Session, make_patient, make_specialist, auth_headers
):
    patient = make_patient()
    specialist = make_specialist()
    appt = Appointment(
        patient_id=patient.id,
        specialist_id=specialist.id,
        scheduled_at=datetime.now(timezone.utc) + timedelta(days=2),
        duration_minutes=60,
        status=AppointmentStatusEnum.APPROVED,
        appointment_type=ConsultationModeEnum.ONLINE,
    )
    db_session.add(appt)
    db_session.commit()

    resp = client.get(
        f"/api/v1/patients/{patient.id}",
        headers=auth_headers(specialist.id, USERTYPE.SPECIALIST.value),
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == str(patient.id)
    assert "email" not in body
    assert "phone" not in body
    assert "date_of_birth" not in body


def test_admin_can_view_full_patient_profile(
    client: TestClient, make_patient, make_admin, auth_headers
):
    patient = make_patient()
    admin = make_admin()

    resp = client.get(
        f"/api/v1/patients/{patient.id}",
        headers=auth_headers(admin.id, USERTYPE.ADMIN.value),
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["email"] == patient.email
    assert body["date_of_birth"] == str(patient.date_of_birth)

