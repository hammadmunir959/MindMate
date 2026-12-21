from datetime import timedelta
from typing import Callable, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.v1.deps import is_account_enabled
from app.core.config import settings
from app.core.security import create_access_token, get_password_hash, verify_password
from app.db.session import get_db
from app.models.enums import USERTYPE
from app.schemas.auth import (
    ForgotPasswordRequest,
    LoginRequest,
    ResendOtpRequest,
    ResetPasswordRequest,
    TokenResponse,
    VerifyOtpRequest,
)
from app.services.admin_service import AdminService
from app.services.otp_service import OtpService
from app.services.patient_service import PatientService
from app.services.specialist_service import SpecialistService

router = APIRouter()

_USER_LOOKUP_BY_ROLE: dict[USERTYPE, Callable[[Session, str], Optional[object]]] = {
    USERTYPE.PATIENT: PatientService.get_patient_by_email,
    USERTYPE.SPECIALIST: SpecialistService.get_by_email,
    USERTYPE.ADMIN: AdminService.get_admin_by_email,
}


@router.post("/login", response_model=TokenResponse)
def login(data: LoginRequest, db: Session = Depends(get_db)):
    """Unified login for patients, specialists, and admins (CQ-08, CQ-22, D21-07)."""
    try:
        role = USERTYPE(data.user_type)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid user type")

    user = _USER_LOOKUP_BY_ROLE[role](db, data.email)
    hashed_password = getattr(user, "hashed_password", None) if user else None

    if not user or not hashed_password or not verify_password(data.password, hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not is_account_enabled(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is inactive or suspended.",
        )

    access_token_expires = timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(
        subject=user.id,
        user_type=role.value,
        expires_delta=access_token_expires,
    )

    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user_type": role.value,
        "user_id": str(user.id),
        "admin_role": user.role.value if role == USERTYPE.ADMIN and getattr(user, "role", None) else None,
    }


@router.get("/helplines")
def get_crisis_helplines():
    """Return config-managed Pakistan crisis helpline metadata (public, read-only)."""
    return {
        "emergency": settings.CRISIS_EMERGENCY_SERVICES,
        "umang": settings.CRISIS_UMANG_NUMBER,
        "rozan": settings.CRISIS_ROZAN_NUMBER,
        "verified_on": settings.CRISIS_HELPLINES_VERIFIED_ON,
    }


_OTP_LOOKUP_BY_ROLE: dict[USERTYPE, Callable[[Session, str], Optional[object]]] = {
    USERTYPE.PATIENT: PatientService.get_patient_by_email,
    USERTYPE.SPECIALIST: SpecialistService.get_by_email,
}


@router.post("/verify-otp")
def verify_otp(data: VerifyOtpRequest, db: Session = Depends(get_db)):
    """Verify email OTP for patient or specialist registration (D21-03)."""
    try:
        role = USERTYPE(data.user_type)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid user type")
    if role not in _OTP_LOOKUP_BY_ROLE:
        raise HTTPException(status_code=400, detail="OTP verification is only supported for patients and specialists.")

    user = _OTP_LOOKUP_BY_ROLE[role](db, data.email)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found.")

    ok, message = OtpService.verify(user, data.otp)
    if not ok:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=message)

    db.commit()
    return {"message": message, "is_verified": True}


@router.post("/resend-otp")
def resend_otp(data: ResendOtpRequest, db: Session = Depends(get_db)):
    """Re-issue and email a fresh verification OTP (D21-03)."""
    try:
        role = USERTYPE(data.user_type)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid user type")
    if role not in _OTP_LOOKUP_BY_ROLE:
        raise HTTPException(status_code=400, detail="OTP resend is only supported for patients and specialists.")

    user = _OTP_LOOKUP_BY_ROLE[role](db, data.email)
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found.")
    if getattr(user, "is_verified", False):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Account is already verified.")

    OtpService.issue_and_send(user)
    db.commit()
    return {"message": "Verification OTP sent."}


@router.post("/forgot-password")
def forgot_password(data: ForgotPasswordRequest, db: Session = Depends(get_db)):
    """Request a password reset OTP without revealing whether the email exists (Story 03)."""
    generic_response = {"message": "If an account exists for that email, a reset OTP has been sent."}
    try:
        role = USERTYPE(data.user_type)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid user type")
    if role not in _OTP_LOOKUP_BY_ROLE:
        raise HTTPException(
            status_code=400,
            detail="Password reset is only supported for patients and specialists.",
        )

    user = _OTP_LOOKUP_BY_ROLE[role](db, data.email)
    if user:
        OtpService.issue_password_reset(user)
        db.commit()
    return generic_response


@router.post("/reset-password")
def reset_password(data: ResetPasswordRequest, db: Session = Depends(get_db)):
    """Reset password using a single-use, non-expired OTP (Story 03)."""
    try:
        role = USERTYPE(data.user_type)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid user type")
    if role not in _OTP_LOOKUP_BY_ROLE:
        raise HTTPException(
            status_code=400,
            detail="Password reset is only supported for patients and specialists.",
        )

    user = _OTP_LOOKUP_BY_ROLE[role](db, data.email)
    if not user:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid OTP.")

    ok, message = OtpService.verify_password_reset(user, data.otp)
    if not ok:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=message)

    user.hashed_password = get_password_hash(data.new_password)
    db.commit()
    return {"message": "Password reset successfully."}
