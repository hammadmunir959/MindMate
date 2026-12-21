from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.v1.deps import CurrentUser, get_current_patient, get_current_user
from app.api.v1.pagination import Pagination, get_pagination
from app.db.session import get_db
from app.models.enums import AppointmentStatusEnum, USERTYPE
from app.models.patient import Patient
from app.schemas.appointment import (
    AppointmentCreate,
    AppointmentListResponse,
    AppointmentResponse,
    AppointmentUpdate,
)
from app.services.appointment import AppointmentService

router = APIRouter()


@router.post("/", response_model=AppointmentResponse, status_code=status.HTTP_201_CREATED)
def create_appointment(
    appointment_in: AppointmentCreate,
    db: Session = Depends(get_db),
    current_patient: Patient = Depends(get_current_patient),
):
    """Create a new appointment. Only patients can book."""
    appt = AppointmentService.create_appointment(
        db,
        patient_id=current_patient.id,
        data=appointment_in,
    )
    return AppointmentService.enrich_responses(db, [appt])[0]


@router.get("/me", response_model=AppointmentListResponse)
def list_my_appointments(
    status: Optional[AppointmentStatusEnum] = None,
    pagination: Pagination = Depends(get_pagination),
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """List appointments for the current user."""
    appointments, total = AppointmentService.list_appointments(
        db,
        user_id=current_user.id,
        user_role=current_user.role,
        status=status,
        page=pagination.page,
        page_size=pagination.page_size,
    )
    return {
        "appointments": AppointmentService.enrich_responses(db, appointments),
        "total": total,
    }


@router.get("/{id}", response_model=AppointmentResponse)
def get_appointment(
    id: UUID,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Get appointment details. Enforces ownership."""
    appt = AppointmentService.get_appointment(
        db,
        appointment_id=id,
        user_id=current_user.id,
        user_role=current_user.role,
    )
    return AppointmentService.enrich_responses(db, [appt])[0]


@router.patch("/{id}", response_model=AppointmentResponse)
def update_appointment(
    id: UUID,
    appointment_in: AppointmentUpdate,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Update appointment status or details. Enforces role-based permissions."""
    db_obj = AppointmentService.get_appointment(
        db,
        appointment_id=id,
        user_id=current_user.id,
        user_role=current_user.role,
    )

    if current_user.role == USERTYPE.PATIENT:
        if appointment_in.status and appointment_in.status != AppointmentStatusEnum.CANCELLED:
            raise HTTPException(status_code=403, detail="Patients can only cancel appointments")
        if (
            appointment_in.notes
            or appointment_in.meeting_link
            or appointment_in.scheduled_at is not None
            or appointment_in.duration_minutes is not None
        ):
            raise HTTPException(
                status_code=403,
                detail="Patients cannot modify appointment time, duration, notes, or meeting links",
            )

    updated = AppointmentService.update_appointment(db, db_obj=db_obj, data=appointment_in)
    return AppointmentService.enrich_responses(db, [updated])[0]


@router.delete("/{id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_appointment(
    id: UUID,
    db: Session = Depends(get_db),
    current_user: CurrentUser = Depends(get_current_user),
):
    """Delete an appointment. Only Admin or Owner can delete."""
    db_obj = AppointmentService.get_appointment(
        db,
        appointment_id=id,
        user_id=current_user.id,
        user_role=current_user.role,
    )
    if current_user.role != USERTYPE.ADMIN and db_obj.patient_id != current_user.id:
        raise HTTPException(
            status_code=403,
            detail="Not enough permissions to delete this appointment",
        )
    AppointmentService.delete_appointment(db, db_obj=db_obj)
    return None
