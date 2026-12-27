"""In-app notification creation helpers.

Notifications are rows in the ``notifications`` table, created inside the
caller's transaction (these helpers never commit). Messages should include
the public complaint reference (e.g. ``CT-000042``) so the notification is
meaningful on its own; ``complaint_id`` provides the deep link.
"""

from collections.abc import Iterable

from sqlalchemy.orm import Session

from app.models import Notification


def notify(
    db: Session,
    user_id: int,
    message: str,
    complaint_id: int | None = None,
) -> Notification:
    """Add one notification for ``user_id`` to the current transaction."""
    notification = Notification(user_id=user_id, complaint_id=complaint_id, message=message)
    db.add(notification)
    return notification


def notify_many(
    db: Session,
    user_ids: Iterable[int],
    message: str,
    complaint_id: int | None = None,
) -> list[Notification]:
    """Add the same notification for several users, de-duplicated in order."""
    seen: set[int] = set()
    notifications: list[Notification] = []
    for user_id in user_ids:
        if user_id in seen:
            continue
        seen.add(user_id)
        notifications.append(notify(db, user_id, message, complaint_id))
    return notifications
