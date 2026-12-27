"""Response schemas for SLA escalations (plan Section 10.4, Step 8).

``EscalationOut`` is the ``GET /api/v1/escalations`` list item; its field
set is the contract the frontend escalation dashboards are built against.
``ActiveEscalationOut`` / ``EscalationHistoryOut`` are embedded in the
complaint detail response for officer/admin viewers only (citizens and
workers receive ``active_escalation=null`` and ``escalation_history=[]``).
"""

from datetime import datetime

from pydantic import BaseModel

from app.models.enums import ComplaintStatus


class EscalationOut(BaseModel):
    """One escalation row joined with its complaint (list item)."""

    id: int
    complaint_id: int
    complaint_reference: str
    complaint_title: str
    complaint_status: ComplaintStatus
    # Null for unrouted complaints (admin review queue).
    department_id: int | None
    department_name: str | None
    category_name: str
    current_worker_name: str | None
    escalated_at: datetime
    sla_deadline: datetime
    overdue_by_hours: float
    resolved_at: datetime | None
    resolved_by_name: str | None
    is_active: bool
    reopen_count: int


class ActiveEscalationOut(BaseModel):
    """The complaint's unresolved escalation, embedded in its detail."""

    id: int
    escalated_at: datetime
    sla_deadline: datetime
    overdue_by_hours: float


class EscalationHistoryOut(ActiveEscalationOut):
    """One escalation (active or resolved) in the detail history list."""

    resolved_at: datetime | None
    resolved_by_name: str | None
    is_active: bool
