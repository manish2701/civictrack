"""Shared escalation presentation helpers (plan Section 10.4, Step 8)."""

from datetime import UTC, datetime


def overdue_by_hours(sla_deadline: datetime, now: datetime | None = None) -> float:
    """Hours past ``sla_deadline`` at ``now``, clamped at 0, rounded to 2dp.

    Naive datetimes are treated as UTC (all stored timestamps are
    timezone-aware UTC; this only guards values constructed in tests or
    read back from a backend that drops tzinfo).
    """
    moment = now if now is not None else datetime.now(UTC)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    deadline = sla_deadline
    if deadline.tzinfo is None:
        deadline = deadline.replace(tzinfo=UTC)
    hours = (moment - deadline).total_seconds() / 3600
    return round(max(0.0, hours), 2)
