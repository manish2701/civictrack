"""Pytest fixtures.

Database-backed tests run against `civictrack_test` (override with the
TEST_DATABASE_URL environment variable). If no test database is reachable,
database fixtures skip with a clear reason instead of failing obscurely;
metadata-only tests still run.
"""

import os
from collections.abc import Generator

# Tests must never run the SLA scheduler (plan Section 10.4). Set this
# before any app import loads settings, so the FastAPI lifespan stays
# scheduler-free even when a test enters the TestClient context.
os.environ["ENABLE_SCHEDULER"] = "false"

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

import app.models  # noqa: F401  (registers all tables)
from app.core.database import Base

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg2://civictrack:civictrack@localhost:5432/civictrack_test",
)


@pytest.fixture(scope="session")
def db_engine():
    """Engine for the test database, with the schema built once per session."""
    engine = create_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError:
        engine.dispose()
        pytest.skip(
            "Test database not reachable at TEST_DATABASE_URL; "
            "start Docker Compose (docker compose up -d) to run DB-backed tests."
        )
    with engine.begin() as connection:
        connection.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield engine
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


@pytest.fixture()
def db_session(db_engine) -> Generator[Session, None, None]:
    """A session wrapped in a transaction that is rolled back after each test."""
    connection = db_engine.connect()
    transaction = connection.begin()
    # create_savepoint: endpoint commit()/rollback() operate on a savepoint
    # inside the outer transaction, so a rollback in application code undoes
    # only that request's work (as in production) and the fixture rollback
    # still isolates every test.
    session = sessionmaker(
        bind=connection,
        autoflush=False,
        autocommit=False,
        join_transaction_mode="create_savepoint",
    )()
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture()
def client(db_session):
    """TestClient whose database dependency uses the rolled-back session.

    Also mounts a test-only ADMIN route (never present in production code)
    so wrong-role ``403`` behaviour can be verified before real admin
    endpoints exist in later steps.
    """
    from fastapi import Depends
    from fastapi.testclient import TestClient

    from app.core.database import get_db
    from app.core.deps import require_roles
    from app.main import app
    from app.models import UserRole

    if not any(getattr(route, "path", None) == "/api/v1/test-only/admin" for route in app.routes):

        @app.get("/api/v1/test-only/admin")
        def _test_only_admin(user=Depends(require_roles(UserRole.ADMIN))):  # noqa: ANN001, ANN202, B008
            return {"role": user.role.value}

    def _override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_db, None)
