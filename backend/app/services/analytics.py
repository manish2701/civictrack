"""Analytics computations (plan Section 10.6, Step 9).

Metric definitions, defined once here:

- **Scope:** admin = everything; officer = own department; citizen = own
  complaints; worker = complaints *currently* assigned to them (their
  task list). Department/worker/map analytics are officer+admin only
  (enforced in the router).
- **Average/median resolution time:** hours from ``created_at`` to the
  *first* ``RESOLVED`` history transition, for complaints first resolved
  in the selected period (``days``, default 30). Rejected complaints never
  reach RESOLVED, so they are excluded by construction. A reopened
  complaint counts once, at its first resolution.
- **Overdue count:** ``is_overdue = true`` in scope (Section 10.4).
- **Escalated count:** complaints with an unresolved escalation in scope.
- **Trend:** per UTC day over the last ``days`` days (today included),
  complaints submitted (``created_at``) vs first resolved, zero-filled.
- **Feedback:** count/average rating over feedback on in-scope complaints.
"""

import statistics
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import Select, exists, false, func, select
from sqlalchemy.orm import Session

from app.models import (
    Assignment,
    Complaint,
    ComplaintCategory,
    ComplaintStatus,
    Department,
    Escalation,
    Feedback,
    StatusHistory,
    User,
    UserRole,
)
from app.services.workflow import ELIGIBLE_OPEN_STATUSES

OPEN_STATUSES = ELIGIBLE_OPEN_STATUSES


def scoped_complaints(user: User) -> Select:
    """``select(Complaint)`` restricted to the viewer's analytics scope."""
    query = select(Complaint)
    if user.role is UserRole.ADMIN:
        return query
    if user.role is UserRole.CITIZEN:
        return query.where(Complaint.user_id == user.user_id)
    if user.role is UserRole.OFFICER:
        if user.department_id is None:
            return query.where(false())
        return query.where(Complaint.department_id == user.department_id)
    # WORKER: currently assigned tasks only.
    return query.where(
        exists(
            select(Assignment.assignment_id).where(
                Assignment.complaint_id == Complaint.complaint_id,
                Assignment.worker_id == user.user_id,
                Assignment.is_current.is_(True),
            )
        )
    )


def _scoped_ids(user: User) -> Select:
    return scoped_complaints(user).with_only_columns(Complaint.complaint_id)


def first_resolved_subquery() -> Select:
    """complaint_id + first RESOLVED timestamp per complaint."""
    return (
        select(
            StatusHistory.complaint_id.label("complaint_id"),
            func.min(StatusHistory.updated_at).label("first_resolved_at"),
        )
        .where(StatusHistory.new_status == ComplaintStatus.RESOLVED)
        .group_by(StatusHistory.complaint_id)
        .subquery()
    )


def resolution_hours(
    db: Session, user: User | None, days: int, now: datetime | None = None
) -> list[float]:
    """Resolution hours for complaints first resolved in the period.

    ``user=None`` means unscoped (public stats).
    """
    now = now or datetime.now(UTC)
    since = now - timedelta(days=days)
    first = first_resolved_subquery()
    query = (
        select(Complaint.created_at, first.c.first_resolved_at)
        .join(first, first.c.complaint_id == Complaint.complaint_id)
        .where(first.c.first_resolved_at >= since)
    )
    if user is not None:
        query = query.where(Complaint.complaint_id.in_(_scoped_ids(user)))
    hours = []
    for created_at, resolved_at in db.execute(query).all():
        delta = resolved_at - created_at
        hours.append(delta.total_seconds() / 3600)
    return hours


def mean_median(hours: list[float]) -> tuple[float | None, float | None]:
    if not hours:
        return None, None
    return round(statistics.fmean(hours), 2), round(statistics.median(hours), 2)


def summary(db: Session, user: User, days: int) -> dict:
    base = scoped_complaints(user)
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0

    status_rows = db.execute(
        select(Complaint.status, func.count())
        .where(Complaint.complaint_id.in_(_scoped_ids(user)))
        .group_by(Complaint.status)
    ).all()
    by_status = {status: 0 for status in ComplaintStatus}
    for status, count in status_rows:
        by_status[status] = count

    overdue = (
        db.scalar(
            select(func.count())
            .select_from(Complaint)
            .where(
                Complaint.complaint_id.in_(_scoped_ids(user)),
                Complaint.is_overdue.is_(True),
            )
        )
        or 0
    )
    escalated = (
        db.scalar(
            select(func.count(func.distinct(Escalation.complaint_id))).where(
                Escalation.resolved_at.is_(None),
                Escalation.complaint_id.in_(_scoped_ids(user)),
            )
        )
        or 0
    )
    feedback_count, average_rating = db.execute(
        select(func.count(Feedback.feedback_id), func.avg(Feedback.rating)).where(
            Feedback.complaint_id.in_(_scoped_ids(user))
        )
    ).one()

    hours = resolution_hours(db, user, days)
    average, median = mean_median(hours)
    return {
        "total": total,
        "open_count": sum(by_status[s] for s in OPEN_STATUSES),
        "resolved_count": by_status[ComplaintStatus.RESOLVED]
        + by_status[ComplaintStatus.VERIFIED],
        "closed_count": by_status[ComplaintStatus.CLOSED],
        "rejected_count": by_status[ComplaintStatus.REJECTED],
        "overdue_count": overdue,
        "escalated_count": escalated,
        "by_status": [
            {"status": status, "count": by_status[status]}
            for status in ComplaintStatus
        ],
        "period_days": days,
        "resolved_in_period": len(hours),
        "average_resolution_hours": average,
        "median_resolution_hours": median,
        "feedback_count": feedback_count or 0,
        "average_rating": (
            round(float(average_rating), 2) if average_rating is not None else None
        ),
    }


