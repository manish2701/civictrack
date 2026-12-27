"""Complaint image (evidence) model.

Citizen evidence is always BEFORE (including reopening photos); worker
resolution evidence is always AFTER. Old evidence is never deleted.
"""

from datetime import datetime

from sqlalchemy import DateTime, Enum, ForeignKey, Identity, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.enums import ImageType


class ComplaintImage(Base):
    __tablename__ = "complaint_images"

    image_id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    complaint_id: Mapped[int] = mapped_column(
        ForeignKey("complaints.complaint_id", ondelete="CASCADE"), nullable=False
    )
    # Relative path under the uploads folder; never the original filename.
    image_url: Mapped[str] = mapped_column(String(512), nullable=False)
    image_type: Mapped[ImageType] = mapped_column(
        Enum(ImageType, name="image_type"), nullable=False
    )
    uploaded_by: Mapped[int] = mapped_column(
        ForeignKey("users.user_id", ondelete="RESTRICT"), nullable=False
    )
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
