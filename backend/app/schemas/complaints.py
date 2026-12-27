"""Request/response schemas for categories, complaints, and images.

Complaint representations never expose the reporter's email or phone
(plan Sections 8 and 10.3). Step 4 adds ``reporter_name`` to the detail
response only, for the owning citizen, administrators, and the department
officer (never for workers, and never in list items). Step 5 merges work
notes into the timeline (``HistoryItem.item_type``) and adds the worker
start/note request bodies.
"""

from datetime import datetime
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.enums import ComplaintStatus, ImageType
from app.schemas.escalations import ActiveEscalationOut, EscalationHistoryOut

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    """List envelope used by every list endpoint."""

    items: list[T]
    total: int
    page: int
    page_size: int


class CategoryOut(BaseModel):
    category_id: int
    category_name: str
    department_id: int | None
    department_name: str | None
    sla_hours: int
    is_active: bool


class DuplicateOut(BaseModel):
    """Possible-duplicate candidate; no reporter details, ever."""

    complaint_id: int
    reference: str
    title: str
    status: ComplaintStatus
    category_id: int
    category_name: str
    latitude: float
    longitude: float
    distance_m: int
    created_at: datetime
    thumbnail_image_id: int | None


class ComplaintImageOut(BaseModel):
    image_id: int
    image_type: ImageType
    uploaded_by: int
    uploaded_at: datetime


class AssignmentSummary(BaseModel):
    assignment_id: int
    officer_id: int
    officer_name: str
    worker_id: int
    worker_name: str
    assigned_at: datetime


class LinkedTo(BaseModel):
    complaint_id: int
    reference: str
    status: ComplaintStatus


class HistoryItem(BaseModel):
    """One merged-timeline item: a status transition or a work note.

    ``item_type`` is ``"STATUS"`` for ``status_history`` rows (the default,
    so pre-Step-5 consumers keep working) and ``"NOTE"`` for ``work_notes``
    rows. Exactly one of ``history_id`` / ``note_id`` is set. NOTE items
    have null old/new status and carry the note text in ``remarks``;
    ``updated_at`` is the note's ``created_at``.
    """

    item_type: Literal["STATUS", "NOTE"] = "STATUS"
    history_id: int | None = None
    note_id: int | None = None
    old_status: ComplaintStatus | None = None
    new_status: ComplaintStatus | None = None
    remarks: str | None = None
    updated_at: datetime
    # Actor fields are null for system transitions (and for the reporter
    # when the viewer is a worker; see routers.complaints._history_items).
    actor_id: int | None = None
    actor_name: str | None = None
    actor_role: str | None = None


class ComplaintListItem(BaseModel):
    complaint_id: int
    reference: str
    title: str
    description: str
    address_landmark: str | None
    latitude: float
    longitude: float
    status: ComplaintStatus
    category_id: int
    category_name: str
    department_id: int | None
    department_name: str | None
    sla_deadline: datetime
    is_overdue: bool
    reopen_count: int
    # Reason from the most recent REOPENED history row (null if never
    # reopened); the officer reopened queue shows it with a Reopened xN badge.
    latest_reopen_reason: str | None = None
    created_at: datetime
    updated_at: datetime
    linked_to: LinkedTo | None
    linked_reports_count: int
    images: list[ComplaintImageOut]
    current_assignment: AssignmentSummary | None


class AssignmentRecord(BaseModel):
    """One assignment-history row (Step 4 officer detail)."""

    assignment_id: int
    officer_id: int
    officer_name: str
    worker_id: int
    worker_name: str
    assigned_at: datetime
    is_current: bool


class LinkedReport(BaseModel):
    """A report linked to this complaint as the same issue (reference only)."""

    complaint_id: int
    reference: str
    status: ComplaintStatus



class FeedbackOut(BaseModel):
    """Citizen feedback on a verified/closed complaint (at most one row)."""

    feedback_id: int
    rating: int
    comments: str | None
    created_at: datetime


class ComplaintDetail(ComplaintListItem):
    timeline: list[HistoryItem]
    # Reporter name only (never email/phone); null for worker viewers.
    reporter_name: str | None = None
    assignments: list[AssignmentRecord] = []
    linked_reports: list[LinkedReport] = []
    # Visible to owner, officers, and admins; null for worker viewers
    # (and when no feedback has been given yet).
    feedback: FeedbackOut | None = None
    # SLA escalation (Step 8): populated for officer/admin viewers only.
    # Citizens and workers always receive active_escalation=null and
    # escalation_history=[] (they still see sla_deadline / is_overdue).
    # History is newest first.
    active_escalation: ActiveEscalationOut | None = None
    escalation_history: list[EscalationHistoryOut] = []


class DepartmentRouteRequest(BaseModel):
    """Admin routing fix: assign a complaint to a department."""

    model_config = ConfigDict(extra="forbid")

    department_id: int




class WorkerOut(BaseModel):
    """Active worker in the officer's department (no contact details)."""

    user_id: int
    name: str
    department_id: int


class AssignRequest(BaseModel):
    """Officer assignment: worker plus an optional note for the history."""

    model_config = ConfigDict(extra="forbid")

    worker_id: int
    note: str | None = Field(default=None, max_length=500)


class RejectRequest(BaseModel):
    """Officer rejection: a meaningful reason is required (min 10 chars)."""

    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=10, max_length=1000)


class StartRequest(BaseModel):
    """Worker start-work body: an optional note for the history remark.

    The whole body is optional at the endpoint; when present, ``note`` is
    stripped, blank becomes null, and at most 500 characters are kept.
    """

    model_config = ConfigDict(extra="forbid")

    note: str | None = None

    @field_validator("note")
    @classmethod
    def _strip_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            return None
        if len(value) > 500:
            raise ValueError("Note must be at most 500 characters")
        return value


class WorkNoteRequest(BaseModel):
    """Worker progress note: stripped, 3-1000 characters, nothing else."""

    model_config = ConfigDict(extra="forbid")

    note: str

    @field_validator("note")
    @classmethod
    def _strip_note(cls, value: str) -> str:
        value = value.strip()
        if not 3 <= len(value) <= 1000:
            raise ValueError("Note must be between 3 and 1000 characters")
        return value


def _clean_comments(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    if len(value) > 1000:
        raise ValueError("Comments must be at most 1000 characters")
    return value


class VerifyRequest(BaseModel):
    """Citizen verification: optional feedback in the same request.

    Comments require a rating (plan Step 6); rating is 1-5. The whole
    body is optional at the endpoint (verify with no feedback).
    """

    model_config = ConfigDict(extra="forbid")

    rating: int | None = Field(default=None, ge=1, le=5)
    comments: str | None = None

    @field_validator("comments")
    @classmethod
    def _strip_comments(cls, value: str | None) -> str | None:
        return _clean_comments(value)

    @model_validator(mode="after")
    def _comments_require_rating(self) -> "VerifyRequest":
        if self.comments is not None and self.rating is None:
            raise ValueError("Comments require a rating")
        return self


class FeedbackRequest(BaseModel):
    """Feedback after closure: rating required, comments optional."""

    model_config = ConfigDict(extra="forbid")

    rating: int = Field(ge=1, le=5)
    comments: str | None = None

    @field_validator("comments")
    @classmethod
    def _strip_comments(cls, value: str | None) -> str | None:
        return _clean_comments(value)
