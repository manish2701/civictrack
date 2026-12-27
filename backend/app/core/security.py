"""Password hashing, password policy, and JWT helpers.

Passwords are bcrypt-hashed via passlib (``bcrypt==4.0.1`` is pinned in
requirements). JWTs carry ``sub`` (user_id) and ``role`` and expire after
``JWT_EXPIRE_MINUTES`` (480 by default). The role claim is informational:
``get_current_user`` always reloads the user from the database, so role
changes and deactivation take effect immediately.
"""

import re
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from passlib.context import CryptContext

from app.core.config import get_settings
from app.models.enums import UserRole

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# bcrypt only considers the first 72 bytes of a password; reject longer
# passwords instead of silently truncating them.
MAX_PASSWORD_BYTES = 72
MIN_PASSWORD_LENGTH = 8

settings = get_settings()


def hash_password(password: str) -> str:
    """Return a bcrypt hash of ``password``."""
    return pwd_context.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Check ``password`` against a stored bcrypt hash."""
    try:
        return pwd_context.verify(password, password_hash)
    except (ValueError, TypeError):
        return False


def validate_password_policy(password: str) -> str:
    """Validate the minimum password policy; return the password unchanged.

    Raises ``ValueError`` with a user-facing message when the password is
    too weak. FastAPI/Pydantic turns that into a ``422`` response.
    """
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.")
    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise ValueError("Password is too long (maximum 72 bytes).")
    if not re.search(r"[A-Za-z]", password):
        raise ValueError("Password must contain at least one letter.")
    if not re.search(r"\d", password):
        raise ValueError("Password must contain at least one number.")
    if not re.search(r"[^A-Za-z0-9]", password):
        raise ValueError("Password must contain at least one special character (e.g. @, #, !).")
    return password


def create_access_token(
    user_id: int,
    role: UserRole,
    expires_delta: timedelta | None = None,
) -> str:
    """Create a signed JWT for a user."""
    now = datetime.now(UTC)
    expire = now + (expires_delta or timedelta(minutes=settings.jwt_expire_minutes))
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "role": role.value,
        "iat": now,
        "exp": expire,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def decode_access_token(token: str) -> dict[str, Any]:
    """Decode and verify a JWT. Raises ``jwt.PyJWTError`` if invalid/expired."""
    return jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
