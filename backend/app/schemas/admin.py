"""Request/response schemas for administrator configuration (Step 7).

Admin representations never include password hashes. Unknown fields are
rejected (``extra="forbid"``) so, for example, an email change attempted
through ``PATCH /admin/users/{id}`` fails with ``422`` instead of being
silently ignored — email is the login identity and is not editable here.
"""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.security import validate_password_policy
from app.models.enums import UserRole
from app.schemas.auth import normalise_email, normalise_phone


def _strip_required_name(value: str, label: str) -> str:
    name = value.strip()
    if len(name) < 2:
        raise ValueError(f"{label} must be at least 2 characters long.")
    return name


def _strip_optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    text = value.strip()
    return text or None


class AdminUserCreate(BaseModel):
    """Create a user of any role (admin only)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=120)
    email: str = Field(max_length=255)
    password: str
    phone: str | None = Field(default=None, max_length=32)
    role: UserRole = UserRole.CITIZEN
    department_id: int | None = None
    is_active: bool = True

    _validate_email = field_validator("email")(normalise_email)
    _validate_phone = field_validator("phone")(normalise_phone)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        return _strip_required_name(value, "Name")

    @field_validator("password")
    @classmethod
    def _check_password(cls, value: str) -> str:
        return validate_password_policy(value)


class AdminUserUpdate(BaseModel):
    """Partial user update. Email/password are deliberately absent."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=2, max_length=120)
    phone: str | None = Field(default=None, max_length=32)
    role: UserRole | None = None
    department_id: int | None = None
    is_active: bool | None = None

    _validate_phone = field_validator("phone")(normalise_phone)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _strip_required_name(value, "Name")


class DepartmentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    department_name: str = Field(min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    is_active: bool = True

    @field_validator("department_name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        return _strip_required_name(value, "Department name")

    @field_validator("description")
    @classmethod
    def _strip_description(cls, value: str | None) -> str | None:
        return _strip_optional_text(value)


class DepartmentUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    department_name: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    is_active: bool | None = None

    @field_validator("department_name")
    @classmethod
    def _strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _strip_required_name(value, "Department name")

    @field_validator("description")
    @classmethod
    def _strip_description(cls, value: str | None) -> str | None:
        return _strip_optional_text(value)


class DepartmentOut(BaseModel):
    department_id: int
    department_name: str
    description: str | None
    is_active: bool


class CategoryCreate(BaseModel):
    """Create a category. ``department_id=None`` means unmapped: complaints
    in the category go to the admin review queue."""

    model_config = ConfigDict(extra="forbid")

    category_name: str = Field(min_length=2, max_length=120)
    department_id: int | None = None
    sla_hours: int = Field(gt=0)
    is_active: bool = True

    @field_validator("category_name")
    @classmethod
    def _strip_name(cls, value: str) -> str:
        return _strip_required_name(value, "Category name")


class CategoryUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category_name: str | None = Field(default=None, min_length=2, max_length=120)
    department_id: int | None = None
    sla_hours: int | None = Field(default=None, gt=0)
    is_active: bool | None = None

    @field_validator("category_name")
    @classmethod
    def _strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _strip_required_name(value, "Category name")


class AuditLogOut(BaseModel):
    log_id: int
    user_id: int | None
    actor_name: str | None
    action: str
    entity_type: str
    entity_id: int | None
    details: dict[str, Any] | None
    created_at: datetime
