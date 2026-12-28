"""Server-side verification of Google ID tokens (Google Identity Services).

The browser sends the Google ID token (``credential``) to
``POST /api/v1/auth/google``; it is never trusted until verified here.
``google-auth`` checks the signature against Google's public keys, the
audience (our ``GOOGLE_CLIENT_ID``), and expiry. We additionally check the
issuer. Tests monkeypatch :func:`verify_google_credential`, so no real
Google calls happen in the test suite.
"""

from typing import Any

from google.auth.transport import requests as google_requests
from google.oauth2 import id_token as google_id_token

_GOOGLE_ISSUERS = frozenset({"accounts.google.com", "https://accounts.google.com"})


class GoogleAuthConfigError(Exception):
    """Google login is not configured (no GOOGLE_CLIENT_ID)."""


class GoogleAuthInvalidError(Exception):
    """The Google ID token is invalid, expired, or for another audience."""


class _TimeoutRequest(google_requests.Request):
    """google-auth transport with a short timeout.

    The library default (120 s) would hang sign-in for two minutes when
    Google's key endpoint is unreachable; fail fast instead.
    """

    def __call__(self, url, method="GET", body=None, headers=None, timeout=10, **kwargs):
        return super().__call__(
            url, method=method, body=body, headers=headers, timeout=timeout, **kwargs
        )


def verify_google_credential(credential: str, client_id: str) -> dict[str, Any]:
    """Verify a Google ID token and return its claims.

    Raises :class:`GoogleAuthConfigError` when ``client_id`` is empty and
    :class:`GoogleAuthInvalidError` for any verification failure.
    """
    if not client_id.strip():
        raise GoogleAuthConfigError("GOOGLE_CLIENT_ID is not configured")
    try:
        claims = google_id_token.verify_oauth2_token(
            credential,
            _TimeoutRequest(),
            client_id.strip(),
        )
    except Exception as exc:  # ValueError / transport errors from google-auth
        raise GoogleAuthInvalidError("Google ID token verification failed") from exc
    if claims.get("iss") not in _GOOGLE_ISSUERS:
        raise GoogleAuthInvalidError("Unexpected Google token issuer")
    return claims
