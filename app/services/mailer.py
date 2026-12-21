"""Mailer protocol for dependency inversion (CQ-27)."""

from typing import Protocol


class Mailer(Protocol):
    def send_verification_otp(self, email: str, name: str, otp: str) -> bool: ...

    def send_password_reset_otp(self, email: str, otp: str) -> bool: ...

    def send_appointment_confirmed(
        self, email: str, name: str, appointment_data: dict
    ) -> bool: ...
