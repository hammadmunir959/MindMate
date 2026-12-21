from pydantic import BaseModel, EmailStr, Field


class LoginRequest(BaseModel):
    email: EmailStr
    password: str
    user_type: str  # patient, specialist, admin


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_type: str
    user_id: str
    admin_role: str | None = None


class VerifyOtpRequest(BaseModel):
    email: EmailStr
    otp: str = Field(..., min_length=4, max_length=10)
    user_type: str  # patient, specialist


class ResendOtpRequest(BaseModel):
    email: EmailStr
    user_type: str  # patient, specialist


class ForgotPasswordRequest(BaseModel):
    email: EmailStr
    user_type: str  # patient, specialist


class ResetPasswordRequest(BaseModel):
    email: EmailStr
    otp: str = Field(..., min_length=4, max_length=10)
    new_password: str = Field(..., min_length=8, max_length=128)
    user_type: str  # patient, specialist