def by_category(db: Session, user: User) -> list[dict]:
    """Every category (incl. inactive/zero) with in-scope counts."""
    counts = (
        select(
            Complaint.category_id.label("category_id"),
            func.count().label("count"),
            func.count().filter(Complaint.is_overdue.is_(True)).label("overdue"),
        )
        .where(Complaint.complaint_id.in_(_scoped_ids(user)))
        .group_by(Complaint.category_id)
        .subquery()
    )
    rows = db.execute(
        select(
            ComplaintCategory.category_id,
            ComplaintCategory.category_name,
            func.coalesce(counts.c.count, 0),
            func.coalesce(counts.c.overdue, 0),
        )
        .outerjoin(counts, counts.c.category_id == ComplaintCategory.category_id)
        .order_by(ComplaintCategory.category_name)
    ).all()
    return [
        {
            "category_id": category_id,
            "category_name": name,
            "count": count,
            "overdue_count": overdue,
        }
        for category_id, name, count, overdue in rows
    ]


def by_department(db: Session, user: User) -> list[dict]:
    """Per-department counts. Admin: all + unrouted row; officer: own only."""
    escalated_ids = select(Escalation.complaint_id).where(
        Escalation.resolved_at.is_(None)
    )
    query = select(
        Complaint.department_id,
        func.count(),
        func.count().filter(Complaint.status.in_(OPEN_STATUSES)),
        func.count().filter(Complaint.is_overdue.is_(True)),
        func.count().filter(Complaint.complaint_id.in_(escalated_ids)),
    ).group_by(Complaint.department_id)
    if user.role is UserRole.OFFICER:
        if user.department_id is None:
            return []
        query = query.where(Complaint.department_id == user.department_id)
    counts = {row[0]: row[1:] for row in db.execute(query).all()}

    departments = db.scalars(select(Department).order_by(Department.department_name)).all()
    if user.role is UserRole.OFFICER:
        departments = [d for d in departments if d.department_id == user.department_id]
    result = []
    for department in departments:
        count, open_count, overdue, escalated = counts.get(
            department.department_id, (0, 0, 0, 0)
        )
        result.append(
            {
                "department_id": department.department_id,
                "department_name": department.department_name,
                "count": count,
                "open_count": open_count,
                "overdue_count": overdue,
                "escalated_count": escalated,
            }
        )
    if user.role is UserRole.ADMIN and None in counts:
        count, open_count, overdue, escalated = counts[None]
        result.append(
            {
                "department_id": None,
                "department_name": "Unrouted (review queue)",
                "count": count,
                "open_count": open_count,
                "overdue_count": overdue,
                "escalated_count": escalated,
            }
        )
    return result


def trend(db: Session, user: User, days: int, now: datetime | None = None) -> list[dict]:
    """Submitted vs first-resolved per UTC day, zero-filled, oldest first."""
    now = now or datetime.now(UTC)
    today = now.date()
    start_day = today - timedelta(days=days - 1)
    window_start = datetime.combine(start_day, time.min, tzinfo=UTC)
    window_end = window_start + timedelta(days=days)

    submitted_rows = db.execute(
        select(Complaint.created_at).where(
            Complaint.complaint_id.in_(_scoped_ids(user)),
            Complaint.created_at >= window_start,
            Complaint.created_at < window_end,
        )
    ).scalars()
    first = first_resolved_subquery()
    resolved_rows = db.execute(
        select(first.c.first_resolved_at).where(
            first.c.complaint_id.in_(_scoped_ids(user)),
            first.c.first_resolved_at >= window_start,
            first.c.first_resolved_at < window_end,
        )
    ).scalars()

    submitted: dict[date, int] = {}
    for created_at in submitted_rows:
        day = created_at.astimezone(UTC).date()
        submitted[day] = submitted.get(day, 0) + 1
    resolved: dict[date, int] = {}
    for resolved_at in resolved_rows:
        day = resolved_at.astimezone(UTC).date()
        resolved[day] = resolved.get(day, 0) + 1

    return [
        {
            "date": start_day + timedelta(days=offset),
            "submitted": submitted.get(start_day + timedelta(days=offset), 0),
            "resolved": resolved.get(start_day + timedelta(days=offset), 0),
        }
        for offset in range(days)
    ]


