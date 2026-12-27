"""Complaint endpoints: duplicate check, submission, lists, detail, routing,
the Step 4 officer actions (assign/reassign/reject), the Step 5 worker
actions (start work, progress notes, resolve with AFTER photos), and the
Step 6 citizen actions (verify with optional feedback, reopen with reason
and optional photos, feedback after closure).

Step 3-5 scope (plan Sections 5, 6, 10.2, 10.3, 10.5). Visibility is decided only
by ``services.scope``; status changes only by ``services.workflow``.
Duplicate detection is advisory: it never blocks a submission, and two
reports at the same spot both succeed. Linking a report notifies the
linked citizen (confirmation) and the department officers (or admins when
unrouted) with a "duplicate linked" message; the parent owner is notified
later, whenever the parent changes status.
"""

import logging
import math
import re
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi import status as http_status
from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import CurrentUser, require_roles
from app.models import (
    Assignment,
    Complaint,
    ComplaintCategory,
    ComplaintImage,
    ComplaintLink,
    ComplaintStatus,
    Department,
    Escalation,
    Feedback,
    ImageType,
    StatusHistory,
    User,
    UserRole,
    WorkNote,
)
from app.schemas.complaints import (
    AssignmentRecord,
    AssignmentSummary,
    AssignRequest,
    ComplaintDetail,
    ComplaintImageOut,
    ComplaintListItem,
    DepartmentRouteRequest,
    DuplicateOut,
    FeedbackOut,
    FeedbackRequest,
    HistoryItem,
    LinkedReport,
    LinkedTo,
    Page,
    RejectRequest,
    StartRequest,
    VerifyRequest,
    WorkNoteRequest,
)
from app.schemas.escalations import ActiveEscalationOut, EscalationHistoryOut
from app.services.audit import write_audit
from app.services.escalations import overdue_by_hours
from app.services.geo import find_duplicates, make_point
from app.services.images import delete_files, process_upload, save_processed_image
from app.services.notify import notify, notify_many
from app.services.scope import (
    following_linked_ids,
    get_scoped_complaint,
    is_following_parent,
    scope_complaints,
)
from app.services.workflow import ELIGIBLE_OPEN_STATUSES, change_status, record_creation

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/complaints", tags=["complaints"])

CitizenUser = Annotated[User, Depends(require_roles(UserRole.CITIZEN))]
AdminUser = Annotated[User, Depends(require_roles(UserRole.ADMIN))]
OfficerUser = Annotated[User, Depends(require_roles(UserRole.OFFICER))]
WorkerUser = Annotated[User, Depends(require_roles(UserRole.WORKER))]

_REFERENCE_RE = re.compile(r"(?i)ct-?(\d+)")
_DIGITS_RE = re.compile(r"\d+")


def _unprocessable(detail: str) -> HTTPException:
    return HTTPException(
        status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY, detail=detail
    )


def _validate_coordinates(latitude: float, longitude: float) -> None:
    if not math.isfinite(latitude) or not -90 <= latitude <= 90:
        raise _unprocessable("Latitude must be between -90 and 90")
    if not math.isfinite(longitude) or not -180 <= longitude <= 180:
        raise _unprocessable("Longitude must be between -180 and 180")


def _validate_pagination(page: int, page_size: int) -> None:
    if page < 1 or not 1 <= page_size <= 100:
        raise _unprocessable("page must be at least 1 and page_size between 1 and 100")


def _active_officer_ids(db: Session, department_id: int) -> list[int]:
    return list(
        db.scalars(
            select(User.user_id).where(
                User.role == UserRole.OFFICER,
                User.department_id == department_id,
                User.is_active.is_(True),
            )
        )
    )


def _active_admin_ids(db: Session) -> list[int]:
    return list(
        db.scalars(
            select(User.user_id).where(
                User.role == UserRole.ADMIN, User.is_active.is_(True)
            )
        )
    )


def _history_items(
    db: Session, complaint: Complaint, viewer: User | None = None
) -> list[HistoryItem]:
    """Merged timeline: status transitions and work notes, oldest first.

    Ordering is deterministic: by timestamp, then STATUS before NOTE on a
    tie, then by row id. NOTE items carry the note text in ``remarks`` and
    null old/new status. Privacy: a worker viewer never sees who reported
    the complaint, so actor fields are nulled on rows acted by the reporter
    (e.g. the creation row); note actors are workers by construction.
    """
    hide_reporter = viewer is not None and viewer.role is UserRole.WORKER

    def actor_fields(actor: User | None) -> dict:
        if actor is None or (hide_reporter and actor.user_id == complaint.user_id):
            return {"actor_id": None, "actor_name": None, "actor_role": None}
        return {
            "actor_id": actor.user_id,
            "actor_name": actor.name,
            "actor_role": actor.role.value,
        }

    items: list[HistoryItem] = []
    status_rows = db.execute(
        select(StatusHistory, User)
        .outerjoin(User, User.user_id == StatusHistory.updated_by)
        .where(StatusHistory.complaint_id == complaint.complaint_id)
    ).all()
    for history, actor in status_rows:
        items.append(
            HistoryItem(
                item_type="STATUS",
                history_id=history.history_id,
                note_id=None,
                old_status=history.old_status,
                new_status=history.new_status,
                remarks=history.remarks,
                updated_at=history.updated_at,
                **actor_fields(actor),
            )
        )
    note_rows = db.execute(
        select(WorkNote, User)
        .outerjoin(User, User.user_id == WorkNote.user_id)
        .where(WorkNote.complaint_id == complaint.complaint_id)
    ).all()
    for note, actor in note_rows:
        items.append(
            HistoryItem(
                item_type="NOTE",
                history_id=None,
                note_id=note.note_id,
                old_status=None,
                new_status=None,
                remarks=note.note,
                updated_at=note.created_at,
                **actor_fields(actor),
            )
        )
    items.sort(
        key=lambda item: (
            item.updated_at,
            0 if item.item_type == "STATUS" else 1,
            item.history_id if item.history_id is not None else item.note_id or 0,
        )
    )
    return items


