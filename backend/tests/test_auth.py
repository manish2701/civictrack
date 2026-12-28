"""Google-only authentication tests (verifier monkeypatched, no real Google calls)."""

from datetime import timedelta

import jwt
import pytest
from sqlalchemy import select

import app.routers.auth as auth_router
from app.core.config import Settings
from app.core.security import create_access_token, decode_access_token
from app.models import AuditLog, Department, User, UserRole
from app.services.google_auth import GoogleAuthInvalidError
from seed import seed

ADMIN_EMAIL = "boss@example.com"
OFFICER_EMAIL = "officer.google@example.com"
WORKER_EMAIL = "worker.google@example.com"


def _claims(email, sub=None, name="Google User", **extra):
    claims = {
        "email": email,
        "sub": sub or f"sub-{email}",
        "name": name,
        "email_verified": True,
        "iss": "https://accounts.google.com",
    }
    claims.update(extra)
    return claims


@pytest.fixture()
def seeded(db_session):
    seed(db_session)
    return db_session


@pytest.fixture()
def google(monkeypatch):
    settings = Settings(
        google_client_id="test-client-id.apps.googleusercontent.com",
        google_admin_email=ADMIN_EMAIL,
        google_officer_email=OFFICER_EMAIL,
        google_worker_email=WORKER_EMAIL,
        google_staff_department_name="Roads and Public Works",
    )
    monkeypatch.setattr(auth_router, "get_settings", lambda: settings)
    registry = {}

    def fake_verify(credential, client_id):
        assert client_id == settings.google_client_id
        if credential not in registry:
            raise GoogleAuthInvalidError("bad token")
        return registry[credential]

    monkeypatch.setattr(auth_router, "verify_google_credential", fake_verify)
    return registry


def _google_login(client, registry, email, credential="test-credential", **kwargs):
    registry[credential] = _claims(email, **kwargs)
    return client.post("/api/v1/auth/google", json={"credential": credential})


def _auth_header(token):
    return {"Authorization": f"Bearer {token}"}


def _minted_header(db, email):
    user = db.scalar(select(User).where(User.email == email))
    assert user is not None
    return _auth_header(create_access_token(user.user_id, user.role))


def test_jwt_round_trip_contains_sub_and_role():
    payload = decode_access_token(create_access_token(42, UserRole.OFFICER))
    assert payload["sub"] == "42"
    assert payload["role"] == "OFFICER"


def test_expired_jwt_is_rejected_by_decoder():
    token = create_access_token(42, UserRole.CITIZEN, expires_delta=timedelta(minutes=-1))
    with pytest.raises(jwt.ExpiredSignatureError):
        decode_access_token(token)


@pytest.mark.parametrize("url", ["/api/v1/auth/login", "/api/v1/auth/register"])
def test_password_login_and_register_are_removed(client, url):
    response = client.post(url, json={"email": "a@example.com", "password": "Strong@123"})
    assert response.status_code == 404


@pytest.mark.parametrize(
    ("email", "role", "department_name"),
    [
        (ADMIN_EMAIL, "ADMIN", None),
        (OFFICER_EMAIL, "OFFICER", "Roads and Public Works"),
        (WORKER_EMAIL, "WORKER", "Roads and Public Works"),
        ("someone.new@example.com", "CITIZEN", None),
    ],
)
def test_google_login_maps_configured_emails_and_new_citizens(
    client, seeded, google, email, role, department_name
):
    response = _google_login(client, google, email)
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["user"]["email"] == email
    assert body["user"]["role"] == role
    assert body["user"]["department_name"] == department_name
    assert "password" not in response.text
    me = client.get("/api/v1/auth/me", headers=_auth_header(body["access_token"]))
    assert me.status_code == 200
    assert me.json()["role"] == role
    user = seeded.scalar(select(User).where(User.email == email))
    assert user.google_sub == f"sub-{email}"
    assert user.password_hash is None
    assert user.name == "Google User"


def test_google_login_email_matching_is_case_insensitive(client, seeded, google):
    response = _google_login(client, google, "BOSS@Example.COM")
    assert response.status_code == 200
    assert response.json()["user"]["role"] == "ADMIN"
    assert response.json()["user"]["email"] == ADMIN_EMAIL


