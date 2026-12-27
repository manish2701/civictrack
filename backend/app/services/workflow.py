"""Complaint status workflow engine (plan Sections 6 and 10.2).

``change_status`` is the single place that moves a complaint between
statuses. It locks the complaint row (``SELECT ... FOR UPDATE``), validates
the transition against :data:`ALLOWED_TRANSITIONS` (``409`` if invalid),
updates the status, writes the ``status_history`` row, and runs the hooks:

- ``REOPENED``: fresh SLA period, ``is_overdue`` cleared, ``reopen_count``
  incremented, and any duplicate link to a parent is removed so the report
  becomes independent again.
- ``RESOLVED`` / ``REJECTED``: ``is_overdue`` cleared and any active
  escalation resolved.
- Linked reports: owners of reports linked to this complaint are notified
  of the parent's status change. When the parent is ``RESOLVED``, linked
  reports still in an eligible open status move to ``RESOLVED`` via a
  system transition so their owners can verify/reopen independently. When
  the parent is ``REJECTED``, linked reports become independent: the link
  is deleted, they return to ``SUBMITTED`` with a fresh SLA period, and
  their owners are notified.

It never commits; the caller owns the transaction so the whole action
(status + history + assignments + notifications + ...) is atomic.
"""

from datetime import UTC, datetime, timedelta

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    Complaint,
    ComplaintCategory,
    ComplaintLink,
    ComplaintStatus,
    Escalation,
    StatusHistory,
    User,
)
from app.services.notify import notify

# Statuses in which a complaint is "open" for duplicate detection, linking,
# officer queues, and SLA escalation.
ELIGIBLE_OPEN_STATUSES: frozenset[ComplaintStatus] = frozenset(
    {
        ComplaintStatus.SUBMITTED,
        ComplaintStatus.ASSIGNED,
        ComplaintStatus.IN_PROGRESS,
        ComplaintStatus.REOPENED,
    }
)

# Section 6 transition table. CLOSED and REJECTED are final.
ALLOWED_TRANSITIONS: dict[ComplaintStatus, frozenset[ComplaintStatus]] = {
    ComplaintStatus.SUBMITTED: frozenset(
        {ComplaintStatus.ASSIGNED, ComplaintStatus.REJECTED}
    ),
    ComplaintStatus.ASSIGNED: frozenset(
        {
            ComplaintStatus.IN_PROGRESS,
            ComplaintStatus.ASSIGNED,  # reassign to another worker
            ComplaintStatus.REJECTED,
        }
    ),
    ComplaintStatus.IN_PROGRESS: frozenset(
        {
            ComplaintStatus.ASSIGNED,  # reassign; new worker starts again
            ComplaintStatus.RESOLVED,
        }
    ),
    ComplaintStatus.RESOLVED: frozenset(
        {ComplaintStatus.VERIFIED, ComplaintStatus.REOPENED}
    ),
    ComplaintStatus.VERIFIED: frozenset({ComplaintStatus.CLOSED}),
    ComplaintStatus.CLOSED: frozenset(),
    ComplaintStatus.REOPENED: frozenset(
        {ComplaintStatus.ASSIGNED, ComplaintStatus.REJECTED}
    ),
    ComplaintStatus.REJECTED: frozenset(),
}


def _fresh_sla_deadline(db: Session, complaint: Complaint, now: datetime) -> datetime:
    """Return ``now + category.sla_hours`` for a new SLA period."""
    category = db.get(ComplaintCategory, complaint.category_id)
    sla_hours = category.sla_hours if category is not None else 0
    return now + timedelta(hours=sla_hours)


def _resolve_active_escalation(
    db: Session, complaint: Complaint, user: User | None, now: datetime
) -> None:
    escalation = db.scalar(
        select(Escalation).where(
            Escalation.complaint_id == complaint.complaint_id,
            Escalation.resolved_at.is_(None),
        )
    )
    if escalation is not None:
        escalation.resolved_at = now
        escalation.resolved_by = user.user_id if user is not None else None


def record_creation(
    db: Session,
    complaint: Complaint,
    user: User | None,
    remarks: str | None = None,
) -> StatusHistory:
    """Write the creation history row (``old_status`` is null)."""
    history = StatusHistory(
        complaint_id=complaint.complaint_id,
        old_status=None,
        new_status=complaint.status,
        updated_by=user.user_id if user is not None else None,
        remarks=remarks,
    )
    db.add(history)
    return history


def _linked_children(db: Session, parent_id: int) -> list[tuple[ComplaintLink, Complaint]]:
    rows = db.execute(
        select(ComplaintLink, Complaint)
        .join(Complaint, Complaint.complaint_id == ComplaintLink.linked_complaint_id)
        .where(ComplaintLink.parent_complaint_id == parent_id)
        .order_by(ComplaintLink.link_id)
    ).all()
    return [(link, child) for link, child in rows]


