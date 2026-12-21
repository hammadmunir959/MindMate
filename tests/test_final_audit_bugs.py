import asyncio
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.agents.nodes.clinical import specialist_matcher_node
from app.models.enums import AvailabilityStatusEnum, ConsultationModeEnum, USERTYPE
from app.models.patient import AssessmentSession
from app.schemas.agent_schemas import DiagnosisDetail, DiagnosisOutput


def test_booking_rejects_past_time_and_unavailable_specialist(
    client: TestClient, make_patient, make_specialist, auth_headers
):
    patient = make_patient()
    headers = auth_headers(patient.id, USERTYPE.PATIENT.value)
    spec_ok = make_specialist()
    spec_waitlist = make_specialist(availability_status=AvailabilityStatusEnum.WAITLIST_ONLY)

    past = (datetime.now(timezone.utc) - timedelta(days=1)).replace(microsecond=0).isoformat()
    r_past = client.post(
        "/api/v1/appointments/",
        headers=headers,
        json={
            "specialist_id": str(spec_ok.id),
            "scheduled_at": past,
            "duration_minutes": 60,
            "appointment_type": ConsultationModeEnum.ONLINE.value,
        },
    )
    assert r_past.status_code == 400

    future = (datetime.now(timezone.utc) + timedelta(days=3)).replace(microsecond=0).isoformat()
    r_wait = client.post(
        "/api/v1/appointments/",
        headers=headers,
        json={
            "specialist_id": str(spec_waitlist.id),
            "scheduled_at": future,
            "duration_minutes": 60,
            "appointment_type": ConsultationModeEnum.ONLINE.value,
        },
    )
    assert r_wait.status_code == 400


def test_booking_rejects_other_patients_assessment_session(
    client: TestClient, db_session: Session, make_patient, make_specialist, auth_headers
):
    alice = make_patient()
    bob = make_patient()
    spec = make_specialist()
    bob_session = AssessmentSession(patient_id=bob.id, session_id="sess_bob_private")
    db_session.add(bob_session)
    db_session.commit()
    db_session.refresh(bob_session)

    future = (datetime.now(timezone.utc) + timedelta(days=4)).replace(microsecond=0).isoformat()
    resp = client.post(
        "/api/v1/appointments/",
        headers=auth_headers(alice.id, USERTYPE.PATIENT.value),
        json={
            "specialist_id": str(spec.id),
            "scheduled_at": future,
            "duration_minutes": 60,
            "appointment_type": ConsultationModeEnum.ONLINE.value,
            "assessment_session_id": str(bob_session.id),
        },
    )
    assert resp.status_code == 403


def test_specialist_matcher_ranks_matching_specialty_first(
    db_session: Session, make_specialist
):
    general_spec = make_specialist(city="Lahore", first_name="General")
    general_spec.specialties_in_mental_health = ["Addiction"]
    matched_spec = make_specialist(city="Lahore", first_name="Matched")
    matched_spec.specialties_in_mental_health = ["Anxiety", "GAD"]
    unavailable = make_specialist(
        city="Lahore",
        first_name="Unavailable",
        availability_status=AvailabilityStatusEnum.NOT_ACCEPTING_NEW_PATIENTS,
    )
    db_session.commit()

    class _NoCloseSession:
        def __init__(self, inner):
            self._inner = inner

        def execute(self, *args, **kwargs):
            return self._inner.execute(*args, **kwargs)

        def close(self):
            pass

    state = {
        "diagnosis": DiagnosisOutput(
            differential_diagnoses=[
                DiagnosisDetail(disorder="GAD", confidence=0.85, rationale="Worry", is_primary=True)
            ],
            dsm5_code_estimates=["F41.1"],
        ),
        "patient_context": {"city": "Lahore"},
    }

    result = asyncio.run(
        specialist_matcher_node(state, session_factory=lambda: _NoCloseSession(db_session))
    )
    matches = result["specialists"]
    assert len(matches) == 2
    assert all(m["specialist_id"] != str(unavailable.id) for m in matches)
    assert matches[0]["specialist_id"] == str(matched_spec.id)
    assert matches[0]["match_score"] > matches[1]["match_score"]

