"""Administrator configuration endpoints (Step 7): users and audit log.

Department/category administration lives in their own routers. Every
endpoint here is admin-only (non-admin ``403``, unauthenticated ``401``)
and every mutation writes an audit row in the same transaction.

Guard rails (plan was silent; documented in README/TASKS):

- Officers/workers must have a department; citizens/admins must not
  (sending one for them is ``422``, and demoting staff to citizen/admin
  clears the department).
- A worker with a current assignment on an ASSIGNED/IN_PROGRESS
  complaint cannot be deactivated, moved to another department, or
  changed to another role (``409``) — reassign or finish the work first.
- An admin cannot deactivate or demote themselves, and the last active
  admin cannot be deactivated or demoted (``409``).
- Email is the login identity and is not editable via PATCH (``422``).
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_roles
from app.core.security import hash_password
from app.models import (
    Assignment,
    AuditLog,
    Complaint,
    ComplaintStatus,
    Department,
    User,
    UserRole,
)
from app.schemas.admin import (
    AdminUserCreate,
    AdminUserUpdate,
    AuditLogOut,
)
from app.schemas.auth import UserOut
from app.schemas.complaints import Page
from app.services.audit import create_details, update_details, write_audit

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])

AdminUser = Annotated[User, Depends(require_roles(UserRole.ADMIN))]
DbSession = Annotated[Session, Depends(get_db)]

_STAFF_ROLES = frozenset({UserRole.OFFICER, UserRole.WORKER})
_OPEN_ASSIGNMENT_STATUSES = frozenset(
    {ComplaintStatus.ASSIGNED, ComplaintStatus.IN_PROGRESS}
)


def _unprocessable(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=detail
    )


def _conflict(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)


def validate_pagination(page: int, page_size: int) -> None:
    if page < 1 or not 1 <= page_size <= 100:
        raise _unprocessable(
            "page must be at least 1 and page_size between 1 and 100"
        )


def _user_out(user: User, department_name: str | None) -> UserOut:
    return UserOut(
        user_id=user.user_id,
        name=user.name,
        email=user.email,
        role=user.role,
        phone=user.phone,
        department_id=user.department_id,
        department_name=department_name,
        is_active=user.is_active,
        created_at=user.created_at,
    )


def _user_snapshot(user: User) -> dict[str, Any]:
    """Auditable user fields. Never the password or its hash."""
    return {
        "name": user.name,
        "email": user.email,
        "phone": user.phone,
        "role": user.role.value,
        "department_id": user.department_id,
        "is_active": user.is_active,
    }


def _require_active_department(db: Session, department_id: int) -> Department:
    department = db.get(Department, department_id)
    if department is None:
        raise _unprocessable("Department not found")
    if not department.is_active:
        raise _unprocessable("Department is inactive")
    return department


def _worker_has_open_assignment(db: Session, worker_id: int) -> bool:
    return (
        db.scalar(
            select(func.count())
            .select_from(Assignment)
            .join(Complaint, Complaint.complaint_id == Assignment.complaint_id)
            .where(
                Assignment.worker_id == worker_id,
                Assignment.is_current.is_(True),
                Complaint.status.in_(_OPEN_ASSIGNMENT_STATUSES),
            )
        )
        or 0
    ) > 0


@router.get("/users", response_model=Page[UserOut])
def list_users(
    current_user: AdminUser,
    db: DbSession,
    page: Annotated[int, Query()] = 1,
    page_size: Annotated[int, Query()] = 20,
    role: Annotated[UserRole | None, Query()] = None,
    department_id: Annotated[int | None, Query()] = None,
    is_active: Annotated[bool | None, Query()] = None,
    search: Annotated[str | None, Query()] = None,
) -> Page[UserOut]:
    """All users (admin only), filterable by role/department/active/search."""
    validate_pagination(page, page_size)
    conditions = []
    if role is not None:
        conditions.append(User.role == role)
    if department_id is not None:
        conditions.append(User.department_id == department_id)
    if is_active is not None:
        conditions.append(User.is_active.is_(is_active))
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        conditions.append(
            or_(User.name.ilike(pattern), User.email.ilike(pattern))
        )
    total = (
        db.scalar(select(func.count()).select_from(User).where(*conditions)) or 0
    )
    rows = db.execute(
        select(User, Department.department_name)
        .outerjoin(Department, Department.department_id == User.department_id)
        .where(*conditions)
        .order_by(User.name.asc(), User.user_id.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return Page(
        items=[_user_out(user, dept_name) for user, dept_name in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post(
    "/users", response_model=UserOut, status_code=status.HTTP_201_CREATED
)
def create_user(
    payload: AdminUserCreate, current_user: AdminUser, db: DbSession
) -> UserOut:
    """Create a user of any role. Staff roles require an active department."""
    department: Department | None = None
    if payload.role in _STAFF_ROLES:
        if payload.department_id is None:
            raise _unprocessable(
                "A department is required for officers and workers"
            )
        department = _require_active_department(db, payload.department_id)
    elif payload.department_id is not None:
        raise _unprocessable(
            "Citizens and administrators do not belong to a department"
        )
    if db.scalar(select(User).where(User.email == payload.email)) is not None:
        raise _conflict("An account with this email already exists")
    user = User(
        name=payload.name,
        email=payload.email,
        password_hash=hash_password(payload.password),
        role=payload.role,
        phone=payload.phone,
        department_id=department.department_id if department else None,
        is_active=payload.is_active,
    )
    db.add(user)
    try:
        db.flush()
        write_audit(
            db,
            actor_id=current_user.user_id,
            action="user.create",
            entity_type="user",
            entity_id=user.user_id,
            details=create_details(_user_snapshot(user)),
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        raise _conflict("An account with this email already exists") from None
    db.refresh(user)
    return _user_out(
        user, department.department_name if department else None
    )


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(
    user_id: int,
    payload: AdminUserUpdate,
    current_user: AdminUser,
    db: DbSession,
) -> UserOut:
    """Update name/phone/role/department/active flag, with guard rails."""
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found"
        )
    fields = payload.model_fields_set
    for field in ("name", "role", "is_active"):
        if field in fields and getattr(payload, field) is None:
            raise _unprocessable(f"{field} cannot be null")

    old_snapshot = _user_snapshot(user)
    final_role = payload.role if "role" in fields else user.role
    final_is_active = (
        payload.is_active if "is_active" in fields else user.is_active
    )
    if final_role in _STAFF_ROLES:
        final_department_id = (
            payload.department_id
            if "department_id" in fields
            else user.department_id
        )
        if final_department_id is None:
            raise _unprocessable(
                "A department is required for officers and workers"
            )
        department = db.get(Department, final_department_id)
        if department is None:
            raise _unprocessable("Department not found")
        # Moving into a department (or becoming staff in one) requires it
        # to be active; merely editing a user whose department was later
        # deactivated stays possible.
        if not department.is_active and (
            final_department_id != user.department_id
            or user.role not in _STAFF_ROLES
        ):
            raise _unprocessable("Department is inactive")
    else:
        if "department_id" in fields and payload.department_id is not None:
            raise _unprocessable(
                "Citizens and administrators do not belong to a department"
            )
        final_department_id = None
        department = None

    # Self / last-admin protection.
    losing_admin = user.role == UserRole.ADMIN and (
        final_role != UserRole.ADMIN or not final_is_active
    )
    if losing_admin and user.user_id == current_user.user_id:
        raise _conflict("You cannot deactivate or demote your own account")
    if losing_admin:
        active_admins = (
            db.scalar(
                select(func.count())
                .select_from(User)
                .where(User.role == UserRole.ADMIN, User.is_active.is_(True))
            )
            or 0
        )
        if active_admins <= 1:
            raise _conflict("The last active administrator cannot be removed")

    # A busy worker must finish or be reassigned before being deactivated,
    # moved, or changed to another role.
    if user.role == UserRole.WORKER and (
        not final_is_active
        or final_role != UserRole.WORKER
        or final_department_id != user.department_id
    ):
        if _worker_has_open_assignment(db, user.user_id):
            raise _conflict(
                "This worker has open assignments; reassign or complete "
                "them before deactivating, moving, or changing their role"
            )

    if "name" in fields:
        user.name = payload.name  # type: ignore[assignment]
    if "phone" in fields:
        user.phone = payload.phone
    user.role = final_role
    user.department_id = final_department_id
    user.is_active = final_is_active

    details = update_details(old_snapshot, _user_snapshot(user))
    if details is not None:
        write_audit(
            db,
            actor_id=current_user.user_id,
            action="user.update",
            entity_type="user",
            entity_id=user.user_id,
            details=details,
        )
    db.commit()
    db.refresh(user)
    department_name = None
    if user.department_id is not None:
        dept = db.get(Department, user.department_id)
        department_name = dept.department_name if dept else None
    return _user_out(user, department_name)


@router.get("/audit-log", response_model=Page[AuditLogOut])
def list_audit_log(
    current_user: AdminUser,
    db: DbSession,
    page: Annotated[int, Query()] = 1,
    page_size: Annotated[int, Query()] = 20,
    action: Annotated[str | None, Query()] = None,
    entity_type: Annotated[str | None, Query()] = None,
    entity_id: Annotated[int | None, Query()] = None,
    actor_id: Annotated[int | None, Query()] = None,
) -> Page[AuditLogOut]:
    """Audit entries, newest first, filterable by action/entity/actor."""
    validate_pagination(page, page_size)
    conditions = []
    if action:
        conditions.append(AuditLog.action == action)
    if entity_type:
        conditions.append(AuditLog.entity_type == entity_type)
    if entity_id is not None:
        conditions.append(AuditLog.entity_id == entity_id)
    if actor_id is not None:
        conditions.append(AuditLog.user_id == actor_id)
    total = (
        db.scalar(select(func.count()).select_from(AuditLog).where(*conditions))
        or 0
    )
    rows = db.execute(
        select(AuditLog, User.name)
        .outerjoin(User, User.user_id == AuditLog.user_id)
        .where(*conditions)
        .order_by(AuditLog.created_at.desc(), AuditLog.log_id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return Page(
        items=[
            AuditLogOut(
                log_id=row.log_id,
                user_id=row.user_id,
                actor_name=actor_name,
                action=row.action,
                entity_type=row.entity_type,
                entity_id=row.entity_id,
                details=row.details,
                created_at=row.created_at,
            )
            for row, actor_name in rows
        ],
        total=total,
        page=page,
        page_size=page_size,
    )