def _serialize(db: Session, complaints: list[Complaint]) -> list[ComplaintListItem]:
    """Build list/detail representations with batched lookups (no N+1)."""
    if not complaints:
        return []
    ids = [complaint.complaint_id for complaint in complaints]

    categories = {
        category.category_id: category
        for category in db.scalars(
            select(ComplaintCategory).where(
                ComplaintCategory.category_id.in_(
                    {complaint.category_id for complaint in complaints}
                )
            )
        )
    }
    department_ids = {
        complaint.department_id
        for complaint in complaints
        if complaint.department_id is not None
    }
    departments = (
        {
            department.department_id: department
            for department in db.scalars(
                select(Department).where(Department.department_id.in_(department_ids))
            )
        }
        if department_ids
        else {}
    )

    images_by_complaint: dict[int, list[ComplaintImageOut]] = {}
    for image in db.scalars(
        select(ComplaintImage)
        .where(ComplaintImage.complaint_id.in_(ids))
        .order_by(ComplaintImage.image_id.asc())
    ):
        images_by_complaint.setdefault(image.complaint_id, []).append(
            ComplaintImageOut(
                image_id=image.image_id,
                image_type=image.image_type,
                uploaded_by=image.uploaded_by,
                uploaded_at=image.uploaded_at,
            )
        )

    assignments = list(
        db.scalars(
            select(Assignment).where(
                Assignment.complaint_id.in_(ids), Assignment.is_current.is_(True)
            )
        )
    )
    user_names: dict[int, str] = {}
    if assignments:
        user_ids = {a.officer_id for a in assignments} | {a.worker_id for a in assignments}
        user_names = {
            user.user_id: user.name
            for user in db.scalars(select(User).where(User.user_id.in_(user_ids)))
        }
    assignment_by_complaint = {
        assignment.complaint_id: AssignmentSummary(
            assignment_id=assignment.assignment_id,
            officer_id=assignment.officer_id,
            officer_name=user_names.get(assignment.officer_id, ""),
            worker_id=assignment.worker_id,
            worker_name=user_names.get(assignment.worker_id, ""),
            assigned_at=assignment.assigned_at,
        )
        for assignment in assignments
    }

    linked_to_by_complaint: dict[int, LinkedTo] = {}
    for link, parent in db.execute(
        select(ComplaintLink, Complaint)
        .join(Complaint, Complaint.complaint_id == ComplaintLink.parent_complaint_id)
        .where(ComplaintLink.linked_complaint_id.in_(ids))
    ).all():
        linked_to_by_complaint[link.linked_complaint_id] = LinkedTo(
            complaint_id=parent.complaint_id,
            reference=parent.reference,
            status=parent.status,
        )

    linked_counts = {
        parent_id: count
        for parent_id, count in db.execute(
            select(ComplaintLink.parent_complaint_id, func.count())
            .where(ComplaintLink.parent_complaint_id.in_(ids))
            .group_by(ComplaintLink.parent_complaint_id)
        ).all()
    }

    # Latest reopen reason per complaint (officer reopened queue + banner).
    # The workflow appends an "Unlinked from parent..." note to the remark
    # for linked reports; strip it so the citizen's reason stands alone.
    latest_reopen_reason: dict[int, str | None] = {}
    for history in db.scalars(
        select(StatusHistory)
        .where(
            StatusHistory.complaint_id.in_(ids),
            StatusHistory.new_status == ComplaintStatus.REOPENED,
        )
        .order_by(StatusHistory.updated_at.asc(), StatusHistory.history_id.asc())
    ):
        reason = history.remarks
        if reason and " Unlinked from parent complaint" in reason:
            reason = reason.split(" Unlinked from parent complaint")[0]
        latest_reopen_reason[history.complaint_id] = reason

    items: list[ComplaintListItem] = []
    for complaint in complaints:
        category = categories.get(complaint.category_id)
        department = (
            departments.get(complaint.department_id)
            if complaint.department_id is not None
            else None
        )
        items.append(
            ComplaintListItem(
                complaint_id=complaint.complaint_id,
                reference=complaint.reference,
                title=complaint.title,
                description=complaint.description,
                address_landmark=complaint.address_landmark,
                latitude=complaint.latitude,
                longitude=complaint.longitude,
                status=complaint.status,
                category_id=complaint.category_id,
                category_name=category.category_name if category else "",
                department_id=complaint.department_id,
                department_name=department.department_name if department else None,
                sla_deadline=complaint.sla_deadline,
                is_overdue=complaint.is_overdue,
                reopen_count=complaint.reopen_count,
                latest_reopen_reason=latest_reopen_reason.get(complaint.complaint_id),
                created_at=complaint.created_at,
                updated_at=complaint.updated_at,
                linked_to=linked_to_by_complaint.get(complaint.complaint_id),
                linked_reports_count=linked_counts.get(complaint.complaint_id, 0),
                images=images_by_complaint.get(complaint.complaint_id, []),
                current_assignment=assignment_by_complaint.get(complaint.complaint_id),
            )
        )
    return items


