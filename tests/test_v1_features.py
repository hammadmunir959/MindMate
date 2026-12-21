from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.middleware import RateLimitMiddleware
from app.models.audit import PhiAccessLog
from app.models.enums import AdminRoleEnum, USERTYPE


def test_forgot_and_reset_password_flow(
    client: TestClient, db_session: Session, make_patient
):
    patient = make_patient(password="OldPassword123!")

    # Unknown email returns same generic message (no enumeration)
    r_unknown = client.post(
        "/api/v1/auth/forgot-password",
        json={"email": "doesnotexist@example.com", "user_type": USERTYPE.PATIENT.value},
    )
    assert r_unknown.status_code == 200

    # Known email issues reset OTP
    r_req = client.post(
        "/api/v1/auth/forgot-password",
        json={"email": patient.email, "user_type": USERTYPE.PATIENT.value},
    )
    assert r_req.status_code == 200
    assert r_req.json() == r_unknown.json()

    db_session.refresh(patient)
    otp = patient.verification_otp
    assert otp is not None

    # Wrong OTP rejected
    r_bad = client.post(
        "/api/v1/auth/reset-password",
        json={
            "email": patient.email,
            "otp": "000000",
            "new_password": "NewPassword123!",
            "user_type": USERTYPE.PATIENT.value,
        },
    )
    assert r_bad.status_code == 400

    # Valid OTP resets password and clears OTP
    r_ok = client.post(
        "/api/v1/auth/reset-password",
        json={
            "email": patient.email,
            "otp": otp,
            "new_password": "NewPassword123!",
            "user_type": USERTYPE.PATIENT.value,
        },
    )
    assert r_ok.status_code == 200

    # Reuse rejected
    r_reuse = client.post(
        "/api/v1/auth/reset-password",
        json={
            "email": patient.email,
            "otp": otp,
            "new_password": "AnotherPassword123!",
            "user_type": USERTYPE.PATIENT.value,
        },
    )
    assert r_reuse.status_code == 400

    # Login succeeds with new password
    r_login = client.post(
        "/api/v1/auth/login",
        json={"email": patient.email, "password": "NewPassword123!", "user_type": USERTYPE.PATIENT.value},
    )
    assert r_login.status_code == 200


def test_patient_consent_is_owner_isolated(client: TestClient, make_patient, auth_headers):
    alice = make_patient()
    bob = make_patient()

    r_create = client.post(
        "/api/v1/patients/me/consent",
        headers=auth_headers(alice.id, USERTYPE.PATIENT.value),
        json={"consent_type": "ai_screening", "policy_version": "1.0", "granted": True},
    )
    assert r_create.status_code == 201
    assert r_create.json()["granted"] is True

    r_alice = client.get(
        "/api/v1/patients/me/consent",
        headers=auth_headers(alice.id, USERTYPE.PATIENT.value),
    )
    assert r_alice.status_code == 200
    assert len(r_alice.json()) == 1

    r_bob = client.get(
        "/api/v1/patients/me/consent",
        headers=auth_headers(bob.id, USERTYPE.PATIENT.value),
    )
    assert r_bob.status_code == 200
    assert r_bob.json() == []


def test_security_headers_and_rate_limiter(client: TestClient):
    resp = client.get("/health")
    assert resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert resp.headers.get("X-Frame-Options") == "DENY"
    assert resp.headers.get("Referrer-Policy") == "no-referrer"

    mini = FastAPI()
    mini.add_middleware(RateLimitMiddleware, max_requests=2, window_seconds=60)

    @mini.get("/api/v1/auth/ping")
    def _ping():
        return {"ok": True}

    mini_client = TestClient(mini)
    assert mini_client.get("/api/v1/auth/ping").status_code == 200
    assert mini_client.get("/api/v1/auth/ping").status_code == 200
    assert mini_client.get("/api/v1/auth/ping").status_code == 429


def test_phi_access_audit_log_recorded_and_superadmin_only(
    client: TestClient, db_session: Session, make_patient, make_admin, auth_headers
):
    patient = make_patient()
    admin = make_admin(role=AdminRoleEnum.ADMIN)
    superadmin = make_admin(role=AdminRoleEnum.SUPER_ADMIN)

    r_view = client.get(
        f"/api/v1/patients/{patient.id}",
        headers=auth_headers(admin.id, USERTYPE.ADMIN.value),
    )
    assert r_view.status_code == 200

    entry = (
        db_session.query(PhiAccessLog)
        .filter(PhiAccessLog.actor_id == admin.id, PhiAccessLog.resource_id == patient.id)
        .first()
    )
    assert entry is not None
    assert entry.action == "view_patient_profile"

    # Regular admin cannot read audit logs
    r_forbidden = client.get(
        "/api/v1/admins/audit-logs",
        headers=auth_headers(admin.id, USERTYPE.ADMIN.value),
    )
    assert r_forbidden.status_code == 403

    # SuperAdmin can read audit logs
    r_logs = client.get(
        "/api/v1/admins/audit-logs",
        headers=auth_headers(superadmin.id, USERTYPE.ADMIN.value),
    )
    assert r_logs.status_code == 200
    assert r_logs.json()["total"] >= 1
    assert any(log["resource_id"] == str(patient.id) for log in r_logs.json()["logs"])

