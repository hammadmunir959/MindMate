from sqlalchemy import or_
from sqlalchemy.orm import Session
from uuid import UUID
from typing import List, Optional

from app.models.enums import AvailabilityStatusEnum, SpecialistTypeEnum
from app.models.specialist import Specialist
from app.schemas.specialist import SpecialistCreate, SpecialistUpdate
from app.core.security import get_password_hash
from app.db.helpers import active, apply_update
from app.services.email import email_service
from app.services.mailer import Mailer
from app.services.otp_service import OtpService

class SpecialistService:
    """Service class holding business logic for Specialists."""

    @staticmethod
    def create(
        db: Session,
        data: SpecialistCreate,
        *,
        mailer: Mailer = email_service,
    ) -> Specialist:
        db_obj = Specialist(
            first_name=data.first_name,
            last_name=data.last_name,
            email=data.email,
            phone=data.phone,
            cnic_number=data.cnic_number,
            gender=data.gender,
            specialist_type=data.specialist_type,
            years_experience=data.years_experience,
            city=data.city,
            country=data.country,
            address=data.address,
            clinic_name=data.clinic_name,
            consultation_fee=data.consultation_fee,
            bio=data.bio,
            languages_spoken=data.languages_spoken,
            hashed_password=get_password_hash(data.password),
        )
        db.add(db_obj)
        OtpService.issue_and_send(db_obj, mailer=mailer)
        db.commit()
        db.refresh(db_obj)

        return db_obj

    @staticmethod
    def get(db: Session, id: UUID) -> Optional[Specialist]:
        """Retrieves a single specialist by ID."""
        return active(db.query(Specialist).filter(Specialist.id == id), Specialist).first()

    @staticmethod
    def get_by_email(db: Session, email: str) -> Optional[Specialist]:
        """Retrieves a specialist by email."""
        return active(db.query(Specialist).filter(Specialist.email == email), Specialist).first()

    @staticmethod
    def list(
        db: Session,
        skip: int = 0,
        limit: int = 100,
        *,
        city: Optional[str] = None,
        specialist_type: Optional[SpecialistTypeEnum] = None,
        availability_status: Optional[AvailabilityStatusEnum] = None,
        max_fee: Optional[float] = None,
        q: Optional[str] = None,
    ) -> List[Specialist]:
        """
        Retrieves a paginated list of specialists for public browsing.
        Only returns specialists who are verified, approved, and active.
        """
        query = db.query(Specialist).filter(*Specialist.publicly_available_criteria())
        if city:
            query = query.filter(Specialist.city.ilike(city.strip()))
        if specialist_type is not None:
            query = query.filter(Specialist.specialist_type == specialist_type)
        if availability_status is not None:
            query = query.filter(Specialist.availability_status == availability_status)
        if max_fee is not None:
            query = query.filter(Specialist.consultation_fee <= max_fee)
        if q and q.strip():
            term = f"%{q.strip()}%"
            query = query.filter(
                or_(
                    Specialist.first_name.ilike(term),
                    Specialist.last_name.ilike(term),
                    Specialist.city.ilike(term),
                    Specialist.clinic_name.ilike(term),
                )
            )
        return query.offset(skip).limit(limit).all()

    @staticmethod
    def get_public(db: Session, id: UUID) -> Optional[Specialist]:
        """Public minimal card lookup — strictly approved, verified, active, non-deleted."""
        return (
            db.query(Specialist)
            .filter(Specialist.id == id, *Specialist.publicly_available_criteria())
            .first()
        )

    @staticmethod
    def update(db: Session, db_obj: Specialist, update_data: SpecialistUpdate) -> Specialist:
        """Updates an existing specialist using the update schema."""
        apply_update(db_obj, update_data)
        db.commit()
        db.refresh(db_obj)
        return db_obj

    @staticmethod
    def delete(db: Session, db_obj: Specialist) -> Specialist:
        """Performs soft delete on specialist."""
        db_obj.is_deleted = True
        db.commit()
        return db_obj
