"""Request/response schemas for authentication and profile endpoints."""

import re
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.security import validate_password_policy
from app.models.enums import UserRole

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PHONE_RE = re.compile(r"^[+0-9][0-9\s-]{6,31}$")


def normalise_email(value: str) -> str:
    email = value.strip().lower()
    if not _EMAIL_RE.match(email):
        raise ValueError("Enter a valid email address.")
    return email


def normalise_phone(value: str | None) -> str | None:
    if value is None:
        return None
    phone = value.strip()
    if not phone:
        return None
    if not _PHONE_RE.match(phone):
        raise ValueError("Enter a valid phone number.")
    return phone


class RegisterRequest(BaseModel):
    """Public registration. Always creates a CITIZEN.

    A ``role`` field sent by the client is accepted and deliberately
    ignored: privileged roles are provisioned by an administrator or
    seed data, never through public registration.
    """

    name: str = Field(min_length=2, max_length=120)
    email: str = Field(max_length=255)
    password: str
    phone: str | None = Field(default=None, max_length=32)
    role: str | None = Field(default=None, exclude=True)

    _validate_email = field_validator("email")(normalise_email)
    _validate_phone = field_validator("phone")(normalise_phone)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        name = value.strip()
        if len(name) < 2:
            raise ValueError("Name must be at least 2 characters long.")
        return name

    @field_validator("password")
    @classmethod
    def _check_password(cls, value: str) -> str:
        return validate_password_policy(value)


class LoginRequest(BaseModel):
    email: str = Field(max_length=255)
    password: str

    _validate_email = field_validator("email")(normalise_email)


class UserOut(BaseModel):
    """Public representation of a user. Never includes the password hash."""

    user_id: int
    name: str
    email: str
    role: UserRole
    phone: str | None
    department_id: int | None
    department_name: str | None
    is_active: bool
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class ProfileUpdateRequest(BaseModel):
    """Profile fields a user may change about themselves.

    Unknown fields (``role``, ``email``, ``department_id``, ``is_active``,
    ...) are rejected with ``422`` so profile updates can never be used
    for privilege escalation.
    """

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=2, max_length=120)
    phone: str | None = Field(default=None, max_length=32)

    _validate_phone = field_validator("phone")(normalise_phone)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        name = value.strip()
        if len(name) < 2:
            raise ValueError("Name must be at least 2 characters long.")
        return name
