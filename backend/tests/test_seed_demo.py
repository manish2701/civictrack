"""Step 10 tests: demo seed data (seed_demo.py).

Runs ``seed.seed`` + ``seed_demo.seed_demo`` against the rolled-back test
session with uploads in a temp dir: exactly 40 complaints across every
status/category, coherent backdated history, feedback, reopened cycles,
five overdue complaints escalated by the built-in SLA check, a linked
duplicate pair, unrouted review-queue rows, and placeholder image files
on disk. Also covers the safety contract: no-reset skips when complaints
exist, reset wipes complaint data/files but keeps users/config, missing
seed data is a clear error, and the non-local reset guard.
"""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from PIL import Image
from sqlalchemy import func, select

import seed_demo
from app.models import (
    AuditLog,
    Complaint,
    ComplaintCategory,
    ComplaintImage,
    ComplaintLink,
    ComplaintStatus,
    Department,
    Escalation,
    Feedback,
    ImageType,
    Notification,
    StatusHistory,
    User,
)
from app.services.geo import haversine_m
from seed import seed
from seed_demo import is_local_database_url, map_center_from_env, reset_demo_data

NOW = datetime(2026, 12, 27, 12, 0, tzinfo=UTC)
CENTER = (23.0225, 72.5714)

EXPECTED_BY_STATUS = {
    "SUBMITTED": 6,
    "ASSIGNED": 6,
    "IN_PROGRESS": 6,
    "RESOLVED": 5,
    "VERIFIED": 1,
    "CLOSED": 9,
    "REJECTED": 3,
    "REOPENED": 4,
}


def _seed_demo(db_session, tmp_path, **kwargs):
    uploads = tmp_path / "uploads"
    uploads.mkdir(exist_ok=True)
    summary = seed_demo.seed_demo(
        db_session,
        uploads_root=uploads,
        now=NOW,
        center_lat=CENTER[0],
        center_lng=CENTER[1],
        **kwargs,
    )
    return summary, uploads


def _count(db, model, *where):
    return db.scalar(select(func.count()).select_from(model).where(*where)) or 0


