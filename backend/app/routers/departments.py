"""Department endpoints.

Step 4: the officer's own workers (id + name only — no email/phone).
Step 7: administrator department management (list incl. inactive,
create, update). Deactivating a department is allowed even while it has
categories, staff, or open complaints: existing complaints and staff
keep working, but nothing new can be routed/mapped/assigned into it
(routing fixes, category mappings, and staff creation/moves require an
active department). Every admin change is audit-logged.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi import status as http_status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_roles
from app.models import Department, User, UserRole
from app.routers.admin import validate_pagination
from app.schemas.admin import DepartmentCreate, DepartmentOut, DepartmentUpdate
from app.schemas.complaints import Page, WorkerOut
from app.services.audit import create_details, update_details, write_audit

router = APIRouter(prefix="/api/v1/departments", tags=["departments"])

OfficerUser = Annotated[User, Depends(require_roles(UserRole.OFFICER))]
AdminUser = Annotated[User, Depends(require_roles(UserRole.ADMIN))]
DbSession = Annotated[Session, Depends(get_db)]


def _department_out(department: Department) -> DepartmentOut:
    return DepartmentOut(
        department_id=department.department_id,
        department_name=department.department_name,
        description=department.description,
        is_active=department.is_active,
    )


def _snapshot(department: Department) -> dict[str, Any]:
    return {
        "department_name": department.department_name,
        "description": department.description,
        "is_active": department.is_active,
    }


def _name_taken(db: Session, name: str, exclude_id: int | None = None) -> bool:
    query = select(func.count()).select_from(Department).where(
        func.lower(Department.department_name) == name.lower()
    )
    if exclude_id is not None:
        query = query.where(Department.department_id != exclude_id)
    return (db.scalar(query) or 0) > 0


@router.get("", response_model=Page[DepartmentOut])
def list_departments(
    current_user: AdminUser,
    db: DbSession,
    page: Annotated[int, Query()] = 1,
    page_size: Annotated[int, Query()] = 100,
    is_active: Annotated[bool | None, Query()] = None,
    search: Annotated[str | None, Query()] = None,
) -> Page[DepartmentOut]:
    """All departments incl. inactive (admin only), ordered by name."""
    validate_pagination(page, page_size)
    conditions = []
    if is_active is not None:
        conditions.append(Department.is_active.is_(is_active))
    if search and search.strip():
        conditions.append(
            Department.department_name.ilike(f"%{search.strip()}%")
        )
    total = (
        db.scalar(select(func.count()).select_from(Department).where(*conditions))
        or 0
    )
    departments = db.scalars(
        select(Department)
        .where(*conditions)
        .order_by(Department.department_name.asc(), Department.department_id.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return Page(
        items=[_department_out(d) for d in departments],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("", response_model=DepartmentOut, status_code=http_status.HTTP_201_CREATED)
def create_department(
    payload: DepartmentCreate, current_user: AdminUser, db: DbSession
) -> DepartmentOut:
    if _name_taken(db, payload.department_name):
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail="A department with this name already exists",
        )
    department = Department(
        department_name=payload.department_name,
        description=payload.description,
        is_active=payload.is_active,
    )
    db.add(department)
    try:
        db.flush()
        write_audit(
            db,
            actor_id=current_user.user_id,
            action="department.create",
            entity_type="department",
            entity_id=department.department_id,
            details=create_details(_snapshot(department)),
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail="A department with this name already exists",
        ) from None
    db.refresh(department)
    return _department_out(department)


@router.patch("/{department_id}", response_model=DepartmentOut)
def update_department(
    department_id: int,
    payload: DepartmentUpdate,
    current_user: AdminUser,
    db: DbSession,
) -> DepartmentOut:
    department = db.get(Department, department_id)
    if department is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail="Department not found",
        )
    fields = payload.model_fields_set
    for field in ("department_name", "is_active"):
        if field in fields and getattr(payload, field) is None:
            raise HTTPException(
                status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"{field} cannot be null",
            )
    if (
        "department_name" in fields
        and payload.department_name is not None
        and _name_taken(db, payload.department_name, exclude_id=department_id)
    ):
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail="A department with this name already exists",
        )
    old_snapshot = _snapshot(department)
    if "department_name" in fields and payload.department_name is not None:
        department.department_name = payload.department_name
    if "description" in fields:
        department.description = payload.description
    if "is_active" in fields and payload.is_active is not None:
        department.is_active = payload.is_active
    details = update_details(old_snapshot, _snapshot(department))
    if details is not None:
        write_audit(
            db,
            actor_id=current_user.user_id,
            action="department.update",
            entity_type="department",
            entity_id=department.department_id,
            details=details,
        )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail="A department with this name already exists",
        ) from None
    db.refresh(department)
    return _department_out(department)


@router.get("/me/workers", response_model=Page[WorkerOut])
def list_my_workers(
    current_user: OfficerUser,
    db: Annotated[Session, Depends(get_db)],
) -> Page[WorkerOut]:
    """Active field workers in the officer's department (officers only)."""
    if current_user.department_id is None:
        # The DB constraint requires staff to have a department, but it is
        # ON DELETE SET NULL, so a deleted department can leave an officer
        # department-less; they then manage nobody.
        raise HTTPException(
            status_code=http_status.HTTP_403_FORBIDDEN,
            detail="Your account is not assigned to a department",
        )
    workers = list(
        db.scalars(
            select(User)
            .where(
                User.role == UserRole.WORKER,
                User.department_id == current_user.department_id,
                User.is_active.is_(True),
            )
            .order_by(User.name.asc(), User.user_id.asc())
        )
    )
    items = [
        WorkerOut(
            user_id=worker.user_id,
            name=worker.name,
            department_id=current_user.department_id,
        )
        for worker in workers
    ]
    return Page(items=items, total=len(items), page=1, page_size=len(items))
