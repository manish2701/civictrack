"""JWT helpers for CivicTrack sessions.

Authentication is Google-only: Google verifies the user's identity
(see ``app.services.google_auth``) and CivicTrack then issues its own
JWT. JWTs carry ``sub`` (user_id) and ``role`` and expire after
``JWT_EXPIRE_MINUTES`` (480 by default). The role claim is informational:
``get_current_user`` always reloads the user from the database, so role
changes and deactivation take effect immediately. There are no CivicTrack
passwords anymore.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

import jwt

from app.core.config import get_settings
from app.models.enums import UserRole

settings = get_settings()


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