def _detail(
    db: Session, complaint: Complaint, viewer: User | None = None
) -> ComplaintDetail:
    item = _serialize(db, [complaint])[0]

    # Reporter name only, and only for the owner, admins, and officers.
    # Workers (and list items) never see who reported the complaint, and
    # nobody sees the reporter's email or phone here.
    reporter_name: str | None = None
    if viewer is not None and viewer.role is not UserRole.WORKER:
        reporter = db.get(User, complaint.user_id)
        reporter_name = reporter.name if reporter is not None else None

    assignment_rows = list(
        db.scalars(
            select(Assignment)
            .where(Assignment.complaint_id == complaint.complaint_id)
            .order_by(Assignment.assigned_at.asc(), Assignment.assignment_id.asc())
        )
    )
    names: dict[int, str] = {}
    if assignment_rows:
        user_ids = {a.officer_id for a in assignment_rows} | {
            a.worker_id for a in assignment_rows
        }
        names = {
            user.user_id: user.name
            for user in db.scalars(select(User).where(User.user_id.in_(user_ids)))
        }
    assignments = [
        AssignmentRecord(
            assignment_id=row.assignment_id,
            officer_id=row.officer_id,
            officer_name=names.get(row.officer_id, ""),
            worker_id=row.worker_id,
            worker_name=names.get(row.worker_id, ""),
            assigned_at=row.assigned_at,
            is_current=row.is_current,
        )
        for row in assignment_rows
    ]

    linked_reports = [
        LinkedReport(
            complaint_id=child.complaint_id,
            reference=child.reference,
            status=child.status,
        )
        for _link, child in db.execute(
            select(ComplaintLink, Complaint)
            .join(Complaint, Complaint.complaint_id == ComplaintLink.linked_complaint_id)
            .where(ComplaintLink.parent_complaint_id == complaint.complaint_id)
            .order_by(ComplaintLink.link_id.asc())
        ).all()
    ]

    # Feedback is visible to the owner, officers, and admins (plan Step 6);
    # workers never see it.
    feedback_out: FeedbackOut | None = None
    if viewer is not None and viewer.role is not UserRole.WORKER:
        feedback = db.scalar(
            select(Feedback).where(Feedback.complaint_id == complaint.complaint_id)
        )
        if feedback is not None:
            feedback_out = FeedbackOut(
                feedback_id=feedback.feedback_id,
                rating=feedback.rating,
                comments=feedback.comments,
                created_at=feedback.created_at,
            )

    # SLA escalation (Step 8): officers/admins see the active escalation
    # and the full history (newest first); citizens/workers get
    # active_escalation=null and escalation_history=[] and rely on
    # sla_deadline / is_overdue.
    active_escalation: ActiveEscalationOut | None = None
    escalation_history: list[EscalationHistoryOut] = []
    if viewer is not None and viewer.role in (UserRole.OFFICER, UserRole.ADMIN):
        now = datetime.now(UTC)
        for escalation, resolver_name in db.execute(
            select(Escalation, User.name)
            .outerjoin(User, User.user_id == Escalation.resolved_by)
            .where(Escalation.complaint_id == complaint.complaint_id)
            .order_by(
                Escalation.escalated_at.desc(), Escalation.escalation_id.desc()
            )
        ).all():
            entry = EscalationHistoryOut(
                id=escalation.escalation_id,
                escalated_at=escalation.escalated_at,
                sla_deadline=complaint.sla_deadline,
                overdue_by_hours=overdue_by_hours(complaint.sla_deadline, now),
                resolved_at=escalation.resolved_at,
                resolved_by_name=resolver_name,
                is_active=escalation.resolved_at is None,
            )
            escalation_history.append(entry)
            if entry.is_active and active_escalation is None:
                active_escalation = ActiveEscalationOut(
                    id=entry.id,
                    escalated_at=entry.escalated_at,
                    sla_deadline=entry.sla_deadline,
                    overdue_by_hours=entry.overdue_by_hours,
                )

    return ComplaintDetail(
        **item.model_dump(),
        timeline=_history_items(db, complaint, viewer),
        reporter_name=reporter_name,
        assignments=assignments,
        linked_reports=linked_reports,
        feedback=feedback_out,
        active_escalation=active_escalation,
        escalation_history=escalation_history,
    )


# Registered before /{complaint_id} so "check-duplicates" is not captured as an id.
@router.get("/check-duplicates", response_model=Page[DuplicateOut])
def check_duplicates(
    current_user: CitizenUser,
    db: Annotated[Session, Depends(get_db)],
    category_id: Annotated[int, Query()],
    latitude: Annotated[float, Query()],
    longitude: Annotated[float, Query()],
) -> Page[DuplicateOut]:
    """Possible duplicates near a pin (citizens only, advisory only).

    A missing or inactive category is a ``422``: the report form only ever
    offers active categories, so anything else is a client error.
    """
    _validate_coordinates(latitude, longitude)
    category = db.get(ComplaintCategory, category_id)
    if category is None or not category.is_active:
        raise _unprocessable("Category not found or inactive")

    duplicates = find_duplicates(db, category_id, latitude, longitude)
    thumbnails: dict[int, int] = {}
    if duplicates:
        duplicate_ids = [complaint.complaint_id for complaint, _ in duplicates]
        for image in db.scalars(
            select(ComplaintImage)
            .where(
                ComplaintImage.complaint_id.in_(duplicate_ids),
                ComplaintImage.image_type == ImageType.BEFORE,
            )
            .order_by(ComplaintImage.image_id.asc())
        ):
            thumbnails.setdefault(image.complaint_id, image.image_id)

    items = [
        DuplicateOut(
            complaint_id=complaint.complaint_id,
            reference=complaint.reference,
            title=complaint.title,
            status=complaint.status,
            category_id=complaint.category_id,
            category_name=category.category_name,
            latitude=complaint.latitude,
            longitude=complaint.longitude,
            distance_m=round(distance_m),
            created_at=complaint.created_at,
            thumbnail_image_id=thumbnails.get(complaint.complaint_id),
        )
        for complaint, distance_m in duplicates
    ]
    return Page(items=items, total=len(items), page=1, page_size=len(items))


