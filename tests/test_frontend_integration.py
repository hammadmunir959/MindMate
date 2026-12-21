"""TDD tests for backend endpoints & enrichments required by mindmate-frontend (G-01..G-12)."""

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.appointment import Appointment
from app.models.audit import PhiAccessLog
from app.models.enums import (
    AdminRoleEnum,
    AppointmentStatusEnum,
    ApprovalStatusEnum,
    AvailabilityStatusEnum,
    ConsultationModeEnum,
    ForumCategoryEnum,
    SpecialistTypeEnum,
    USERTYPE,
)
from app.models.patient import AssessmentSession


def test_g01_admin_can_list_specialists_by_approval_status_and_non_admin_is_403(
    client: TestClient, make_admin, make_specialist, make_patient, auth_headers
):
    admin = make_admin()
    patient = make_patient()
    pending = make_specialist(approval_status=ApprovalStatusEnum.PENDING, first_name="PendingDoc")
    approved = make_specialist(approval_status=ApprovalStatusEnum.APPROVED, first_name="ApprovedDoc")

    # Non-admin denied
    assert (
        client.get(
            "/api/v1/admins/specialists",
            headers=auth_headers(patient.id, USERTYPE.PATIENT.value),
        ).status_code
        == 403
    )
    assert (
        client.get(
            "/api/v1/admins/specialists",
            headers=auth_headers(approved.id, USERTYPE.SPECIALIST.value),
        ).status_code
        == 403
    )

    resp = client.get(
        "/api/v1/admins/specialists?approval_status=pending",
        headers=auth_headers(admin.id, USERTYPE.ADMIN.value),
    )
    assert resp.status_code == 200
    body = resp.json()
    ids = [s["id"] for s in body["specialists"]]
    assert str(pending.id) in ids
    assert str(approved.id) not in ids
    assert body["total"] >= 1
    assert body["page"] == 1


def test_g02_me_endpoints_and_login_admin_role(
    client: TestClient, make_specialist, make_admin, make_patient, auth_headers
):
    spec = make_specialist(first_name="MeSpec")
    admin = make_admin(role=AdminRoleEnum.SUPER_ADMIN, password="SuperPassword1!")
    std_admin = make_admin(role=AdminRoleEnum.ADMIN, password="AdminPassword1!")
    patient = make_patient()

    # /specialists/me
    r_spec = client.get(
        "/api/v1/specialists/me",
        headers=auth_headers(spec.id, USERTYPE.SPECIALIST.value),
    )
    assert r_spec.status_code == 200
    assert r_spec.json()["id"] == str(spec.id)
    assert (
        client.get(
            "/api/v1/specialists/me",
            headers=auth_headers(patient.id, USERTYPE.PATIENT.value),
        ).status_code
        == 403
    )

    # /admins/me
    r_adm = client.get(
        "/api/v1/admins/me",
        headers=auth_headers(admin.id, USERTYPE.ADMIN.value),
    )
    assert r_adm.status_code == 200
    assert r_adm.json()["role"] == "super_admin"

    # login returns admin_role for admins without exposing it for patients
    r_login_sa = client.post(
        "/api/v1/auth/login",
        json={"email": admin.email, "password": "SuperPassword1!", "user_type": "admin"},
    )
    assert r_login_sa.status_code == 200
    assert r_login_sa.json()["admin_role"] == "super_admin"

    r_login_a = client.post(
        "/api/v1/auth/login",
        json={"email": std_admin.email, "password": "AdminPassword1!", "user_type": "admin"},
    )
    assert r_login_a.status_code == 200
    assert r_login_a.json()["admin_role"] == "admin"


