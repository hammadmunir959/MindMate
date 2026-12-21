from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.models.enums import AccountStatusEnum, ApprovalStatusEnum, ConsultationModeEnum, USERTYPE


def test_soft_deleted_patient_cannot_login_or_access_me(
    client: TestClient, make_patient, auth_headers
):
    patient = make_patient(password="Secret123!", is_deleted=True)

    login_resp = client.post(
        "/api/v1/auth/login",
        json={"email": patient.email, "password": "Secret123!", "user_type": USERTYPE.PATIENT.value},
    )
    assert login_resp.status_code == 401

    me_resp = client.get(
        "/api/v1/patients/me",
        headers=auth_headers(patient.id, USERTYPE.PATIENT.value),
    )
    assert me_resp.status_code == 404


def test_inactive_patient_cannot_access_me(client: TestClient, make_patient, auth_headers):
    patient = make_patient(is_active=False)

    me_resp = client.get(
        "/api/v1/patients/me",
        headers=auth_headers(patient.id, USERTYPE.PATIENT.value),
    )
    assert me_resp.status_code in (401, 403)


def test_soft_deleted_admin_cannot_login(client: TestClient, make_admin):
    admin = make_admin(password="AdminSecret123!", is_deleted=True)

    resp = client.post(
        "/api/v1/auth/login",
        json={"email": admin.email, "password": "AdminSecret123!", "user_type": USERTYPE.ADMIN.value},
    )
    assert resp.status_code == 401


def test_booking_unapproved_or_unverified_specialist_is_rejected(
    client: TestClient, make_patient, make_specialist, auth_headers
):
    patient = make_patient()
    pending_spec = make_specialist(approval_status=ApprovalStatusEnum.PENDING)
    unverified_spec = make_specialist(is_verified=False)
    suspended_spec = make_specialist(account_status=AccountStatusEnum.SUSPENDED)
    slot = (datetime.now(timezone.utc) + timedelta(days=7)).replace(microsecond=0).isoformat()

    for spec in (pending_spec, unverified_spec, suspended_spec):
        resp = client.post(
            "/api/v1/appointments/",
            headers=auth_headers(patient.id, USERTYPE.PATIENT.value),
            json={
                "specialist_id": str(spec.id),
                "scheduled_at": slot,
                "duration_minutes": 60,
                "appointment_type": ConsultationModeEnum.ONLINE.value,
            },
        )
        assert resp.status_code in (400, 403, 404)