@router.post("", response_model=ComplaintDetail, status_code=http_status.HTTP_201_CREATED)
async def create_complaint(
    current_user: CitizenUser,
    db: Annotated[Session, Depends(get_db)],
    title: Annotated[str, Form()],
    description: Annotated[str, Form()],
    category_id: Annotated[int, Form()],
    latitude: Annotated[float, Form()],
    longitude: Annotated[float, Form()],
    images: Annotated[list[UploadFile], File()],
    address_landmark: Annotated[str | None, Form()] = None,
    link_to_complaint_id: Annotated[int | None, Form()] = None,
) -> ComplaintDetail:
    """Submit a complaint with 1-5 BEFORE photos (citizens only).

    One transaction: complaint, image rows/files, optional duplicate link,
    creation history, and notifications. On any failure everything rolls
    back and written files are deleted.
    """
    title = title.strip()
    if not 3 <= len(title) <= 120:
        raise _unprocessable("Title must be between 3 and 120 characters")
    description = description.strip()
    if not 10 <= len(description) <= 2000:
        raise _unprocessable("Description must be between 10 and 2000 characters")
    landmark = address_landmark.strip() if address_landmark else None
    if landmark is not None and len(landmark) > 255:
        raise _unprocessable("Address/landmark must be at most 255 characters")
    if not landmark:
        landmark = None
    _validate_coordinates(latitude, longitude)

    category = db.get(ComplaintCategory, category_id)
    if category is None or not category.is_active:
        raise _unprocessable("Category not found or inactive")

    parent: Complaint | None = None
    if link_to_complaint_id is not None:
        parent = db.get(Complaint, link_to_complaint_id)
        if (
            parent is None
            or parent.status not in ELIGIBLE_OPEN_STATUSES
            or parent.category_id != category_id
            or is_following_parent(db, parent)
        ):
            raise _unprocessable(
                "Linked complaint must be an open complaint in the same category"
            )

    if not 1 <= len(images) <= 5:
        raise _unprocessable("Attach between 1 and 5 images")
    # Validate/process every image in memory before writing anything.
    processed_images = [await process_upload(image) for image in images]

    now = datetime.now(UTC)
    written_files: list[str] = []
    try:
        complaint = Complaint(
            user_id=current_user.user_id,
            category_id=category.category_id,
            # Snapshot routing + SLA from the category; later configuration
            # changes affect future complaints only. Null = admin queue.
            department_id=category.department_id,
            title=title,
            description=description,
            address_landmark=landmark,
            latitude=latitude,
            longitude=longitude,
            location=make_point(latitude, longitude),
            status=ComplaintStatus.SUBMITTED,
            sla_deadline=now + timedelta(hours=category.sla_hours),
            is_overdue=False,
            reopen_count=0,
        )
        db.add(complaint)
        db.flush()  # assigns complaint_id / reference

        for processed in processed_images:
            relative_path = save_processed_image(complaint.complaint_id, processed)
            written_files.append(relative_path)
            db.add(
                ComplaintImage(
                    complaint_id=complaint.complaint_id,
                    image_url=relative_path,
                    image_type=ImageType.BEFORE,
                    uploaded_by=current_user.user_id,
                )
            )

        if parent is not None:
            db.add(
                ComplaintLink(
                    parent_complaint_id=parent.complaint_id,
                    linked_complaint_id=complaint.complaint_id,
                    created_by=current_user.user_id,
                )
            )
            record_creation(
                db,
                complaint,
                current_user,
                remarks=(
                    f"Complaint submitted and linked to parent complaint "
                    f"{parent.reference}."
                ),
            )
        else:
            record_creation(db, complaint, current_user, remarks="Complaint submitted.")

        if parent is not None:
            notify(
                db,
                current_user.user_id,
                f"Your complaint {complaint.reference} has been submitted and linked "
                f"to {parent.reference}. We will notify you as it progresses.",
                complaint.complaint_id,
            )
            staff_message = (
                f"Duplicate report {complaint.reference} ({category.category_name}) "
                f"was linked to {parent.reference}."
            )
        else:
            notify(
                db,
                current_user.user_id,
                f"Your complaint {complaint.reference} has been submitted.",
                complaint.complaint_id,
            )
            staff_message = (
                f"New complaint {complaint.reference} ({category.category_name}) "
                "has been submitted."
            )
        if complaint.department_id is not None:
            recipient_ids = _active_officer_ids(db, complaint.department_id)
        else:
            # Unrouted: the admin review queue owns it until routed.
            recipient_ids = _active_admin_ids(db)
            staff_message += " It is unrouted and needs a department."
        notify_many(db, recipient_ids, staff_message, complaint.complaint_id)

        db.commit()
    except HTTPException:
        db.rollback()
        delete_files(written_files)
        raise
    except Exception:
        db.rollback()
        delete_files(written_files)
        logger.exception("Complaint submission failed; transaction rolled back")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not submit the complaint. Please try again.",
        ) from None

    db.refresh(complaint)
    return _detail(db, complaint, current_user)


