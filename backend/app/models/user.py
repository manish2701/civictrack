"""User model. Authentication is Google-only: new Google emails become
citizens; the configured admin/officer/worker emails get those roles."""

from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Identity,
    String,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.enums import UserRole


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "role NOT IN ('OFFICER', 'WORKER') OR department_id IS NOT NULL",
            name="ck_users_department_required_for_staff",
        ),
    )

    user_id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    # Stored lowercase; uniqueness enforced here and normalised on write.
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    # Legacy column kept nullable for migration history; Google-only auth
    # stores no CivicTrack password (always NULL for new users).
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Google account subject id ("sub" claim), unique when present.
    google_sub: Mapped[str | None] = mapped_column(
        String(255), unique=True, index=True, nullable=True
    )
    role: Mapped[UserRole] = mapped_column(
        Enum(UserRole, name="user_role"), default=UserRole.CITIZEN, nullable=False
    )
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    department_id: Mapped[int | None] = mapped_column(
        ForeignKey("departments.department_id", ondelete="SET NULL"), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
