from fastapi.testclient import TestClient

from app.models.enums import USERTYPE


def test_patient_login_returns_token(client: TestClient, make_patient):
    patient = make_patient(password="Secret123!")

    resp = client.post(
        "/api/v1/auth/login",
        json={"email": patient.email, "password": "Secret123!", "user_type": USERTYPE.PATIENT.value},
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["access_token"]
    assert body["token_type"] == "bearer"
    assert body["user_type"] == "patient"
    assert body["user_id"] == str(patient.id)


def test_specialist_login_returns_token(client: TestClient, make_specialist):
    specialist = make_specialist(password="Secret123!")

    resp = client.post(
        "/api/v1/auth/login",
        json={
            "email": specialist.email,
            "password": "Secret123!",
            "user_type": USERTYPE.SPECIALIST.value,
        },
    )

    assert resp.status_code == 200
    assert resp.json()["user_id"] == str(specialist.id)


def test_admin_login_returns_token(client: TestClient, make_admin):
    admin = make_admin(password="AdminSecret123!")

    resp = client.post(
        "/api/v1/auth/login",
        json={"email": admin.email, "password": "AdminSecret123!", "user_type": USERTYPE.ADMIN.value},
    )

    assert resp.status_code == 200
    assert resp.json()["user_id"] == str(admin.id)


def test_login_wrong_password_returns_401(client: TestClient, make_patient):
    patient = make_patient(password="Secret123!")

    resp = client.post(
        "/api/v1/auth/login",
        json={"email": patient.email, "password": "WrongPassword!", "user_type": "patient"},
    )

    assert resp.status_code == 401


def test_login_unknown_email_returns_401(client: TestClient):
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@example.com", "password": "Secret123!", "user_type": "patient"},
    )

    assert resp.status_code == 401


def test_login_invalid_user_type_returns_400(client: TestClient):
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": "a@example.com", "password": "Secret123!", "user_type": "ghost"},
    )

    assert resp.status_code in (400, 422)

