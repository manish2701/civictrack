"""Step 10 edge-case tests: every plan Section 14.3 bullet, named.

Mapping (Section 14.3 -> test):

- Missing/invalid coordinates -> test_edge_missing_coordinates_422,
  test_edge_invalid_coordinates_422
- No image -> test_edge_no_image_422
- Bad / oversized / mislabelled image -> test_edge_bad_image_422,
  test_edge_oversized_image_422, test_edge_mislabelled_image_422
- EXIF stripped -> test_edge_exif_stripped_from_stored_image
- Several duplicate candidates ->
  test_edge_several_duplicate_candidates_nearest_first
- Two near-simultaneous reports at the same spot ->
  test_edge_two_near_simultaneous_reports_same_spot
- No department mapped to a category ->
  test_edge_no_department_mapped_category_unrouted_review_queue
- Inactive worker assignment -> test_edge_inactive_worker_assignment_422
- Deactivating a busy worker -> test_edge_deactivating_busy_worker_409
- Overdue more than once after reopen ->
  test_edge_overdue_more_than_once_after_reopen_second_escalation
- Reopening a non-resolved complaint ->
  test_edge_reopening_non_resolved_complaint_409
- Reading another citizen's complaint ->
  test_edge_reading_another_citizen_complaint_404
- Worker verifying their own resolution ->
  test_edge_worker_verifying_own_resolution_403
- Failure during upload leaves no rows/files ->
  test_edge_failure_during_upload_leaves_no_rows_or_files
- Simultaneous conflicting transitions ->
  test_edge_simultaneous_assign_vs_reject_consistent_outcome,
  test_edge_simultaneous_reassign_vs_resolve_exactly_one_succeeds
  (true two-session thread races against the test database; see those
  docstrings for the honest assign-vs-reject outcome analysis)
- Full lifecycle incl. reopen + duplicate-link variants ->
  tests/test_lifecycle.py

Plus Section 10.7 hardening tests (CORS, pagination caps, no static
uploads mount, error responses without echoed input/stack traces).
Some bullets also have earlier-step coverage (noted per test); these
named tests add the Section 14.3 assertion in one place.
"""

import asyncio
import io
import os
import threading
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException, UploadFile
from PIL import Image
from sqlalchemy import delete, func, select
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings, get_settings
from app.core.security import create_access_token, hash_password
from app.jobs.sla_job import run_sla_check
from app.models import (
    Assignment,
    Complaint,
    ComplaintCategory,
    ComplaintImage,
    ComplaintLink,
    ComplaintStatus,
    Department,
    Escalation,
    Feedback,
    Notification,
    StatusHistory,
    User,
    UserRole,
    WorkNote,
)
from app.services.geo import make_point

BASE_LAT, BASE_LNG = 23.0225, 72.5714
_PASSWORD_HASH = hash_password("Demo@1234")


@pytest.fixture(autouse=True)
def upload_dir(tmp_path, monkeypatch):
    root = tmp_path / "uploads"
    root.mkdir()
    monkeypatch.setattr(get_settings(), "upload_dir", str(root))
    return root


