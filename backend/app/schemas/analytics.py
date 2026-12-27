"""Response schemas for analytics + public stats (plan Section 10.6, Step 9)."""

from datetime import date

from pydantic import BaseModel

from app.models.enums import ComplaintStatus


class StatusCount(BaseModel):
    status: ComplaintStatus
    count: int


class AnalyticsSummary(BaseModel):
    """Scoped headline numbers. Resolution-time stats cover complaints whose
    first RESOLVED transition falls in the last ``period_days`` days."""

    total: int
    open_count: int
    resolved_count: int
    closed_count: int
    rejected_count: int
    overdue_count: int
    escalated_count: int
    by_status: list[StatusCount]
    period_days: int
    resolved_in_period: int
    average_resolution_hours: float | None
    median_resolution_hours: float | None
    feedback_count: int
    average_rating: float | None


class CategoryCount(BaseModel):
    category_id: int
    category_name: str
    count: int
    overdue_count: int


class DepartmentCount(BaseModel):
    department_id: int | None
    department_name: str
    count: int
    open_count: int
    overdue_count: int
    escalated_count: int


class TrendDay(BaseModel):
    date: date
    submitted: int
    resolved: int


class WorkerPerformance(BaseModel):
    worker_id: int
    worker_name: str
    department_id: int | None
    department_name: str | None
    current_tasks: int
    in_progress_tasks: int
    overdue_tasks: int
    completed_tasks: int


class MapPoint(BaseModel):
    complaint_id: int
    reference: str
    title: str
    status: ComplaintStatus
    category_name: str
    department_name: str | None
    latitude: float
    longitude: float
    is_overdue: bool


class PublicCategoryCount(BaseModel):
    category_name: str
    count: int


class PublicStats(BaseModel):
    """Aggregates only: no names, emails, coordinates, titles or references."""

    total_complaints: int
    resolved_or_closed: int
    open_complaints: int
    by_category: list[PublicCategoryCount]
    average_resolution_hours: float | None
    feedback_count: int
    average_rating: float | None
