import uuid
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.v1 import deps
from app.api.v1.pagination import Pagination, get_pagination
from app.db.helpers import active
from app.models.admin import Admin
from app.models.enums import USERTYPE
from app.models.patient import AssessmentSession, Patient
from app.models.specialist import Specialist
from app.schemas.patient import (
    PatientCreate,
    PatientResponse,
    PatientSafeSummary,
    PatientSpecialistView,
    PatientUpdate,
)
from app.services.audit_service import AuditService
from app.services.consent_service import ConsentService
from app.services.patient_service import PatientService

router = APIRouter()


class ConsentRequest(BaseModel):
    consent_type: str = Field(default="ai_screening", max_length=64)
    policy_version: str = Field(default="1.0", max_length=32)
    granted: bool = True


@router.post("/", response_model=PatientResponse, status_code=status.HTTP_201_CREATED)
def create_patient(
    *,
    db: Session = Depends(deps.get_db),
    patient_in: PatientCreate,
) -> Any:
    """Create new patient (Public - Registration)."""
    return PatientService.create_patient(db=db, patient_in=patient_in)


@router.get("/me", response_model=PatientResponse)
def get_my_profile(
    *,
    current_patient: Patient = Depends(deps.get_current_patient),
) -> Any:
    """Get the currently authenticated patient's own full profile."""
    return current_patient


@router.get("/my-patients", response_model=List[PatientSpecialistView])
def get_my_patients(
    *,
    db: Session = Depends(deps.get_db),
    current_specialist: Specialist = Depends(deps.get_current_specialist),
) -> Any:
    """Get all patients who have an appointment with the authenticated specialist."""
    AuditService.record_phi_access(
        db,
        actor_id=current_specialist.id,
        actor_role=USERTYPE.SPECIALIST,
        action="list_associated_patients",
        resource_type="specialist_patients",
        resource_id=current_specialist.id,
    )
    return PatientService.get_patients_by_specialist(db=db, specialist_id=current_specialist.id)


@router.post("/me/consent", status_code=status.HTTP_201_CREATED)
def record_my_consent(
    *,
    db: Session = Depends(deps.get_db),
    current_patient: Patient = Depends(deps.get_current_patient),
    consent_in: ConsentRequest,
) -> dict:
    """Record explicit patient consent for AI screening / data processing (Story 19)."""
    entry = ConsentService.record(
        db,
        patient_id=current_patient.id,
        consent_type=consent_in.consent_type,
        policy_version=consent_in.policy_version,
        granted=consent_in.granted,
    )
    return {
        "id": str(entry.id),
        "consent_type": entry.consent_type,
        "policy_version": entry.policy_version,
        "granted": entry.granted,
        "accepted_at": entry.accepted_at.isoformat(),
    }


@router.get("/me/consent")
def list_my_consents(
    *,
    db: Session = Depends(deps.get_db),
    current_patient: Patient = Depends(deps.get_current_patient),
) -> list[dict]:
    """List the current patient's own consent records (Story 19)."""
    rows = ConsentService.list_for_patient(db, current_patient.id)
    return [
        {
            "id": str(r.id),
            "consent_type": r.consent_type,
            "policy_version": r.policy_version,
            "granted": r.granted,
            "accepted_at": r.accepted_at.isoformat(),
        }
        for r in rows
    ]