@router.get("", response_model=Page[ComplaintListItem])
def list_complaints(
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    status: Annotated[list[str] | None, Query()] = None,
    category_id: Annotated[int | None, Query()] = None,
    is_overdue: Annotated[bool | None, Query()] = None,
    search: Annotated[str | None, Query()] = None,
    unrouted: Annotated[bool, Query()] = False,
    current_only: Annotated[bool, Query()] = False,
    page: Annotated[int, Query()] = 1,
    page_size: Annotated[int, Query()] = 20,
) -> Page[ComplaintListItem]:
    """Scoped complaint list, newest first.

    Officer queues exclude linked reports following an open parent (the
    parent carries a linked-reports count instead). ``unrouted=true`` is
    the admin review queue and is admin-only. ``current_only=true`` keeps
    only complaints whose *current* assignment's worker is the caller
    (the worker My-tasks tabs combine it with ``status``); for non-worker
    callers it naturally matches nothing, since they are never the
    assigned worker.
    """
    _validate_pagination(page, page_size)
    if unrouted and current_user.role is not UserRole.ADMIN:
        raise HTTPException(
            status_code=http_status.HTTP_403_FORBIDDEN,
            detail="Only administrators can view the unrouted queue",
        )

    statuses: list[ComplaintStatus] = []
    for raw in status or []:
        for value in raw.split(","):
            value = value.strip().upper()
            if not value:
                continue
            try:
                statuses.append(ComplaintStatus(value))
            except ValueError:
                raise _unprocessable(f"Invalid status filter: {value}") from None

    query = scope_complaints(select(Complaint), current_user)
    if current_user.role is UserRole.OFFICER:
        query = query.where(Complaint.complaint_id.not_in(following_linked_ids()))
    if statuses:
        query = query.where(Complaint.status.in_(statuses))
    if category_id is not None:
        query = query.where(Complaint.category_id == category_id)
    if is_overdue is not None:
        query = query.where(Complaint.is_overdue.is_(is_overdue))
    if unrouted:
        query = query.where(Complaint.department_id.is_(None))
    if current_only:
        query = query.where(
            exists(
                select(Assignment.assignment_id).where(
                    Assignment.complaint_id == Complaint.complaint_id,
                    Assignment.worker_id == current_user.user_id,
                    Assignment.is_current.is_(True),
                )
            )
        )
    if search and search.strip():
        term = search.strip()
        reference_match = _REFERENCE_RE.fullmatch(term) or _DIGITS_RE.fullmatch(term)
        if reference_match:
            digits = reference_match.group(1) if reference_match.re is _REFERENCE_RE else term
            query = query.where(Complaint.complaint_id == int(digits))
        else:
            escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            query = query.where(Complaint.title.ilike(f"%{escaped}%", escape="\\"))

    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    complaints = list(
        db.scalars(
            query.order_by(Complaint.created_at.desc(), Complaint.complaint_id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    )
    return Page(
        items=_serialize(db, complaints), total=total, page=page, page_size=page_size
    )


@router.get("/{complaint_id}", response_model=ComplaintDetail)
def get_complaint(
    complaint_id: int,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> ComplaintDetail:
    """Scoped complaint detail including the timeline (oldest first)."""
    complaint = get_scoped_complaint(db, current_user, complaint_id)
    return _detail(db, complaint, current_user)


@router.get("/{complaint_id}/history", response_model=Page[HistoryItem])
def get_complaint_history(
    complaint_id: int,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    page: Annotated[int, Query()] = 1,
    page_size: Annotated[int, Query()] = 100,
) -> Page[HistoryItem]:
    """Scoped merged timeline (status transitions + work notes), oldest first."""
    _validate_pagination(page, page_size)
    complaint = get_scoped_complaint(db, current_user, complaint_id)
    items = _history_items(db, complaint, current_user)
    start = (page - 1) * page_size
    return Page(
        items=items[start : start + page_size],
        total=len(items),
        page=page,
        page_size=page_size,
    )


@router.patch("/{complaint_id}/department", response_model=ComplaintDetail)
def route_complaint_department(
    complaint_id: int,
    payload: DepartmentRouteRequest,
    current_user: AdminUser,
    db: Annotated[Session, Depends(get_db)],
) -> ComplaintDetail:
    """Admin routing fix: assign a complaint to a department.

    Writes an audit-log row and a history *remark* row (old and new status
    are both the current status — routing is not a status transition), and
    notifies the department's active officers.
    """
    complaint = get_scoped_complaint(db, current_user, complaint_id)
    department = db.get(Department, payload.department_id)
    if department is None or not department.is_active:
        raise _unprocessable("Department not found or inactive")

    old_department_id = complaint.department_id
    complaint.department_id = department.department_id
    complaint.updated_at = datetime.now(UTC)
    write_audit(
        db,
        actor_id=current_user.user_id,
        action="complaint.route_department",
        entity_type="complaint",
        entity_id=complaint.complaint_id,
        details={
            "reference": complaint.reference,
            "old_department_id": old_department_id,
            "new_department_id": department.department_id,
            "old": {"department_id": old_department_id},
            "new": {"department_id": department.department_id},
        },
    )
    db.add(
        StatusHistory(
            complaint_id=complaint.complaint_id,
            old_status=complaint.status,
            new_status=complaint.status,
            updated_by=current_user.user_id,
            remarks=f"Routed to {department.department_name} by administrator",
        )
    )
    notify_many(
        db,
        _active_officer_ids(db, department.department_id),
        f"Complaint {complaint.reference} has been routed to "
        f"{department.department_name}.",
        complaint.complaint_id,
    )
    db.commit()
    db.refresh(complaint)
    return _detail(db, complaint, current_user)


# --- Step 4: officer assignment and rejection --------------------------------
#
# Both actions lock the complaint row first (then re-check scope, linked
# state, and status under the lock), mutate assignments, and transition via
# change_status, so simultaneous assign/reject cannot both succeed: the
# second transaction re-reads the new status and gets 409. Everything is
# one transaction; any HTTPException rolls the whole action back.

_ASSIGNABLE_STATUSES = frozenset(
    {
        ComplaintStatus.SUBMITTED,
        ComplaintStatus.REOPENED,
        ComplaintStatus.ASSIGNED,
        ComplaintStatus.IN_PROGRESS,
    }
)
_REJECTABLE_STATUSES = frozenset(
    {
        ComplaintStatus.SUBMITTED,
        ComplaintStatus.ASSIGNED,
        ComplaintStatus.REOPENED,
    }
)


def _lock_officer_complaint(
    db: Session, officer: User, complaint_id: int
) -> Complaint:
    """Scope-check (404), then lock the row and re-check under the lock."""
    get_scoped_complaint(db, officer, complaint_id)
    locked = db.scalar(
        select(Complaint)
        .where(Complaint.complaint_id == complaint_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if locked is None or locked.department_id != officer.department_id:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND, detail="Complaint not found"
        )
    if is_following_parent(db, locked):
        # Linked reports follow their parent and are not routed separately
        # while the parent is open (Section 6); acting on the parent is
        # the way to move them.
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail=(
                f"Complaint {locked.reference} is linked to another complaint "
                "and follows its progress; it cannot be assigned or rejected "
                "separately while the parent is open"
            ),
        )
    return locked


def _current_assignment(db: Session, complaint_id: int) -> Assignment | None:
    return db.scalar(
        select(Assignment).where(
            Assignment.complaint_id == complaint_id,
            Assignment.is_current.is_(True),
        )
    )


@router.post("/{complaint_id}/assign", response_model=ComplaintDetail)
def assign_complaint(
    complaint_id: int,
    payload: AssignRequest,
    current_user: OfficerUser,
    db: Annotated[Session, Depends(get_db)],
) -> ComplaintDetail:
    """Assign/reassign to an active worker of the officer's department.

    Valid from SUBMITTED, REOPENED, ASSIGNED, and IN_PROGRESS (reassign;
    the new worker starts again). Assigning is how an officer accepts a
    complaint — there is no separate ACCEPTED status.
    """
    # Validation first (no mutation yet, so no rollback needed on failure);
    # the try-block below only guards the mutating phase.
    complaint = _lock_officer_complaint(db, current_user, complaint_id)
    if complaint.status not in _ASSIGNABLE_STATUSES:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail=(
                f"Complaint {complaint.reference} in status "
                f"{complaint.status.value} cannot be assigned"
            ),
        )

    worker = db.get(User, payload.worker_id)
    if (
        worker is None
        or worker.role is not UserRole.WORKER
        or not worker.is_active
        or worker.department_id != complaint.department_id
    ):
        raise _unprocessable(
            "Worker must be an active field worker in this department"
        )

    previous = _current_assignment(db, complaint.complaint_id)
    if previous is not None and previous.worker_id == worker.user_id:
        raise _unprocessable(
            f"Complaint {complaint.reference} is already assigned to {worker.name}"
        )
    try:
        is_reassign = previous is not None
        previous_worker_id = previous.worker_id if previous is not None else None
        if previous is not None:
            previous.is_current = False
            db.flush()  # partial unique index: one current assignment only

        db.add(
            Assignment(
                complaint_id=complaint.complaint_id,
                officer_id=current_user.user_id,
                worker_id=worker.user_id,
                is_current=True,
            )
        )

        note = payload.note.strip() if payload.note else None
        remarks = (
            f"Reassigned to {worker.name}" if is_reassign else f"Assigned to {worker.name}"
        )
        if note:
            remarks = f"{remarks}. {note}"
        change_status(
            db, complaint, ComplaintStatus.ASSIGNED, user=current_user, remarks=remarks
        )

        notify(
            db,
            worker.user_id,
            f"You have been assigned complaint {complaint.reference}: "
            f"{complaint.title}.",
            complaint.complaint_id,
        )
        if previous_worker_id is not None:
            notify(
                db,
                previous_worker_id,
                f"Complaint {complaint.reference} has been reassigned to "
                f"{worker.name}; it is no longer assigned to you.",
                complaint.complaint_id,
            )
        notify(
            db,
            complaint.user_id,
            f"Your complaint {complaint.reference} has been assigned to "
            f"{worker.name}.",
            complaint.complaint_id,
        )
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    db.refresh(complaint)
    return _detail(db, complaint, current_user)


@router.post("/{complaint_id}/reject", response_model=ComplaintDetail)
def reject_complaint(
    complaint_id: int,
    payload: RejectRequest,
    current_user: OfficerUser,
    db: Annotated[Session, Depends(get_db)],
) -> ComplaintDetail:
    """Reject with a required reason (valid from SUBMITTED/ASSIGNED/REOPENED).

    The reason becomes the history remark and is sent to the citizen.
    Linked reports become independent via the workflow hook (Section 6).
    """
    reason = payload.reason.strip()
    if len(reason) < 10:
        raise _unprocessable("Rejection reason must be at least 10 characters")
    complaint = _lock_officer_complaint(db, current_user, complaint_id)
    if complaint.status not in _REJECTABLE_STATUSES:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail=(
                f"Complaint {complaint.reference} in status "
                f"{complaint.status.value} cannot be rejected"
            ),
        )
    try:
        previous = _current_assignment(db, complaint.complaint_id)
        previous_worker_id = previous.worker_id if previous is not None else None
        if previous is not None:
            previous.is_current = False
            db.flush()

        change_status(
            db, complaint, ComplaintStatus.REJECTED, user=current_user, remarks=reason
        )
        notify(
            db,
            complaint.user_id,
            f"Your complaint {complaint.reference} has been rejected. "
            f"Reason: {reason}",
            complaint.complaint_id,
        )
        if previous_worker_id is not None:
            notify(
                db,
                previous_worker_id,
                f"Complaint {complaint.reference} has been rejected by the "
                "officer and is no longer assigned to you.",
                complaint.complaint_id,
            )
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    db.refresh(complaint)
    return _detail(db, complaint, current_user)


# --- Step 5: worker start, progress notes, resolve ---------------------------
#
# A worker may *view* any complaint ever assigned to them (scope.py), but
# may only *act* while they are the current assignee: a former assignee
# gets 403, a never-assigned worker gets 404 (out of scope, indistinguish-
# able from missing). Actions lock the complaint row and re-check the
# current assignment and status under the lock, like the officer actions:
# officer reassign/reject take the same lock first, so the assignment
# cannot change underneath a worker action. Everything is one transaction.


def _check_current_worker(db: Session, worker: User, complaint_id: int) -> Complaint:
    """Scope-check (404 if never assigned), then require current assignee (403)."""
    complaint = get_scoped_complaint(db, worker, complaint_id)
    current = _current_assignment(db, complaint.complaint_id)
    if current is None or current.worker_id != worker.user_id:
        raise HTTPException(
            status_code=http_status.HTTP_403_FORBIDDEN,
            detail="Only the currently assigned worker can perform this action",
        )
    return complaint


def _lock_worker_complaint(db: Session, worker: User, complaint_id: int) -> Complaint:
    """Scope/current-assignee check, then lock the row and re-check both."""
    _check_current_worker(db, worker, complaint_id)
    locked = db.scalar(
        select(Complaint)
        .where(Complaint.complaint_id == complaint_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if locked is None:  # pragma: no cover - deleted between check and lock
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND, detail="Complaint not found"
        )
    current = _current_assignment(db, locked.complaint_id)
    if current is None or current.worker_id != worker.user_id:
        raise HTTPException(
            status_code=http_status.HTTP_403_FORBIDDEN,
            detail="Only the currently assigned worker can perform this action",
        )
    return locked


def _notify_citizen_and_officers(
    db: Session, complaint: Complaint, citizen_message: str, officer_message: str
) -> None:
    notify(db, complaint.user_id, citizen_message, complaint.complaint_id)
    if complaint.department_id is not None:
        notify_many(
            db,
            _active_officer_ids(db, complaint.department_id),
            officer_message,
            complaint.complaint_id,
        )


@router.post("/{complaint_id}/start", response_model=ComplaintDetail)
def start_complaint(
    complaint_id: int,
    current_user: WorkerUser,
    db: Annotated[Session, Depends(get_db)],
    payload: Annotated[StartRequest | None, Body()] = None,
) -> ComplaintDetail:
    """Start work: ASSIGNED -> IN_PROGRESS (currently assigned worker only).

    The JSON body is optional; ``{"note": ...}`` (max 500 chars) is appended
    to the history remark. Notifies the citizen and the department's
    active officers.
    """
    complaint = _lock_worker_complaint(db, current_user, complaint_id)
    if complaint.status is not ComplaintStatus.ASSIGNED:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail=(
                f"Complaint {complaint.reference} in status "
                f"{complaint.status.value} cannot be started"
            ),
        )
    note = payload.note if payload is not None else None
    remarks = f"Work started. {note}" if note else "Work started."
    try:
        change_status(
            db,
            complaint,
            ComplaintStatus.IN_PROGRESS,
            user=current_user,
            remarks=remarks,
        )
        _notify_citizen_and_officers(
            db,
            complaint,
            f"Work has started on your complaint {complaint.reference}.",
            f"Work has started on complaint {complaint.reference} "
            f"({current_user.name}).",
        )
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    db.refresh(complaint)
    return _detail(db, complaint, current_user)


@router.post(
    "/{complaint_id}/notes",
    response_model=HistoryItem,
    status_code=http_status.HTTP_201_CREATED,
)
def add_work_note(
    complaint_id: int,
    payload: WorkNoteRequest,
    current_user: WorkerUser,
    db: Annotated[Session, Depends(get_db)],
) -> HistoryItem:
    """Add a progress note (currently assigned worker, ASSIGNED/IN_PROGRESS).

    Returns the created NOTE timeline item. Notes deliberately send no
    notifications: they are progress detail for anyone viewing the
    timeline, not events worth interrupting the citizen or officers for.
    """
    complaint = _lock_worker_complaint(db, current_user, complaint_id)
    if complaint.status not in (ComplaintStatus.ASSIGNED, ComplaintStatus.IN_PROGRESS):
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail=(
                f"Complaint {complaint.reference} in status "
                f"{complaint.status.value} cannot take work notes"
            ),
        )
    try:
        note = WorkNote(
            complaint_id=complaint.complaint_id,
            user_id=current_user.user_id,
            note=payload.note,
        )
        db.add(note)
        db.flush()
        db.refresh(note)  # server-default created_at
        item = HistoryItem(
            item_type="NOTE",
            history_id=None,
            note_id=note.note_id,
            old_status=None,
            new_status=None,
            remarks=note.note,
            updated_at=note.created_at,
            actor_id=current_user.user_id,
            actor_name=current_user.name,
            actor_role=current_user.role.value,
        )
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    return item


