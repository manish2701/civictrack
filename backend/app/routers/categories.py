"""Category endpoints.

Step 3: read-only list of active categories for the report form (any
authenticated role). Step 7: administrators can also list inactive
categories (``?include_inactive=true``, admin only), create categories,
and update name/department mapping/SLA hours/active flag. Changes
affect future complaints only: existing complaints keep the department
and SLA deadline snapshotted at submission. Every admin change is
audit-logged. Mapping a category to a department requires that
department to exist and be active; ``department_id=null`` unmaps it
(complaints then go to the admin review queue).
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import CurrentUser, require_roles
from app.models import ComplaintCategory, Department, User, UserRole
from app.routers.admin import validate_pagination
from app.schemas.admin import CategoryCreate, CategoryUpdate
from app.schemas.complaints import CategoryOut, Page
from app.services.audit import create_details, update_details, write_audit

router = APIRouter(prefix="/api/v1/categories", tags=["categories"])

AdminUser = Annotated[User, Depends(require_roles(UserRole.ADMIN))]
DbSession = Annotated[Session, Depends(get_db)]


def _category_out(
    category: ComplaintCategory, department_name: str | None
) -> CategoryOut:
    return CategoryOut(
        category_id=category.category_id,
        category_name=category.category_name,
        department_id=category.department_id,
        department_name=department_name,
        sla_hours=category.sla_hours,
        is_active=category.is_active,
    )


def _snapshot(category: ComplaintCategory) -> dict[str, Any]:
    return {
        "category_name": category.category_name,
        "department_id": category.department_id,
        "sla_hours": category.sla_hours,
        "is_active": category.is_active,
    }


def _name_taken(db: Session, name: str, exclude_id: int | None = None) -> bool:
    query = (
        select(func.count())
        .select_from(ComplaintCategory)
        .where(func.lower(ComplaintCategory.category_name) == name.lower())
    )
    if exclude_id is not None:
        query = query.where(ComplaintCategory.category_id != exclude_id)
    return (db.scalar(query) or 0) > 0


def _require_active_department(db: Session, department_id: int) -> Department:
    department = db.get(Department, department_id)
    if department is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Department not found",
        )
    if not department.is_active:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Department is inactive",
        )
    return department


def _duplicate() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="A category with this name already exists",
    )


@router.get("", response_model=Page[CategoryOut])
def list_categories(
    current_user: CurrentUser,
    db: DbSession,
    page: Annotated[int, Query()] = 1,
    page_size: Annotated[int, Query()] = 100,
    include_inactive: Annotated[bool, Query()] = False,
) -> Page[CategoryOut]:
    """Active categories for any role; inactive ones for admins on request."""
    validate_pagination(page, page_size)
    if include_inactive and current_user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only administrators can list inactive categories",
        )
    conditions = []
    if not include_inactive:
        conditions.append(ComplaintCategory.is_active.is_(True))
    total = (
        db.scalar(
            select(func.count()).select_from(ComplaintCategory).where(*conditions)
        )
        or 0
    )
    rows = db.execute(
        select(ComplaintCategory, Department.department_name)
        .outerjoin(
            Department, Department.department_id == ComplaintCategory.department_id
        )
        .where(*conditions)
        .order_by(
            ComplaintCategory.category_name.asc(),
            ComplaintCategory.category_id.asc(),
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return Page(
        items=[_category_out(category, dept_name) for category, dept_name in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("", response_model=CategoryOut, status_code=status.HTTP_201_CREATED)
def create_category(
    payload: CategoryCreate, current_user: AdminUser, db: DbSession
) -> CategoryOut:
    department: Department | None = None
    if payload.department_id is not None:
        department = _require_active_department(db, payload.department_id)
    if _name_taken(db, payload.category_name):
        raise _duplicate()
    category = ComplaintCategory(
        category_name=payload.category_name,
        department_id=department.department_id if department else None,
        sla_hours=payload.sla_hours,
        is_active=payload.is_active,
    )
    db.add(category)
    try:
        db.flush()
        write_audit(
            db,
            actor_id=current_user.user_id,
            action="category.create",
            entity_type="category",
            entity_id=category.category_id,
            details=create_details(_snapshot(category)),
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        raise _duplicate() from None
    db.refresh(category)
    return _category_out(
        category, department.department_name if department else None
    )


@router.patch("/{category_id}", response_model=CategoryOut)
def update_category(
    category_id: int,
    payload: CategoryUpdate,
    current_user: AdminUser,
    db: DbSession,
) -> CategoryOut:
    category = db.get(ComplaintCategory, category_id)
    if category is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Category not found"
        )
    fields = payload.model_fields_set
    for field in ("category_name", "sla_hours", "is_active"):
        if field in fields and getattr(payload, field) is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"{field} cannot be null",
            )
    if (
        "category_name" in fields
        and payload.category_name is not None
        and _name_taken(db, payload.category_name, exclude_id=category_id)
    ):
        raise _duplicate()
    if (
        "department_id" in fields
        and payload.department_id is not None
        and payload.department_id != category.department_id
    ):
        _require_active_department(db, payload.department_id)

    old_snapshot = _snapshot(category)
    if "category_name" in fields and payload.category_name is not None:
        category.category_name = payload.category_name
    if "department_id" in fields:
        category.department_id = payload.department_id
    if "sla_hours" in fields and payload.sla_hours is not None:
        category.sla_hours = payload.sla_hours
    if "is_active" in fields and payload.is_active is not None:
        category.is_active = payload.is_active
    details = update_details(old_snapshot, _snapshot(category))
    if details is not None:
        write_audit(
            db,
            actor_id=current_user.user_id,
            action="category.update",
            entity_type="category",
            entity_id=category.category_id,
            details=details,
        )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise _duplicate() from None
    db.refresh(category)
    department_name = None
    if category.department_id is not None:
        dept = db.get(Department, category.department_id)
        department_name = dept.department_name if dept else None
    return _category_out(category, department_name)
