"""Step 2 authentication and role-shell backend tests."""

from datetime import timedelta

import jwt
import pytest
from sqlalchemy import select

from app.core.rate_limit import MAX_FAILED_ATTEMPTS, login_rate_limiter
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    validate_password_policy,
    verify_password,
)
from app.models import User, UserRole
from seed import DEMO_PASSWORD, seed

REGISTER_PAYLOAD = {
    "name": "Test Citizen",
    "email": "new.citizen@example.com",
    "password": "Strong@123",
    "phone": "+91 98765 43210",
}


@pytest.fixture(autouse=True)
def _reset_rate_limiter():
    login_rate_limiter.reset_all()
    yield
    login_rate_limiter.reset_all()


@pytest.fixture()
def seeded(db_session):
    seed(db_session)
    return db_session


def _login(client, email: str, password: str = DEMO_PASSWORD):
    return client.post("/api/v1/auth/login", json={"email": email, "password": password})


def _auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# --- Security primitives ---------------------------------------------------


def test_hash_and_verify_password() -> None:
    password_hash = hash_password("Strong@123")
    assert password_hash != "Strong@123"
    assert verify_password("Strong@123", password_hash)
    assert not verify_password("Wrong@123", password_hash)


@pytest.mark.parametrize(
    "weak",
    ["short1!", "onlyletters!", "12345678!", "NoSpecial123"],
)
def test_password_policy_rejects_weak_passwords(weak: str) -> None:
    with pytest.raises(ValueError):
        validate_password_policy(weak)


def test_jwt_round_trip_contains_sub_and_role() -> None:
    token = create_access_token(42, UserRole.OFFICER)
    payload = decode_access_token(token)
    assert payload["sub"] == "42"
    assert payload["role"] == "OFFICER"


def test_expired_jwt_is_rejected_by_decoder() -> None:
    token = create_access_token(42, UserRole.CITIZEN, expires_delta=timedelta(minutes=-1))
    with pytest.raises(jwt.ExpiredSignatureError):
        decode_access_token(token)


# --- Registration ----------------------------------------------------------


def test_register_success_creates_citizen_and_returns_token(client, db_session) -> None:
    response = client.post("/api/v1/auth/register", json=REGISTER_PAYLOAD)
    assert response.status_code == 201
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["access_token"]
    assert body["user"]["email"] == "new.citizen@example.com"
    assert body["user"]["role"] == "CITIZEN"
    assert "password_hash" not in body["user"]

    user = db_session.scalar(select(User).where(User.email == "new.citizen@example.com"))
    assert user is not None
    assert user.role is UserRole.CITIZEN
    assert verify_password("Strong@123", user.password_hash)


def test_register_with_admin_role_still_creates_citizen(client) -> None:
    payload = {**REGISTER_PAYLOAD, "email": "sneaky@example.com", "role": "ADMIN"}
    response = client.post("/api/v1/auth/register", json=payload)
    assert response.status_code == 201
    assert response.json()["user"]["role"] == "CITIZEN"


def test_register_duplicate_email_returns_409(client) -> None:
    assert client.post("/api/v1/auth/register", json=REGISTER_PAYLOAD).status_code == 201
    response = client.post("/api/v1/auth/register", json=REGISTER_PAYLOAD)
    assert response.status_code == 409


def test_register_weak_password_returns_422(client) -> None:
    payload = {**REGISTER_PAYLOAD, "password": "weak"}
    response = client.post("/api/v1/auth/register", json=payload)
    assert response.status_code == 422


def test_register_invalid_email_returns_422(client) -> None:
    payload = {**REGISTER_PAYLOAD, "email": "not-an-email"}
    response = client.post("/api/v1/auth/register", json=payload)
    assert response.status_code == 422


# --- Login -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("email", "role"),
    [
        ("admin@civictrack.test", "ADMIN"),
        ("officer.roads@civictrack.test", "OFFICER"),
        ("worker.roads1@civictrack.test", "WORKER"),
        ("citizen1@civictrack.test", "CITIZEN"),
    ],
)
def test_login_success_for_each_seeded_role(client, seeded, email: str, role: str) -> None:
    response = _login(client, email)
    assert response.status_code == 200
    body = response.json()
    assert body["user"]["role"] == role
    me = client.get("/api/v1/auth/me", headers=_auth_header(body["access_token"]))
    assert me.status_code == 200
    assert me.json()["email"] == email