def _user(db, name, email, role, department_id=None, is_active=True):
    user = User(
        name=name,
        email=email,
        password_hash=_PASSWORD_HASH,
        role=role,
        department_id=department_id,
        is_active=is_active,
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
    garbage = ComplaintCategory(
        category_name="Garbage overflow",
        department_id=sanitation.department_id,
        sla_hours=24,
    )
    unmapped = ComplaintCategory(
        category_name="Other issue", department_id=None, sla_hours=48
    )
    db_session.add_all([road_damage, garbage, unmapped])
    db_session.flush()
    return SimpleNamespace(
        db=db_session,
        roads=roads,
        sanitation=sanitation,
        road_damage=road_damage,
        garbage=garbage,
        unmapped=unmapped,
        admin=_user(db_session, "Admin", "admin@civictrack.test", UserRole.ADMIN),
        officer=_user(
            db_session, "Roads Officer", "officer.roads@civictrack.test",
            UserRole.OFFICER, roads.department_id,
        ),
        officer_sanitation=_user(
            db_session, "Sanitation Officer", "officer.sanitation@civictrack.test",
            UserRole.OFFICER, sanitation.department_id,
        ),
        worker1=_user(
            db_session, "Roads Worker One", "worker.roads1@civictrack.test",
            UserRole.WORKER, roads.department_id,
        ),
        worker2=_user(
            db_session, "Roads Worker Two", "worker.roads2@civictrack.test",
            UserRole.WORKER, roads.department_id,
        ),
        worker_inactive=_user(
            db_session, "Inactive Roads Worker", "worker.roads3@civictrack.test",
            UserRole.WORKER, roads.department_id, is_active=False,
        ),
        citizen1=_user(
            db_session, "Citizen One", "citizen1@civictrack.test", UserRole.CITIZEN
        ),
        citizen2=_user(
            db_session, "Citizen Two", "citizen2@civictrack.test", UserRole.CITIZEN
        ),
    )


def _headers(user):
    return {"Authorization": f"Bearer {create_access_token(user.user_id, user.role)}"}


def _image_bytes(fmt="JPEG", size=(64, 48), color=(200, 40, 40), exif=False):
    image = Image.new("RGB", size, color)
    buffer = io.BytesIO()
    if exif and fmt == "JPEG":
        exif_data = Image.Exif()
        exif_data[271] = "SecretCameraMake"  # Make
        exif_data[315] = "Secret Photographer"  # Artist
        exif_data[305] = "SecretSoftware"  # Software
        image.save(buffer, format=fmt, exif=exif_data.tobytes())
    else:
        image.save(buffer, format=fmt)
    return buffer.getvalue()


def _submit_data(world, **overrides):
    data = {
        "title": "Large pothole near the junction",
        "description": "A deep pothole is causing vehicles to swerve suddenly.",
        "category_id": str(world.road_damage.category_id),
        "latitude": str(BASE_LAT),
        "longitude": str(BASE_LNG),
        "address_landmark": "Near the bus stop",
    }
    data.update({key: str(value) for key, value in overrides.items()})
    return data


def _submit(client, world, user=None, files=None, **overrides):
    if files is None:
        files = [("images", ("photo.jpg", _image_bytes(), "image/jpeg"))]
    return client.post(
        "/api/v1/complaints",
        data=_submit_data(world, **overrides),
        files=files,
        headers=_headers(user or world.citizen1),
    )


def _make_complaint(world, *, owner=None, category=None,
                    status=ComplaintStatus.SUBMITTED, latitude=BASE_LAT,
                    longitude=BASE_LNG, title="Large pothole",
                    deadline_hours=168):
    category = category or world.road_damage
    complaint = Complaint(
        user_id=(owner or world.citizen1).user_id,
        category_id=category.category_id,
        department_id=category.department_id,
        title=title,
        description="A detailed description of the reported issue.",
        address_landmark="Near the bus stop",
        latitude=latitude,
        longitude=longitude,
        location=make_point(latitude, longitude),
        status=status,
        sla_deadline=datetime.now(UTC) + timedelta(hours=deadline_hours),
        is_overdue=False,
        reopen_count=0,
    )
    world.db.add(complaint)
    world.db.flush()
    return complaint


def _assign_row(world, complaint, worker, is_current=True):
    row = Assignment(
        complaint_id=complaint.complaint_id,
        officer_id=world.officer.user_id,
        worker_id=worker.user_id,
        is_current=is_current,
    )
    world.db.add(row)
    world.db.flush()
    return row


def _count(world, model, *where):
    return world.db.scalar(select(func.count()).select_from(model).where(*where)) or 0


def _messages(world, user):
    return [
        n.message
        for n in world.db.scalars(
            select(Notification)
            .where(Notification.user_id == user.user_id)
            .order_by(Notification.notification_id)
        )
    ]


def _north(metres: float) -> float:
    return BASE_LAT + metres / 111_320.0


# --- Coordinates / images -----------------------------------------------------


@pytest.mark.parametrize("missing", ["latitude", "longitude"])
def test_edge_missing_coordinates_422(client, world, missing):
    data = _submit_data(world)
    del data[missing]
    response = client.post(
        "/api/v1/complaints",
        data=data,
        files=[("images", ("photo.jpg", _image_bytes(), "image/jpeg"))],
        headers=_headers(world.citizen1),
    )
    assert response.status_code == 422
    assert _count(world, Complaint) == 0
    # Duplicate check without coordinates is also a 422, never a 500.
    params = {"category_id": world.road_damage.category_id,
              "latitude": BASE_LAT, "longitude": BASE_LNG}
    del params[missing]
    response = client.get(
        "/api/v1/complaints/check-duplicates",
        params=params,
        headers=_headers(world.citizen1),
    )
    assert response.status_code == 422


@pytest.mark.parametrize(
    "overrides",
    [
        {"latitude": 90.0001},
        {"latitude": -90.0001},
        {"longitude": 180.0001},
        {"longitude": -180.0001},
        {"latitude": "nan"},
        {"longitude": "inf"},
        {"latitude": "not-a-number"},
    ],
)
def test_edge_invalid_coordinates_422(client, world, overrides):
    response = _submit(client, world, **overrides)
    assert response.status_code == 422, response.text
    assert _count(world, Complaint) == 0
    # Boundary values themselves are valid coordinates.
    assert _submit(client, world, latitude=90, longitude=180).status_code == 201
    assert _submit(client, world, latitude=-90, longitude=-180).status_code == 201


def test_edge_no_image_422(client, world):
    response = client.post(
        "/api/v1/complaints",
        data=_submit_data(world),
        headers=_headers(world.citizen1),
    )
    assert response.status_code == 422
    # An empty file part (browser with no photo chosen) is also refused.
    response = _submit(
        client, world, files=[("images", ("", b"", "application/octet-stream"))]
    )
    assert response.status_code == 422
    assert _count(world, Complaint) == 0


@pytest.mark.parametrize(
    "filename,content",
    [
        ("photo.jpg", b"plain text wearing a .jpg name"),
        ("photo.jpg", b"\xff\xd8\xff" + b"garbage" * 20),  # truncated JPEG
        ("photo.png", b"\x89PNG\r\n\x1a\n" + b"garbage" * 20),
        ("photo.jpg", b""),
    ],
)
def test_edge_bad_image_422(client, world, filename, content):
    response = _submit(
        client, world, files=[("images", (filename, content, "image/jpeg"))]
    )
    assert response.status_code == 422
    assert _count(world, Complaint) == 0
    assert _count(world, ComplaintImage) == 0


def test_edge_oversized_image_422(client, world, monkeypatch):
    # Shrink the cap to 1 MB so the test stays fast; the default 5 MB cap
    # is covered in test_complaints.py. Same validation path either way.
    monkeypatch.setattr(get_settings(), "max_image_mb", 1)
    noise = Image.frombytes("RGB", (900, 700), os.urandom(900 * 700 * 3))
    buffer = io.BytesIO()
    noise.save(buffer, format="PNG")
    assert len(buffer.getvalue()) > 1024 * 1024
    response = _submit(
        client, world,
        files=[("images", ("huge.png", buffer.getvalue(), "image/png"))],
    )
    assert response.status_code == 422
    assert "at most 1 MB" in response.json()["detail"]
    assert _count(world, Complaint) == 0


@pytest.mark.parametrize(
    "filename,content,content_type",
    [
        ("photo.jpg", _image_bytes("PNG"), "image/jpeg"),   # PNG bytes, .jpg
        ("photo.png", _image_bytes("JPEG"), "image/png"),   # JPEG bytes, .png
        ("photo.webp", _image_bytes("JPEG"), "image/webp"),  # JPEG bytes, .webp
        ("photo.gif", _image_bytes("GIF"), "image/gif"),    # disallowed type
        ("photo.jpg.exe", _image_bytes(), "image/jpeg"),    # double extension
    ],
)
def test_edge_mislabelled_image_422(client, world, filename, content, content_type):
    response = _submit(
        client, world, files=[("images", (filename, content, content_type))]
    )
    assert response.status_code == 422
    assert _count(world, Complaint) == 0


def test_edge_mislabelled_content_type_alone_is_ignored(client, world):
    """Extension + magic bytes are authoritative; a lying Content-Type
    header with matching extension/bytes is accepted (and stored safely
    under a generated name)."""
    response = _submit(
        client, world,
        files=[("images", ("photo.png", _image_bytes("PNG"), "image/jpeg"))],
    )
    assert response.status_code == 201, response.text
    stored = world.db.scalar(select(ComplaintImage))
    assert stored.image_url.endswith(".png")


def test_edge_exif_stripped_from_stored_image(client, world, upload_dir):
    original = _image_bytes(exif=True)
    assert b"SecretCameraMake" in original
    response = _submit(
        client, world,
        files=[("images", ("gps-photo.jpg", original, "image/jpeg"))],
    )
    assert response.status_code == 201, response.text
    stored = world.db.scalar(select(ComplaintImage))
    stored_bytes = (upload_dir / stored.image_url).read_bytes()
    for secret in (b"SecretCameraMake", b"Secret Photographer", b"SecretSoftware"):
        assert secret not in stored_bytes
    with Image.open(io.BytesIO(stored_bytes)) as reopened:
        assert dict(reopened.getexif()) == {}


# --- Duplicate detection ------------------------------------------------------


def test_edge_several_duplicate_candidates_nearest_first(client, world):
    for metres in (49, 10, 35, 20):  # inserted out of order on purpose
        _make_complaint(world, latitude=_north(metres),
                        title=f"Pothole {metres} metres away")
    _make_complaint(world, latitude=_north(80), title="Too far away")
    _make_complaint(world, category=world.garbage, latitude=_north(5),
                    title="Garbage, other category")
    _make_complaint(world, latitude=_north(15), title="Already closed",
                    status=ComplaintStatus.CLOSED)

    response = client.get(
        "/api/v1/complaints/check-duplicates",
        params={
            "category_id": world.road_damage.category_id,
            "latitude": BASE_LAT,
            "longitude": BASE_LNG,
        },
        headers=_headers(world.citizen2),
    )
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert [item["title"] for item in items] == [
        "Pothole 10 metres away",
        "Pothole 20 metres away",
        "Pothole 35 metres away",
        "Pothole 49 metres away",
    ]
    distances = [item["distance_m"] for item in items]
    assert distances == sorted(distances)
    assert all(0 < d <= 50 for d in distances)
    # Candidates never leak the reporter's identity.
    assert "Citizen One" not in response.text
    assert "citizen1@civictrack.test" not in response.text


def test_edge_two_near_simultaneous_reports_same_spot(client, world):
    """Sequential requests moments apart (the advisory check is not a
    lock): the second citizen sees the first report as a candidate and
    links to it; an independent third report still succeeds."""
    first = _submit(client, world)
    assert first.status_code == 201, first.text
    parent_id = first.json()["complaint_id"]
    parent_ref = first.json()["reference"]

    check = client.get(
        "/api/v1/complaints/check-duplicates",
        params={
            "category_id": world.road_damage.category_id,
            "latitude": BASE_LAT,
            "longitude": BASE_LNG,
        },
        headers=_headers(world.citizen2),
    )
    assert [c["reference"] for c in check.json()["items"]] == [parent_ref]

    second = _submit(client, world, user=world.citizen2,
                     title="Same pothole, second report",
                     link_to_complaint_id=parent_id)
    assert second.status_code == 201, second.text
    assert second.json()["linked_to"]["complaint_id"] == parent_id
    assert _count(world, ComplaintLink) == 1

    # Advisory only: submitting separately at the same spot never blocks.
    third = _submit(client, world, title="Same pothole, independent report")
    assert third.status_code == 201, third.text
    assert _count(world, Complaint) == 3


# --- Routing / assignment guards ----------------------------------------------


def test_edge_no_department_mapped_category_unrouted_review_queue(client, world):
    response = _submit(client, world, category_id=world.unmapped.category_id,
                       title="Mystery issue with no department")
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["department_id"] is None
    assert body["department_name"] is None

    # Admin review queue contains it; officer queues do not.
    queue = client.get(
        "/api/v1/complaints",
        params={"unrouted": "true"},
        headers=_headers(world.admin),
    ).json()["items"]
    assert [item["reference"] for item in queue] == [body["reference"]]
    for officer in (world.officer, world.officer_sanitation):
        items = client.get(
            "/api/v1/complaints", headers=_headers(officer)
        ).json()["items"]
        assert body["reference"] not in [item["reference"] for item in items]
        detail = client.get(
            f"/api/v1/complaints/{body['complaint_id']}",
            headers=_headers(officer),
        )
        assert detail.status_code == 404
    # Admins are notified; officers are not.
    assert any(body["reference"] in m for m in _messages(world, world.admin))
    assert _messages(world, world.officer) == []
    assert _messages(world, world.officer_sanitation) == []


def test_edge_inactive_worker_assignment_422(client, world):
    complaint = _make_complaint(world)
    response = client.post(
        f"/api/v1/complaints/{complaint.complaint_id}/assign",
        json={"worker_id": world.worker_inactive.user_id},
        headers=_headers(world.officer),
    )
    assert response.status_code == 422
    world.db.refresh(complaint)
    assert complaint.status is ComplaintStatus.SUBMITTED
    assert _count(world, Assignment) == 0
    # The inactive worker is also absent from the officer's worker list.
    workers = client.get(
        "/api/v1/departments/me/workers", headers=_headers(world.officer)
    ).json()["items"]
    assert world.worker_inactive.user_id not in [w["user_id"] for w in workers]


def test_edge_deactivating_busy_worker_409(client, world):
    complaint = _make_complaint(world, status=ComplaintStatus.IN_PROGRESS)
    _assign_row(world, complaint, world.worker1)
    url = f"/api/v1/admin/users/{world.worker1.user_id}"
    response = client.patch(
        url, json={"is_active": False}, headers=_headers(world.admin)
    )
    assert response.status_code == 409
    world.db.refresh(world.worker1)
    assert world.worker1.is_active is True

    # After reassigning the open work away, deactivation succeeds.
    reassign = client.post(
        f"/api/v1/complaints/{complaint.complaint_id}/assign",
        json={"worker_id": world.worker2.user_id},
        headers=_headers(world.officer),
    )
    assert reassign.status_code == 200, reassign.text
    response = client.patch(
        url, json={"is_active": False}, headers=_headers(world.admin)
    )
    assert response.status_code == 200, response.text
    assert response.json()["is_active"] is False


# --- SLA / reopen / scope -----------------------------------------------------


def test_edge_overdue_more_than_once_after_reopen_second_escalation(client, world):
    complaint = _make_complaint(
        world, status=ComplaintStatus.IN_PROGRESS, deadline_hours=-2
    )
    _assign_row(world, complaint, world.worker1)

    summary = run_sla_check(world.db)
    assert summary["escalated"] == 1
    world.db.refresh(complaint)
    assert complaint.is_overdue is True
    officer_messages = len(_messages(world, world.officer))

    # Resolve (clears escalation/flag), citizen reopens (fresh SLA),
    # then the new period lapses too.
    resolve = client.post(
        f"/api/v1/complaints/{complaint.complaint_id}/resolve",
        data={"resolution_notes": "Filled the pothole and levelled the surface."},
        files=[("images", ("after.jpg", _image_bytes(color=(40, 160, 40)),
                           "image/jpeg"))],
        headers=_headers(world.worker1),
    )
    assert resolve.status_code == 200, resolve.text
    assert resolve.json()["is_overdue"] is False

    reopen = client.post(
        f"/api/v1/complaints/{complaint.complaint_id}/reopen",
        data={"reason": "The pothole has opened up again already."},
        headers=_headers(world.citizen1),
    )
    assert reopen.status_code == 200, reopen.text
    assert reopen.json()["reopen_count"] == 1

    world.db.refresh(complaint)
    complaint.sla_deadline = datetime.now(UTC) - timedelta(hours=1)
    world.db.commit()
    summary = run_sla_check(world.db)
    assert summary["flagged"] == 1
    assert summary["escalated"] == 1

    escalations = list(
        world.db.scalars(
            select(Escalation)
            .where(Escalation.complaint_id == complaint.complaint_id)
            .order_by(Escalation.escalation_id)
        )
    )
    assert len(escalations) == 2
    assert escalations[0].resolved_at is not None   # first period
    assert escalations[1].resolved_at is None       # second period, active
    world.db.refresh(complaint)
    assert complaint.is_overdue is True
    # Officers were notified again for the second escalation.
    assert len(_messages(world, world.officer)) > officer_messages
    assert sum(
        "breached its SLA deadline" in m for m in _messages(world, world.officer)
    ) == 2


@pytest.mark.parametrize(
    "status",
    [
        ComplaintStatus.SUBMITTED,
        ComplaintStatus.ASSIGNED,
        ComplaintStatus.IN_PROGRESS,
        ComplaintStatus.VERIFIED,
        ComplaintStatus.CLOSED,
        ComplaintStatus.REJECTED,
        ComplaintStatus.REOPENED,
    ],
)
def test_edge_reopening_non_resolved_complaint_409(client, world, status):
    complaint = _make_complaint(world, status=status)
    response = client.post(
        f"/api/v1/complaints/{complaint.complaint_id}/reopen",
        data={"reason": "Trying to reopen a non-resolved complaint."},
        headers=_headers(world.citizen1),
    )
    assert response.status_code == 409, response.text
    world.db.refresh(complaint)
    assert complaint.status is status
    assert complaint.reopen_count == 0


def test_edge_reading_another_citizen_complaint_404(client, world):
    response = _submit(client, world)
    assert response.status_code == 201, response.text
    complaint_id = response.json()["complaint_id"]
    image_id = response.json()["images"][0]["image_id"]

    for url in (
        f"/api/v1/complaints/{complaint_id}",
        f"/api/v1/complaints/{complaint_id}/history",
        f"/api/v1/images/{image_id}",
    ):
        other = client.get(url, headers=_headers(world.citizen2))
        assert other.status_code == 404, url
        own = client.get(url, headers=_headers(world.citizen1))
        assert own.status_code == 200, url
    listing = client.get(
        "/api/v1/complaints", headers=_headers(world.citizen2)
    ).json()["items"]
    assert complaint_id not in [item["complaint_id"] for item in listing]


def test_edge_worker_verifying_own_resolution_403(client, world):
    complaint = _make_complaint(world, status=ComplaintStatus.RESOLVED)
    _assign_row(world, complaint, world.worker1)
    for action, kwargs in (
        ("verify", {"json": {"rating": 5}}),
        ("reopen", {"data": {"reason": "Worker trying to reopen own work."}}),
        ("feedback", {"json": {"rating": 5}}),
    ):
        response = client.post(
            f"/api/v1/complaints/{complaint.complaint_id}/{action}",
            headers=_headers(world.worker1),
            **kwargs,
        )
        assert response.status_code == 403, action
    world.db.refresh(complaint)
    assert complaint.status is ComplaintStatus.RESOLVED
    # The owning citizen can still verify normally afterwards.
    response = client.post(
        f"/api/v1/complaints/{complaint.complaint_id}/verify",
        json={"rating": 5},
        headers=_headers(world.citizen1),
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "CLOSED"


def test_edge_failure_during_upload_leaves_no_rows_or_files(
    client, world, upload_dir, monkeypatch
):
    """Second image save explodes mid-submission: the first written file
    is deleted and every table rolls back (extends the notify-failure
    case in test_complaints.py)."""
    import app.routers.complaints as complaints_router

    real_save = complaints_router.save_processed_image
    calls = {"count": 0}

    def flaky_save(complaint_id, processed):
        calls["count"] += 1
        if calls["count"] == 2:
            raise RuntimeError("disk exploded on the second image")
        return real_save(complaint_id, processed)

    monkeypatch.setattr(complaints_router, "save_processed_image", flaky_save)
    world.db.commit()  # setup data committed, as in production
    response = _submit(
        client, world,
        files=[
            ("images", ("one.jpg", _image_bytes(), "image/jpeg")),
            ("images", ("two.jpg", _image_bytes(color=(40, 160, 40)), "image/jpeg")),
        ],
    )
    assert response.status_code == 500
    assert response.json() == {
        "detail": "Could not submit the complaint. Please try again."
    }
    assert "Traceback" not in response.text
    for model in (Complaint, ComplaintImage, StatusHistory, Notification,
                  ComplaintLink, Assignment, Feedback):
        assert _count(world, model) == 0, model.__tablename__
    assert [p for p in upload_dir.rglob("*") if p.is_file()] == []
    # Pre-existing setup data survived the rollback.
    assert _count(world, User) == 8


# --- Simultaneous conflicting transitions -------------------------------------
#
# True concurrency: setup rows are COMMITTED to the test database (the
# rolled-back db_session fixture cannot be shared across transactions),
# then two threads race the real endpoint functions on separate sessions
# released by a barrier. Auth dependencies are bypassed (user objects are
# passed directly, as FastAPI would after authentication); everything
# else -- row locking, status re-checks, transactions -- is production
# code. Committed rows are deleted in a finally block so no other test
# sees them.


def _committed_race_world(db_engine, status, with_assignment=False):
    suffix = uuid.uuid4().hex[:8]
    session = sessionmaker(bind=db_engine, autoflush=False)()
    try:
        dept = Department(department_name=f"Race Department {suffix}")
        session.add(dept)
        session.flush()
        category = ComplaintCategory(
            category_name=f"Race category {suffix}",
            department_id=dept.department_id,
            sla_hours=168,
        )
        session.add(category)
        session.flush()

        def make_user(name, role, department_id=None):
            user = User(
                name=name,
                email=f"{name.lower().replace(' ', '.')}.{suffix}@civictrack.test",
                password_hash=_PASSWORD_HASH,
                role=role,
                department_id=department_id,
            )
            session.add(user)
            session.flush()
            return user

        officer = make_user("Race Officer", UserRole.OFFICER, dept.department_id)
        worker1 = make_user("Race Worker One", UserRole.WORKER, dept.department_id)
        worker2 = make_user("Race Worker Two", UserRole.WORKER, dept.department_id)
        citizen = make_user("Race Citizen", UserRole.CITIZEN)
        complaint = Complaint(
            user_id=citizen.user_id,
            category_id=category.category_id,
            department_id=dept.department_id,
            title="Race condition pothole",
            description="A complaint used for a concurrency race test.",
            latitude=BASE_LAT,
            longitude=BASE_LNG,
            location=make_point(BASE_LAT, BASE_LNG),
            status=status,
            sla_deadline=datetime.now(UTC) + timedelta(hours=168),
            is_overdue=False,
            reopen_count=0,
        )
        session.add(complaint)
        session.flush()
        if with_assignment:
            session.add(Assignment(
                complaint_id=complaint.complaint_id,
                officer_id=officer.user_id,
                worker_id=worker1.user_id,
                is_current=True,
            ))
        session.commit()
        return {
            "complaint_id": complaint.complaint_id,
            "officer_id": officer.user_id,
            "worker1_id": worker1.user_id,
            "worker2_id": worker2.user_id,
            "citizen_id": citizen.user_id,
            "category_id": category.category_id,
            "department_id": dept.department_id,
        }
    finally:
        session.close()


def _cleanup_race_world(db_engine, ids):
    session = sessionmaker(bind=db_engine, autoflush=False)()
    try:
        complaint_id = ids["complaint_id"]
        for model in (Notification, Feedback, Escalation,
                      WorkNote, StatusHistory, Assignment, ComplaintImage):
            session.execute(
                delete(model).where(model.complaint_id == complaint_id)
            )
        session.execute(delete(ComplaintLink).where(
            (ComplaintLink.parent_complaint_id == complaint_id)
            | (ComplaintLink.linked_complaint_id == complaint_id)
        ))
        session.execute(
            delete(Complaint).where(Complaint.complaint_id == complaint_id)
        )
        session.execute(delete(User).where(User.user_id.in_([
            ids["officer_id"], ids["worker1_id"], ids["worker2_id"],
            ids["citizen_id"],
        ])))
        session.execute(delete(ComplaintCategory).where(
            ComplaintCategory.category_id == ids["category_id"]))
        session.execute(delete(Department).where(
            Department.department_id == ids["department_id"]))
        session.commit()
    finally:
        session.close()


def _race(db_engine, actions):
    """Run ``actions`` (name -> fn(session) -> detail) simultaneously.

    Returns {name: ("ok", status_value) | ("http", status_code)}.
    Unexpected exceptions are re-raised in the main thread.
    """
    barrier = threading.Barrier(len(actions))
    results: dict[str, tuple] = {}
    errors: dict[str, BaseException] = {}

    def run(name, action):
        session = sessionmaker(bind=db_engine, autoflush=False)()
        try:
            barrier.wait(timeout=10)
            detail = action(session)
            results[name] = ("ok", detail.status.value)
        except HTTPException as exc:
            results[name] = ("http", exc.status_code)
        except BaseException as exc:  # surfaced below, never swallowed
            errors[name] = exc
        finally:
            session.rollback()
            session.close()

    threads = [
        threading.Thread(target=run, args=(name, action), daemon=True)
        for name, action in actions.items()
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert not any(thread.is_alive() for thread in threads), "race deadlocked"
    if errors:
        raise AssertionError(f"race raised unexpectedly: {errors!r}")
    return results


def _final_state(db_engine, complaint_id):
    session = sessionmaker(bind=db_engine, autoflush=False)()
    try:
        complaint = session.get(Complaint, complaint_id)
        current = session.scalar(
            select(Assignment).where(
                Assignment.complaint_id == complaint_id,
                Assignment.is_current.is_(True),
            )
        )
        history = [
            row.new_status
            for row in session.scalars(
                select(StatusHistory)
                .where(StatusHistory.complaint_id == complaint_id)
                .order_by(StatusHistory.history_id)
            )
        ]
        return (
            complaint.status,
            current.worker_id if current is not None else None,
            history,
        )
    finally:
        session.rollback()
        session.close()


def test_edge_simultaneous_assign_vs_reject_consistent_outcome(db_engine):
    """Assign vs reject raced on two real transactions.

    Honest outcome analysis: the transition table allows
    ASSIGNED -> REJECTED, so if assign wins the row lock first, the
    reject that follows is still legal and also succeeds; if reject
    wins, assign gets 409. Either way the complaint ends REJECTED with
    no current assignment and a legal history -- never corrupted, never
    a 500, and exactly one *final* outcome. (Sequential stale-state 409
    evidence is in test_officer.py.)
    """
    from app.routers.complaints import assign_complaint, reject_complaint
    from app.schemas.complaints import AssignRequest, RejectRequest

    ids = _committed_race_world(db_engine, ComplaintStatus.SUBMITTED)
    try:
        def do_assign(session):
            officer = session.get(User, ids["officer_id"])
            return assign_complaint(
                ids["complaint_id"],
                AssignRequest(worker_id=ids["worker1_id"]),
                officer,
                session,
            )

        def do_reject(session):
            officer = session.get(User, ids["officer_id"])
            return reject_complaint(
                ids["complaint_id"],
                RejectRequest(
                    reason="Outside municipal jurisdiction for this road."
                ),
                officer,
                session,
            )

        results = _race(db_engine, {"assign": do_assign, "reject": do_reject})
        assert results["reject"] == ("ok", "REJECTED")
        assert results["assign"] in (("ok", "ASSIGNED"), ("http", 409))

        status, current, history = _final_state(db_engine, ids["complaint_id"])
        assert status is ComplaintStatus.REJECTED
        assert current is None
        assert history in (
            [ComplaintStatus.REJECTED],
            [ComplaintStatus.ASSIGNED, ComplaintStatus.REJECTED],
        )
    finally:
        _cleanup_race_world(db_engine, ids)


def test_edge_simultaneous_reassign_vs_resolve_exactly_one_succeeds(db_engine):
    """Officer reassign (IN_PROGRESS -> ASSIGNED, worker 2) raced against
    worker 1 resolving (IN_PROGRESS -> RESOLVED): exactly one succeeds.
    The loser gets 409 (reassign after resolve) or 403 (resolve after
    reassign, no longer the current worker) -- the row lock serialises
    them and the loser re-checks under the lock."""
    from app.routers.complaints import assign_complaint, resolve_complaint
    from app.schemas.complaints import AssignRequest

    ids = _committed_race_world(
        db_engine, ComplaintStatus.IN_PROGRESS, with_assignment=True
    )
    try:
        def do_reassign(session):
            officer = session.get(User, ids["officer_id"])
            return assign_complaint(
                ids["complaint_id"],
                AssignRequest(worker_id=ids["worker2_id"]),
                officer,
                session,
            )

        def do_resolve(session):
            worker = session.get(User, ids["worker1_id"])
            upload = UploadFile(
                filename="after.jpg",
                file=io.BytesIO(_image_bytes(color=(40, 160, 40))),
            )
            return asyncio.run(resolve_complaint(
                ids["complaint_id"],
                worker,
                session,
                resolution_notes="Pothole filled and levelled properly.",
                images=[upload],
            ))

        results = _race(
            db_engine, {"reassign": do_reassign, "resolve": do_resolve}
        )
        outcomes = sorted(result[0] for result in results.values())
        assert outcomes == ["http", "ok"], results
        loser = next(r for r in results.values() if r[0] == "http")
        assert loser[1] in (403, 409)

        status, current, history = _final_state(db_engine, ids["complaint_id"])
        assert len(history) == 1  # exactly one transition was recorded
        if results["reassign"][0] == "ok":
            assert status is ComplaintStatus.ASSIGNED
            assert current == ids["worker2_id"]
            assert history == [ComplaintStatus.ASSIGNED]
        else:
            assert status is ComplaintStatus.RESOLVED
            assert current == ids["worker1_id"]
            assert history == [ComplaintStatus.RESOLVED]
    finally:
        _cleanup_race_world(db_engine, ids)


# --- Section 10.7 hardening ---------------------------------------------------


def test_hardening_cors_restricted_to_configured_origins(client):
    allowed = client.get(
        "/api/v1/health", headers={"Origin": "http://localhost:5173"}
    )
    assert allowed.headers.get("access-control-allow-origin") == (
        "http://localhost:5173"
    )
    evil = client.get(
        "/api/v1/health", headers={"Origin": "https://evil.example"}
    )
    assert evil.headers.get("access-control-allow-origin") is None
    # A wildcard in configuration is dropped (credentials are allowed).
    settings = Settings(cors_origins="*,http://localhost:5173")
    assert settings.cors_origin_list == ["http://localhost:5173"]


def test_hardening_pagination_caps(client, world):
    for url, user in (
        ("/api/v1/complaints?page_size=101", world.citizen1),
        ("/api/v1/complaints?page=0", world.citizen1),
        ("/api/v1/notifications?page_size=1000", world.citizen1),
        ("/api/v1/escalations?page_size=101", world.officer),
        ("/api/v1/admin/users?page_size=101", world.admin),
        ("/api/v1/analytics/map?limit=1001", world.officer),
        ("/api/v1/analytics/trend?days=366", world.admin),
    ):
        response = client.get(url, headers=_headers(user))
        assert response.status_code == 422, url
    # The cap itself is allowed.
    ok = client.get(
        "/api/v1/complaints?page_size=100", headers=_headers(world.citizen1)
    )
    assert ok.status_code == 200


def test_hardening_uploads_not_statically_mounted(client, world):
    response = _submit(client, world)
    assert response.status_code == 201, response.text
    image_id = response.json()["images"][0]["image_id"]
    stored = world.db.scalar(select(ComplaintImage))
    # No static route exposes the file by path, with or without auth.
    for url in (f"/uploads/{stored.image_url}", "/uploads",
                f"/api/v1/uploads/{stored.image_url}"):
        assert client.get(url).status_code == 404, url
        assert client.get(
            url, headers=_headers(world.citizen1)
        ).status_code == 404, url
    # The authorised endpoint requires authentication.
    assert client.get(f"/api/v1/images/{image_id}").status_code == 401
    assert client.get(
        f"/api/v1/images/{image_id}", headers=_headers(world.citizen1)
    ).status_code == 200


def test_hardening_validation_errors_do_not_echo_password(client):
    response = client.post(
        "/api/v1/auth/register",
        json={
            "name": "Test User",
            "email": "not-an-email",
            "password": "ZxqwSecret",
        },
    )
    assert response.status_code == 422
    assert "ZxqwSecret" not in response.text
    assert "not-an-email" not in response.text
    for error in response.json()["detail"]:
        assert set(error.keys()) <= {"type", "loc", "msg"}


def test_hardening_unhandled_error_no_stack_trace(client):
    from fastapi.testclient import TestClient

    from app.main import app

    if not any(
        getattr(route, "path", None) == "/api/v1/test-only/boom"
        for route in app.routes
    ):

        @app.get("/api/v1/test-only/boom")
        def _boom():
            raise RuntimeError("secret internal failure detail")

    quiet_client = TestClient(app, raise_server_exceptions=False)
    response = quiet_client.get("/api/v1/test-only/boom")
    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}
    assert "Traceback" not in response.text
    assert "secret internal failure" not in response.text
    assert "test_edge_cases" not in response.text
