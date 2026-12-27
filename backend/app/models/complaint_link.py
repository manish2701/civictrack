"""Complaint link model: a linked duplicate report and its parent."""

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Identity, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class ComplaintLink(Base):
    __tablename__ = "complaint_links"
    __table_args__ = (
        CheckConstraint(
            "parent_complaint_id <> linked_complaint_id",
            name="ck_complaint_links_no_self_reference",
        ),
        UniqueConstraint(
            "parent_complaint_id", "linked_complaint_id", name="uq_complaint_links_pair"
        ),
    )

    link_id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    parent_complaint_id: Mapped[int] = mapped_column(
        ForeignKey("complaints.complaint_id", ondelete="CASCADE"), nullable=False
    )
    linked_complaint_id: Mapped[int] = mapped_column(
        ForeignKey("complaints.complaint_id", ondelete="CASCADE"), nullable=False
    )
    created_by: Mapped[int] = mapped_column(
        ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