def test_g03_agent_session_messages_ownership_and_audit(
    client: TestClient, db_session: Session, make_patient, make_specialist, auth_headers
):
    owner = make_patient()
    other = make_patient()
    spec = make_specialist()

    sess = AssessmentSession(
        patient_id=owner.id,
        session_id="sess_hist_001",
        is_completed=False,
        risk_hold=True,
        risk_tier="critical",
        conversation_history=[
            {"role": "user", "content": "I feel hopeless"},
            {"role": "assistant", "content": "Support resources"},
        ],
    )
    db_session.add(sess)
    db_session.commit()

    # Owner succeeds
    ok = client.get(
        "/api/v1/agent/sessions/sess_hist_001/messages",
        headers=auth_headers(owner.id, USERTYPE.PATIENT.value),
    )
    assert ok.status_code == 200
    data = ok.json()
    assert data["session_id"] == "sess_hist_001"
    assert data["risk_hold"] is True
    assert data["risk_tier"] == "critical"
    assert len(data["messages"]) == 2

    # Other patient & specialist blocked
    assert (
        client.get(
            "/api/v1/agent/sessions/sess_hist_001/messages",
            headers=auth_headers(other.id, USERTYPE.PATIENT.value),
        ).status_code
        == 403
    )
    assert (
        client.get(
            "/api/v1/agent/sessions/sess_hist_001/messages",
            headers=auth_headers(spec.id, USERTYPE.SPECIALIST.value),
        ).status_code
        == 403
    )
    assert (
        client.get(
            "/api/v1/agent/sessions/sess_missing/messages",
            headers=auth_headers(owner.id, USERTYPE.PATIENT.value),
        ).status_code
        == 404
    )

    # Audit row created
    logs = (
        db_session.query(PhiAccessLog)
        .filter(PhiAccessLog.action == "view_session_messages", PhiAccessLog.actor_id == owner.id)
        .all()
    )
    assert len(logs) == 1


def test_g05_specialist_directory_filters_and_public_card_detail(
    client: TestClient, make_specialist, make_patient, db_session: Session
):
    lahore = make_specialist(city="Lahore", approval_status=ApprovalStatusEnum.APPROVED)
    lahore.specialist_type = SpecialistTypeEnum.PSYCHIATRIST
    lahore.consultation_fee = 4000
    lahore.availability_status = AvailabilityStatusEnum.ACCEPTING_NEW_PATIENTS

    karachi = make_specialist(city="Karachi", approval_status=ApprovalStatusEnum.APPROVED)
    karachi.specialist_type = SpecialistTypeEnum.COUNSELOR
    karachi.consultation_fee = 1500
    karachi.availability_status = AvailabilityStatusEnum.WAITLIST_ONLY

    pending = make_specialist(city="Lahore", approval_status=ApprovalStatusEnum.PENDING)
    db_session.commit()

    # Filtered directory query
    resp = client.get("/api/v1/specialists/?city=Lahore&max_fee=5000&specialist_type=psychiatrist")
    assert resp.status_code == 200
    ids = [s["id"] for s in resp.json()]
    assert str(lahore.id) in ids
    assert str(karachi.id) not in ids
    assert str(pending.id) not in ids

    # Public detail card has NO contact fields or CNIC
    pub = client.get(f"/api/v1/specialists/{lahore.id}/public")
    assert pub.status_code == 200
    card = pub.json()
    assert card["id"] == str(lahore.id)
    assert "email" not in card
    assert "phone" not in card
    assert "cnic_number" not in card
    assert "address" not in card

    # Pending specialist not exposed publicly
    assert client.get(f"/api/v1/specialists/{pending.id}/public").status_code == 404


