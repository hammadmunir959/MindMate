from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from typing import Any, List, Literal, Optional
from uuid import UUID

from app.agents.ledger import upsert_ledger_entry
from app.agents.synthesis import build_specialist_screening_summary
from app.api.v1.deps import get_current_specialist, get_current_user_payload
from app.db.helpers import active
from app.db.session import get_db
from app.models.appointment import Appointment
from app.models.enums import USERTYPE
from app.models.patient import AssessmentSession
from app.schemas.specialist import SpecialistCreate, SpecialistUpdate, SpecialistDetailResponse, SpecialistListResponse
from app.services.audit_service import AuditService
from app.services.specialist_service import SpecialistService

router = APIRouter()


class SpecialistOverrideRequest(BaseModel):
    criterion_id: Optional[str] = Field(None, max_length=64)
    status: Optional[Literal["met", "not_met", "uncertain", "not_assessed"]] = None
    release_to_patient: bool = False


def _get_linked_session(db: Session, specialist_id: UUID, session_id: str) -> AssessmentSession:
    """Enforce base rule: specialist may only inspect sessions of appointment-linked patients."""
    sess = active(
        db.query(AssessmentSession).filter(AssessmentSession.session_id == session_id),
        AssessmentSession,
    ).first()
    if not sess:
        raise HTTPException(status_code=404, detail="Assessment session not found.")

    linked = active(
        db.query(Appointment).filter(
            Appointment.specialist_id == specialist_id,
            Appointment.patient_id == sess.patient_id,
        ),
        Appointment,
    ).first()
    if not linked:
        raise HTTPException(
            status_code=403,
            detail="Not authorized to review this patient's assessment session.",
        )
    return sess


@router.get("/me/reviews/{session_id}")
def get_specialist_review_session(
    session_id: str,
    db: Session = Depends(get_db),
    current_specialist=Depends(get_current_specialist),
) -> dict[str, Any]:
    """Return specialist-only ledger, trace, and screening summary (appointment-linked only)."""
    sess = _get_linked_session(db, current_specialist.id, session_id)
    AuditService.record_phi_access(
        db,
        actor_id=current_specialist.id,
        actor_role=USERTYPE.SPECIALIST,
        action="specialist_review_session",
        resource_type="assessment_session",
        resource_id=sess.id,
    )
    summary = build_specialist_screening_summary(
        evidence_ledger=sess.evidence_ledger,
        decision_trace=sess.decision_trace,
        risk_tier=sess.risk_tier or "none",
    )
    return {
        "session_id": sess.session_id,
        "review_status": sess.review_status,
        "risk_hold": sess.risk_hold,
        "risk_tier": sess.risk_tier,
        "evidence_ledger": sess.evidence_ledger or {},
        "decision_trace": sess.decision_trace or [],
        "screening_summary": summary,
    }


@router.post("/me/reviews/{session_id}/override")
def override_specialist_review(
    session_id: str,
    payload: SpecialistOverrideRequest,
    db: Session = Depends(get_db),
    current_specialist=Depends(get_current_specialist),
) -> dict[str, Any]:
    """Allow linked specialist to override a ledger status and/or release review (Phase 4)."""
    sess = _get_linked_session(db, current_specialist.id, session_id)
    if payload.criterion_id and payload.status:
        sess.evidence_ledger = upsert_ledger_entry(
            sess.evidence_ledger or {},
            criterion_id=payload.criterion_id,
            status=payload.status,
            strength="explicit",
            updated_by=f"specialist:{current_specialist.id}",
        )
    if payload.release_to_patient:
        sess.review_status = "released"
    sess.updated_by = str(current_specialist.id)
    db.add(sess)
    db.commit()
    db.refresh(sess)

    AuditService.record_phi_access(
        db,
        actor_id=current_specialist.id,
        actor_role=USERTYPE.SPECIALIST,
        action="specialist_override_review",
        resource_type="assessment_session",
        resource_id=sess.id,
    )
    return {
        "session_id": sess.session_id,
        "review_status": sess.review_status,
        "evidence_ledger": sess.evidence_ledger or {},
    }

@router.post("/", response_model=SpecialistDetailResponse, status_code=status.HTTP_201_CREATED)
def create_specialist(
    specialist_in: SpecialistCreate,
    db: Session = Depends(get_db)
):
    """Register a new specialist (Public - Registration)."""
    if SpecialistService.get_by_email(db, email=specialist_in.email):
        raise HTTPException(
            status_code=400,
            detail="The specialist with this email already exists in the system.",
        )
    return SpecialistService.create(db, data=specialist_in)


@router.get("/", response_model=List[SpecialistListResponse])
def read_specialists(
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db)
):
    """
    Browse the specialist directory (Public).
    Returns minimal public cards — no contact details.
    """
    return SpecialistService.list(db, skip=skip, limit=limit)


@router.get("/{id}", response_model=SpecialistDetailResponse)
def read_specialist(
    id: UUID,
    db: Session = Depends(get_db),
    current_user: dict = Depends(get_current_user_payload)
):
    """
    Get full specialist profile.
    Only accessible to the specialist themselves or an admin.
    """
    user_type = current_user.get("user_type")
    user_id = current_user.get("user_id")

    # Allow only the specialist themselves or admins
    if user_type == USERTYPE.SPECIALIST.value and str(user_id) != str(id):
        raise HTTPException(status_code=403, detail="Not authorized to view this specialist's profile.")
    if user_type == USERTYPE.PATIENT.value:
        raise HTTPException(status_code=403, detail="Patients cannot access detailed specialist profiles.")

    specialist = SpecialistService.get(db, id=id)
    if not specialist:
        raise HTTPException(status_code=404, detail="Specialist not found")
    return specialist


@router.patch("/{id}", response_model=SpecialistDetailResponse)
def update_specialist(
    id: UUID,
    specialist_in: SpecialistUpdate,
    db: Session = Depends(get_db),
    current_specialist = Depends(get_current_specialist)
):
    """Update a specialist's profile. Requires auth and ownership."""
    if current_specialist.id != id:
        raise HTTPException(status_code=403, detail="Not enough permissions to update this profile")

    specialist = SpecialistService.get(db, id=id)
    if not specialist:
        raise HTTPException(status_code=404, detail="Specialist not found")

    return SpecialistService.update(db, db_obj=specialist, update_data=specialist_in)


@router.delete("/{id}", response_model=SpecialistDetailResponse)
def delete_specialist(
    id: UUID,
    db: Session = Depends(get_db),
    current_specialist = Depends(get_current_specialist)
):
    """Soft delete a specialist profile. Requires auth and ownership."""
    if current_specialist.id != id:
        raise HTTPException(status_code=403, detail="Not enough permissions to delete this profile")

    specialist = SpecialistService.get(db, id=id)
    if not specialist:
        raise HTTPException(status_code=404, detail="Specialist not found")

    return SpecialistService.delete(db, db_obj=specialist)
