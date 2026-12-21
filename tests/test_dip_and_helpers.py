import asyncio
import json

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.agents.nodes.clinical import specialist_matcher_node
from app.models.enums import ApprovalStatusEnum, USERTYPE
from app.models.patient import AssessmentSession
from app.schemas.agent_schemas import DiagnosisDetail, DiagnosisOutput
from app.services.assessment_service import AssessmentService
from app.services.otp_service import OtpService


class _FakeMailer:
    def __init__(self):
        self.sent = []

    def send_verification_otp(self, email: str, name: str, otp: str) -> bool:
        self.sent.append((email, name, otp))
        return True

    def send_appointment_confirmed(self, email: str, name: str, appointment_data: dict) -> bool:
        self.sent.append((email, name, appointment_data))
        return True


def test_assessment_service_accepts_injected_session(db_session: Session, make_patient):
    patient = make_patient()
    record = AssessmentSession(patient_id=patient.id, session_id="sess-dip-1")
    db_session.add(record)
    db_session.commit()

    # D22-01: is_completed=True is only persisted once clinical_report exists
    saved = AssessmentService.save_session_progress(
        "sess-dip-1",
        {
            "interview_summary": "Mild stress noted",
            "clinical_report": "Screening report content",
            "is_interview_complete": True,
        },
        db=db_session,
    )
    assert saved is True
    db_session.refresh(record)
    assert record.interview_summary == "Mild stress noted"
    assert record.is_completed is True


def test_specialist_matcher_filters_available_and_returns_json_safe_id(
    db_session: Session, make_specialist
):
    approved = make_specialist(city="Lahore", approval_status=ApprovalStatusEnum.APPROVED)
    make_specialist(city="Lahore", approval_status=ApprovalStatusEnum.PENDING)
    make_specialist(city="Lahore", is_verified=False)

    state = {
        "diagnosis": DiagnosisOutput(
            differential_diagnoses=[
                DiagnosisDetail(disorder="GAD", confidence=0.8, rationale="Worry", is_primary=True)
            ],
            dsm5_code_estimates=["F41.1"],
        ),
        "patient_context": {"city": "Lahore"},
    }

    class _NoCloseSession:
        def __init__(self, inner):
            self._inner = inner

        def execute(self, *args, **kwargs):
            return self._inner.execute(*args, **kwargs)

        def close(self):
            pass

    result = asyncio.run(
        specialist_matcher_node(state, session_factory=lambda: _NoCloseSession(db_session))
    )
    matches = result["specialists"]
    assert len(matches) == 1
    assert matches[0]["specialist_id"] == str(approved.id)
    json.dumps(matches)  # Must be JSON serializable (D21-11)


def test_pagination_rejects_excessive_page_size(client: TestClient):
    resp = client.get("/api/v1/forum/questions?page=1&page_size=500")
    assert resp.status_code == 422


def test_otp_service_uses_injected_mailer(make_patient):
    patient = make_patient()
    mailer = _FakeMailer()
    otp = OtpService.issue_and_send(patient, mailer=mailer)

    assert len(otp) >= 4
    assert patient.verification_otp == otp
    assert patient.otp_created_at is not None
    assert len(mailer.sent) == 1
    assert mailer.sent[0][0] == patient.email


def test_login_with_null_hashed_password_returns_401(
    client: TestClient, db_session: Session, make_patient
):
    patient = make_patient()
    patient.hashed_password = None
    db_session.commit()

    resp = client.post(
        "/api/v1/auth/login",
        json={"email": patient.email, "password": "AnyPassword123!", "user_type": USERTYPE.PATIENT.value},
    )
    assert resp.status_code == 401