def test_g06_appointments_include_safe_names_and_session_ref(
    client: TestClient, db_session: Session, make_patient, make_specialist, auth_headers
):
    patient = make_patient(first_name="Aisha", last_name="Noor")
    spec = make_specialist(first_name="Usman", last_name="Tariq")
    sess = AssessmentSession(patient_id=patient.id, session_id="sess_link_123", is_completed=True)
    db_session.add(sess)
    db_session.commit()
    db_session.refresh(sess)

    slot = (datetime.now(timezone.utc) + timedelta(days=2)).replace(microsecond=0).isoformat()
    created = client.post(
        "/api/v1/appointments/",
        headers=auth_headers(patient.id, USERTYPE.PATIENT.value),
        json={
            "specialist_id": str(spec.id),
            "assessment_session_id": str(sess.id),
            "scheduled_at": slot,
            "duration_minutes": 45,
            "appointment_type": ConsultationModeEnum.ONLINE.value,
        },
    )
    assert created.status_code == 201
    appt = created.json()
    assert appt["specialist_name"] == "Dr. Usman Tariq"
    assert appt["patient_name"] == "Aisha Noor"
    assert appt["assessment_session_ref"] == "sess_link_123"
    assert "email" not in appt
    assert "phone" not in appt

    listed = client.get(
        "/api/v1/appointments/me",
        headers=auth_headers(spec.id, USERTYPE.SPECIALIST.value),
    )
    assert listed.status_code == 200
    row = listed.json()["appointments"][0]
    assert row["patient_name"] == "Aisha Noor"
    assert row["assessment_session_ref"] == "sess_link_123"


