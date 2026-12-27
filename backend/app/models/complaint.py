"""Complaint model.

`department_id` and `sla_deadline` are snapshotted from the category at
creation time; later configuration changes affect future complaints only.
`location` is a PostGIS geography point always set from latitude/longitude.
"""

from datetime import datetime

from geoalchemy2 import Geography
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Identity,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.enums import ComplaintStatus


class Complaint(Base):
    __tablename__ = "complaints"
    __table_args__ = (
        CheckConstraint("latitude >= -90 AND latitude <= 90", name="ck_complaints_latitude_range"),
        CheckConstraint(
            "longitude >= -180 AND longitude <= 180", name="ck_complaints_longitude_range"
        ),
        CheckConstraint("reopen_count >= 0", name="ck_complaints_reopen_count_nonnegative"),
        Index("ix_complaints_status", "status"),
        Index("ix_complaints_department_id", "department_id"),
        Index("ix_complaints_user_id", "user_id"),
        Index("ix_complaints_category_status", "category_id", "status"),
    )

    complaint_id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False
    )
    category_id: Mapped[int] = mapped_column(
        ForeignKey("complaint_categories.category_id", ondelete="RESTRICT"), nullable=False
    )
    department_id: Mapped[int | None] = mapped_column(
        ForeignKey("departments.department_id", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    address_landmark: Mapped[str | None] = mapped_column(String(255), nullable=True)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    location: Mapped[object] = mapped_column(
        Geography(geometry_type="POINT", srid=4326, spatial_index=True), nullable=False
    )
    status: Mapped[ComplaintStatus] = mapped_column(
        Enum(ComplaintStatus, name="complaint_status"),
        default=ComplaintStatus.SUBMITTED,
        nullable=False,
    )
    sla_deadline: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    is_overdue: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    reopen_count: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    @property
    def reference(self) -> str | None:
        """Public complaint reference, e.g. CT-000042. Computed, not stored."""
        if self.complaint_id is None:
            return None
        return f"CT-{self.complaint_id:06d}"
