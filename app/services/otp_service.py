"""Shared OTP issuance and verification helper (CQ-07, D21-03, Story 03)."""

import hmac
from datetime import datetime, timedelta, timezone
from typing import Any

from app.core.security import generate_otp
from app.services.email import email_service
from app.services.mailer import Mailer

DEFAULT_OTP_TTL_MINUTES = 15
RESET_OTP_TTL_MINUTES = 60


class OtpService:
    @staticmethod
    def issue_and_send(user: Any, *, mailer: Mailer = email_service) -> str:
        """Assign a fresh OTP + timestamp to the user record and email it."""
        otp = generate_otp()
        user.verification_otp = otp
        user.otp_created_at = datetime.now(timezone.utc)
        mailer.send_verification_otp(
            email=user.email,
            name=f"{user.first_name} {user.last_name}",
            otp=otp,
        )
        return otp

    @staticmethod
    def issue_password_reset(user: Any, *, mailer: Mailer = email_service) -> str:
        """Assign a fresh password reset OTP and send it via email."""
        otp = generate_otp()
        user.verification_otp = otp
        user.otp_created_at = datetime.now(timezone.utc)
        mailer.send_password_reset_otp(email=user.email, otp=otp)
        return otp

    @staticmethod
    def _check_otp(user: Any, otp: str, ttl_minutes: int) -> tuple[bool, str]:
        stored_otp = getattr(user, "verification_otp", None)
        created_at = getattr(user, "otp_created_at", None)
        if not stored_otp or not created_at:
            return False, "No active OTP found."
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) - created_at > timedelta(minutes=ttl_minutes):
            return False, "OTP has expired."
        if not hmac.compare_digest(str(stored_otp), str(otp)):
            return False, "Invalid OTP."
        return True, "ok"

    @staticmethod
    def verify(
        user: Any,
        otp: str,
        *,
        ttl_minutes: int = DEFAULT_OTP_TTL_MINUTES,
    ) -> tuple[bool, str]:
        """Verify a single-use account verification OTP and mark the account verified."""
        if getattr(user, "is_verified", False):
            return False, "Account is already verified."
        ok, message = OtpService._check_otp(user, otp, ttl_minutes)
        if not ok:
            return False, message

        user.is_verified = True
        user.verification_otp = None
        user.otp_created_at = None
        return True, "Email verified successfully."

    @staticmethod
    def verify_password_reset(
        user: Any,
        otp: str,
        *,
        ttl_minutes: int = RESET_OTP_TTL_MINUTES,
    ) -> tuple[bool, str]:
        """Verify a single-use password reset OTP without touching verification state."""
        ok, message = OtpService._check_otp(user, otp, ttl_minutes)
        if not ok:
            return False, message

        user.verification_otp = None
        user.otp_created_at = None
        return True, "Password reset OTP verified."