def test_seed_demo_creates_full_demo_set(db_session, tmp_path):
    seed(db_session)
    summary, uploads = _seed_demo(db_session, tmp_path)

    assert summary["skipped"] is False
    assert summary["created"] == 40
    assert summary["by_status"] == EXPECTED_BY_STATUS
    assert set(summary["by_category"].values()) == {8}
    assert len(summary["by_category"]) == 5
    assert summary["feedback_count"] == 8
    assert summary["unrouted_count"] == 2
    assert summary["overdue_count"] == 5
    assert summary["escalations_active"] == 5
    # 5 active from the SLA check + 3 resolved from earlier cycles.
    assert summary["escalations_total"] == 8
    assert summary["sla_check"]["flagged"] == 5
    assert summary["sla_check"]["escalated"] == 5
    assert summary["sla_check"]["errors"] == 0

    complaints = list(db_session.scalars(select(Complaint)))
    assert len(complaints) == 40
    assert {c.status for c in complaints} == set(ComplaintStatus)
    # Around the configured centre, spread over the last 30 days.
    assert all(abs(c.latitude - CENTER[0]) <= 0.026 for c in complaints)
    assert all(abs(c.longitude - CENTER[1]) <= 0.031 for c in complaints)
    assert min(c.created_at for c in complaints) <= NOW - timedelta(days=28)
    assert max(c.created_at for c in complaints) >= NOW - timedelta(days=1)
    assert all(c.created_at <= NOW for c in complaints)
    # References unique and chronological with created_at.
    by_created = sorted(complaints, key=lambda c: c.created_at)
    assert [c.complaint_id for c in by_created] == sorted(
        c.complaint_id for c in complaints
    )

    # History is coherent: last transition is the current status, times
    # never go backwards, and nothing predates creation.
    for complaint in complaints:
        rows = list(
            db_session.scalars(
                select(StatusHistory)
                .where(StatusHistory.complaint_id == complaint.complaint_id)
                .order_by(StatusHistory.history_id)
            )
        )
        assert rows, complaint.reference
        assert rows[0].old_status is None
        assert rows[-1].new_status is complaint.status
        times = [row.updated_at for row in rows]
        assert times == sorted(times)
        assert times[0] == complaint.created_at

    # Reopened: 4 still REOPENED + 2 through a second cycle.
    assert _count(db_session, Complaint, Complaint.reopen_count >= 1) == 6
    # Feedback only on closed complaints.
    feedback_complaints = list(
        db_session.scalars(
            select(Complaint).join(
                Feedback, Feedback.complaint_id == Complaint.complaint_id
            )
        )
    )
    assert len(feedback_complaints) == 8
    assert all(c.status is ComplaintStatus.CLOSED for c in feedback_complaints)

    # Overdue set: varied statuses, one unrouted, one reopened (second
    # escalation), each with exactly one active escalation.
    overdue = [c for c in complaints if c.is_overdue]
    assert len(overdue) == 5
    assert {c.status for c in overdue} == {
        ComplaintStatus.SUBMITTED,
        ComplaintStatus.ASSIGNED,
        ComplaintStatus.IN_PROGRESS,
        ComplaintStatus.REOPENED,
    }
    assert sum(1 for c in overdue if c.department_id is None) == 1
    assert sum(1 for c in overdue if c.reopen_count >= 1) == 1
    for complaint in overdue:
        assert complaint.sla_deadline < NOW
        assert _count(
            db_session,
            Escalation,
            Escalation.complaint_id == complaint.complaint_id,
            Escalation.resolved_at.is_(None),
        ) == 1

    # Linked duplicate pair: child follows the in-progress parent, nearby.
    links = list(db_session.scalars(select(ComplaintLink)))
    assert len(links) == 1
    parent = db_session.get(Complaint, links[0].parent_complaint_id)
    child = db_session.get(Complaint, links[0].linked_complaint_id)
    assert [parent.reference, child.reference] == summary["linked_pair"]
    assert parent.status is ComplaintStatus.IN_PROGRESS
    assert child.status is ComplaintStatus.SUBMITTED
    assert parent.user_id != child.user_id
    distance = haversine_m(
        parent.latitude, parent.longitude, child.latitude, child.longitude
    )
    assert distance < 50

    # Unrouted rows keep a mapped category but no department.
    unrouted = [c for c in complaints if c.department_id is None]
    assert len(unrouted) == 2
    for complaint in unrouted:
        category = db_session.get(ComplaintCategory, complaint.category_id)
        assert category.department_id is not None

    # Placeholder images: rows and files, BEFORE everywhere, AFTER where
    # a resolution happened, grey BEFORE / green AFTER.
    images = list(db_session.scalars(select(ComplaintImage)))
    assert len(images) == summary["images_count"]
    assert all((uploads / image.image_url).is_file() for image in images)
    assert all((uploads / image.image_url).stat().st_size > 0 for image in images)
    before_ids = {i.complaint_id for i in images if i.image_type is ImageType.BEFORE}
    after_ids = {i.complaint_id for i in images if i.image_type is ImageType.AFTER}
    assert before_ids == {c.complaint_id for c in complaints}
    resolved_ever = {
        c.complaint_id
        for c in complaints
        if c.status
        in (
            ComplaintStatus.RESOLVED,
            ComplaintStatus.VERIFIED,
            ComplaintStatus.CLOSED,
            ComplaintStatus.REOPENED,
        )
    }
    assert after_ids == resolved_ever
    sample_before = next(i for i in images if i.image_type is ImageType.BEFORE)
    sample_after = next(i for i in images if i.image_type is ImageType.AFTER)
    with Image.open(uploads / sample_before.image_url) as img:
        red, green, blue = img.convert("RGB").getpixel((320, 400))
        assert abs(red - green) < 12 and abs(green - blue) < 12  # grey
    with Image.open(uploads / sample_after.image_url) as img:
        red, green, blue = img.convert("RGB").getpixel((320, 400))
        assert green > red + 40 and green > blue + 40  # green

    # Notifications were backdated with the events, for every party.
    assert _count(db_session, Notification) > 100
    assert _count(
        db_session, Notification, Notification.created_at < NOW - timedelta(days=20)
    ) > 0
    assert _count(
        db_session, Notification, Notification.is_read.is_(False)
    ) > 0  # recent unread for the bell demo


