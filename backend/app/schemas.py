import math
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)

FLAG_KEY_PATTERN = re.compile(r"^[a-z0-9_-]{3,100}$")
RuleScalar = StrictBool | StrictInt | StrictFloat | StrictStr


def _normalize_email(value: object) -> object:
    if isinstance(value, str):
        return value.strip().lower()
    return value


def _validate_finite_scalar(item: RuleScalar) -> None:
    if isinstance(item, float) and not math.isfinite(item):
        raise ValueError("Numeric rule values must be finite.")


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


class ProjectCreateRequest(BaseModel):
    """Payload for creating a new project."""

    name: str

    @field_validator("name", mode="before")
    @classmethod
    def strip_and_validate_name(cls, value: object) -> str:
        """Trim surrounding spaces and enforce 1..100 characters."""
        if not isinstance(value, str):
            raise ValueError("Project name must be a string.")
        cleaned = value.strip()
        if not 1 <= len(cleaned) <= 100:
            raise ValueError("Project name must be between 1 and 100 characters.")
        return cleaned


class EnvironmentCreatedResponse(BaseModel):
    """Environment details returned ONCE with its plaintext API key."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    api_key: str
    api_key_prefix: str
    created_at: datetime


class EnvironmentResponse(BaseModel):
    """Environment details returned on reads (prefix only, never the key or hash)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    api_key_prefix: str
    created_at: datetime


class ProjectCreatedResponse(BaseModel):
    """Created project with dev/prod environments and one-time plaintext keys."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    created_at: datetime
    environments: list[EnvironmentCreatedResponse]


class ProjectResponse(BaseModel):
    """Project details with environments showing only key prefixes."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    created_at: datetime
    environments: list[EnvironmentResponse]


class RuleSchema(BaseModel):
    """Single attribute-targeting rule validated per Section 10.3."""

    attribute: str
    operator: Literal["equals", "not_equals", "in"]
    value: RuleScalar | list[RuleScalar]
    serve: StrictBool

    @field_validator("attribute", mode="before")
    @classmethod
    def validate_attribute(cls, value: object) -> str:
        if not isinstance(value, str):
            raise ValueError("Rule attribute must be a string.")
        cleaned = value.strip()
        if not 1 <= len(cleaned) <= 50:
            raise ValueError("Rule attribute must be between 1 and 50 characters.")
        return cleaned

    @model_validator(mode="after")
    def validate_operator_and_value(self) -> "RuleSchema":
        """Ensure value shape matches the chosen operator."""
        if self.operator == "in":
            if not isinstance(self.value, list):
                raise ValueError("The 'in' operator requires a list of values.")
            if not 1 <= len(self.value) <= 50:
                raise ValueError("The 'in' list must contain between 1 and 50 values.")
            for item in self.value:
                _validate_finite_scalar(item)
        else:
            if isinstance(self.value, list):
                raise ValueError(
                    f"The '{self.operator}' operator requires a string, number, or boolean."
                )
            _validate_finite_scalar(self.value)
        return self


class FlagCreateRequest(BaseModel):
    """Payload for creating a feature flag inside a project."""

    key: str
    description: str = Field(default="", max_length=500)
    default_value: StrictBool = False

    @field_validator("key")
    @classmethod
    def validate_flag_key(cls, value: str) -> str:
        """Enforce lowercase letters, digits, hyphens, and underscores (3 to 100 chars)."""
        if not FLAG_KEY_PATTERN.fullmatch(value):
            raise ValueError(
                "Flag key must be 3 to 100 characters of lowercase letters, "
                "digits, hyphens, or underscores."
            )
        return value


class FlagUpdateRequest(BaseModel):
    """Payload for updating a flag's description and/or default_value."""

    description: str | None = Field(default=None, max_length=500)
    default_value: StrictBool | None = None


class FlagSettingUpdateRequest(BaseModel):
    """Payload for partially updating a flag setting with optimistic locking."""

    enabled: StrictBool | None = None
    rollout_percent: Decimal | None = None
    rules: list[RuleSchema] | None = Field(default=None, max_length=20)
    expected_version: StrictInt = Field(ge=1)

    @field_validator("rollout_percent", mode="before")
    @classmethod
    def validate_rollout_percent(cls, value: object) -> Decimal | None:
        """Accept 0..100 with at most 2 decimal places; reject booleans and NaN."""
        if value is None:
            return None
        if isinstance(value, bool):
            raise ValueError("rollout_percent must be a number, not a boolean.")
        try:
            dec = Decimal(str(value))
        except (InvalidOperation, ValueError) as exc:
            raise ValueError("rollout_percent must be a valid number.") from exc
        if not dec.is_finite():
            raise ValueError("rollout_percent must be finite.")
        if dec < Decimal("0") or dec > Decimal("100"):
            raise ValueError("rollout_percent must be between 0 and 100.")
        exp = dec.normalize().as_tuple().exponent
        if isinstance(exp, int) and exp < -2:
            raise ValueError("rollout_percent may have at most 2 decimal places.")
        return dec.quantize(Decimal("0.01"))

    @model_validator(mode="after")
    def validate_at_least_one_field(self) -> "FlagSettingUpdateRequest":
        """Require at least one non-null changeable field alongside expected_version."""
        for field_name in ("enabled", "rollout_percent", "rules"):
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null.")
        if self.enabled is None and self.rollout_percent is None and self.rules is None:
            raise ValueError("At least one of enabled, rollout_percent, or rules must be provided.")
        return self


class FlagSettingResponse(BaseModel):
    """Per-environment flag setting state."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    flag_id: int
    environment_id: int
    enabled: bool
    rollout_percent: float
    rules: list[RuleSchema]
    version: int
    updated_at: datetime


class FlagResponse(BaseModel):
    """Feature flag with its per-environment settings."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    key: str
    description: str
    default_value: bool
    created_at: datetime
    settings: list[FlagSettingResponse]


class PaginatedFlagsResponse(BaseModel):
    """Paginated list of flags returned by GET /projects/{id}/flags."""

    items: list[FlagResponse]
    total: int
    page: int
    page_size: int
