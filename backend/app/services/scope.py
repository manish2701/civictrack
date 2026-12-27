"""Complaint visibility scoping (plan Sections 3.5 and 10.2).

``scope_complaints`` is the only place that decides who can see which
complaint: citizens see their own, officers their department's, workers
complaints assigned to them (current or past), admins everything.
Out-of-scope complaints are indistinguishable from missing ones (``404``).
"""

from fastapi import HTTPException, status
from sqlalchemy import Select, exists, false, select
from sqlalchemy.orm import Session, aliased

from app.models import Assignment, Complaint, ComplaintLink, User, UserRole
from app.services.workflow import ELIGIBLE_OPEN_STATUSES


def scope_complaints(query: Select, user: User) -> Select:
    """Restrict a ``select(Complaint)`` query to what ``user`` may see."""
    if user.role is UserRole.ADMIN:
        return query
    if user.role is UserRole.CITIZEN:
        return query.where(Complaint.user_id == user.user_id)
    if user.role is UserRole.OFFICER:
        if user.department_id is None:
            return query.where(false())
        return query.where(Complaint.department_id == user.department_id)
    # WORKER: any assignment row, current or past (acting on a complaint
    # additionally requires the current assignment, checked by endpoints).
    return query.where(
        exists(
            select(Assignment.assignment_id).where(
                Assignment.complaint_id == Complaint.complaint_id,
                Assignment.worker_id == user.user_id,
            )
        )
    )


def get_scoped_complaint(db: Session, user: User, complaint_id: int) -> Complaint:
    """Return the complaint if it exists and is in ``user``'s scope, else 404."""
    complaint = db.scalar(
        scope_complaints(select(Complaint), user).where(
            Complaint.complaint_id == complaint_id
        )
    )
    if complaint is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Complaint not found"
        )
    return complaint


def following_linked_ids() -> Select:
    """Subquery of complaint ids currently following an open parent.

    A report is "following" when a link row exists, the parent is in an
    eligible open status, and the linked report itself is too. Following
    reports are excluded from officer queues and duplicate candidates.
    """
    parent = aliased(Complaint)
    child = aliased(Complaint)
    return (
        select(ComplaintLink.linked_complaint_id)
        .join(parent, parent.complaint_id == ComplaintLink.parent_complaint_id)
        .join(child, child.complaint_id == ComplaintLink.linked_complaint_id)
        .where(
            parent.status.in_(ELIGIBLE_OPEN_STATUSES),
            child.status.in_(ELIGIBLE_OPEN_STATUSES),
        )
    )


def following_link(db: Session, complaint: Complaint) -> ComplaintLink | None:
    """Return the link row if ``complaint`` is following an open parent."""
    return db.scalar(
        select(ComplaintLink).where(
            ComplaintLink.linked_complaint_id == complaint.complaint_id,
            ComplaintLink.linked_complaint_id.in_(following_linked_ids()),
        )
    )


def is_following_parent(db: Session, complaint: Complaint) -> bool:
    """True when ``complaint`` is a linked report following an open parent."""
    return following_link(db, complaint) is not None
