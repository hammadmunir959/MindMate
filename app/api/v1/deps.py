from dataclasses import dataclass
from typing import Callable, Type, TypeVar
from uuid import UUID

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.helpers import active
from app.db.session import get_db
from app.models.admin import Admin
from app.models.enums import AccountStatusEnum, AdminRoleEnum, USERTYPE
from app.models.patient import Patient
from app.models.specialist import Specialist

T = TypeVar("T")

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="api/v1/auth/login")
oauth2_scheme_optional = OAuth2PasswordBearer(tokenUrl="api/v1/auth/login", auto_error=False)


@dataclass(frozen=True)
class CurrentUser:
    """Typed representation of the authenticated principal from JWT (CQ-04)."""

    id: UUID
    role: USERTYPE


def get_current_user_payload(token: str = Depends(oauth2_scheme)) -> dict:
    """Decodes JWT and returns payload."""
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
        user_id: str | None = payload.get("sub")
        user_type: str | None = payload.get("user_type")
        if user_id is None or user_type is None:
            raise credentials_exception
    except JWTError:
        raise credentials_exception

    return {"user_id": user_id, "user_type": user_type}


def get_current_user(payload: dict = Depends(get_current_user_payload)) -> CurrentUser:
    """Parses and validates user_id and role into a CurrentUser object (CQ-04)."""
    try:
        role = USERTYPE(payload.get("user_type"))
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid user role in token.",
        )
    try:
        user_id = UUID(payload.get("user_id"))
    except (TypeError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid user ID format in token.",
        )
    return CurrentUser(id=user_id, role=role)


def get_optional_current_user(token: str | None = Depends(oauth2_scheme_optional)) -> CurrentUser | None:
    """Best-effort auth parser for public read endpoints that reveal caller-only flags (e.g. is_owner)."""
    if not token:
        return None
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
        user_id = payload.get("sub")
        user_type = payload.get("user_type")
        if not user_id or not user_type:
            return None
        return CurrentUser(id=UUID(user_id), role=USERTYPE(user_type))
    except (JWTError, ValueError, TypeError):
        return None


def is_account_enabled(user: object) -> bool:
    """Single source of truth for whether a non-deleted account can act (D-22, D21-04)."""
    if hasattr(user, "is_active") and not getattr(user, "is_active"):
        return False
    status_val = getattr(user, "account_status", None) or getattr(user, "status", None)
    if status_val is not None and status_val != AccountStatusEnum.ACTIVE:
        return False
    return True


def _current(model: Type[T], required_role: USERTYPE, label: str) -> Callable[..., T]:
    """Factory for role-guarded current-user dependencies (CQ-03)."""

    def _dependency(
        current_user: CurrentUser = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> T:
        if current_user.role != required_role:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Not authorized, require {label.lower()} role.",
            )
        user = active(db.query(model).filter(model.id == current_user.id), model).first()
        if not user:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{label} not found")
        if not is_account_enabled(user):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"{label} account is inactive or suspended.",
            )
        return user

    return _dependency


get_current_specialist = _current(Specialist, USERTYPE.SPECIALIST, "Specialist")
get_current_patient = _current(Patient, USERTYPE.PATIENT, "Patient")
get_current_admin = _current(Admin, USERTYPE.ADMIN, "Admin")


def get_current_superadmin(
    current_admin: Admin = Depends(get_current_admin),
) -> Admin:
    """Returns the current admin if they are a super admin."""
    if current_admin.role != AdminRoleEnum.SUPER_ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized, require super admin role.",
        )
    return current_admin
