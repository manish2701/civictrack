"""Authentication endpoints: Google login only, plus current user.

Login flow: the browser obtains a Google ID token via Google Identity
Services and posts it to ``POST /auth/google``. The token is verified
server-side (signature/audience/expiry/issuer), then the verified email
is mapped to a role from configuration:

- ``GOOGLE_ADMIN_EMAIL``   -> ADMIN (no department)
- ``GOOGLE_OFFICER_EMAIL`` -> OFFICER (staff department)
- ``GOOGLE_WORKER_EMAIL``  -> WORKER (staff department)
- any other verified email -> CITIZEN (auto-provisioned on first login)

Existing users are never demoted automatically: a configured email is
promoted/enforced to its configured role on login, but removing an email
from the configuration does not strip a role — an administrator must do
that in Admin -> Users. This also means admin-provisioned staff keep
their role when they Google-login. Seeded demo users remain as data
actors (they own demo complaints/assignments) but cannot log in: there
is no password login anymore (``/auth/login`` and ``/auth/register``
return 404).
"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import CurrentUser
from app.core.security import create_access_token
from app.models import Department, User, UserRole
from app.schemas.auth import GoogleLoginRequest, TokenResponse, UserOut
from app.services.audit import update_details, write_audit
from app.services.google_auth import (
    GoogleAuthConfigError,
    GoogleAuthInvalidError,
    verify_google_credential,
)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

_STAFF_ROLES = frozenset({UserRole.OFFICER, UserRole.WORKER})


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


def _configured_role(email: str) -> UserRole | None:
    """Role configured for ``email`` in .env, or None (citizen/new user)."""
    settings = get_settings()
    mapping = settings.google_role_emails
    # Same email configured for two roles is a setup mistake: fail loudly
    # instead of silently picking one.
    matches = [role for role, configured in mapping.items() if configured == email]
    if len(matches) > 1:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Google role emails are misconfigured: the same email is set "
                "for more than one role in backend/.env."
            ),
        )
    return UserRole(matches[0]) if matches else None


def _staff_department(db: Session) -> Department:
    name = get_settings().google_staff_department_name.strip()
    department = db.scalar(
        select(Department).where(Department.department_name == name)
    )
    if department is None or not department.is_active:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                f"Google staff department '{name}' does not exist or is "
                "inactive. Check GOOGLE_STAFF_DEPARTMENT_NAME in backend/.env "
                "and run the seed."
            ),
        )
    return department


def _claims_email_and_sub(claims: dict[str, Any]) -> tuple[str, str]:
    email = str(claims.get("email") or "").strip().lower()
    sub = str(claims.get("sub") or "").strip()
    if not email or "@" not in email or not sub:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Google account did not provide a verified email.",
        )
    verified = claims.get("email_verified")
    if verified is not True and str(verified).lower() != "true":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Google email is not verified.",
        )
    return email, sub


@router.post("/google", response_model=TokenResponse)
def google_login(
    payload: GoogleLoginRequest,
    db: Annotated[Session, Depends(get_db)],
) -> TokenResponse:
    """Log in (or auto-provision) with a verified Google ID token."""
    settings = get_settings()
    if not settings.google_client_id.strip():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Google login is not configured yet. Set GOOGLE_CLIENT_ID "
                "(and the role emails) in backend/.env — see START_HERE.md."
            ),
        )
    try:
        claims = verify_google_credential(payload.credential, settings.google_client_id)
    except GoogleAuthConfigError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google login is not configured yet. See START_HERE.md.",
        ) from None
    except GoogleAuthInvalidError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired Google sign-in. Please try again.",
        ) from None

    email, sub = _claims_email_and_sub(claims)
    configured_role = _configured_role(email)
    staff_department = (
        _staff_department(db) if configured_role in _STAFF_ROLES else None
    )

    # Match by Google subject first, then by email (backfilling the sub).
    user = db.scalar(select(User).where(User.google_sub == sub))
    if user is not None and user.email != email:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This Google account is linked to a different CivicTrack email.",
        )
    if user is None:
        user = db.scalar(select(User).where(User.email == email))
        if user is not None and user.google_sub not in (None, sub):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This email is linked to a different Google account.",
            )

    if user is not None and not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is inactive. Please contact the administrator.",
        )

    if user is None:
        profile_name = str(claims.get("name") or "").strip()
        user = User(
            name=(profile_name or email.split("@")[0])[:120],
            email=email,
            password_hash=None,
            google_sub=sub,
            role=configured_role or UserRole.CITIZEN,
            phone=None,
            department_id=staff_department.department_id if staff_department else None,
            is_active=True,
        )
        db.add(user)
    else:
        old = {
            "role": user.role.value,
            "department_id": user.department_id,
            "google_sub": user.google_sub,
        }
        user.google_sub = sub
        user.password_hash = None  # no CivicTrack passwords under Google-only auth
        if configured_role is not None:
            # Configuration is the source of truth for the three role
            # emails: promote/enforce. Never auto-demote anyone else.
            user.role = configured_role
            user.department_id = (
                staff_department.department_id if staff_department else None
            )
        new = {
            "role": user.role.value,
            "department_id": user.department_id,
            "google_sub": user.google_sub,
        }
        details = update_details(old, new)
        if details is not None:
            db.flush()
            write_audit(
                db,
                actor_id=user.user_id,
                action="user.google_role_sync",
                entity_type="user",
                entity_id=user.user_id,
                details=details,
            )

    try:
        db.commit()
    except IntegrityError:
        # Concurrent first login for the same Google account: the other
        # request won; return that user if it is this identity.
        db.rollback()
        existing = db.scalar(select(User).where(User.google_sub == sub))
        if existing is None or existing.email != email or not existing.is_active:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Account conflict. Please try signing in again.",
            ) from None
        user = existing
    db.refresh(user)
    return _token_response(db, user)


@router.get("/me", response_model=UserOut)
def me(current_user: CurrentUser, db: Annotated[Session, Depends(get_db)]) -> UserOut:
    """Return the currently authenticated user."""
    return user_out(db, current_user)