def worker_performance(db: Session, user: User) -> list[dict]:
    """Per-worker task counts. Admin: all workers; officer: own department."""
    workers_query = (
        select(User, Department.department_name)
        .outerjoin(Department, Department.department_id == User.department_id)
        .where(User.role == UserRole.WORKER)
        .order_by(User.name)
    )
    if user.role is UserRole.OFFICER:
        if user.department_id is None:
            return []
        workers_query = workers_query.where(User.department_id == user.department_id)
    workers = db.execute(workers_query).all()

    current_rows = db.execute(
        select(
            Assignment.worker_id,
            func.count(),
            func.count().filter(Complaint.status == ComplaintStatus.IN_PROGRESS),
            func.count().filter(Complaint.is_overdue.is_(True)),
            func.count().filter(
                Complaint.status.in_(
                    [
                        ComplaintStatus.RESOLVED,
                        ComplaintStatus.VERIFIED,
                        ComplaintStatus.CLOSED,
                    ]
                )
            ),
        )
        .join(Complaint, Complaint.complaint_id == Assignment.complaint_id)
        .where(Assignment.is_current.is_(True))
        .group_by(Assignment.worker_id)
    ).all()
    stats = {row[0]: row[1:] for row in current_rows}

    return [
        {
            "worker_id": worker.user_id,
            "worker_name": worker.name,
            "department_id": worker.department_id,
            "department_name": department_name,
            "current_tasks": stats.get(worker.user_id, (0, 0, 0, 0))[0],
            "in_progress_tasks": stats.get(worker.user_id, (0, 0, 0, 0))[1],
            "overdue_tasks": stats.get(worker.user_id, (0, 0, 0, 0))[2],
            "completed_tasks": stats.get(worker.user_id, (0, 0, 0, 0))[3],
        }
        for worker, department_name in workers
    ]


def map_points(db: Session, user: User, limit: int) -> list[dict]:
    """Scoped complaint coordinates for the officer/admin map (capped)."""
    rows = db.execute(
        select(Complaint, ComplaintCategory.category_name, Department.department_name)
        .join(
            ComplaintCategory,
            ComplaintCategory.category_id == Complaint.category_id,
        )
        .outerjoin(Department, Department.department_id == Complaint.department_id)
        .where(Complaint.complaint_id.in_(_scoped_ids(user)))
        .order_by(Complaint.created_at.desc(), Complaint.complaint_id.desc())
        .limit(limit)
    ).all()
    return [
        {
            "complaint_id": complaint.complaint_id,
            "reference": complaint.reference,
            "title": complaint.title,
            "status": complaint.status,
            "category_name": category_name,
            "department_name": department_name,
            "latitude": complaint.latitude,
            "longitude": complaint.longitude,
            "is_overdue": complaint.is_overdue,
        }
        for complaint, category_name, department_name in rows
    ]


def public_stats(db: Session) -> dict:
    """Aggregates only — no personal data, titles, references or coordinates."""
    total = db.scalar(select(func.count()).select_from(Complaint)) or 0
    resolved_or_closed = (
        db.scalar(
            select(func.count())
            .select_from(Complaint)
            .where(
                Complaint.status.in_(
                    [
                        ComplaintStatus.RESOLVED,
                        ComplaintStatus.VERIFIED,
                        ComplaintStatus.CLOSED,
                    ]
                )
            )
        )
        or 0
    )
    open_count = (
        db.scalar(
            select(func.count())
            .select_from(Complaint)
            .where(Complaint.status.in_(OPEN_STATUSES))
        )
        or 0
    )
    category_rows = db.execute(
        select(ComplaintCategory.category_name, func.count(Complaint.complaint_id))
        .outerjoin(Complaint, Complaint.category_id == ComplaintCategory.category_id)
        .group_by(ComplaintCategory.category_name)
        .order_by(ComplaintCategory.category_name)
    ).all()
    feedback_count, average_rating = db.execute(
        select(func.count(Feedback.feedback_id), func.avg(Feedback.rating))
    ).one()
    average, _median = mean_median(resolution_hours(db, None, days=36500))
    return {
        "total_complaints": total,
        "resolved_or_closed": resolved_or_closed,
        "open_complaints": open_count,
        "by_category": [
            {"category_name": name, "count": count} for name, count in category_rows
        ],
        "average_resolution_hours": average,
        "feedback_count": feedback_count or 0,
        "average_rating": (
            round(float(average_rating), 2) if average_rating is not None else None
        ),
    }
