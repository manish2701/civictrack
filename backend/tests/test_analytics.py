"""Step 9 tests: notifications API, analytics, public stats.

Analytics numbers are asserted against a known fixture (10 complaints
across statuses/categories/departments/dates, see ``world``). Definitions
(plan Section 10.6): average/median resolution = created_at to first
RESOLVED transition for complaints first resolved in the period (rejected
excluded by construction, reopened counted once at first resolution);
trend = submitted vs first-resolved per UTC day, zero-filled.
"""

import io
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from PIL import Image
from sqlalchemy import select

from app.core.config import get_settings
from app.core.security import create_access_token, hash_password
from app.jobs.sla_job import run_sla_check
from app.models import (
    Assignment,
    Complaint,
    ComplaintCategory,
    ComplaintStatus,
    Department,
    Escalation,
    Feedback,
    Notification,
    StatusHistory,
    User,
    UserRole,
)
from app.services.geo import make_point

_PASSWORD_HASH = hash_password("Demo@1234")
NOW = datetime.now(UTC).replace(microsecond=0)


@pytest.fixture(autouse=True)
def upload_dir(tmp_path, monkeypatch):
    """Keep resolve-upload files out of the repo uploads folder."""
    root = tmp_path / "uploads"
    root.mkdir()
    monkeypatch.setattr(get_settings(), "upload_dir", str(root))
    return root


def _user(db, name, email, role, department_id=None):
    user = User(
        name=name,
        email=email,
        password_hash=_PASSWORD_HASH,
        role=role,
        department_id=department_id,
    )
    db.add(user)
    db.flush()
    return user


def _headers(user):
    return {"Authorization": f"Bearer {create_access_token(user.user_id, user.role)}"}


def _complaint(
    world,
    *,
    owner,
    category,
    department_id,
    status,
    created_days_ago,
    title="Fixture complaint",
    overdue=False,
    history=(),
    worker=None,
    worker_current=True,
    officer=None,
    rating=None,
    escalated=False,
):
    created_at = NOW - timedelta(days=created_days_ago)
    complaint = Complaint(
        user_id=owner.user_id,
        category_id=category.category_id,
        department_id=department_id,
        title=title,
        description="A detailed description of the reported issue.",
        latitude=27.7172,
        longitude=85.3240,
        location=make_point(27.7172, 85.3240),
        status=status,
        sla_deadline=created_at + timedelta(hours=48),
        is_overdue=overdue,
        created_at=created_at,
        updated_at=created_at,
    )
    world.db.add(complaint)
    world.db.flush()
    for new_status, days_ago in history:
        world.db.add(
            StatusHistory(
                complaint_id=complaint.complaint_id,
                old_status=None,
                new_status=new_status,
                updated_by=None,
                updated_at=NOW - timedelta(days=days_ago),
            )
        )
    if worker is not None:
        world.db.add(
            Assignment(
                complaint_id=complaint.complaint_id,
                officer_id=(officer or world.officer_roads).user_id,
                worker_id=worker.user_id,
                is_current=worker_current,
            )
        )
    if rating is not None:
        world.db.add(
            Feedback(
                complaint_id=complaint.complaint_id,
                user_id=owner.user_id,
                rating=rating,
            )
        )
    if escalated:
        world.db.add(
            Escalation(
                complaint_id=complaint.complaint_id,
                escalated_at=NOW - timedelta(hours=2),
                reason="SLA deadline breached.",
            )
        )
    world.db.flush()
    return complaint


