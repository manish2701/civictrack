"""Step 6 tests: citizen verification, reopening, feedback (MVP checkpoint).

Covers the Step 6 contract: verify RESOLVED -> VERIFIED -> CLOSED with two
history rows and at most one feedback row, role/ownership guards, rating
validation, reopen with reason/photos (reopen_count, fresh SLA, overdue
cleared, assignment cleared, linked report made independent, evidence
kept), feedback after closure exactly once, feedback visibility by role,
linked-child behaviour when the parent is verified/closed, and a second
full assign -> resolve -> verify cycle after reopening.
"""

import io
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from PIL import Image
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.security import create_access_token, hash_password
from app.models import (
    Assignment,
    Complaint,
    ComplaintCategory,
    ComplaintImage,
    ComplaintLink,
    ComplaintStatus,
    Department,
    Feedback,
    ImageType,
    Notification,
    StatusHistory,
    User,
    UserRole,
)
from app.services.geo import make_point

BASE_LAT, BASE_LNG = 27.7172, 85.3240
_PASSWORD_HASH = hash_password("Demo@1234")
REASON = "The pothole is still there, only partly filled."


@pytest.fixture(autouse=True)
def upload_dir(tmp_path, monkeypatch):
    root = tmp_path / "uploads"
    root.mkdir()
    monkeypatch.setattr(get_settings(), "upload_dir", str(root))
    return root


def _user(db, name, email, role, department_id=None, phone=None):
    user = User(
        name=name,
        email=email,
        password_hash=_PASSWORD_HASH,
        role=role,
        department_id=department_id,
        phone=phone,
    )
    db.add(user)
    db.flush()
    return user


@pytest.fixture()
def world(db_session):
    roads = Department(department_name="Roads and Public Works")
    sanitation = Department(department_name="Sanitation")
    db_session.add_all([roads, sanitation])
    db_session.flush()
    road_damage = ComplaintCategory(
        category_name="Road damage", department_id=roads.department_id, sla_hours=168
    )
    db_session.add(road_damage)
    db_session.flush()
    return SimpleNamespace(
        db=db_session,
        roads=roads,
        sanitation=sanitation,
        road_damage=road_damage,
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
        citizen1=_user(
            db_session, "Citizen One", "citizen1@civictrack.test",
            UserRole.CITIZEN, phone="+977-9800000001",
        ),
        citizen2=_user(
            db_session, "Citizen Two", "citizen2@civictrack.test", UserRole.CITIZEN
        ),
    )


def _headers(user):
    return {"Authorization": f"Bearer {create_access_token(user.user_id, user.role)}"}


def _make_complaint(world, *, owner=None, status=ComplaintStatus.RESOLVED,
                    title="Large pothole", is_overdue=False, reopen_count=0):
    complaint = Complaint(
        user_id=(owner or world.citizen1).user_id,
        category_id=world.road_damage.category_id,
        department_id=world.roads.department_id,
        title=title,
        description="A detailed description of the reported issue.",
        address_landmark="Near the bus stop",
        latitude=BASE_LAT,
        longitude=BASE_LNG,
        location=make_point(BASE_LAT, BASE_LNG),
        status=status,
        sla_deadline=datetime.now(UTC) + timedelta(hours=168),
        is_overdue=is_overdue,
        reopen_count=reopen_count,
    )
    world.db.add(complaint)
    world.db.flush()
    return complaint


def _resolved(world, worker=None, **kwargs):
    """RESOLVED complaint currently assigned to worker_roads1."""
    complaint = _make_complaint(world, **kwargs)
    world.db.add(
        Assignment(
            complaint_id=complaint.complaint_id,
            officer_id=world.officer_roads.user_id,
            worker_id=(worker or world.worker_roads1).user_id,
            is_current=True,
        )
    )
    world.db.flush()
    return complaint


def _link(world, parent, child):
    link = ComplaintLink(
        parent_complaint_id=parent.complaint_id,
        linked_complaint_id=child.complaint_id,
        created_by=child.user_id,
    )
    world.db.add(link)
    world.db.flush()
    return link


def _notifications_for(world, user):
    return list(
        world.db.scalars(
            select(Notification)
            .where(Notification.user_id == user.user_id)
            .order_by(Notification.notification_id)
        )
    )


def _history_rows(world, complaint):
    return list(
        world.db.scalars(
            select(StatusHistory)
            .where(StatusHistory.complaint_id == complaint.complaint_id)
            .order_by(StatusHistory.history_id)
        )
    )


def _feedback_rows(world, complaint):
    return list(
        world.db.scalars(
            select(Feedback).where(Feedback.complaint_id == complaint.complaint_id)
        )
    )


