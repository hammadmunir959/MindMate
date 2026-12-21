from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.models.enums import AppointmentStatusEnum, ConsultationModeEnum, USERTYPE


def test_patient_can_book_and_list_own_appointment(
    client: TestClient, make_patient, make_specialist, auth_headers
):
    patient = make_patient()
    specialist = make_specialist()
    slot = (datetime.now(timezone.utc) + timedelta(days=3)).replace(microsecond=0).isoformat()

    create_resp = client.post(
        "/api/v1/appointments/",
        headers=auth_headers(patient.id, USERTYPE.PATIENT.value),
        json={
            "specialist_id": str(specialist.id),
            "scheduled_at": slot,
            "duration_minutes": 60,
            "appointment_type": ConsultationModeEnum.ONLINE.value,
            "reason": "Initial screening follow-up",
        },
    )
    assert create_resp.status_code == 201
    appt = create_resp.json()
    assert appt["patient_id"] == str(patient.id)
    assert appt["status"] == AppointmentStatusEnum.PENDING.value

    list_resp = client.get(
        "/api/v1/appointments/me",
        headers=auth_headers(patient.id, USERTYPE.PATIENT.value),
    )
    assert list_resp.status_code == 200
    assert list_resp.json()["total"] == 1


def test_other_patient_cannot_access_appointment(
    client: TestClient, make_patient, make_specialist, auth_headers
):
    owner = make_patient()
    other = make_patient()
    specialist = make_specialist()
    slot = (datetime.now(timezone.utc) + timedelta(days=4)).replace(microsecond=0).isoformat()

    create_resp = client.post(
        "/api/v1/appointments/",
        headers=auth_headers(owner.id, USERTYPE.PATIENT.value),
        json={
            "specialist_id": str(specialist.id),
            "scheduled_at": slot,
            "duration_minutes": 60,
            "appointment_type": ConsultationModeEnum.ONLINE.value,
        },
    )
    assert create_resp.status_code == 201
    appt_id = create_resp.json()["id"]

    other_get = client.get(
        f"/api/v1/appointments/{appt_id}",
        headers=auth_headers(other.id, USERTYPE.PATIENT.value),
    )
    assert other_get.status_code in (403, 404)


def test_patient_cannot_approve_or_edit_notes(
    client: TestClient, make_patient, make_specialist, auth_headers
):
    patient = make_patient()
    specialist = make_specialist()
    slot = (datetime.now(timezone.utc) + timedelta(days=5)).replace(microsecond=0).isoformat()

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

    patch_approve = client.patch(
        f"/api/v1/appointments/{appt_id}",
        headers=auth_headers(patient.id, USERTYPE.PATIENT.value),
        json={"status": AppointmentStatusEnum.APPROVED.value},
    )
    assert patch_approve.status_code == 403

    patch_notes = client.patch(
        f"/api/v1/appointments/{appt_id}",
        headers=auth_headers(patient.id, USERTYPE.PATIENT.value),
        json={"notes": "Trying to inject clinical note"},
    )
    assert patch_notes.status_code == 403


def test_double_booking_same_slot_is_rejected(
    client: TestClient, make_patient, make_specialist, auth_headers
):
    p1 = make_patient()
    p2 = make_patient()
    specialist = make_specialist()
    slot = (datetime.now(timezone.utc) + timedelta(days=6)).replace(microsecond=0).isoformat()
    payload = {
        "specialist_id": str(specialist.id),
        "scheduled_at": slot,
        "duration_minutes": 60,
        "appointment_type": ConsultationModeEnum.ONLINE.value,
    }

    r1 = client.post(
        "/api/v1/appointments/",
        headers=auth_headers(p1.id, USERTYPE.PATIENT.value),
        json=payload,
    )
    assert r1.status_code == 201

    r2 = client.post(
        "/api/v1/appointments/",
        headers=auth_headers(p2.id, USERTYPE.PATIENT.value),
        json=payload,
    )
    assert r2.status_code in (400, 409)

