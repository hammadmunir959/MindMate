"""Patient privacy and AI screening consent records (Story 19)."""

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID

from .base import Base, BaseModel


class PatientConsent(Base, BaseModel):
    """Append-only record of a patient's explicit consent for AI screening / data processing."""

    __tablename__ = "patient_consents"

    patient_id = Column(UUID(as_uuid=True), ForeignKey("patients.id"), nullable=False, index=True)
    consent_type = Column(String(64), nullable=False, index=True)  # e.g. "ai_screening"
    policy_version = Column(String(32), nullable=False, default="1.0")
    granted = Column(Boolean, nullable=False, default=True)
    accepted_at = Column(DateTime(timezone=True), nullable=False)

