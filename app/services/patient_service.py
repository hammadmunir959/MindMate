from sqlalchemy.orm import Session
from uuid import UUID
from typing import Optional
from fastapi import HTTPException, status

from app.models.patient import Patient
from app.schemas.patient import PatientCreate, PatientUpdate
from app.core.security import get_password_hash
from app.db.helpers import active, apply_update
from app.services.email import email_service
from app.services.mailer import Mailer
from app.services.otp_service import OtpService

class PatientService:
    @staticmethod
    def get_patient(db: Session, patient_id: UUID) -> Patient:
        patient = active(db.query(Patient).filter(Patient.id == patient_id), Patient).first()
        if not patient:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Patient not found"
            )
        return patient

    @staticmethod
    def get_patient_by_email(db: Session, email: str) -> Optional[Patient]:
        return active(db.query(Patient).filter(Patient.email == email), Patient).first()

    @staticmethod
    def create_patient(
        db: Session,
        patient_in: PatientCreate,
        *,
        mailer: Mailer = email_service,
    ) -> Patient:
        # Check if email is already registered
        if PatientService.get_patient_by_email(db, patient_in.email):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Email already exists"
            )

        # Hash password and create patient
        patient_data = patient_in.model_dump(exclude={"password"})
        hashed_password = get_password_hash(patient_in.password)
        
        patient = Patient(
            **patient_data,
            hashed_password=hashed_password,
        )
        db.add(patient)
        OtpService.issue_and_send(patient, mailer=mailer)
        db.commit()
        db.refresh(patient)

        return patient

    @staticmethod
    def update_patient(db: Session, patient_id: UUID, patient_in: PatientUpdate) -> Patient:
        patient = PatientService.get_patient(db, patient_id)
        apply_update(patient, patient_in)
        db.commit()
        db.refresh(patient)
        return patient
        
    @staticmethod
    def list_patients(db: Session, skip: int = 0, limit: int = 100) -> list[Patient]:
        return active(db.query(Patient), Patient).offset(skip).limit(limit).all()

    @staticmethod
    def list_assessments(
        db: Session, 
        patient_id: UUID, 
        page: int = 1, 
        page_size: int = 10,
        is_completed: Optional[bool] = None
    ) -> tuple[list, int]:
        """Lists assessment sessions for a patient with pagination and filtering."""
        from app.models.patient import AssessmentSession
        query = db.query(AssessmentSession).filter(AssessmentSession.patient_id == patient_id)
        
        if is_completed is not None:
            query = query.filter(AssessmentSession.is_completed == is_completed)
            
        total = query.count()
        results = query.order_by(AssessmentSession.created_at.desc())\
                       .offset((page - 1) * page_size)\
                       .limit(page_size)\
                       .all()
        return results, total

    @staticmethod
    def get_patients_by_specialist(db: Session, specialist_id: UUID) -> list[Patient]:
        """Returns distinct patients who have at least one appointment with the given specialist."""
        from app.models.appointment import Appointment
        return (
            active(
                db.query(Patient)
                .join(Appointment, Appointment.patient_id == Patient.id)
                .filter(Appointment.specialist_id == specialist_id),
                Patient,
            )
            .distinct()
            .all()
        )

    @staticmethod
    def is_patient_associated_with_specialist(db: Session, patient_id: UUID, specialist_id: UUID) -> bool:
        """Checks if a specialist has at least one active appointment with a given patient."""
        from app.models.appointment import Appointment
        return (
            active(
                db.query(Appointment).filter(
                    Appointment.specialist_id == specialist_id,
                    Appointment.patient_id == patient_id,
                ),
                Appointment,
            ).first()
            is not None
        )