def _image_bytes(exif=False):
    image = Image.new("RGB", (64, 48), (180, 60, 40))
    buffer = io.BytesIO()
    if exif:
        exif_data = Image.Exif()
        exif_data[271] = "SecretCameraMake"
        image.save(buffer, format="JPEG", exif=exif_data.tobytes())
    else:
        image.save(buffer, format="JPEG")
    return buffer.getvalue()


def _verify(client, world, complaint, user=None, **kwargs):
    return client.post(
        f"/api/v1/complaints/{complaint.complaint_id}/verify",
        headers=_headers(user or world.citizen1),
        **kwargs,
    )


def _reopen(client, world, complaint, user=None, reason=REASON, files=None):
    kwargs = {}
    if files is not None:
        kwargs["files"] = files
    return client.post(
        f"/api/v1/complaints/{complaint.complaint_id}/reopen",
        data={"reason": reason},
        headers=_headers(user or world.citizen1),
        **kwargs,
    )


def _feedback(client, world, complaint, user=None, payload=None):
    return client.post(
        f"/api/v1/complaints/{complaint.complaint_id}/feedback",
        json=payload if payload is not None else {"rating": 4, "comments": "Good work."},
        headers=_headers(user or world.citizen1),
    )


# --- Verify -------------------------------------------------------------------


