"""Authentication endpoints: register, login, and current user.

Public registration always creates a CITIZEN. Login failures return one
generic message so the endpoint does not reveal whether an email exists,
and failed attempts are rate-limited per client IP + email.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import CurrentUser
from app.core.rate_limit import login_rate_limiter
from app.core.security import create_access_token, hash_password, verify_password
from app.models import Department, User, UserRole
from app.schemas.auth import LoginRequest, RegisterRequest, TokenResponse, UserOut

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

# Verified against when the email does not exist, so login timing does not
# reveal whether an account exists.
_DUMMY_PASSWORD_HASH = hash_password("Dummy-Password-For-Timing-1!")


def user_out(db: Session, user: User) -> UserOut:
    """Build the public user representation, resolving the department name."""
    department_name = None
    if user.department_id is not None:
        department = db.get(Department, user.department_id)
        department_name = department.department_name if department else None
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


def _token_response(db: Session, user: User) -> TokenResponse:
    return TokenResponse(
        access_token=create_access_token(user.user_id, user.role),
        user=user_out(db, user),
    )


@router.post(
    "/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
)
def register(
    payload: RegisterRequest,
    db: Annotated[Session, Depends(get_db)],
) -> TokenResponse:
    """Register a new citizen account and return a login token."""
    existing = db.scalar(select(User).where(User.email == payload.email))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        )
    user = User(
        name=payload.name,
        email=payload.email,
        password_hash=hash_password(payload.password),
        role=UserRole.CITIZEN,  # Always CITIZEN, whatever the client sent.
        phone=payload.phone,
        department_id=None,
        is_active=True,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        ) from None
    db.refresh(user)
    return _token_response(db, user)


@router.post("/login", response_model=TokenResponse)
def login(
    payload: LoginRequest,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> TokenResponse:
    """Log in with email + password. Rate-limited per IP + email."""
    client_ip = request.client.host if request.client else "unknown"
    rate_key = f"{client_ip}:{payload.email}"
    if login_rate_limiter.is_blocked(rate_key):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed login attempts. Please try again in a few minutes.",
        )

    user = db.scalar(select(User).where(User.email == payload.email))
    password_hash = user.password_hash if user is not None else _DUMMY_PASSWORD_HASH
    if user is None or not verify_password(payload.password, password_hash):
        login_rate_limiter.record_failure(rate_key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is inactive. Please contact the administrator.",
        )
    login_rate_limiter.reset_key(rate_key)
    return _token_response(db, user)


@router.get("/me", response_model=UserOut)
def me(current_user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> UserOut:
    """Return the currently authenticated user."""
    return user_out(db, current_user)
