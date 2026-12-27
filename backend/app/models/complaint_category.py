"""Complaint category model, mapped to a responsible department."""

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Identity, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class ComplaintCategory(Base):
    __tablename__ = "complaint_categories"
    __table_args__ = (CheckConstraint("sla_hours > 0", name="ck_categories_sla_hours_positive"),)

    category_id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    category_name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    # Null means unmapped: complaints in this category go to the admin review queue.
    department_id: Mapped[int | None] = mapped_column(
        ForeignKey("departments.department_id", ondelete="SET NULL"), nullable=True
    )
    sla_hours: Mapped[int] = mapped_column(Integer, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