def test_returning_citizen_is_same_user(client, seeded, google):
    first = _google_login(client, google, "returning@example.com")
    second = _google_login(client, google, "returning@example.com")
    assert first.json()["user"]["user_id"] == second.json()["user"]["user_id"]


def test_name_falls_back_to_email_prefix(client, seeded, google):
    response = _google_login(client, google, "priya.sharma@example.com", name="")
    assert response.json()["user"]["name"] == "priya.sharma"


def test_existing_citizen_promoted_when_email_configured_as_officer(
    client, seeded, google, monkeypatch
):
    settings = Settings(
        google_client_id="test-client-id.apps.googleusercontent.com",
        google_admin_email=ADMIN_EMAIL,
    )
    monkeypatch.setattr(auth_router, "get_settings", lambda: settings)
    assert _google_login(client, google, OFFICER_EMAIL).json()["user"]["role"] == "CITIZEN"
    settings.google_officer_email = OFFICER_EMAIL
    second = _google_login(client, google, OFFICER_EMAIL)
    assert second.json()["user"]["role"] == "OFFICER"
    assert second.json()["user"]["department_name"] == "Roads and Public Works"
    rows = seeded.scalars(
        select(AuditLog).where(AuditLog.action == "user.google_role_sync")
    ).all()
    assert len(rows) == 1
    assert rows[0].details["old"]["role"] == "CITIZEN"
    assert rows[0].details["new"]["role"] == "OFFICER"


def test_admin_provisioned_staff_not_demoted_by_google_login(client, seeded, google):
    sanitation = seeded.scalar(
        select(Department).where(Department.department_name == "Sanitation")
    )
    seeded.add(
        User(
            name="Provisioned Officer",
            email="provisioned.officer@example.com",
            password_hash=None,
            role=UserRole.OFFICER,
            department_id=sanitation.department_id,
            is_active=True,
        )
    )
    seeded.commit()
    response = _google_login(client, google, "provisioned.officer@example.com")
    assert response.json()["user"]["role"] == "OFFICER"
    assert response.json()["user"]["department_name"] == "Sanitation"


def test_google_sub_backfilled_for_existing_user(client, seeded, google):
    existing = User(
        name="Existing Citizen",
        email="existing@example.com",
        password_hash="legacy-hash",
        role=UserRole.CITIZEN,
        is_active=True,
    )
    seeded.add(existing)
    seeded.commit()
    response = _google_login(client, google, "existing@example.com", sub="sub-existing")
    assert response.status_code == 200
    seeded.refresh(existing)
    assert existing.google_sub == "sub-existing"
    assert existing.password_hash is None
    assert existing.name == "Existing Citizen"


def test_google_login_missing_config_returns_503(client, seeded, monkeypatch):
    monkeypatch.setattr(auth_router, "get_settings", lambda: Settings(google_client_id=""))
    response = client.post("/api/v1/auth/google", json={"credential": "anything-long-enough"})
    assert response.status_code == 503
    assert "GOOGLE_CLIENT_ID" in response.json()["detail"]


def test_google_login_invalid_token_returns_401(client, seeded, google):
    response = client.post("/api/v1/auth/google", json={"credential": "not-registered"})
    assert response.status_code == 401


def test_google_login_unverified_email_rejected(client, seeded, google):
    response = _google_login(client, google, "unverified@example.com", email_verified=False)
    assert response.status_code == 403


@pytest.mark.parametrize(
    "claims", [{"email": "", "sub": "x"}, {"email": "a@example.com", "sub": ""}]
)
def test_google_login_missing_email_or_sub_returns_401(client, seeded, google, claims):
    google["test-credential"] = {**_claims("a@example.com"), **claims}
    response = client.post(
        "/api/v1/auth/google", json={"credential": "test-credential"}
    )
    assert response.status_code == 401


