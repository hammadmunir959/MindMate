from sqlalchemy.orm import Session
from sqlalchemy import and_, or_
from uuid import UUID
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Tuple
from fastapi import HTTPException, status

from app.db.helpers import active, apply_update
from app.models.appointment import Appointment
from app.models.patient import AssessmentSession, Patient
from app.models.specialist import Specialist
from app.models.enums import (
    AppointmentStatusEnum,
    AvailabilityStatusEnum,
    ConsultationModeEnum,
    USERTYPE,
)
from app.schemas.appointment import AppointmentCreate, AppointmentResponse, AppointmentUpdate
from app.services.email import email_service
from app.services.mailer import Mailer

_ALLOWED_STATUS_TRANSITIONS: dict[AppointmentStatusEnum, set[AppointmentStatusEnum]] = {
    AppointmentStatusEnum.PENDING: {AppointmentStatusEnum.APPROVED, AppointmentStatusEnum.CANCELLED},
    AppointmentStatusEnum.APPROVED: {AppointmentStatusEnum.COMPLETED, AppointmentStatusEnum.CANCELLED},
    AppointmentStatusEnum.CANCELLED: set(),
    AppointmentStatusEnum.COMPLETED: set(),
}

class AppointmentService:
    """Service class for Appointment logic in app"""

    @staticmethod
    def create_appointment(db: Session, patient_id: UUID, data: AppointmentCreate) -> Appointment:
        """Creates a new appointment with eligibility, session ownership, and locked collision check."""
        # 0a. Validate scheduled_at is in the future (D21-09)
        scheduled_at = data.scheduled_at
        if scheduled_at.tzinfo is None:
            scheduled_at = scheduled_at.replace(tzinfo=timezone.utc)
        if scheduled_at <= datetime.now(timezone.utc):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Appointment must be scheduled in the future.",
            )

        # 0b. Lock specialist row to serialize concurrent bookings (D21-10)
        #     and verify approved, verified, active, non-deleted, and accepting patients (D21-09)
        specialist = (
            db.query(Specialist)
            .filter(Specialist.id == data.specialist_id, *Specialist.publicly_available_criteria())
            .with_for_update()
            .first()
        )
        if not specialist:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Specialist not available for booking.",
            )
        if specialist.availability_status != AvailabilityStatusEnum.ACCEPTING_NEW_PATIENTS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Specialist is not currently accepting new patients.",
            )

        # 0c. Enforce ownership on optional assessment_session_id (D21-09)
        if data.assessment_session_id is not None:
            session_row = active(
                db.query(AssessmentSession).filter(AssessmentSession.id == data.assessment_session_id),
                AssessmentSession,
            ).first()
            if not session_row:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Assessment session not found.",
                )
            if session_row.patient_id != patient_id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Not authorized to attach this assessment session.",
                )

        # 1. Collision detection (Specialist and Patient)
        new_start = scheduled_at
        new_end = new_start + timedelta(minutes=data.duration_minutes)

        # Check for conflicts for both specialist and patient
        # Conflicts are existing appointments that overlap and are not cancelled
        conflict = active(
            db.query(Appointment).filter(
                or_(
                    Appointment.specialist_id == data.specialist_id,
                    Appointment.patient_id == patient_id
                ),
                Appointment.status != AppointmentStatusEnum.CANCELLED,
                and_(
                    Appointment.scheduled_at < new_end,
                    (Appointment.scheduled_at + Appointment.duration_minutes * timedelta(minutes=1)) > new_start
                )
            ),
            Appointment,
        ).first()

        if conflict:
            role = "Specialist" if conflict.specialist_id == data.specialist_id else "You"
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"{role} already has an appointment during this time."
            )

        # 2. Create the appointment
        db_obj = Appointment(
            patient_id=patient_id,
            specialist_id=data.specialist_id,
            assessment_session_id=data.assessment_session_id,
            scheduled_at=data.scheduled_at,
            duration_minutes=data.duration_minutes,
            appointment_type=data.appointment_type,
            reason=data.reason,
            status=AppointmentStatusEnum.PENDING
        )
        
        db.add(db_obj)
        db.commit()
        db.refresh(db_obj)
        return db_obj

    @staticmethod
    def get_appointment(db: Session, appointment_id: UUID, user_id: UUID, user_role: str) -> Appointment:
        """Retrieves an appointment with ownership enforcement"""
        appointment = active(
            db.query(Appointment).filter(Appointment.id == appointment_id),
            Appointment,
        ).first()
        
        if not appointment:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Appointment not found")

        # Ownership check
        if user_role == USERTYPE.ADMIN:
            return appointment
        
        if str(appointment.patient_id) != str(user_id) and str(appointment.specialist_id) != str(user_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, 
                detail="You do not have permission to view this appointment"
            )
            
        return appointment

    @staticmethod
    def update_appointment(
        db: Session,
        db_obj: Appointment,
        data: AppointmentUpdate,
        *,
        mailer: Mailer = email_service,
    ) -> Appointment:
        """Updates appointment status (enforcing valid transitions) and meeting links."""
        if data.status is not None and data.status != db_obj.status:
            allowed = _ALLOWED_STATUS_TRANSITIONS.get(db_obj.status, set())
            if data.status not in allowed:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Cannot transition appointment from {db_obj.status.value} to {data.status.value}.",
                )

        notify_approved = (
            data.status == AppointmentStatusEnum.APPROVED
            and db_obj.appointment_type == ConsultationModeEnum.ONLINE
        )
        if notify_approved and not db_obj.meeting_link:
            db_obj.meeting_link = f"https://meet.jit.si/MindMate-{db_obj.id}"

        apply_update(db_obj, data)
        db.commit()
        db.refresh(db_obj)

        # Send confirmation email after commit (CQ-19 / CQ-27)
        if notify_approved:
            patient = active(db.query(Patient).filter(Patient.id == db_obj.patient_id), Patient).first()
            specialist = active(
                db.query(Specialist).filter(Specialist.id == db_obj.specialist_id),
                Specialist,
            ).first()
            if patient and specialist:
                mailer.send_appointment_confirmed(
                    email=patient.email,
                    name=f"{patient.first_name} {patient.last_name}",
                    appointment_data={
                        "date": db_obj.scheduled_at.strftime("%B %d, %Y"),
                        "time": db_obj.scheduled_at.strftime("%I:%M %p"),
                        "specialist_name": f"{specialist.first_name} {specialist.last_name}",
                        "type": db_obj.appointment_type.value,
                        "meeting_link": db_obj.meeting_link,
                    },
                )
        return db_obj

    @staticmethod
    def list_appointments(
        db: Session, 
        user_id: UUID, 
        user_role: str,
        status: Optional[AppointmentStatusEnum] = None,
        page: int = 1,
        page_size: int = 20
    ) -> Tuple[List[Appointment], int]:
        """Lists appointments for a specific user (Patient or Specialist)"""
        
        query = active(db.query(Appointment), Appointment)
        
        if user_role == USERTYPE.PATIENT:
            query = query.filter(Appointment.patient_id == user_id)
        elif user_role == USERTYPE.SPECIALIST:
            query = query.filter(Appointment.specialist_id == user_id)
        # Admins can see all (or we could add filtering)

        if status:
            query = query.filter(Appointment.status == status)

        total = query.count()
        appointments = query.order_by(Appointment.scheduled_at.desc())\
                            .offset((page - 1) * page_size)\
                            .limit(page_size)\
                            .all()
        
        return appointments, total

    @staticmethod
    def delete_appointment(db: Session, db_obj: Appointment) -> Appointment:
        """Soft-deletes and cancels an appointment record (D-12, D-22, D21-06)."""
        db_obj.status = AppointmentStatusEnum.CANCELLED
        db_obj.is_deleted = True
        db.commit()
        db.refresh(db_obj)
        return db_obj

    @staticmethod
    def enrich_responses(db: Session, appointments: List[Appointment]) -> List[AppointmentResponse]:
        """Bulk-populate display names and session_id string ref without N+1 queries (G-06)."""
        if not appointments:
            return []
        spec_ids = {a.specialist_id for a in appointments if a.specialist_id}
        patient_ids = {a.patient_id for a in appointments if a.patient_id}
        session_ids = {a.assessment_session_id for a in appointments if a.assessment_session_id}

        specs = (
            {s.id: s for s in db.query(Specialist).filter(Specialist.id.in_(spec_ids)).all()}
            if spec_ids
            else {}
        )
        patients = (
            {p.id: p for p in db.query(Patient).filter(Patient.id.in_(patient_ids)).all()}
            if patient_ids
            else {}
        )
        sessions = (
            {
                s.id: s.session_id
                for s in db.query(AssessmentSession)
                .filter(AssessmentSession.id.in_(session_ids))
                .all()
            }
            if session_ids
            else {}
        )

        enriched: List[AppointmentResponse] = []
        for a in appointments:
            resp = AppointmentResponse.model_validate(a)
            if a.specialist_id in specs:
                s = specs[a.specialist_id]
                resp.specialist_name = f"Dr. {s.first_name} {s.last_name}"
            if a.patient_id in patients:
                p = patients[a.patient_id]
                resp.patient_name = f"{p.first_name} {p.last_name}"
            if a.assessment_session_id and a.assessment_session_id in sessions:
                resp.assessment_session_ref = sessions[a.assessment_session_id]
            enriched.append(resp)
        return enriched