@pytest.fixture()
def world(db_session):
    roads = Department(department_name="Roads and Public Works")
    sanitation = Department(department_name="Sanitation")
    db_session.add_all([roads, sanitation])
    db_session.flush()
    road_damage = ComplaintCategory(
        category_name="Road damage", department_id=roads.department_id, sla_hours=168
    )
    garbage = ComplaintCategory(
        category_name="Garbage overflow",
        department_id=sanitation.department_id,
        sla_hours=24,
    )
    unmapped = ComplaintCategory(
        category_name="Other issue", department_id=None, sla_hours=72
    )
    db_session.add_all([road_damage, garbage, unmapped])
    db_session.flush()
    w = SimpleNamespace(
        db=db_session,
        roads=roads,
        sanitation=sanitation,
        road_damage=road_damage,
        garbage=garbage,
        unmapped=unmapped,
        admin=_user(db_session, "Admin", "admin@civictrack.test", UserRole.ADMIN),
        officer_roads=_user(
            db_session, "Roads Officer", "officer.roads@civictrack.test",
            UserRole.OFFICER, roads.department_id,
        ),
        officer_sanitation=_user(
            db_session, "Sanitation Officer", "officer.sanitation@civictrack.test",
            UserRole.OFFICER, sanitation.department_id,
        ),
        worker_roads1=_user(
            db_session, "Roads Worker One", "worker.roads1@civictrack.test",
            UserRole.WORKER, roads.department_id,
        ),
        worker_roads2=_user(
            db_session, "Roads Worker Two", "worker.roads2@civictrack.test",
            UserRole.WORKER, roads.department_id,
        ),
        worker_sanitation=_user(
            db_session, "Sanitation Worker", "worker.sanitation@civictrack.test",
            UserRole.WORKER, sanitation.department_id,
        ),
        citizen1=_user(db_session, "Citizen One", "citizen1@civictrack.test", UserRole.CITIZEN),
        citizen2=_user(db_session, "Citizen Two", "citizen2@civictrack.test", UserRole.CITIZEN),
    )
    # A: roads SUBMITTED today, overdue + escalated (citizen1)
    w.a = _complaint(w, owner=w.citizen1, category=road_damage,
                     department_id=roads.department_id,
                     status=ComplaintStatus.SUBMITTED, created_days_ago=0,
                     overdue=True, escalated=True)
    # B: roads IN_PROGRESS, current worker_roads1 (citizen1)
    w.b = _complaint(w, owner=w.citizen1, category=road_damage,
                     department_id=roads.department_id,
                     status=ComplaintStatus.IN_PROGRESS, created_days_ago=2,
                     worker=w.worker_roads1)
    # C: roads CLOSED, resolved in 48h 8d ago, rating 5, worker_roads1 (citizen2)
    w.c = _complaint(w, owner=w.citizen2, category=road_damage,
                     department_id=roads.department_id,
                     status=ComplaintStatus.CLOSED, created_days_ago=10,
                     history=[(ComplaintStatus.RESOLVED, 8)],
                     worker=w.worker_roads1, rating=5)
    # D: sanitation RESOLVED in 24h 4d ago, rating 4, worker_sanitation (citizen1)
    w.d = _complaint(w, owner=w.citizen1, category=garbage,
                     department_id=sanitation.department_id,
                     status=ComplaintStatus.RESOLVED, created_days_ago=5,
                     history=[(ComplaintStatus.RESOLVED, 4)],
                     worker=w.worker_sanitation, officer=w.officer_sanitation,
                     rating=4)
    # E: sanitation REJECTED (citizen2) — excluded from resolution stats
    w.e = _complaint(w, owner=w.citizen2, category=garbage,
                     department_id=sanitation.department_id,
                     status=ComplaintStatus.REJECTED, created_days_ago=3,
                     history=[(ComplaintStatus.REJECTED, 2)])
    # F: roads REOPENED, first resolved in 48h 18d ago, former worker (citizen1)
    w.f = _complaint(w, owner=w.citizen1, category=road_damage,
                     department_id=roads.department_id,
                     status=ComplaintStatus.REOPENED, created_days_ago=20,
                     history=[(ComplaintStatus.RESOLVED, 18),
                              (ComplaintStatus.REOPENED, 1)],
                     worker=w.worker_roads2, worker_current=False)
    # G: unrouted SUBMITTED exactly 29d ago — trend boundary day (citizen2)
    w.g = _complaint(w, owner=w.citizen2, category=unmapped, department_id=None,
                     status=ComplaintStatus.SUBMITTED, created_days_ago=29)
    # H: roads CLOSED 40d ago, resolved in 120h 35d ago (outside 30d), rating 3
    w.h = _complaint(w, owner=w.citizen1, category=road_damage,
                     department_id=roads.department_id,
                     status=ComplaintStatus.CLOSED, created_days_ago=40,
                     history=[(ComplaintStatus.RESOLVED, 35)], rating=3)
    # I: sanitation ASSIGNED today, overdue + escalated, worker_sanitation
    w.i = _complaint(w, owner=w.citizen2, category=garbage,
                     department_id=sanitation.department_id,
                     status=ComplaintStatus.ASSIGNED, created_days_ago=0,
                     overdue=True, escalated=True, worker=w.worker_sanitation,
                     officer=w.officer_sanitation)
    # J: roads RESOLVED in 24h 2d ago (citizen1)
    w.j = _complaint(w, owner=w.citizen1, category=road_damage,
                     department_id=roads.department_id,
                     status=ComplaintStatus.RESOLVED, created_days_ago=3,
                     history=[(ComplaintStatus.RESOLVED, 2)])
    return w


