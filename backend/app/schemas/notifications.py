"""Response schemas for in-app notifications (plan Section 10.5, Step 9)."""

from datetime import datetime

from pydantic import BaseModel


class NotificationOut(BaseModel):
    """One notification; ``complaint_id``/``complaint_reference`` deep-link."""

    id: int
    message: str
    complaint_id: int | None
    complaint_reference: str | None
    is_read: bool
    created_at: datetime


class UnreadCountOut(BaseModel):
    unread_count: int


class MarkAllReadOut(BaseModel):
    marked_read: int
    unread_count: int
