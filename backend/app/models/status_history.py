"""Status history model: one row per complaint status transition."""

from datetime import datetime

from sqlalchemy import DateTime, Enum, ForeignKey, Identity, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.enums import ComplaintStatus


class StatusHistory(Base):
    __tablename__ = "status_history"

    history_id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    complaint_id: Mapped[int] = mapped_column(
        ForeignKey("complaints.complaint_id", ondelete="CASCADE"), nullable=False
    )
    # Null on the creation row.
    old_status: Mapped[ComplaintStatus | None] = mapped_column(
        Enum(ComplaintStatus, name="complaint_status"), nullable=True
    )
    new_status: Mapped[ComplaintStatus] = mapped_column(
        Enum(ComplaintStatus, name="complaint_status"), nullable=False
    )
    # Null for system transitions (e.g. VERIFIED -> CLOSED).
    updated_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.user_id", ondelete="SET NULL"), nullable=True
    )
    remarks: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
