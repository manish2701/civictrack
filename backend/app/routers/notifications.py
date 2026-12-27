"""Notification endpoints (plan Section 10.5, Step 9).

Every endpoint is scoped to the caller: a user only ever sees and marks
their own notifications. Another user's notification id is a ``404``
(indistinguishable from missing), unauthenticated requests are ``401``.
Notification rows themselves are created by the lifecycle endpoints and
the SLA job (Steps 3-8); this router only reads/marks them.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi import status as http_status
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import CurrentUser
from app.models import Notification
from app.schemas.complaints import Page
from app.schemas.notifications import (
    MarkAllReadOut,
    NotificationOut,
    UnreadCountOut,
)

router = APIRouter(prefix="/api/v1/notifications", tags=["notifications"])


def _to_out(notification: Notification) -> NotificationOut:
    return NotificationOut(
        id=notification.notification_id,
        message=notification.message,
        complaint_id=notification.complaint_id,
        complaint_reference=(
            f"CT-{notification.complaint_id:06d}"
            if notification.complaint_id is not None
            else None
        ),
        is_read=notification.is_read,
        created_at=notification.created_at,
    )


@router.get("", response_model=Page[NotificationOut])
def list_notifications(
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    unread_only: Annotated[bool, Query()] = False,
    page: Annotated[int, Query()] = 1,
    page_size: Annotated[int, Query()] = 20,
) -> Page[NotificationOut]:
    """Own notifications, newest first, optionally unread only."""
    if page < 1 or not 1 <= page_size <= 100:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="page must be at least 1 and page_size between 1 and 100",
        )
    query = select(Notification).where(Notification.user_id == current_user.user_id)
    if unread_only:
        query = query.where(Notification.is_read.is_(False))
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(
        query.order_by(Notification.created_at.desc(), Notification.notification_id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return Page(
        items=[_to_out(row) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/unread-count", response_model=UnreadCountOut)
def unread_count(
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> UnreadCountOut:
    """Own unread count (polled by the bell every 30 seconds)."""
    count = (
        db.scalar(
            select(func.count())
            .select_from(Notification)
            .where(
                Notification.user_id == current_user.user_id,
                Notification.is_read.is_(False),
            )
        )
        or 0
    )
    return UnreadCountOut(unread_count=count)


@router.post("/read-all", response_model=MarkAllReadOut)
def mark_all_read(
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> MarkAllReadOut:
    """Mark all of the caller's unread notifications read.

    Registered before ``/{notification_id}/read`` so ``read-all`` is not
    captured as an id.
    """
    result = db.execute(
        update(Notification)
        .where(
            Notification.user_id == current_user.user_id,
            Notification.is_read.is_(False),
        )
        .values(is_read=True)
    )
    db.commit()
    return MarkAllReadOut(marked_read=result.rowcount or 0, unread_count=0)


@router.post("/{notification_id}/read", response_model=NotificationOut)
def mark_read(
    notification_id: int,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> NotificationOut:
    """Mark one own notification read (idempotent; others' ids are 404)."""
    notification = db.scalar(
        select(Notification).where(
            Notification.notification_id == notification_id,
            Notification.user_id == current_user.user_id,
        )
    )
    if notification is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail="Notification not found",
        )
    if not notification.is_read:
        notification.is_read = True
        db.commit()
        db.refresh(notification)
    return _to_out(notification)