def _summary(client, user, **params):
    response = client.get(
        "/api/v1/analytics/summary", headers=_headers(user), params=params
    )
    assert response.status_code == 200, response.text
    return response.json()


# --- Analytics summary / scoping -------------------------------------------


def test_summary_admin_matches_fixture(client, world):
    body = _summary(client, world.admin)
    assert body["total"] == 10
    assert body["open_count"] == 5
    assert body["resolved_count"] == 2
    assert body["closed_count"] == 2
    assert body["rejected_count"] == 1
    assert body["overdue_count"] == 2
    assert body["escalated_count"] == 2
    by_status = {row["status"]: row["count"] for row in body["by_status"]}
    assert by_status == {
        "SUBMITTED": 2, "ASSIGNED": 1, "IN_PROGRESS": 1, "RESOLVED": 2,
        "VERIFIED": 0, "CLOSED": 2, "REOPENED": 1, "REJECTED": 1,
    }
    # First-resolved in 30d: C 48h, D 24h, F 48h (reopened, counted once),
    # J 24h. E rejected and H (35d ago) excluded.
    assert body["resolved_in_period"] == 4
    assert body["average_resolution_hours"] == 36.0
    assert body["median_resolution_hours"] == 36.0
    assert body["feedback_count"] == 3
    assert body["average_rating"] == 4.0


def test_summary_period_parameter(client, world):
    body = _summary(client, world.admin, days=365)
    assert body["resolved_in_period"] == 5
    assert body["average_resolution_hours"] == 52.8
    response = client.get(
        "/api/v1/analytics/summary", headers=_headers(world.admin),
        params={"days": 0},
    )
    assert response.status_code == 422


def test_summary_scoping_by_role(client, world):
    citizen = _summary(client, world.citizen1)
    assert citizen["total"] == 6  # A B D F H J
    assert citizen["average_resolution_hours"] == 32.0  # D24 F48 J24
    assert citizen["average_rating"] == 3.5  # D4 H3

    officer = _summary(client, world.officer_roads)
    assert officer["total"] == 6  # roads: A B C F H J
    assert officer["overdue_count"] == 1
    sanitation = _summary(client, world.officer_sanitation)
    assert sanitation["total"] == 3  # D E I

    worker = _summary(client, world.worker_roads1)
    assert worker["total"] == 2  # currently assigned: B C
    former = _summary(client, world.worker_roads2)
    assert former["total"] == 0  # F is a former assignment only


def test_by_category_scoped_with_zero_rows(client, world):
    rows = client.get(
        "/api/v1/analytics/by-category", headers=_headers(world.admin)
    ).json()
    assert {r["category_name"]: r["count"] for r in rows} == {
        "Road damage": 6, "Garbage overflow": 3, "Other issue": 1,
    }
    assert {r["category_name"]: r["overdue_count"] for r in rows} == {
        "Road damage": 1, "Garbage overflow": 1, "Other issue": 0,
    }
    officer_rows = client.get(
        "/api/v1/analytics/by-category", headers=_headers(world.officer_sanitation)
    ).json()
    assert {r["category_name"]: r["count"] for r in officer_rows} == {
        "Road damage": 0, "Garbage overflow": 3, "Other issue": 0,
    }


