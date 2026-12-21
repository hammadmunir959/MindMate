import uuid
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.v1 import deps
from app.api.v1.pagination import Pagination, get_pagination
from app.models.admin import Admin
from app.models.enums import USERTYPE
from app.models.patient import Patient
from app.models.specialist import Specialist
from app.schemas.patient import (
    AssessmentSessionResponse,
    PatientCreate,
    PatientResponse,
    PatientSpecialistView,
    PatientUpdate,
)
from app.services.patient_service import PatientService

router = APIRouter()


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
    return PatientService.get_patients_by_specialist(db=db, specialist_id=current_specialist.id)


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
    return PatientService.update_patient(db=db, patient_id=id, patient_in=patient_in)


@router.get("/", response_model=List[PatientResponse])
def get_patients(
    db: Session = Depends(deps.get_db),
    current_admin: Admin = Depends(deps.get_current_superadmin),
    skip: int = 0,
    limit: int = 100,
) -> Any:
    """Retrieve all patients. SuperAdmin only."""
    return PatientService.list_patients(db=db, skip=skip, limit=limit)


@router.get("/me/assessments", response_model=List[AssessmentSessionResponse])
def get_my_assessments(
    *,
    db: Session = Depends(deps.get_db),
    current_patient: Patient = Depends(deps.get_current_patient),
    pagination: Pagination = Depends(get_pagination),
    is_completed: Optional[bool] = None,
) -> Any:
    """Get current patient's assessment history."""
    results, _ = PatientService.list_assessments(
        db=db,
        patient_id=current_patient.id,
        page=pagination.page,
        page_size=pagination.page_size,
        is_completed=is_completed,
    )
    return results