def test_login_officer_includes_department_name(client, seeded) -> None:
    response = _login(client, "officer.roads@civictrack.test")
    assert response.json()["user"]["department_name"] == "Roads and Public Works"


def test_login_wrong_password_returns_generic_401(client, seeded) -> None:
    response = _login(client, "citizen1@civictrack.test", "Wrong@123")
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid email or password"}


def test_login_unknown_email_returns_same_generic_401(client, seeded) -> None:
    response = _login(client, "nobody@example.com", "Wrong@123")
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid email or password"}


def test_login_inactive_user_returns_403(client, seeded) -> None:
    user = seeded.scalar(select(User).where(User.email == "citizen1@civictrack.test"))
    user.is_active = False
    seeded.commit()
    response = _login(client, "citizen1@civictrack.test")
    assert response.status_code == 403


def test_login_rate_limit_returns_429_after_max_failures(client, seeded) -> None:
    for _ in range(MAX_FAILED_ATTEMPTS):
        assert _login(client, "citizen1@civictrack.test", "Wrong@123").status_code == 401
    # Even the correct password is rejected once the limit is exhausted.
    response = _login(client, "citizen1@civictrack.test")
    assert response.status_code == 429


# --- Token / role enforcement ----------------------------------------------


def test_me_without_token_returns_401(client, seeded) -> None:
    assert client.get("/api/v1/auth/me").status_code == 401


def test_me_with_invalid_token_returns_401(client, seeded) -> None:
    response = client.get("/api/v1/auth/me", headers=_auth_header("not-a-token"))
    assert response.status_code == 401


def test_me_with_expired_token_returns_401(client, seeded) -> None:
    user = seeded.scalar(select(User).where(User.email == "citizen1@civictrack.test"))
    token = create_access_token(
        user.user_id, user.role, expires_delta=timedelta(minutes=-1)
    )
    response = client.get("/api/v1/auth/me", headers=_auth_header(token))
    assert response.status_code == 401


def test_wrong_role_returns_403_and_admin_succeeds(client, seeded) -> None:
    citizen_token = _login(client, "citizen1@civictrack.test").json()["access_token"]
    response = client.get("/api/v1/test-only/admin", headers=_auth_header(citizen_token))
    assert response.status_code == 403

    admin_token = _login(client, "admin@civictrack.test").json()["access_token"]
    response = client.get("/api/v1/test-only/admin", headers=_auth_header(admin_token))
    assert response.status_code == 200
    assert response.json() == {"role": "ADMIN"}


def test_deactivated_users_existing_token_is_rejected(client, seeded) -> None:
    token = _login(client, "citizen1@civictrack.test").json()["access_token"]
    assert client.get("/api/v1/auth/me", headers=_auth_header(token)).status_code == 200

    user = seeded.scalar(select(User).where(User.email == "citizen1@civictrack.test"))
    user.is_active = False
    seeded.commit()

    response = client.get("/api/v1/auth/me", headers=_auth_header(token))
    assert response.status_code == 403


# --- Profile update --------------------------------------------------------


def test_patch_my_profile_updates_name_and_phone(client, seeded) -> None:
    token = _login(client, "citizen1@civictrack.test").json()["access_token"]
    response = client.patch(
        "/api/v1/users/me",
        json={"name": "Renamed Citizen", "phone": "+91 90000 00000"},
        headers=_auth_header(token),
    )
    assert response.status_code == 200
    assert response.json()["name"] == "Renamed Citizen"
    assert response.json()["phone"] == "+91 90000 00000"
    assert response.json()["role"] == "CITIZEN"


@pytest.mark.parametrize(
    "payload",
    [
        {"role": "ADMIN"},
        {"email": "other@example.com"},
        {"department_id": 1},
        {"is_active": False},
    ],
)
def test_patch_my_profile_cannot_escalate(client, seeded, payload: dict) -> None:
    token = _login(client, "citizen1@civictrack.test").json()["access_token"]
    response = client.patch(
        "/api/v1/users/me", json=payload, headers=_auth_header(token)
    )
    assert response.status_code == 422
    me = client.get("/api/v1/auth/me", headers=_auth_header(token))
    assert me.json()["role"] == "CITIZEN"
    assert me.json()["email"] == "citizen1@civictrack.test"
    assert me.json()["is_active"] is True