def test_by_department_admin_and_officer(client, world):
    rows = client.get(
        "/api/v1/analytics/by-department", headers=_headers(world.admin)
    ).json()
    by_name = {r["department_name"]: r for r in rows}
    assert by_name["Roads and Public Works"]["count"] == 6
    assert by_name["Sanitation"]["count"] == 3
    assert by_name["Sanitation"]["escalated_count"] == 1
    assert by_name["Unrouted (review queue)"]["count"] == 1
    assert by_name["Unrouted (review queue)"]["department_id"] is None

    officer_rows = client.get(
        "/api/v1/analytics/by-department", headers=_headers(world.officer_roads)
    ).json()
    assert [r["department_name"] for r in officer_rows] == ["Roads and Public Works"]
    assert officer_rows[0]["count"] == 6


def test_officer_admin_only_endpoints_forbidden_for_others(client, world):
    for path in ("/analytics/by-department", "/analytics/workers", "/analytics/map"):
        for user in (world.citizen1, world.worker_roads1):
            response = client.get(f"/api/v1{path}", headers=_headers(user))
            assert response.status_code == 403, (path, user.role)
        assert client.get(f"/api/v1{path}").status_code == 401
    for path in ("/analytics/summary", "/analytics/by-category", "/analytics/trend"):
        assert client.get(f"/api/v1{path}").status_code == 401


def test_trend_zero_filled_with_boundary_day(client, world):
    rows = client.get(
        "/api/v1/analytics/trend", headers=_headers(world.admin)
    ).json()
    assert len(rows) == 30
    today = NOW.date()
    assert rows[0]["date"] == (today - timedelta(days=29)).isoformat()
    assert rows[-1]["date"] == today.isoformat()
    by_date = {row["date"]: row for row in rows}
    # Boundary day (29d ago): G submitted, nothing resolved.
    assert by_date[rows[0]["date"]]["submitted"] == 1
    assert by_date[rows[0]["date"]]["resolved"] == 0
    assert by_date[today.isoformat()]["submitted"] == 2  # A + I
    assert by_date[(today - timedelta(days=2)).isoformat()]["resolved"] == 1  # J
    assert by_date[(today - timedelta(days=8)).isoformat()]["resolved"] == 1  # C
    # H (40d ago) is outside; everything else inside.
    assert sum(r["submitted"] for r in rows) == 9
    assert sum(r["resolved"] for r in rows) == 4
    # Citizen trend is own-only.
    citizen_rows = client.get(
        "/api/v1/analytics/trend", headers=_headers(world.citizen1)
    ).json()
    assert sum(r["submitted"] for r in citizen_rows) == 5  # A B D F J (H out)
    assert sum(r["resolved"] for r in citizen_rows) == 3  # D F J


def test_worker_performance_scoping(client, world):
    rows = client.get(
        "/api/v1/analytics/workers", headers=_headers(world.officer_roads)
    ).json()
    assert {r["worker_name"] for r in rows} == {"Roads Worker One", "Roads Worker Two"}
    one = next(r for r in rows if r["worker_name"] == "Roads Worker One")
    assert one["current_tasks"] == 2
    assert one["in_progress_tasks"] == 1
    assert one["completed_tasks"] == 1
    assert one["overdue_tasks"] == 0
    admin_rows = client.get(
        "/api/v1/analytics/workers", headers=_headers(world.admin)
    ).json()
    assert len(admin_rows) == 3
    sanitation = next(r for r in admin_rows if r["worker_name"] == "Sanitation Worker")
    assert sanitation["current_tasks"] == 2
    assert sanitation["overdue_tasks"] == 1
    assert sanitation["completed_tasks"] == 1


