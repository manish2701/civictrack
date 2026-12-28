"""Seed idempotency test.

Runs the seed logic against an in-memory SQLite database containing only
the departments/categories/users tables, so it verifies idempotency and
Google-only seeded users (no passwords) without needing PostgreSQL. The full seed against
PostGIS is verified in CI / with Docker Compose running.
"""

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from app.models import ComplaintCategory, Department, User, UserRole
from seed import seed


def test_seed_is_idempotent_and_users_have_no_passwords() -> None:
    engine = create_engine("sqlite://")
    for table in (Department.__table__, ComplaintCategory.__table__, User.__table__):
        table.create(bind=engine)
    session = sessionmaker(bind=engine)()
    try:
        seed(session)
        seed(session)  # second run must not duplicate or fail

        assert session.scalar(select(func.count()).select_from(Department)) == 5
        assert session.scalar(select(func.count()).select_from(ComplaintCategory)) == 5
        # 1 admin + 5 officers + 10 workers + 2 citizens
        assert session.scalar(select(func.count()).select_from(User)) == 18

        admin = session.scalar(select(User).where(User.email == "admin@civictrack.test"))
        assert admin is not None
        assert admin.role == UserRole.ADMIN
        assert admin.password_hash is None
        assert admin.google_sub is None
        assert all(
            user.password_hash is None
            for user in session.scalars(select(User)).all()
        )

        officers = session.scalars(select(User).where(User.role == UserRole.OFFICER)).all()
        assert len(officers) == 5
        assert all(officer.department_id is not None for officer in officers)

        categories = {
            category.category_name: category.sla_hours
            for category in session.scalars(select(ComplaintCategory)).all()
        }
        assert categories == {
            "Road damage": 168,
            "Garbage overflow": 24,
            "Streetlight failure": 72,
            "Water leakage": 48,
            "Drainage problems": 72,
        }
    finally:
        session.close()
        engine.dispose()