@router.get("/{id}")
def get_patient(
    *,
    db: Session = Depends(deps.get_db),
    id: uuid.UUID,
    current_user: deps.CurrentUser = Depends(deps.get_current_user),
) -> Any:
    """
    Get patient by ID:
    - Patient themselves or Admin -> full PatientResponse
    - Associated Specialist -> limited PatientSpecialistView (no email, phone, DOB)
    - Everyone else -> 403
    """
    patient = PatientService.get_patient(db=db, patient_id=id)

    if current_user.role == USERTYPE.ADMIN:
        AuditService.record_phi_access(
            db,
            actor_id=current_user.id,
            actor_role=current_user.role,
            action="view_patient_profile",
            resource_type="patient",
            resource_id=id,
        )
        return PatientResponse.model_validate(patient)

    if current_user.role == USERTYPE.PATIENT:
        if current_user.id != id:
            raise HTTPException(
                status_code=403,
                detail="Not authorized to view this patient's profile.",
            )
        return PatientResponse.model_validate(patient)

    if current_user.role == USERTYPE.SPECIALIST:
        is_linked = PatientService.is_patient_associated_with_specialist(
            db=db,
            patient_id=id,
            specialist_id=current_user.id,
        )
        if not is_linked:
            raise HTTPException(
                status_code=403,
                detail="You do not have access to this patient's profile. No appointment association found.",
            )
        AuditService.record_phi_access(
            db,
            actor_id=current_user.id,
            actor_role=current_user.role,
            action="view_patient_limited_profile",
            resource_type="patient",
            resource_id=id,
        )
        return PatientSpecialistView.model_validate(patient)

    raise HTTPException(status_code=403, detail="Not authorized.")


@router.patch("/{id}", response_model=PatientResponse)
def update_patient(
    *,
    db: Session = Depends(deps.get_db),
    id: uuid.UUID,
    patient_in: PatientUpdate,
    current_patient: Patient = Depends(deps.get_current_patient),
) -> Any:
    """Update a patient's profile. Only the patient themselves can update."""
    if current_patient.id != id:
        raise HTTPException(
            status_code=403,
            detail="Not authorized to update this patient's profile.",
        )
    updated = PatientService.update_patient(db=db, patient_id=id, patient_in=patient_in)
    AuditService.record_phi_access(
        db,
        actor_id=current_patient.id,
        actor_role=USERTYPE.PATIENT,
        action="update_own_profile",
        resource_type="patient",
        resource_id=id,
    )
    return updated


@router.get("/", response_model=List[PatientResponse])
def get_patients(
    db: Session = Depends(deps.get_db),
    current_admin: Admin = Depends(deps.get_current_superadmin),
    skip: int = 0,
    limit: int = 100,
) -> Any:
    """Retrieve all patients. SuperAdmin only."""
    return PatientService.list_patients(db=db, skip=skip, limit=limit)


@router.get("/me/assessments", response_model=List[PatientSafeSummary])
def get_my_assessments(
    *,
    db: Session = Depends(deps.get_db),
    current_patient: Patient = Depends(deps.get_current_patient),
    pagination: Pagination = Depends(get_pagination),
    is_completed: Optional[bool] = None,
) -> Any:
    """Get current patient's assessment history."""
    AuditService.record_phi_access(
        db,
        actor_id=current_patient.id,
        actor_role=USERTYPE.PATIENT,
        action="list_own_assessments",
        resource_type="patient",
        resource_id=current_patient.id,
    )
    results, _ = PatientService.list_assessments(
        db=db,
        patient_id=current_patient.id,
        page=pagination.page,
        page_size=pagination.page_size,
        is_completed=is_completed,
    )
    return results


@router.get("/me/assessments/{session_id}", response_model=PatientSafeSummary)
def get_my_assessment_detail(
    *,
    db: Session = Depends(deps.get_db),
    current_patient: Patient = Depends(deps.get_current_patient),
    session_id: str,
) -> Any:
    """Get a single patient-safe assessment summary enforcing owner isolation (G-07, D22-07)."""
    sess = active(
        db.query(AssessmentSession).filter(AssessmentSession.session_id == session_id),
        AssessmentSession,
    ).first()
    if not sess:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assessment session not found.")
    if sess.patient_id != current_patient.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to view this assessment session.",
        )
    AuditService.record_phi_access(
        db,
        actor_id=current_patient.id,
        actor_role=USERTYPE.PATIENT,
        action="view_own_assessment",
        resource_type="assessment_session",
        resource_id=sess.id,
    )
    return sess
