import hmac
import uuid
from typing import Any, Optional
from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.api.v1 import deps
from app.api.v1.pagination import Pagination, get_pagination
from app.core.config import settings
from app.db.helpers import active
from app.models.admin import Admin
from app.models.audit import PhiAccessLog
from sqlalchemy import or_
from app.models.enums import ApprovalStatusEnum, USERTYPE
from app.models.specialist import Specialist
from app.schemas.admin import AdminCreate, AdminUpdate, AdminResponse, SpecialistApprovalRequest
from app.schemas.specialist import SpecialistDetailResponse
from app.services.admin_service import AdminService
from app.services.audit_service import AuditService

router = APIRouter()

@router.post("/", response_model=AdminResponse, status_code=status.HTTP_201_CREATED)
def create_admin(
    *,
    db: Session = Depends(deps.get_db),
    admin_in: AdminCreate,
    current_admin: Admin = Depends(deps.get_current_superadmin),
) -> Any:
    """Create new admin."""
    return AdminService.create_admin(db=db, admin_in=admin_in)

@router.get("/me", response_model=AdminResponse)
def get_my_admin_profile(
    current_admin: Admin = Depends(deps.get_current_admin),
) -> Any:
    """Return the authenticated admin's own profile and role (G-02)."""
    return current_admin


@router.get("/specialists")
def list_specialists_for_admin(
    *,
    db: Session = Depends(deps.get_db),
    current_admin: Admin = Depends(deps.get_current_admin),
    approval_status: Optional[ApprovalStatusEnum] = None,
    q: Optional[str] = None,
    pagination: Pagination = Depends(get_pagination),
) -> dict:
    """List specialists across all approval statuses for admin review queue (G-01)."""
    query = active(db.query(Specialist), Specialist)
    if approval_status is not None:
        query = query.filter(Specialist.approval_status == approval_status)
    if q and q.strip():
        term = f"%{q.strip()}%"
        query = query.filter(
            or_(
                Specialist.first_name.ilike(term),
                Specialist.last_name.ilike(term),
                Specialist.email.ilike(term),
                Specialist.city.ilike(term),
            )
        )
    total = query.count()
    rows = (
        query.order_by(Specialist.created_at.desc())
        .offset(pagination.offset)
        .limit(pagination.page_size)
        .all()
    )
    return {
        "specialists": [SpecialistDetailResponse.model_validate(s).model_dump(mode="json") for s in rows],
        "total": total,
        "page": pagination.page,
        "page_size": pagination.page_size,
    }


@router.patch("/specialists/{id}/approval")
def update_specialist_approval(
    *,
    db: Session = Depends(deps.get_db),
    id: uuid.UUID,
    body: SpecialistApprovalRequest,
    current_admin: Admin = Depends(deps.get_current_admin),
) -> dict:
    """Approve, reject, suspend, or review a specialist account (Story 05)."""
    specialist = active(db.query(Specialist).filter(Specialist.id == id), Specialist).first()
    if not specialist:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Specialist not found")

    specialist.approval_status = body.approval_status
    specialist.updated_by = str(current_admin.id)
    db.commit()
    db.refresh(specialist)

    AuditService.record_phi_access(
        db,
        actor_id=current_admin.id,
        actor_role=USERTYPE.ADMIN,
        action=f"specialist_approval_{body.approval_status.value}",
        resource_type="specialist",
        resource_id=specialist.id,
    )
    return {
        "id": str(specialist.id),
        "approval_status": specialist.approval_status.value,
        "is_publicly_available": specialist.is_publicly_available,
    }


@router.get("/audit-logs")
def list_phi_audit_logs(
    *,
    db: Session = Depends(deps.get_db),
    current_admin: Admin = Depends(deps.get_current_superadmin),
    pagination: Pagination = Depends(get_pagination),
    actor_role: Optional[USERTYPE] = None,
    action: Optional[str] = None,
    resource_type: Optional[str] = None,
) -> dict:
    """List PHI access audit logs (SuperAdmin only; Story 21, G-12)."""
    query = active(db.query(PhiAccessLog), PhiAccessLog)
    if actor_role is not None:
        query = query.filter(PhiAccessLog.actor_role == actor_role)
    if action and action.strip():
        query = query.filter(PhiAccessLog.action.ilike(f"%{action.strip()}%"))
    if resource_type and resource_type.strip():
        query = query.filter(PhiAccessLog.resource_type == resource_type.strip())
    total = query.count()
    rows = (
        query.order_by(PhiAccessLog.created_at.desc())
        .offset(pagination.offset)
        .limit(pagination.page_size)
        .all()
    )
    return {
        "logs": [
            {
                "id": str(r.id),
                "actor_id": str(r.actor_id),
                "actor_role": r.actor_role.value,
                "action": r.action,
                "resource_type": r.resource_type,
                "resource_id": str(r.resource_id),
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ],
        "total": total,
        "page": pagination.page,
        "page_size": pagination.page_size,
    }


@router.get("/{id}", response_model=AdminResponse)
def get_admin(
    *,
    db: Session = Depends(deps.get_db),
    id: uuid.UUID,
    current_admin: Admin = Depends(deps.get_current_superadmin),
) -> Any:
    """Get admin by ID."""
    return AdminService.get_admin(db=db, admin_id=id)

@router.patch("/{id}", response_model=AdminResponse)
def update_admin(
    *,
    db: Session = Depends(deps.get_db),
    id: uuid.UUID,
    admin_in: AdminUpdate,
    current_admin: Admin = Depends(deps.get_current_superadmin),
) -> Any:
    """Update an admin."""
    return AdminService.update_admin(db=db, admin_id=id, admin_in=admin_in)

@router.get("/", response_model=list[AdminResponse])
def get_admins(
    db: Session = Depends(deps.get_db),
    current_admin: Admin = Depends(deps.get_current_superadmin),
    skip: int = 0,
    limit: int = 100,
) -> Any:
    """Retrieve admins."""
    return AdminService.list_admins(db=db, skip=skip, limit=limit)

@router.post("/setup-superadmin", response_model=AdminResponse, status_code=status.HTTP_201_CREATED)
def setup_superadmin(
    *,
    db: Session = Depends(deps.get_db),
    registration_key: Optional[str] = Header(default=None, alias="X-Admin-Registration-Key"),
) -> Any:
    """One-time setup for the superadmin; requires ADMIN_REGISTRATION_KEY header (D21-08)."""
    configured_key = settings.ADMIN_REGISTRATION_KEY
    if not configured_key or not registration_key or not hmac.compare_digest(
        registration_key, configured_key
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid or missing admin registration key.",
        )
    return AdminService.setup_superadmin(db=db)
