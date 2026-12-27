"""Schema tests: all 13 tables exist in metadata (and in the DB if available)."""

from sqlalchemy import inspect, text

import app.models  # noqa: F401
from app.core.database import Base
from app.models import Complaint

EXPECTED_TABLES = {
    "users",
    "departments",
    "complaint_categories",
    "complaints",
    "complaint_images",
    "assignments",
    "status_history",
    "work_notes",
    "notifications",
    "feedback",
    "escalations",
    "complaint_links",
    "audit_log",
}


def test_all_thirteen_tables_in_metadata() -> None:
    assert set(Base.metadata.tables) == EXPECTED_TABLES


def test_complaint_reference_format() -> None:
    complaint = Complaint(complaint_id=42)
    assert complaint.reference == "CT-000042"
    assert Complaint().reference is None


def test_all_thirteen_tables_in_database(db_engine) -> None:
    inspector = inspect(db_engine)
    assert EXPECTED_TABLES.issubset(set(inspector.get_table_names()))


def test_postgis_available_in_database(db_engine) -> None:
    with db_engine.connect() as connection:
        version = connection.execute(text("SELECT PostGIS_Version()")).scalar_one()
    assert version