def test_google_login_inactive_user_returns_403(client, seeded, google):
    assert _google_login(client, google, "inactive@example.com").status_code == 200
    user = seeded.scalar(select(User).where(User.email == "inactive@example.com"))
    user.is_active = False
    seeded.commit()
    assert _google_login(client, google, "inactive@example.com").status_code == 403


def test_google_sub_linked_to_other_email_returns_409(client, seeded, google):
    assert _google_login(client, google, "first@example.com", sub="shared-sub").status_code == 200
    assert _google_login(client, google, "second@example.com", sub="shared-sub").status_code == 409


def test_email_linked_to_other_google_account_returns_409(client, seeded, google):
    assert _google_login(client, google, "linked@example.com", sub="sub-one").status_code == 200
    assert _google_login(client, google, "linked@example.com", sub="sub-two").status_code == 409


def test_duplicate_configured_role_email_returns_503(client, seeded, google, monkeypatch):
    settings = Settings(
        google_client_id="test-client-id.apps.googleusercontent.com",
        google_admin_email="same@example.com",
        google_officer_email="same@example.com",
    )
    monkeypatch.setattr(auth_router, "get_settings", lambda: settings)
    assert _google_login(client, google, "same@example.com").status_code == 503


def test_missing_staff_department_returns_503(client, seeded, google, monkeypatch):
    settings = Settings(
        google_client_id="test-client-id.apps.googleusercontent.com",
        google_officer_email=OFFICER_EMAIL,
        google_staff_department_name="No Such Department",
    )
    monkeypatch.setattr(auth_router, "get_settings", lambda: settings)
    response = _google_login(client, google, OFFICER_EMAIL)
    assert response.status_code == 503
    assert "GOOGLE_STAFF_DEPARTMENT_NAME" in response.json()["detail"]


def test_me_without_token_returns_401(client, seeded):
    assert client.get("/api/v1/auth/me").status_code == 401


def test_me_with_invalid_token_returns_401(client, seeded):
    assert client.get("/api/v1/auth/me", headers=_auth_header("not-a-token")).status_code == 401


def test_me_with_expired_token_returns_401(client, seeded):
    user = seeded.scalar(select(User).where(User.email == "citizen1@civictrack.test"))
    token = create_access_token(user.user_id, user.role, expires_delta=timedelta(minutes=-1))
    assert client.get("/api/v1/auth/me", headers=_auth_header(token)).status_code == 401


def test_wrong_role_returns_403_and_admin_succeeds(client, seeded):
    citizen = _minted_header(seeded, "citizen1@civictrack.test")
    assert client.get("/api/v1/test-only/admin", headers=citizen).status_code == 403
    admin = _minted_header(seeded, "admin@civictrack.test")
    response = client.get("/api/v1/test-only/admin", headers=admin)
    assert response.status_code == 200
    assert response.json() == {"role": "ADMIN"}


def test_deactivated_users_existing_token_is_rejected(client, seeded):
    headers = _minted_header(seeded, "citizen1@civictrack.test")
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 200
    user = seeded.scalar(select(User).where(User.email == "citizen1@civictrack.test"))
    user.is_active = False
    seeded.commit()
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 403


def test_patch_my_profile_updates_name_and_phone(client, seeded):
    headers = _minted_header(seeded, "citizen1@civictrack.test")
    response = client.patch(
        "/api/v1/users/me",
        json={"name": "Renamed Citizen", "phone": "+91 90000 00000"},
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json()["name"] == "Renamed Citizen"
    assert response.json()["phone"] == "+91 90000 00000"
    assert response.json()["role"] == "CITIZEN"


@pytest.mark.parametrize(
    "payload",
    [{"role": "ADMIN"}, {"email": "other@example.com"}, {"department_id": 1}, {"is_active": False}],
)
def test_patch_my_profile_cannot_escalate(client, seeded, payload):
    headers = _minted_header(seeded, "citizen1@civictrack.test")
    assert client.patch("/api/v1/users/me", json=payload, headers=headers).status_code == 422
    me = client.get("/api/v1/auth/me", headers=headers)
    assert me.json()["role"] == "CITIZEN"
    assert me.json()["email"] == "citizen1@civictrack.test"
    assert me.json()["is_active"] is True
