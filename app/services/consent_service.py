"""Patient consent service (Story 19)."""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.orm import Session

from app.db.helpers import active
from app.models.consent import PatientConsent

AI_SCREENING_CONSENT = "ai_screening"


class ConsentService:
    @staticmethod
    def record(
        db: Session,
        *,
        patient_id: UUID,
        consent_type: str = AI_SCREENING_CONSENT,
        policy_version: str = "1.0",
        granted: bool = True,
    ) -> PatientConsent:
        """Append a new consent record (grant or revocation)."""
        entry = PatientConsent(
            patient_id=patient_id,
            consent_type=consent_type,
            policy_version=policy_version,
            granted=granted,
            accepted_at=datetime.now(timezone.utc),
            created_by=str(patient_id),
        )
        db.add(entry)
        db.commit()
        db.refresh(entry)
        return entry

    @staticmethod
    def list_for_patient(db: Session, patient_id: UUID) -> list[PatientConsent]:
        """Return all non-deleted consent records for a patient, newest first."""
        return (
            active(
                db.query(PatientConsent).filter(PatientConsent.patient_id == patient_id),
                PatientConsent,
            )
            .order_by(PatientConsent.accepted_at.desc(), PatientConsent.created_at.desc())
            .all()
        )

    @staticmethod
    def has_active_consent(
        db: Session,
        patient_id: UUID,
        consent_type: str = AI_SCREENING_CONSENT,
    ) -> bool:
        """True only if the most recent record for this consent_type has granted=True."""
        latest = (
            active(
                db.query(PatientConsent).filter(
                    PatientConsent.patient_id == patient_id,
                    PatientConsent.consent_type == consent_type,
                ),
                PatientConsent,
            )
            .order_by(PatientConsent.accepted_at.desc(), PatientConsent.created_at.desc())
            .first()
        )
        return bool(latest and latest.granted)

