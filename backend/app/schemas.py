from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


def _normalize_email(value: object) -> object:
    if isinstance(value, str):
        return value.strip().lower()
    return value


class RegisterRequest(BaseModel):
    """Payload for creating a new dashboard user account."""

    email: EmailStr
    password: str

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: object) -> object:
        """Strip surrounding whitespace and lowercase email before validation."""
        return _normalize_email(value)

    @field_validator("password")
    @classmethod
    def validate_password_bounds(cls, value: str) -> str:
        """Enforce minimum 10 characters and bcrypt's 72-byte UTF-8 maximum."""
        if len(value) < 10:
            raise ValueError("Password must be at least 10 characters long.")
        if len(value.encode("utf-8")) > 72:
            raise ValueError("Password must be at most 72 bytes long.")
        return value


class LoginRequest(BaseModel):
    """Payload for logging into the dashboard."""

    email: EmailStr
    password: str = Field(min_length=1)

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, value: object) -> object:
        """Strip surrounding whitespace and lowercase email before validation."""
        return _normalize_email(value)


class TokenResponse(BaseModel):
    """JWT access token returned upon successful login."""

    access_token: str
    token_type: str = "bearer"
    expires_in: int


class UserResponse(BaseModel):
    """Public representation of a dashboard user (never includes password_hash)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    created_at: datetime
