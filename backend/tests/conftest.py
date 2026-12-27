"""Pytest fixtures.

Database-backed tests run against `civictrack_test` (override with the
TEST_DATABASE_URL environment variable). If no test database is reachable,
database fixtures skip with a clear reason instead of failing obscurely;
metadata-only tests still run.
"""

import os
from collections.abc import Generator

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
    session = sessionmaker(bind=connection, autoflush=False, autocommit=False)()
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()
