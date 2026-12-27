"""Escalation dashboard endpoint (plan Section 10.4, Step 8).

``GET /api/v1/escalations``: officers see their own department's
escalations only, admins see all (including unrouted complaints).
Citizens and workers get ``403``; unauthenticated requests ``401``.
Filters: ``active`` (omit for all, ``true`` unresolved only, ``false``
resolved only) and ``department_id`` (admin-only; an officer passing any
``department_id`` gets ``403``). Newest first, paginated with the usual
``{items, total, page, page_size}`` envelope.
"""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi import status as http_status
from sqlalchemy import false, func, select
from sqlalchemy.orm import Session, aliased

from app.core.database import get_db
from app.core.deps import require_roles
from app.models import (
    Assignment,
    Complaint,
    ComplaintCategory,
    Department,
    Escalation,
    User,
    UserRole,
)
from app.schemas.complaints import Page
from app.schemas.escalations import EscalationOut
from app.services.escalations import overdue_by_hours

router = APIRouter(prefix="/api/v1/escalations", tags=["escalations"])

OfficerOrAdmin = Annotated[
    User, Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN))
]


@router.get("", response_model=Page[EscalationOut])
def list_escalations(
    current_user: OfficerOrAdmin,
    db: Annotated[Session, Depends(get_db)],
    active: Annotated[bool | None, Query()] = None,
    department_id: Annotated[int | None, Query()] = None,
    page: Annotated[int, Query()] = 1,
    page_size: Annotated[int, Query()] = 20,
) -> Page[EscalationOut]:
    """Scoped escalation list, newest first (escalated_at desc, id desc)."""
    if page < 1 or not 1 <= page_size <= 100:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="page must be at least 1 and page_size between 1 and 100",
        )
    if current_user.role is UserRole.OFFICER and department_id is not None:
        raise HTTPException(
            status_code=http_status.HTTP_403_FORBIDDEN,
            detail="Only administrators can filter escalations by department",
        )

    worker = aliased(User)
    resolver = aliased(User)
    query = (
        select(
            Escalation,
            Complaint,
            ComplaintCategory.category_name,
            Department.department_name,
            worker.name,
            resolver.name,
        )
        .join(Complaint, Complaint.complaint_id == Escalation.complaint_id)
        .join(
            ComplaintCategory,
            ComplaintCategory.category_id == Complaint.category_id,
        )
        .outerjoin(Department, Department.department_id == Complaint.department_id)
        .outerjoin(
            Assignment,
            (Assignment.complaint_id == Complaint.complaint_id)
            & Assignment.is_current.is_(True),
        )
        .outerjoin(worker, worker.user_id == Assignment.worker_id)
        .outerjoin(resolver, resolver.user_id == Escalation.resolved_by)
    )
    if current_user.role is UserRole.OFFICER:
        if current_user.department_id is None:
            query = query.where(false())
        else:
            query = query.where(Complaint.department_id == current_user.department_id)
    elif department_id is not None:
        query = query.where(Complaint.department_id == department_id)
    if active is True:
        query = query.where(Escalation.resolved_at.is_(None))
    elif active is False:
        query = query.where(Escalation.resolved_at.is_not(None))

    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.execute(
        query.order_by(
            Escalation.escalated_at.desc(), Escalation.escalation_id.desc()
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    now = datetime.now(UTC)
    items = [
        EscalationOut(
            id=escalation.escalation_id,
            complaint_id=complaint.complaint_id,
            complaint_reference=complaint.reference,
            complaint_title=complaint.title,
            complaint_status=complaint.status,
            department_id=complaint.department_id,
            department_name=department_name,
            category_name=category_name,
            current_worker_name=worker_name,
            escalated_at=escalation.escalated_at,
            sla_deadline=complaint.sla_deadline,
            overdue_by_hours=overdue_by_hours(complaint.sla_deadline, now),
            resolved_at=escalation.resolved_at,
            resolved_by_name=resolver_name,
            is_active=escalation.resolved_at is None,
            reopen_count=complaint.reopen_count,
        )
        for (
            escalation,
            complaint,
            category_name,
            department_name,
            worker_name,
            resolver_name,
        ) in rows
    ]
    return Page(items=items, total=total, page=page, page_size=page_size)