def test_g07_single_patient_safe_summary_and_isolation(
    client: TestClient, db_session: Session, make_patient, auth_headers
):
    owner = make_patient()
    other = make_patient()
    sess = AssessmentSession(
        patient_id=owner.id,
        session_id="sess_safe_77",
        is_completed=True,
        interview_summary="Safe plain text summary",
        diagnoser_results={"secret": "F32.9"},
        treatment_plan={"secret": "plan"},
        clinical_report={"secret": "report"},
    )
    db_session.add(sess)
    db_session.commit()

    resp = client.get(
        "/api/v1/patients/me/assessments/sess_safe_77",
        headers=auth_headers(owner.id, USERTYPE.PATIENT.value),
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["interview_summary"] == "Safe plain text summary"
    assert "diagnoser_results" not in body
    assert "treatment_plan" not in body
    assert "clinical_report" not in body
    assert "evidence_ledger" not in body

    assert (
        client.get(
            "/api/v1/patients/me/assessments/sess_safe_77",
            headers=auth_headers(other.id, USERTYPE.PATIENT.value),
        ).status_code
        == 403
    )


def test_g08_specialist_review_queue_lists_only_linked_patients(
    client: TestClient, db_session: Session, make_patient, make_specialist, auth_headers
):
    spec = make_specialist()
    linked_patient = make_patient(first_name="Linked", last_name="One")
    unlinked_patient = make_patient(first_name="Hidden", last_name="Two")

    s_linked = AssessmentSession(
        patient_id=linked_patient.id,
        session_id="sess_rev_linked",
        is_completed=True,
        review_status="pending_review",
        risk_tier="high",
        risk_hold=True,
    )
    s_unlinked = AssessmentSession(
        patient_id=unlinked_patient.id,
        session_id="sess_rev_unlinked",
        is_completed=True,
    )
    appt = Appointment(
        patient_id=linked_patient.id,
        specialist_id=spec.id,
        scheduled_at=datetime.now(timezone.utc) + timedelta(days=1),
        duration_minutes=60,
        status=AppointmentStatusEnum.APPROVED,
        appointment_type=ConsultationModeEnum.ONLINE,
    )
    db_session.add_all([s_linked, s_unlinked, appt])
    db_session.commit()

    resp = client.get(
        "/api/v1/specialists/me/reviews",
        headers=auth_headers(spec.id, USERTYPE.SPECIALIST.value),
    )
    assert resp.status_code == 200
    rows = resp.json()["reviews"]
    session_ids = [r["session_id"] for r in rows]
    assert "sess_rev_linked" in session_ids
    assert "sess_rev_unlinked" not in session_ids
    assert rows[0]["patient_name"] == "Linked One"
    assert rows[0]["risk_hold"] is True


def test_g09_forum_detail_sets_is_owner_only_for_author_without_leaking_id(
    client: TestClient, make_patient, auth_headers
):
    author = make_patient()
    stranger = make_patient()

    created = client.post(
        "/api/v1/forum/questions",
        headers=auth_headers(author.id, USERTYPE.PATIENT.value),
        json={
            "title": "Anonymous ownership check",
            "content": "Testing anonymous author delete visibility.",
            "category": ForumCategoryEnum.GENERAL.value,
            "is_anonymous": True,
        },
    )
    assert created.status_code == 201
    qid = created.json()["id"]

    # Anonymous public read
    pub = client.get(f"/api/v1/forum/questions/{qid}").json()
    assert pub["is_owner"] is False
    assert pub["user_id"] is None
    assert pub["user_type"] is None
    assert pub["author_name"] == "Anonymous"

    # Stranger authenticated read
    other = client.get(
        f"/api/v1/forum/questions/{qid}",
        headers=auth_headers(stranger.id, USERTYPE.PATIENT.value),
    ).json()
    assert other["is_owner"] is False
    assert other["user_id"] is None
    assert other["author_name"] == "Anonymous"

    # Author authenticated read
    mine = client.get(
        f"/api/v1/forum/questions/{qid}",
        headers=auth_headers(author.id, USERTYPE.PATIENT.value),
    ).json()
    assert mine["is_owner"] is True
    assert mine["author_name"] == "Anonymous"


def test_g10_g11_g12_helplines_languages_and_audit_filters(
    client: TestClient, db_session: Session, make_specialist, make_admin, auth_headers
):
    # G-10: Public crisis helplines from config
    hl = client.get("/api/v1/auth/helplines")
    assert hl.status_code == 200
    body = hl.json()
    assert "emergency" in body and "umang" in body and "rozan" in body and "verified_on" in body

    # G-11: SpecialistUpdate accepts languages_spoken
    spec = make_specialist()
    upd = client.patch(
        f"/api/v1/specialists/{spec.id}",
        headers=auth_headers(spec.id, USERTYPE.SPECIALIST.value),
        json={"languages_spoken": ["english", "urdu", "punjabi"]},
    )
    assert upd.status_code == 200
    assert upd.json()["languages_spoken"] == ["english", "urdu", "punjabi"]

    # G-12: Audit log filter params (SuperAdmin only)
    sa = make_admin(role=AdminRoleEnum.SUPER_ADMIN)
    adm = make_admin(role=AdminRoleEnum.ADMIN)
    db_session.add_all(
        [
            PhiAccessLog(
                actor_id=sa.id,
                actor_role=USERTYPE.ADMIN,
                action="specialist_approval_approved",
                resource_type="specialist",
                resource_id=spec.id,
            ),
            PhiAccessLog(
                actor_id=spec.id,
                actor_role=USERTYPE.SPECIALIST,
                action="specialist_review_session",
                resource_type="assessment_session",
                resource_id=spec.id,
            ),
        ]
    )
    db_session.commit()

    assert (
        client.get(
            "/api/v1/admins/audit-logs?actor_role=specialist",
            headers=auth_headers(adm.id, USERTYPE.ADMIN.value),
        ).status_code
        == 403
    )
    filtered = client.get(
        "/api/v1/admins/audit-logs?actor_role=specialist&action=review",
        headers=auth_headers(sa.id, USERTYPE.ADMIN.value),
    )
    assert filtered.status_code == 200
    logs = filtered.json()["logs"]
    assert len(logs) >= 1
    assert all(r["actor_role"] == "specialist" and "review" in r["action"] for r in logs)


def test_cors_preflight_allows_vite_origin(client: TestClient):
    resp = client.options(
        "/api/v1/agent/chat",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    assert resp.status_code == 200
    assert resp.headers.get("access-control-allow-origin") == "http://localhost:5173"

