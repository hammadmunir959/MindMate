"""PHI access audit log model (Story 21). Never stores clinical text, symptoms, or contact info."""

from sqlalchemy import Column, Enum, String
from sqlalchemy.dialects.postgresql import UUID

from .base import Base, BaseModel
from .enums import USERTYPE


class PhiAccessLog(Base, BaseModel):
    """Tracks who accessed sensitive patient resources and when."""

    __tablename__ = "phi_access_logs"

    actor_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    actor_role = Column(Enum(USERTYPE), nullable=False)
    action = Column(String(64), nullable=False)  # e.g. "view_patient_profile"
    resource_type = Column(String(64), nullable=False)  # e.g. "patient", "assessment_session"
    resource_id = Column(UUID(as_uuid=True), nullable=False, index=True)