def test_map_points_scoped_and_capped(client, world):
    rows = client.get(
        "/api/v1/analytics/map", headers=_headers(world.officer_roads)
    ).json()
    assert len(rows) == 6
    assert all(r["department_name"] == "Roads and Public Works" for r in rows)
    assert set(rows[0]) == {
        "complaint_id", "reference", "title", "status", "category_name",
        "department_name", "latitude", "longitude", "is_overdue",
    }
    limited = client.get(
        "/api/v1/analytics/map", headers=_headers(world.admin),
        params={"limit": 3},
    ).json()
    assert len(limited) == 3
    bad = client.get(
        "/api/v1/analytics/map", headers=_headers(world.admin),
        params={"limit": 0},
    )
    assert bad.status_code == 422


def test_public_stats_aggregates_only(client, world):
    response = client.get("/api/v1/public/stats")  # no auth
    assert response.status_code == 200
    body = response.json()
    assert body["total_complaints"] == 10
    assert body["resolved_or_closed"] == 4  # D J C H
    assert body["open_complaints"] == 5
    assert body["average_resolution_hours"] == 52.8  # all-time first resolution
    assert body["feedback_count"] == 3
    assert body["average_rating"] == 4.0
    assert {r["category_name"]: r["count"] for r in body["by_category"]} == {
        "Road damage": 6, "Garbage overflow": 3, "Other issue": 1,
    }
    text = response.text
    for forbidden in (
        "Citizen One", "citizen1@civictrack.test", "Fixture complaint",
        "CT-", "latitude", "longitude", "27.7172", "85.324",
    ):
        assert forbidden not in text


# --- Notifications API -------------------------------------------------------


def _notify(world, user, message, *, complaint=None, read=False, minutes_ago=0):
    notification = Notification(
        user_id=user.user_id,
        complaint_id=complaint.complaint_id if complaint else None,
        message=message,
        is_read=read,
        created_at=NOW - timedelta(minutes=minutes_ago),
    )
    world.db.add(notification)
    world.db.flush()
    return notification


def test_notifications_list_pagination_unread_filter(client, world):
    _notify(world, world.citizen1, "oldest", complaint=world.a, minutes_ago=30)
    _notify(world, world.citizen1, "middle read", read=True, minutes_ago=20)
    newest = _notify(world, world.citizen1, "newest", complaint=world.b, minutes_ago=10)
    _notify(world, world.citizen2, "someone else's", minutes_ago=5)

    body = client.get("/api/v1/notifications", headers=_headers(world.citizen1)).json()
    assert body["total"] == 3
    assert [item["message"] for item in body["items"]] == [
        "newest", "middle read", "oldest",
    ]
    assert body["items"][0]["id"] == newest.notification_id
    assert body["items"][0]["complaint_reference"] == world.b.reference
    assert body["items"][1]["complaint_reference"] is None

    unread = client.get(
        "/api/v1/notifications", headers=_headers(world.citizen1),
        params={"unread_only": True},
    ).json()
    assert unread["total"] == 2
    page2 = client.get(
        "/api/v1/notifications", headers=_headers(world.citizen1),
        params={"page": 2, "page_size": 2},
    ).json()
    assert [item["message"] for item in page2["items"]] == ["oldest"]
    bad = client.get(
        "/api/v1/notifications", headers=_headers(world.citizen1),
        params={"page_size": 101},
    )
    assert bad.status_code == 422