def test_verify_with_feedback_closes_with_two_history_rows(client, world):
    complaint = _resolved(world)
    response = _verify(
        client, world, complaint, json={"rating": 5, "comments": "Fixed properly."}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "CLOSED"
    assert body["feedback"]["rating"] == 5
    assert body["feedback"]["comments"] == "Fixed properly."

    rows = _history_rows(world, complaint)
    assert [(r.old_status, r.new_status) for r in rows[-2:]] == [
        (ComplaintStatus.RESOLVED, ComplaintStatus.VERIFIED),
        (ComplaintStatus.VERIFIED, ComplaintStatus.CLOSED),
    ]
    assert rows[-2].updated_by == world.citizen1.user_id
    assert rows[-1].updated_by is None  # system close

    feedback = _feedback_rows(world, complaint)
    assert len(feedback) == 1
    assert feedback[0].user_id == world.citizen1.user_id

    for user in (world.officer_roads, world.worker_roads1):
        assert any(
            complaint.reference in n.message and "verified" in n.message
            for n in _notifications_for(world, user)
        )
    assert _notifications_for(world, world.officer_sanitation) == []


@pytest.mark.parametrize("kwargs", [{}, {"json": {}}, {"json": {"rating": 3}}])
def test_verify_without_comments(client, world, kwargs):
    complaint = _resolved(world)
    response = _verify(client, world, complaint, **kwargs)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "CLOSED"
    expected = 1 if kwargs.get("json", {}).get("rating") else 0
    assert len(_feedback_rows(world, complaint)) == expected


def test_verify_other_citizen_404_and_wrong_roles_403(client, world):
    complaint = _resolved(world)
    assert _verify(client, world, complaint, user=world.citizen2).status_code == 404
    for user in (world.worker_roads1, world.officer_roads, world.admin):
        assert _verify(client, world, complaint, user=user).status_code == 403
    unauth = client.post(f"/api/v1/complaints/{complaint.complaint_id}/verify", json={})
    assert unauth.status_code == 401
    world.db.refresh(complaint)
    assert complaint.status is ComplaintStatus.RESOLVED


@pytest.mark.parametrize(
    "from_status",
    [
        ComplaintStatus.SUBMITTED,
        ComplaintStatus.ASSIGNED,
        ComplaintStatus.IN_PROGRESS,
        ComplaintStatus.REOPENED,
        ComplaintStatus.CLOSED,
        ComplaintStatus.REJECTED,
    ],
)
def test_verify_and_reopen_non_resolved_409(client, world, from_status):
    complaint = _resolved(world, status=from_status)
    assert _verify(client, world, complaint, json={}).status_code == 409
    assert _reopen(client, world, complaint).status_code == 409


@pytest.mark.parametrize(
    "payload",
    [
        {"rating": 0},
        {"rating": 6},
        {"comments": "No rating given"},
        {"rating": 5, "comments": "x" * 1001},
        {"rating": 5, "extra": 1},
    ],
)
def test_verify_invalid_feedback_422(client, world, payload):
    complaint = _resolved(world)
    assert _verify(client, world, complaint, json=payload).status_code == 422
    world.db.refresh(complaint)
    assert complaint.status is ComplaintStatus.RESOLVED
    assert _feedback_rows(world, complaint) == []


# --- Reopen -------------------------------------------------------------------


def test_reopen_happy_path_with_photos(client, world, upload_dir):
    complaint = _resolved(world, is_overdue=True)
    old_deadline = complaint.sla_deadline
    # Existing BEFORE + AFTER evidence must be kept.
    for image_type in (ImageType.BEFORE, ImageType.AFTER):
        world.db.add(
            ComplaintImage(
                complaint_id=complaint.complaint_id,
                image_url=f"{complaint.complaint_id}/old-{image_type.value}.jpg",
                image_type=image_type,
                uploaded_by=world.citizen1.user_id,
            )
        )
    world.db.flush()

    before = datetime.now(UTC)
    response = _reopen(
        client, world, complaint,
        files=[("images", ("still-broken.jpg", _image_bytes(exif=True), "image/jpeg"))],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "REOPENED"
    assert body["reopen_count"] == 1
    assert body["latest_reopen_reason"] == REASON
    assert body["is_overdue"] is False
    assert body["current_assignment"] is None

    world.db.refresh(complaint)
    assert complaint.reopen_count == 1
    assert complaint.is_overdue is False
    # Fresh SLA period: roughly now + 168h, later than the old deadline.
    assert complaint.sla_deadline > old_deadline
    assert before + timedelta(hours=167) < complaint.sla_deadline
    assert complaint.sla_deadline < datetime.now(UTC) + timedelta(hours=169)

    assignment = world.db.scalar(
        select(Assignment).where(Assignment.complaint_id == complaint.complaint_id)
    )
    assert assignment.is_current is False

    rows = _history_rows(world, complaint)
    assert rows[-1].new_status is ComplaintStatus.REOPENED
    assert rows[-1].remarks == REASON
    assert rows[-1].updated_by == world.citizen1.user_id

    images = list(
        world.db.scalars(
            select(ComplaintImage)
            .where(ComplaintImage.complaint_id == complaint.complaint_id)
            .order_by(ComplaintImage.image_id)
        )
    )
    assert [i.image_type for i in images] == [
        ImageType.BEFORE, ImageType.AFTER, ImageType.BEFORE,
    ]
    stored = (upload_dir / images[-1].image_url).read_bytes()
    assert b"SecretCameraMake" not in stored  # EXIF stripped

    for user in (world.officer_roads, world.worker_roads1):
        assert any(
            complaint.reference in n.message and "reopened" in n.message
            for n in _notifications_for(world, user)
        )


def test_reopen_without_photos(client, world):
    complaint = _resolved(world)
    response = _reopen(client, world, complaint)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "REOPENED"


@pytest.mark.parametrize("reason", ["", "short", "   ", "x" * 1001])
def test_reopen_invalid_reason_422(client, world, reason):
    complaint = _resolved(world)
    assert _reopen(client, world, complaint, reason=reason).status_code == 422
    world.db.refresh(complaint)
    assert complaint.status is ComplaintStatus.RESOLVED
    assert complaint.reopen_count == 0


def test_reopen_too_many_or_bad_photos_422(client, world, upload_dir):
    complaint = _resolved(world)
    many = [("images", (f"p{i}.jpg", _image_bytes(), "image/jpeg")) for i in range(6)]
    assert _reopen(client, world, complaint, files=many).status_code == 422
    fake = [("images", ("fake.jpg", b"not an image", "image/jpeg"))]
    assert _reopen(client, world, complaint, files=fake).status_code == 422
    world.db.refresh(complaint)
    assert complaint.status is ComplaintStatus.RESOLVED
    assert list(upload_dir.rglob("*.jpg")) == []


def test_reopen_other_citizen_404_wrong_roles_403(client, world):
    complaint = _resolved(world)
    assert _reopen(client, world, complaint, user=world.citizen2).status_code == 404
    for user in (world.worker_roads1, world.officer_roads, world.admin):
        assert _reopen(client, world, complaint, user=user).status_code == 403
    unauth = client.post(
        f"/api/v1/complaints/{complaint.complaint_id}/reopen", data={"reason": REASON}
    )
    assert unauth.status_code == 401


def test_reopen_linked_report_becomes_independent(client, world):
    parent = _resolved(world, title="Parent pothole")
    child = _resolved(world, owner=world.citizen2, title="Linked pothole")
    _link(world, parent, child)

    response = _reopen(client, world, child, user=world.citizen2)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "REOPENED"
    assert response.json()["linked_to"] is None
    assert world.db.scalar(select(func.count()).select_from(ComplaintLink)) == 0

    # Now independent: it appears in the officer queue.
    queue = client.get(
        "/api/v1/complaints",
        params={"status": "REOPENED"},
        headers=_headers(world.officer_roads),
    )
    refs = [item["reference"] for item in queue.json()["items"]]
    assert child.reference in refs
    item = next(i for i in queue.json()["items"] if i["reference"] == child.reference)
    assert item["reopen_count"] == 1
    assert item["latest_reopen_reason"] == REASON


def test_parent_verify_close_child_still_independent(client, world):
    """Parent RESOLVED already moved the child to RESOLVED (Step 3/5 hook);
    parent verify/close notifies the child owner, and the child can still
    verify independently afterwards."""
    parent = _resolved(world, title="Parent pothole")
    child = _resolved(world, owner=world.citizen2, title="Linked pothole")
    _link(world, parent, child)

    assert _verify(client, world, parent, json={"rating": 5}).status_code == 200
    world.db.refresh(child)
    assert child.status is ComplaintStatus.RESOLVED
    assert any(
        parent.reference in n.message
        for n in _notifications_for(world, world.citizen2)
    )
    response = _verify(client, world, child, user=world.citizen2, json={})
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "CLOSED"


# --- Feedback after closure -----------------------------------------------------


def _closed(world, **kwargs):
    return _resolved(world, status=ComplaintStatus.CLOSED, **kwargs)


def test_feedback_after_closure_once_only(client, world):
    complaint = _closed(world)
    response = _feedback(client, world, complaint)
    assert response.status_code == 200, response.text
    assert response.json()["feedback"]["rating"] == 4
    assert _feedback(client, world, complaint).status_code == 409
    assert len(_feedback_rows(world, complaint)) == 1
    for user in (world.officer_roads, world.worker_roads1):
        assert any(
            "feedback" in n.message for n in _notifications_for(world, user)
        )


@pytest.mark.parametrize(
    "from_status",
    [ComplaintStatus.RESOLVED, ComplaintStatus.SUBMITTED, ComplaintStatus.REOPENED],
)
def test_feedback_non_closed_409(client, world, from_status):
    complaint = _resolved(world, status=from_status)
    assert _feedback(client, world, complaint).status_code == 409


def test_feedback_guards_and_validation(client, world):
    complaint = _closed(world)
    assert _feedback(client, world, complaint, user=world.citizen2).status_code == 404
    for user in (world.worker_roads1, world.officer_roads, world.admin):
        assert _feedback(client, world, complaint, user=user).status_code == 403
    unauth = client.post(
        f"/api/v1/complaints/{complaint.complaint_id}/feedback", json={"rating": 4}
    )
    assert unauth.status_code == 401
    for payload in ({"rating": 0}, {"rating": 6}, {"comments": "x"},
                    {"rating": 4, "extra": 1}):
        assert _feedback(client, world, complaint, payload=payload).status_code == 422


def test_feedback_visibility_by_role(client, world):
    complaint = _closed(world)
    assert _feedback(client, world, complaint).status_code == 200
    for user in (world.citizen1, world.officer_roads, world.admin):
        detail = client.get(
            f"/api/v1/complaints/{complaint.complaint_id}", headers=_headers(user)
        )
        assert detail.json()["feedback"]["rating"] == 4
    worker_detail = client.get(
        f"/api/v1/complaints/{complaint.complaint_id}",
        headers=_headers(world.worker_roads1),
    )
    assert worker_detail.status_code == 200
    assert worker_detail.json()["feedback"] is None


# --- Second full cycle ----------------------------------------------------------


def test_second_full_cycle_after_reopen(client, world):
    complaint = _resolved(world)
    assert _reopen(client, world, complaint).status_code == 200

    assign = client.post(
        f"/api/v1/complaints/{complaint.complaint_id}/assign",
        json={"worker_id": world.worker_roads2.user_id},
        headers=_headers(world.officer_roads),
    )
    assert assign.status_code == 200, assign.text
    assert assign.json()["status"] == "ASSIGNED"

    start = client.post(
        f"/api/v1/complaints/{complaint.complaint_id}/start",
        headers=_headers(world.worker_roads2),
    )
    assert start.status_code == 200, start.text

    resolve = client.post(
        f"/api/v1/complaints/{complaint.complaint_id}/resolve",
        data={"resolution_notes": "Repaired again, properly this time."},
        files=[("images", ("after2.jpg", _image_bytes(), "image/jpeg"))],
        headers=_headers(world.worker_roads2),
    )
    assert resolve.status_code == 200, resolve.text
    assert resolve.json()["status"] == "RESOLVED"

    verify = _verify(client, world, complaint, json={"rating": 4})
    assert verify.status_code == 200, verify.text
    assert verify.json()["status"] == "CLOSED"
    assert verify.json()["reopen_count"] == 1

    statuses = [r.new_status for r in _history_rows(world, complaint)]
    assert statuses == [
        ComplaintStatus.REOPENED,
        ComplaintStatus.ASSIGNED,
        ComplaintStatus.IN_PROGRESS,
        ComplaintStatus.RESOLVED,
        ComplaintStatus.VERIFIED,
        ComplaintStatus.CLOSED,
    ]
    # Closed is final: cannot reopen again.
    assert _reopen(client, world, complaint).status_code == 409