@router.post("/{complaint_id}/resolve", response_model=ComplaintDetail)
async def resolve_complaint(
    complaint_id: int,
    current_user: WorkerUser,
    db: Annotated[Session, Depends(get_db)],
    resolution_notes: Annotated[str, Form()],
    images: Annotated[list[UploadFile], File()],
) -> ComplaintDetail:
    """Resolve with 1-5 AFTER photos (currently assigned worker only).

    Valid only from IN_PROGRESS. Images are validated/processed in memory
    before anything is written; then image rows/files, the RESOLVED
    transition (which also resolves linked reports via the workflow hook
    and clears overdue/escalation), and notifications commit as one
    transaction — on failure everything rolls back and written files are
    deleted. There is no ``resolved_at`` column: the RESOLVED history row
    is the record of when (and by whom) it was resolved. Notifies the
    citizen (please verify) and the department's active officers.
    """
    # Cheap authorization first so uploads are not processed for workers
    # who may not act; the lock below re-checks under the row lock.
    _check_current_worker(db, current_user, complaint_id)

    resolution_notes = resolution_notes.strip()
    if not 10 <= len(resolution_notes) <= 2000:
        raise _unprocessable(
            "Resolution notes must be between 10 and 2000 characters"
        )
    if not 1 <= len(images) <= 5:
        raise _unprocessable("Attach between 1 and 5 images")
    # Validate/process every image in memory before writing anything.
    processed_images = [await process_upload(image) for image in images]

    complaint = _lock_worker_complaint(db, current_user, complaint_id)
    if complaint.status is not ComplaintStatus.IN_PROGRESS:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail=(
                f"Complaint {complaint.reference} in status "
                f"{complaint.status.value} cannot be resolved"
            ),
        )

    written_files: list[str] = []
    try:
        for processed in processed_images:
            relative_path = save_processed_image(complaint.complaint_id, processed)
            written_files.append(relative_path)
            db.add(
                ComplaintImage(
                    complaint_id=complaint.complaint_id,
                    image_url=relative_path,
                    image_type=ImageType.AFTER,
                    uploaded_by=current_user.user_id,
                )
            )

        change_status(
            db,
            complaint,
            ComplaintStatus.RESOLVED,
            user=current_user,
            remarks=resolution_notes,
        )
        _notify_citizen_and_officers(
            db,
            complaint,
            f"Your complaint {complaint.reference} has been resolved, "
            "please verify the work.",
            f"Complaint {complaint.reference} has been resolved by "
            f"{current_user.name} and is awaiting citizen verification.",
        )
        db.commit()
    except HTTPException:
        db.rollback()
        delete_files(written_files)
        raise
    except Exception:
        db.rollback()
        delete_files(written_files)
        logger.exception("Complaint resolution failed; transaction rolled back")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not resolve the complaint. Please try again.",
        ) from None

    db.refresh(complaint)
    return _detail(db, complaint, current_user)


