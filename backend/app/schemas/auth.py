"""Request/response schemas for authentication and profile endpoints.

Authentication is Google-only: the client posts a Google ID token to
``POST /auth/google``. There is no password registration or login.
"""

import re
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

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


class GoogleLoginRequest(BaseModel):
    """A Google ID token from Google Identity Services."""

    model_config = ConfigDict(extra="forbid")

    credential: str = Field(min_length=10, max_length=10000)


class UserOut(BaseModel):
    """Public representation of a user. Never includes credentials."""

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
