"""Health endpoint tests.

The success path is verified with a stubbed database session so the test
does not depend on a live database; the live-database path is exercised
when Docker Compose is running (and in CI).
"""

from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.core.database import get_db
from app.main import app


class _OkSession:
    def execute(self, _statement):  # noqa: ANN001, ANN202
        return None


class _BrokenSession:
    def execute(self, _statement):  # noqa: ANN001, ANN202
        raise OperationalError("SELECT 1", {}, Exception("connection refused"))


def test_health_ok_when_database_reachable() -> None:
    app.dependency_overrides[get_db] = lambda: _OkSession()
    try:
        response = TestClient(app).get("/api/v1/health")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "connected"}


def test_health_503_when_database_unreachable() -> None:
    app.dependency_overrides[get_db] = lambda: _BrokenSession()
    try:
        response = TestClient(app).get("/api/v1/health")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 503
    assert response.json() == {"detail": "Database unavailable"}