def test_unread_count_read_and_read_all_scoped(client, world):
    mine = _notify(world, world.citizen1, "mine", complaint=world.a)
    _notify(world, world.citizen1, "mine two")
    theirs = _notify(world, world.citizen2, "theirs")

    count = client.get(
        "/api/v1/notifications/unread-count", headers=_headers(world.citizen1)
    ).json()
    assert count == {"unread_count": 2}

    # Another user's notification is indistinguishable from missing.
    response = client.post(
        f"/api/v1/notifications/{theirs.notification_id}/read",
        headers=_headers(world.citizen1),
    )
    assert response.status_code == 404
    assert client.post(
        "/api/v1/notifications/999999/read", headers=_headers(world.citizen1)
    ).status_code == 404

    read = client.post(
        f"/api/v1/notifications/{mine.notification_id}/read",
        headers=_headers(world.citizen1),
    )
    assert read.status_code == 200
    assert read.json()["is_read"] is True
    # Idempotent.
    again = client.post(
        f"/api/v1/notifications/{mine.notification_id}/read",
        headers=_headers(world.citizen1),
    )
    assert again.status_code == 200 and again.json()["is_read"] is True

    result = client.post(
        "/api/v1/notifications/read-all", headers=_headers(world.citizen1)
    ).json()
    assert result == {"marked_read": 1, "unread_count": 0}
    # The other user's unread notification is untouched.
    other = client.get(
        "/api/v1/notifications/unread-count", headers=_headers(world.citizen2)
    ).json()
    assert other == {"unread_count": 1}
    # Read-all with nothing unread is a no-op.
    assert client.post(
        "/api/v1/notifications/read-all", headers=_headers(world.citizen1)
    ).json() == {"marked_read": 0, "unread_count": 0}


def test_notifications_unauthenticated(client, world):
    assert client.get("/api/v1/notifications").status_code == 401
    assert client.get("/api/v1/notifications/unread-count").status_code == 401
    assert client.post("/api/v1/notifications/read-all").status_code == 401
    assert client.post("/api/v1/notifications/1/read").status_code == 401


def _messages(client, user):
    body = client.get(
        "/api/v1/notifications", headers=_headers(user),
        params={"page_size": 100},
    ).json()
    return [item["message"] for item in body["items"]]


def test_lifecycle_events_create_visible_notifications(client, world):
    """Section 10.5 spot checks via the API: assign, resolve, escalation."""
    # Assign A to worker_roads1 -> worker + citizen notified.
    response = client.post(
        f"/api/v1/complaints/{world.a.complaint_id}/assign",
        headers=_headers(world.officer_roads),
        json={"worker_id": world.worker_roads1.user_id},
    )
    assert response.status_code == 200, response.text
    assert any("assigned complaint" in m for m in _messages(client, world.worker_roads1))
    assert any("has been assigned" in m for m in _messages(client, world.citizen1))

    # Resolve B (IN_PROGRESS, worker_roads1) -> citizen + officer notified.
    buffer = io.BytesIO()
    Image.new("RGB", (32, 32), (10, 120, 10)).save(buffer, format="JPEG")
    response = client.post(
        f"/api/v1/complaints/{world.b.complaint_id}/resolve",
        headers=_headers(world.worker_roads1),
        data={"resolution_notes": "Pothole filled and surface levelled."},
        files={"images": ("after.jpg", buffer.getvalue(), "image/jpeg")},
    )
    assert response.status_code == 200, response.text
    assert any("has been resolved" in m for m in _messages(client, world.citizen1))
    assert any("awaiting citizen verification" in m for m in _messages(client, world.officer_roads))

    # Escalation: backdate J's deadline (RESOLVED is ineligible, use F) and
    # run the SLA job -> officer + admin notified.
    world.f.sla_deadline = NOW - timedelta(hours=3)
    world.f.is_overdue = False
    world.db.flush()
    summary = run_sla_check(world.db, now=NOW)
    world.db.commit()
    assert summary["escalated"] >= 1
    assert any("overdue" in m.lower() or "escalat" in m.lower()
               for m in _messages(client, world.officer_roads))
    assert any("overdue" in m.lower() or "escalat" in m.lower()
               for m in _messages(client, world.admin))
    # Deep link data present on the escalation notification.
    items = client.get(
        "/api/v1/notifications", headers=_headers(world.admin),
        params={"page_size": 100},
    ).json()["items"]
    assert any(item["complaint_id"] == world.f.complaint_id for item in items)

    # Stored rows agree with the API view.
    stored = world.db.scalars(
        select(Notification).where(Notification.user_id == world.citizen1.user_id)
    ).all()
    assert len(stored) >= 2