def _free_linked_child(
    db: Session,
    link: ComplaintLink,
    child: Complaint,
    parent: Complaint,
    now: datetime,
) -> None:
    """Make a linked report independent after its parent is rejected."""
    locked_child = db.scalar(
        select(Complaint)
        .where(Complaint.complaint_id == child.complaint_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if locked_child is None:  # pragma: no cover - row deleted concurrently
        return
    old_status = locked_child.status
    db.delete(link)
    if old_status in ELIGIBLE_OPEN_STATUSES:
        locked_child.status = ComplaintStatus.SUBMITTED
        locked_child.sla_deadline = _fresh_sla_deadline(db, locked_child, now)
        locked_child.is_overdue = False
        # Fresh SLA period: close any escalation from before the link so
        # the now-independent report can escalate again (Step 8).
        _resolve_active_escalation(db, locked_child, None, now)
        locked_child.updated_at = now
        db.add(
            StatusHistory(
                complaint_id=locked_child.complaint_id,
                old_status=old_status,
                new_status=ComplaintStatus.SUBMITTED,
                updated_by=None,
                remarks=(
                    f"Parent complaint {parent.reference} was rejected; "
                    "this report is now independent and back in the queue."
                ),
            )
        )
        message = (
            f"Complaint {parent.reference} was rejected, so your linked report "
            f"{locked_child.reference} is now an independent complaint in the queue."
        )
    else:
        message = (
            f"Complaint {parent.reference} was rejected; your report "
            f"{locked_child.reference} is no longer linked to it."
        )
    notify(db, locked_child.user_id, message, locked_child.complaint_id)


def _run_parent_hooks(
    db: Session,
    complaint: Complaint,
    old_status: ComplaintStatus,
    new_status: ComplaintStatus,
    now: datetime,
    visited: frozenset[int],
) -> None:
    """Notify / move linked reports when their parent changes status."""
    for link, child in _linked_children(db, complaint.complaint_id):
        if child.complaint_id in visited:
            continue
        if new_status is ComplaintStatus.RESOLVED and child.status in ELIGIBLE_OPEN_STATUSES:
            change_status(
                db,
                child,
                ComplaintStatus.RESOLVED,
                user=None,
                remarks=(
                    f"Parent complaint {complaint.reference} was resolved; "
                    "this linked report is resolved too. Please verify or reopen it."
                ),
                _visited=visited | {complaint.complaint_id},
                _force=True,
            )
            notify(
                db,
                child.user_id,
                f"Complaint {complaint.reference} has been resolved, so your linked "
                f"report {child.reference} is resolved too. Please verify or reopen it.",
                child.complaint_id,
            )
        elif new_status is ComplaintStatus.REJECTED:
            _free_linked_child(db, link, child, complaint, now)
        else:
            notify(
                db,
                child.user_id,
                f"Complaint {complaint.reference} changed from {old_status.value} to "
                f"{new_status.value}; your linked report {child.reference} is "
                "following it.",
                child.complaint_id,
            )


def change_status(
    db: Session,
    complaint: Complaint,
    new_status: ComplaintStatus | str,
    user: User | None = None,
    remarks: str | None = None,
    _visited: frozenset[int] = frozenset(),
    _force: bool = False,
) -> Complaint:
    """Move ``complaint`` to ``new_status`` with history and hooks.

    Locks the row and re-checks the current status, so a concurrent action
    that already moved the complaint makes this one fail with ``409``.
    ``user`` is the actor (``None`` for system transitions). Does not commit.
    ``_force`` is internal-only: the parent-resolved hook uses it to move a
    linked report (e.g. SUBMITTED) straight to RESOLVED, a system move that
    is deliberately not in the user-facing transition table.
    """
    new_status = ComplaintStatus(new_status)
    locked = db.scalar(
        select(Complaint)
        .where(Complaint.complaint_id == complaint.complaint_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if locked is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Complaint not found"
        )

    old_status = locked.status
    if not _force and new_status not in ALLOWED_TRANSITIONS[old_status]:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Complaint {locked.reference} cannot move from "
                f"{old_status.value} to {new_status.value}"
            ),
        )

    now = datetime.now(UTC)
    history_remarks = remarks

    if new_status is ComplaintStatus.REOPENED:
        locked.sla_deadline = _fresh_sla_deadline(db, locked, now)
        locked.is_overdue = False
        locked.reopen_count += 1
        # Reopening a linked report makes it independent: drop the link row
        # (whatever state the parent is in) and note it in the history.
        link = db.scalar(
            select(ComplaintLink).where(
                ComplaintLink.linked_complaint_id == locked.complaint_id
            )
        )
        if link is not None:
            parent = db.get(Complaint, link.parent_complaint_id)
            parent_reference = parent.reference if parent is not None else "unknown"
            db.delete(link)
            note = (
                f"Unlinked from parent complaint {parent_reference}; "
                "this report is now independent."
            )
            history_remarks = f"{remarks} {note}" if remarks else note

    if new_status in (ComplaintStatus.RESOLVED, ComplaintStatus.REJECTED):
        locked.is_overdue = False
        _resolve_active_escalation(db, locked, user, now)

    locked.status = new_status
    locked.updated_at = now
    db.add(
        StatusHistory(
            complaint_id=locked.complaint_id,
            old_status=old_status,
            new_status=new_status,
            updated_by=user.user_id if user is not None else None,
            remarks=history_remarks,
        )
    )
    db.flush()

    # Parent hooks run after this complaint's own transition is recorded.
    # ``_visited`` guards against recursion through link cycles.
    if locked.complaint_id not in _visited:
        _run_parent_hooks(db, locked, old_status, new_status, now, _visited)
        db.flush()

    return locked