# --- Step 6 citizen verification, reopening, feedback ---------------------
# Only the owning citizen may act: citizen scoping makes another citizen's
# complaint a 404, and require_roles makes worker/officer/admin a 403.
# Actions lock the complaint row and re-check ownership/status under the
# lock, like the officer/worker actions, in one transaction.


def _lock_owner_complaint(db: Session, citizen: User, complaint_id: int) -> Complaint:
    """Scope-check ownership (404), then lock the row and re-check it."""
    get_scoped_complaint(db, citizen, complaint_id)
    locked = db.scalar(
        select(Complaint)
        .where(Complaint.complaint_id == complaint_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if locked is None or locked.user_id != citizen.user_id:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND, detail="Complaint not found"
        )
    return locked


def _notify_officers_and_worker(
    db: Session, complaint: Complaint, officer_message: str, worker_message: str
) -> None:
    if complaint.department_id is not None:
        notify_many(
            db,
            _active_officer_ids(db, complaint.department_id),
            officer_message,
            complaint.complaint_id,
        )
    current = _current_assignment(db, complaint.complaint_id)
    if current is not None:
        notify(db, current.worker_id, worker_message, complaint.complaint_id)


@router.post("/{complaint_id}/verify", response_model=ComplaintDetail)
def verify_complaint(
    complaint_id: int,
    current_user: CitizenUser,
    db: Annotated[Session, Depends(get_db)],
    payload: Annotated[VerifyRequest | None, Body()] = None,
) -> ComplaintDetail:
    """Verify a resolution: RESOLVED -> VERIFIED -> CLOSED (owner only).

    Optional feedback (rating 1-5, comments require a rating) is stored in
    the same transaction; at most one feedback row per complaint. Two
    history rows are written. Notifies department officers and the current
    worker; linked-report owners are notified by the workflow hooks.
    """
    complaint = _lock_owner_complaint(db, current_user, complaint_id)
    if complaint.status is not ComplaintStatus.RESOLVED:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail=(
                f"Complaint {complaint.reference} in status "
                f"{complaint.status.value} cannot be verified"
            ),
        )
    rating = payload.rating if payload is not None else None
    comments = payload.comments if payload is not None else None
    if rating is not None:
        existing = db.scalar(
            select(Feedback).where(Feedback.complaint_id == complaint.complaint_id)
        )
        if existing is not None:
            raise HTTPException(
                status_code=http_status.HTTP_409_CONFLICT,
                detail="Feedback has already been given for this complaint",
            )
    try:
        change_status(
            db,
            complaint,
            ComplaintStatus.VERIFIED,
            user=current_user,
            remarks="Citizen verified the resolution.",
        )
        if rating is not None:
            db.add(
                Feedback(
                    complaint_id=complaint.complaint_id,
                    user_id=current_user.user_id,
                    rating=rating,
                    comments=comments,
                )
            )
            db.flush()
        change_status(
            db,
            complaint,
            ComplaintStatus.CLOSED,
            user=None,
            remarks="Complaint closed after citizen verification.",
        )
        _notify_officers_and_worker(
            db,
            complaint,
            f"Complaint {complaint.reference} was verified by the citizen "
            "and is now closed.",
            f"Complaint {complaint.reference} was verified by the citizen "
            "and is now closed. Thank you for the work.",
        )
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    db.refresh(complaint)
    return _detail(db, complaint, current_user)


