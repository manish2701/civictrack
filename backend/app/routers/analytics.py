"""Analytics + public stats endpoints (plan Section 10.6, Step 9).

Scoping: summary/by-category/trend are available to every role, scoped to
the viewer (admin all, officer own department, citizen own, worker
currently assigned). By-department, worker performance and map points are
officer+admin only (citizen/worker ``403``). ``GET /public/stats`` needs
no auth and returns aggregates only.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi import status as http_status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import CurrentUser, require_roles
from app.models import User, UserRole
from app.schemas.analytics import (
    AnalyticsSummary,
    CategoryCount,
    DepartmentCount,
    MapPoint,
    PublicStats,
    TrendDay,
    WorkerPerformance,
)
from app.services import analytics

router = APIRouter(prefix="/api/v1/analytics", tags=["analytics"])
public_router = APIRouter(prefix="/api/v1/public", tags=["public"])

OfficerOrAdmin = Annotated[
    User, Depends(require_roles(UserRole.OFFICER, UserRole.ADMIN))
]


def _check_days(days: int) -> int:
    if not 1 <= days <= 365:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="days must be between 1 and 365",
        )
    return days


@router.get("/summary", response_model=AnalyticsSummary)
def get_summary(
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    days: Annotated[int, Query()] = 30,
) -> AnalyticsSummary:
    """Scoped headline counts + resolution-time/feedback stats."""
    return AnalyticsSummary(**analytics.summary(db, current_user, _check_days(days)))


@router.get("/by-category", response_model=list[CategoryCount])
def get_by_category(
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> list[CategoryCount]:
    return [CategoryCount(**row) for row in analytics.by_category(db, current_user)]


@router.get("/by-department", response_model=list[DepartmentCount])
def get_by_department(
    current_user: OfficerOrAdmin,
    db: Annotated[Session, Depends(get_db)],
) -> list[DepartmentCount]:
    """Admin: every department (+ unrouted). Officer: own department only."""
    return [DepartmentCount(**row) for row in analytics.by_department(db, current_user)]


@router.get("/trend", response_model=list[TrendDay])
def get_trend(
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    days: Annotated[int, Query()] = 30,
) -> list[TrendDay]:
    """Submitted vs first-resolved per UTC day, zero-filled."""
    return [
        TrendDay(**row) for row in analytics.trend(db, current_user, _check_days(days))
    ]


@router.get("/workers", response_model=list[WorkerPerformance])
def get_workers(
    current_user: OfficerOrAdmin,
    db: Annotated[Session, Depends(get_db)],
) -> list[WorkerPerformance]:
    """Admin: all workers. Officer: own department's workers."""
    return [
        WorkerPerformance(**row)
        for row in analytics.worker_performance(db, current_user)
    ]


@router.get("/map", response_model=list[MapPoint])
def get_map(
    current_user: OfficerOrAdmin,
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query()] = 500,
) -> list[MapPoint]:
    """Scoped complaint points for the dashboard map (newest first, capped)."""
    if not 1 <= limit <= 1000:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="limit must be between 1 and 1000",
        )
    return [MapPoint(**row) for row in analytics.map_points(db, current_user, limit)]


@public_router.get("/stats", response_model=PublicStats)
def get_public_stats(db: Annotated[Session, Depends(get_db)]) -> PublicStats:
    """Public aggregates for the landing page; no personal data."""
    return PublicStats(**analytics.public_stats(db))
