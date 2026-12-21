"""PHI access audit logging helper (Story 21)."""

from uuid import UUID

from sqlalchemy.orm import Session

from app.models.audit import PhiAccessLog
from app.models.enums import USERTYPE


class AuditService:
    @staticmethod
    def record_phi_access(
        db: Session,
        *,
        actor_id: UUID,
        actor_role: USERTYPE,
        action: str,
        resource_type: str,
        resource_id: UUID,
    ) -> PhiAccessLog:
        """Persist a minimal, non-clinical audit entry for PHI access."""
        entry = PhiAccessLog(
            actor_id=actor_id,
            actor_role=actor_role,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            created_by=str(actor_id),
        )
        db.add(entry)
        db.commit()
        return entry