@router.post("/{complaint_id}/reopen", response_model=ComplaintDetail)
async def reopen_complaint(
    complaint_id: int,
    current_user: CitizenUser,
    db: Annotated[Session, Depends(get_db)],
    reason: Annotated[str, Form()],
    images: Annotated[list[UploadFile] | None, File()] = None,
) -> ComplaintDetail:
    """Reopen a resolution (owner only, RESOLVED only; CLOSED is final).

    Reason (min 10 chars) plus optional 0-5 new BEFORE photos. The
    workflow hook increments reopen_count, starts a fresh SLA period,
    clears is_overdue, and unlinks a linked report so it becomes
    independent. The current assignment is cleared: an officer must
    reassign from REOPENED (the previous worker is notified). Earlier
    images, notes, and history are always kept. One transaction; written
    files are deleted on failure.
    """
    # Cheap ownership check before processing uploads; lock re-checks.
    get_scoped_complaint(db, current_user, complaint_id)

    reason = reason.strip()
    if not 10 <= len(reason) <= 1000:
        raise _unprocessable("Reopen reason must be between 10 and 1000 characters")
    # Browsers may send one empty file part when no photo is chosen.
    uploads = [image for image in (images or []) if image.filename]
    if len(uploads) > 5:
        raise _unprocessable("Attach at most 5 images")
    processed_images = [await process_upload(image) for image in uploads]

    complaint = _lock_owner_complaint(db, current_user, complaint_id)
    if complaint.status is not ComplaintStatus.RESOLVED:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail=(
                f"Complaint {complaint.reference} in status "
                f"{complaint.status.value} cannot be reopened"
            ),
        )

    previous = _current_assignment(db, complaint.complaint_id)
    previous_worker_id = previous.worker_id if previous is not None else None

    written_files: list[str] = []
    try:
        for processed in processed_images:
            relative_path = save_processed_image(complaint.complaint_id, processed)
            written_files.append(relative_path)
            db.add(
                ComplaintImage(
                    complaint_id=complaint.complaint_id,
                    image_url=relative_path,
                    image_type=ImageType.BEFORE,
                    uploaded_by=current_user.user_id,
                )
            )
        if previous is not None:
            previous.is_current = False
            db.flush()
        change_status(
            db,
            complaint,
            ComplaintStatus.REOPENED,
            user=current_user,
            remarks=reason,
        )
        if complaint.department_id is not None:
            notify_many(
                db,
                _active_officer_ids(db, complaint.department_id),
                f"Complaint {complaint.reference} was reopened by the citizen: "
                f"{reason}",
                complaint.complaint_id,
            )
        if previous_worker_id is not None:
            notify(
                db,
                previous_worker_id,
                f"Complaint {complaint.reference} was reopened by the citizen: "
                f"{reason}",
                complaint.complaint_id,
            )
        db.commit()
    except HTTPException:
        db.rollback()
        delete_files(written_files)
        raise
    except Exception:
        db.rollback()
        delete_files(written_files)
        logger.exception("Complaint reopen failed; transaction rolled back")
        raise HTTPException(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not reopen the complaint. Please try again.",
        ) from None

    db.refresh(complaint)
    return _detail(db, complaint, current_user)


@router.post("/{complaint_id}/feedback", response_model=ComplaintDetail)
def add_feedback(
    complaint_id: int,
    payload: FeedbackRequest,
    current_user: CitizenUser,
    db: Annotated[Session, Depends(get_db)],
) -> ComplaintDetail:
    """Feedback after closure (owner only, CLOSED, once only).

    Covers citizens who skipped feedback during verification. Notifies
    department officers and the worker who resolved it.
    """
    complaint = _lock_owner_complaint(db, current_user, complaint_id)
    if complaint.status is not ComplaintStatus.CLOSED:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail=(
                f"Complaint {complaint.reference} in status "
                f"{complaint.status.value} cannot take feedback yet"
            ),
        )
    existing = db.scalar(
        select(Feedback).where(Feedback.complaint_id == complaint.complaint_id)
    )
    if existing is not None:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail="Feedback has already been given for this complaint",
        )
    try:
        db.add(
            Feedback(
                complaint_id=complaint.complaint_id,
                user_id=current_user.user_id,
                rating=payload.rating,
                comments=payload.comments,
            )
        )
        db.flush()
        _notify_officers_and_worker(
            db,
            complaint,
            f"Citizen feedback ({payload.rating}/5) was added to complaint "
            f"{complaint.reference}.",
            f"Citizen feedback ({payload.rating}/5) was added to complaint "
            f"{complaint.reference}.",
        )
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    db.refresh(complaint)
    return _detail(db, complaint, current_user)