def test_seed_demo_no_reset_skips_when_complaints_exist(db_session, tmp_path):
    seed(db_session)
    _seed_demo(db_session, tmp_path)
    files_before = sorted(p for p in tmp_path.rglob("*") if p.is_file())

    summary, _uploads = _seed_demo(db_session, tmp_path)
    assert summary == {"skipped": True, "existing_complaints": 40, "created": 0}
    assert _count(db_session, Complaint) == 40
    assert sorted(p for p in tmp_path.rglob("*") if p.is_file()) == files_before


def test_seed_demo_reset_clears_complaints_and_files_keeps_users(
    db_session, tmp_path
):
    seed(db_session)
    _summary, uploads = _seed_demo(db_session, tmp_path)
    (uploads / ".gitkeep").touch()
    db_session.add(AuditLog(action="test.action", entity_type="complaint",
                            entity_id=1, details={}))
    db_session.commit()

    counts = reset_demo_data(db_session, uploads_root=uploads)
    assert counts["complaints"] == 40
    assert counts["files_removed"] > 40
    assert _count(db_session, Complaint) == 0
    assert _count(db_session, ComplaintImage) == 0
    assert _count(db_session, Notification) == 0
    assert _count(db_session, Escalation) == 0
    assert _count(db_session, AuditLog) == 0
    # Users / departments / categories survive.
    assert _count(db_session, User) == 18
    assert _count(db_session, Department) == 5
    assert _count(db_session, ComplaintCategory) == 5
    # Only .gitkeep remains in uploads.
    assert [p.name for p in uploads.iterdir()] == [".gitkeep"]

    # Seeding again after a reset works, and --reset twice works.
    summary, _ = _seed_demo(db_session, tmp_path)
    assert summary["created"] == 40
    summary, _ = _seed_demo(db_session, tmp_path, reset=True)
    assert summary["created"] == 40
    assert summary["reset"]["complaints"] == 40
    assert _count(db_session, Complaint) == 40
    # References were not reused across the reset.
    assert summary["first_reference"] > "CT-000040"


def test_seed_demo_requires_seed_first(db_session, tmp_path):
    with pytest.raises(RuntimeError, match=r"seed\.py"):
        _seed_demo(db_session, tmp_path)
    assert _count(db_session, Complaint) == 0
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == []


@pytest.mark.parametrize(
    "url,expected",
    [
        ("postgresql+psycopg2://u:p@localhost:5432/civictrack", True),
        ("postgresql+psycopg2://u:p@127.0.0.1:5432/civictrack", True),
        ("postgresql+psycopg2://u:p@[::1]:5432/civictrack", True),
        ("postgresql+psycopg2://u:p@db:5432/civictrack", True),
        ("postgresql+psycopg2://u:p@db.example.com:5432/civictrack", False),
        ("postgresql+psycopg2://u:p@192.168.1.10:5432/civictrack", False),
    ],
)
def test_is_local_database_url(url, expected):
    assert is_local_database_url(url) is expected


def test_map_center_from_env():
    assert map_center_from_env({}) == CENTER
    assert map_center_from_env(
        {"MAP_CENTER_LAT": "27.7172", "MAP_CENTER_LNG": "85.3240"}
    ) == (27.7172, 85.3240)
    assert map_center_from_env(
        {"VITE_MAP_CENTER_LAT": "19.0760", "VITE_MAP_CENTER_LNG": "72.8777"}
    ) == (19.0760, 72.8777)
    with pytest.raises(ValueError):
        map_center_from_env({"MAP_CENTER_LAT": "not-a-number"})
    with pytest.raises(ValueError):
        map_center_from_env({"MAP_CENTER_LAT": "123"})


def test_cli_refuses_nonlocal_reset(monkeypatch, capsys):
    monkeypatch.setattr(
        seed_demo,
        "get_settings",
        lambda: SimpleNamespace(
            database_url="postgresql+psycopg2://u:p@db.example.com:5432/prod"
        ),
    )
    assert seed_demo.main(["--reset"]) == 2
    assert "Refusing --reset" in capsys.readouterr().err
