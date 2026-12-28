"""Idempotent seed data for CivicTrack local development and demos.

Safe to run twice: existing departments, categories, and users (matched by
name/email) are left unchanged. Authentication is Google-only, so seeded
users have no password: they are data actors (officers/workers/citizens who
own demo complaints and assignments) and cannot log in. Real logins use
the Google role emails configured in backend/.env (see START_HERE.md).
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.models import ComplaintCategory, Department, User, UserRole

# (department name, email key, description)
DEPARTMENTS = [
    ("Roads and Public Works", "roads", "Roads, potholes, and public works."),
    ("Sanitation", "sanitation", "Garbage collection and public sanitation."),
    ("Electrical / Streetlight", "electrical", "Streetlights and electrical infrastructure."),
    ("Water Supply", "water", "Water supply lines and leakage."),
    ("Drainage / Sewerage", "drainage", "Drainage and sewerage systems."),
]

# (category name, department name, SLA hours)
CATEGORIES = [
    ("Road damage", "Roads and Public Works", 168),
    ("Garbage overflow", "Sanitation", 24),
    ("Streetlight failure", "Electrical / Streetlight", 72),
    ("Water leakage", "Water Supply", 48),
    ("Drainage problems", "Drainage / Sewerage", 72),
]

def get_or_create_department(db: Session, name: str, description: str) -> Department:
    department = db.scalar(select(Department).where(Department.department_name == name))
    if department is None:
        department = Department(department_name=name, description=description)
        db.add(department)
        db.flush()
    return department


def get_or_create_category(
    db: Session, name: str, department: Department, sla_hours: int
) -> ComplaintCategory:
    category = db.scalar(select(ComplaintCategory).where(ComplaintCategory.category_name == name))
    if category is None:
        category = ComplaintCategory(
            category_name=name, department_id=department.department_id, sla_hours=sla_hours
        )
        db.add(category)
        db.flush()
    return category


def get_or_create_user(
    db: Session,
    *,
    name: str,
    email: str,
    role: UserRole,
    department_id: int | None = None,
) -> User:
    email = email.lower()
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        user = User(
            name=name,
            email=email,
            password_hash=None,
            role=role,
            department_id=department_id,
        )
        db.add(user)
        db.flush()
    return user


def seed(db: Session) -> None:
    """Insert departments, categories, and demo users if they do not exist."""
    departments: dict[str, Department] = {}
    for name, _key, description in DEPARTMENTS:
        departments[name] = get_or_create_department(db, name, description)

    for category_name, department_name, sla_hours in CATEGORIES:
        get_or_create_category(db, category_name, departments[department_name], sla_hours)

    get_or_create_user(
        db,
        name="CivicTrack Admin",
        email="admin@civictrack.test",
        role=UserRole.ADMIN,
    )

    for department_name, key, _description in DEPARTMENTS:
        department = departments[department_name]
        get_or_create_user(
            db,
            name=f"{department_name} Officer",
            email=f"officer.{key}@civictrack.test",
            role=UserRole.OFFICER,
            department_id=department.department_id,
        )
        for number in (1, 2):
            get_or_create_user(
                db,
                name=f"{department_name} Worker {number}",
                email=f"worker.{key}{number}@civictrack.test",
                role=UserRole.WORKER,
                department_id=department.department_id,
            )

    for number in (1, 2):
        get_or_create_user(
            db,
            name=f"Demo Citizen {number}",
            email=f"citizen{number}@civictrack.test",
            role=UserRole.CITIZEN,
        )

    db.commit()


def main() -> None:
    db = SessionLocal()
    try:
        seed(db)
    finally:
        db.close()
    print("Seed complete: departments, categories, and demo users are present.")
    print(
        "Login is Google-only: set GOOGLE_CLIENT_ID and the admin/officer/"
        "worker emails in backend/.env (see START_HERE.md). Seeded demo "
        "users are data actors and cannot log in."
    )


if __name__ == "__main__":
    main()
