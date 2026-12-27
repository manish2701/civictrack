"""Step 3 tests: workflow engine, duplicate detection, submission, scope.

Covers the plan's Step 3 test list: every allowed transition and several
disallowed ones, SLA/reference rules, PostGIS duplicate distances, linking
behaviour, upload validation + EXIF stripping, transactional cleanup on
forced failure, and role/scope enforcement on every new endpoint.
"""

import io
import os
import re
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from PIL import Image
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.security import create_access_token, hash_password
from app.models import (
    Assignment,
    AuditLog,
    Complaint,
    ComplaintCategory,
    ComplaintImage,
    ComplaintLink,
    ComplaintStatus,
    Department,
    Escalation,
    ImageType,
    Notification,
    StatusHistory,
    User,
    UserRole,
)
from app.services.geo import find_duplicates, haversine_m, make_point
from app.services.workflow import ALLOWED_TRANSITIONS, change_status

BASE_LAT, BASE_LNG = 27.7172, 85.3240
_PASSWORD_HASH = hash_password("Demo@1234")


@pytest.fixture(autouse=True)
def upload_dir(tmp_path, monkeypatch):
    """Point uploads at a per-test temp dir (settings are read per call)."""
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
    """Two departments, mapped/unmapped/inactive categories, one user per role."""
    roads = Department(department_name="Roads and Public Works")
    sanitation = Department(department_name="Sanitation")
    inactive_dept = Department(department_name="Defunct Department", is_active=False)
    db_session.add_all([roads, sanitation, inactive_dept])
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
    inactive_category = ComplaintCategory(
        category_name="Retired category",
        department_id=roads.department_id,
        sla_hours=24,
        is_active=False,
    )
    db_session.add_all([road_damage, garbage, unmapped, inactive_category])
    db_session.flush()

    return SimpleNamespace(
        db=db_session,
        roads=roads,
        sanitation=sanitation,
        inactive_dept=inactive_dept,
        road_damage=road_damage,
        garbage=garbage,
        unmapped=unmapped,
        inactive_category=inactive_category,
        admin=_user(db_session, "Admin", "admin@civictrack.test", UserRole.ADMIN),
        officer_roads=_user(
            db_session,
            "Roads Officer",
            "officer.roads@civictrack.test",
            UserRole.OFFICER,
            roads.department_id,
        ),
        officer_sanitation=_user(
            db_session,
            "Sanitation Officer",
            "officer.sanitation@civictrack.test",
            UserRole.OFFICER,
            sanitation.department_id,
        ),
        worker_roads=_user(
            db_session,
            "Roads Worker",
            "worker.roads1@civictrack.test",
            UserRole.WORKER,
            roads.department_id,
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


def _north(metres: float) -> float:
    """Latitude roughly ``metres`` north of the base pin."""
    return BASE_LAT + metres / 111_320.0


def _make_complaint(
    world,
    *,
    owner=None,
    category=None,
    status=ComplaintStatus.SUBMITTED,
    latitude=BASE_LAT,
    longitude=BASE_LNG,
    title="Large pothole near the junction",
    is_overdue=False,
    with_image=False,
):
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
        sla_deadline=datetime.now(UTC) + timedelta(hours=category.sla_hours),
        is_overdue=is_overdue,
        reopen_count=0,
    )
    world.db.add(complaint)
    world.db.flush()
    if with_image:
        world.db.add(
            ComplaintImage(
                complaint_id=complaint.complaint_id,
                image_url=f"{complaint.complaint_id}/seeded.jpg",
                image_type=ImageType.BEFORE,
                uploaded_by=complaint.user_id,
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


def _image_bytes(fmt="JPEG", size=(64, 48), color=(200, 40, 40), exif=False):
    image = Image.new("RGB", size, color)
    buffer = io.BytesIO()
    if exif and fmt == "JPEG":
        exif_data = Image.Exif()
        exif_data[271] = "SecretCameraMake"  # Make
        exif_data[315] = "Secret Photographer"  # Artist
        image.save(buffer, format=fmt, exif=exif_data.tobytes())
    else:
        image.save(buffer, format=fmt)
    return buffer.getvalue()


def _submit(client, world, user=None, files=None, **overrides):
    data = {
        "title": "Broken streetlight on main road",
        "description": "The streetlight has been off for three nights now.",
        "category_id": str(world.road_damage.category_id),
        "latitude": str(BASE_LAT),
        "longitude": str(BASE_LNG),
        "address_landmark": "Opposite the pharmacy",
    }
    data.update({key: str(value) for key, value in overrides.items()})
    if files is None:
        files = [("images", ("photo.jpg", _image_bytes(), "image/jpeg"))]
    return client.post(
        "/api/v1/complaints",
        data=data,
        files=files,
        headers=_headers(user or world.citizen1),
    )


# --- Workflow engine ---------------------------------------------------------

ALLOWED = [
    (ComplaintStatus.SUBMITTED, ComplaintStatus.ASSIGNED),
    (ComplaintStatus.SUBMITTED, ComplaintStatus.REJECTED),
    (ComplaintStatus.ASSIGNED, ComplaintStatus.IN_PROGRESS),
    (ComplaintStatus.ASSIGNED, ComplaintStatus.ASSIGNED),
    (ComplaintStatus.ASSIGNED, ComplaintStatus.REJECTED),
    (ComplaintStatus.IN_PROGRESS, ComplaintStatus.ASSIGNED),
    (ComplaintStatus.IN_PROGRESS, ComplaintStatus.RESOLVED),
    (ComplaintStatus.RESOLVED, ComplaintStatus.VERIFIED),
    (ComplaintStatus.RESOLVED, ComplaintStatus.REOPENED),
    (ComplaintStatus.VERIFIED, ComplaintStatus.CLOSED),
    (ComplaintStatus.REOPENED, ComplaintStatus.ASSIGNED),
    (ComplaintStatus.REOPENED, ComplaintStatus.REJECTED),
]

DISALLOWED = [
    (ComplaintStatus.SUBMITTED, ComplaintStatus.IN_PROGRESS),
    (ComplaintStatus.SUBMITTED, ComplaintStatus.RESOLVED),
    (ComplaintStatus.SUBMITTED, ComplaintStatus.VERIFIED),
    (ComplaintStatus.SUBMITTED, ComplaintStatus.CLOSED),
    (ComplaintStatus.SUBMITTED, ComplaintStatus.REOPENED),
    (ComplaintStatus.ASSIGNED, ComplaintStatus.RESOLVED),
    (ComplaintStatus.ASSIGNED, ComplaintStatus.VERIFIED),
    (ComplaintStatus.ASSIGNED, ComplaintStatus.CLOSED),
    (ComplaintStatus.IN_PROGRESS, ComplaintStatus.REJECTED),
    (ComplaintStatus.IN_PROGRESS, ComplaintStatus.VERIFIED),
    (ComplaintStatus.IN_PROGRESS, ComplaintStatus.CLOSED),
    (ComplaintStatus.RESOLVED, ComplaintStatus.ASSIGNED),
    (ComplaintStatus.RESOLVED, ComplaintStatus.IN_PROGRESS),
    (ComplaintStatus.RESOLVED, ComplaintStatus.CLOSED),
    (ComplaintStatus.VERIFIED, ComplaintStatus.REOPENED),
    (ComplaintStatus.VERIFIED, ComplaintStatus.RESOLVED),
    (ComplaintStatus.CLOSED, ComplaintStatus.REOPENED),
    (ComplaintStatus.CLOSED, ComplaintStatus.ASSIGNED),
    (ComplaintStatus.REJECTED, ComplaintStatus.SUBMITTED),
    (ComplaintStatus.REJECTED, ComplaintStatus.ASSIGNED),
    (ComplaintStatus.REOPENED, ComplaintStatus.IN_PROGRESS),
    (ComplaintStatus.REOPENED, ComplaintStatus.RESOLVED),
]


def test_allowed_transitions_table_matches_section_6():
    assert {(src, dst) for src, dsts in ALLOWED_TRANSITIONS.items() for dst in dsts} == set(
        ALLOWED
    )
    assert ALLOWED_TRANSITIONS[ComplaintStatus.CLOSED] == frozenset()
    assert ALLOWED_TRANSITIONS[ComplaintStatus.REJECTED] == frozenset()


@pytest.mark.parametrize(("old_status", "new_status"), ALLOWED)
def test_every_allowed_transition(world, old_status, new_status):
    complaint = _make_complaint(world, status=old_status)
    result = change_status(
        world.db, complaint, new_status, user=world.officer_roads, remarks="moving on"
    )
    assert result.status is new_status
    history = list(
        world.db.scalars(
            select(StatusHistory).where(
                StatusHistory.complaint_id == complaint.complaint_id
            )
        )
    )
    assert len(history) == 1
    assert history[0].old_status is old_status
    assert history[0].new_status is new_status
    assert history[0].updated_by == world.officer_roads.user_id
    assert history[0].remarks == "moving on"


@pytest.mark.parametrize(("old_status", "new_status"), DISALLOWED)
def test_disallowed_transitions_return_409(world, old_status, new_status):
    complaint = _make_complaint(world, status=old_status)
    with pytest.raises(HTTPException) as excinfo:
        change_status(world.db, complaint, new_status, user=world.officer_roads)
    assert excinfo.value.status_code == 409
    world.db.refresh(complaint)
    assert complaint.status is old_status
    count = world.db.scalar(
        select(func.count())
        .select_from(StatusHistory)
        .where(StatusHistory.complaint_id == complaint.complaint_id)
    )
    assert count == 0


def test_reopen_resets_sla_overdue_and_counts(world):
    complaint = _make_complaint(world, status=ComplaintStatus.RESOLVED, is_overdue=True)
    complaint.sla_deadline = datetime.now(UTC) - timedelta(hours=5)
    world.db.flush()
    before = datetime.now(UTC)
    change_status(world.db, complaint, ComplaintStatus.REOPENED, user=world.citizen1)
    after = datetime.now(UTC)
    assert complaint.is_overdue is False
    assert complaint.reopen_count == 1
    expected = timedelta(hours=world.road_damage.sla_hours)
    assert before + expected <= complaint.sla_deadline <= after + expected


def test_resolve_clears_overdue_and_resolves_escalation(world):
    complaint = _make_complaint(
        world, status=ComplaintStatus.IN_PROGRESS, is_overdue=True
    )
    escalation = Escalation(complaint_id=complaint.complaint_id, reason="SLA breached")
    world.db.add(escalation)
    world.db.flush()
    change_status(world.db, complaint, ComplaintStatus.RESOLVED, user=world.worker_roads)
    assert complaint.is_overdue is False
    assert escalation.resolved_at is not None
    assert escalation.resolved_by == world.worker_roads.user_id


def test_reject_resolves_escalation(world):
    complaint = _make_complaint(world, status=ComplaintStatus.SUBMITTED, is_overdue=True)
    escalation = Escalation(complaint_id=complaint.complaint_id, reason="SLA breached")
    world.db.add(escalation)
    world.db.flush()
    change_status(world.db, complaint, ComplaintStatus.REJECTED, user=world.officer_roads)
    assert complaint.is_overdue is False
    assert escalation.resolved_at is not None


def test_parent_status_change_notifies_linked_owner(world):
    parent = _make_complaint(world, owner=world.citizen1)
    child = _make_complaint(world, owner=world.citizen2, title="Same pothole, my photo")
    _link(world, parent, child)
    change_status(world.db, parent, ComplaintStatus.ASSIGNED, user=world.officer_roads)
    notifications = _notifications_for(world, world.citizen2)
    assert len(notifications) == 1
    assert parent.reference in notifications[0].message
    assert child.reference in notifications[0].message
    assert notifications[0].complaint_id == child.complaint_id
    assert child.status is ComplaintStatus.SUBMITTED


def test_parent_resolved_moves_linked_child_and_notifies(world):
    parent = _make_complaint(world, owner=world.citizen1, status=ComplaintStatus.IN_PROGRESS)
    child = _make_complaint(world, owner=world.citizen2, title="Same pothole again")
    _link(world, parent, child)
    change_status(world.db, parent, ComplaintStatus.RESOLVED, user=world.worker_roads)
    world.db.refresh(child)
    assert child.status is ComplaintStatus.RESOLVED
    child_history = list(
        world.db.scalars(
            select(StatusHistory).where(StatusHistory.complaint_id == child.complaint_id)
        )
    )
    assert len(child_history) == 1
    assert child_history[0].old_status is ComplaintStatus.SUBMITTED
    assert child_history[0].new_status is ComplaintStatus.RESOLVED
    assert child_history[0].updated_by is None  # system transition
    assert parent.reference in child_history[0].remarks
    notifications = _notifications_for(world, world.citizen2)
    assert len(notifications) == 1
    assert child.reference in notifications[0].message


def test_parent_rejected_frees_linked_child(world):
    parent = _make_complaint(world, owner=world.citizen1, status=ComplaintStatus.ASSIGNED)
    child = _make_complaint(
        world, owner=world.citizen2, status=ComplaintStatus.REOPENED, is_overdue=True
    )
    child.sla_deadline = datetime.now(UTC) - timedelta(hours=1)
    world.db.flush()
    _link(world, parent, child)
    before = datetime.now(UTC)
    change_status(
        world.db, parent, ComplaintStatus.REJECTED, user=world.officer_roads,
        remarks="Not a municipal road",
    )
    world.db.refresh(child)
    assert child.status is ComplaintStatus.SUBMITTED
    assert child.is_overdue is False
    assert child.sla_deadline >= before + timedelta(hours=world.road_damage.sla_hours)
    links = world.db.scalar(select(func.count()).select_from(ComplaintLink))
    assert links == 0
    child_history = list(
        world.db.scalars(
            select(StatusHistory).where(StatusHistory.complaint_id == child.complaint_id)
        )
    )
    assert len(child_history) == 1
    assert child_history[0].old_status is ComplaintStatus.REOPENED
    assert child_history[0].new_status is ComplaintStatus.SUBMITTED
    notifications = _notifications_for(world, world.citizen2)
    assert len(notifications) == 1
    assert child.reference in notifications[0].message


def test_reopening_linked_child_unlinks_it(world):
    parent = _make_complaint(world, owner=world.citizen1, status=ComplaintStatus.RESOLVED)
    child = _make_complaint(world, owner=world.citizen2, status=ComplaintStatus.RESOLVED)
    _link(world, parent, child)
    change_status(
        world.db, child, ComplaintStatus.REOPENED, user=world.citizen2,
        remarks="Still broken",
    )
    assert world.db.scalar(select(func.count()).select_from(ComplaintLink)) == 0
    assert child.reopen_count == 1
    history = world.db.scalar(
        select(StatusHistory).where(StatusHistory.complaint_id == child.complaint_id)
    )
    assert "Still broken" in history.remarks
    assert parent.reference in history.remarks


def test_reference_format():
    assert Complaint(complaint_id=42).reference == "CT-000042"
    assert Complaint(complaint_id=1234567).reference == "CT-1234567"


# --- Duplicate detection -----------------------------------------------------


def _check_duplicates(client, world, user=None, **params):
    query = {
        "category_id": world.road_damage.category_id,
        "latitude": BASE_LAT,
        "longitude": BASE_LNG,
    }
    query.update(params)
    return client.get(
        "/api/v1/complaints/check-duplicates",
        params=query,
        headers=_headers(user or world.citizen1),
    )


def test_duplicates_at_30m_and_49m_returned_80m_not(world):
    near = _make_complaint(world, latitude=_north(30), title="Thirty metres away")
    edge = _make_complaint(world, latitude=_north(49), title="Forty-nine metres away")
    _make_complaint(world, latitude=_north(80), title="Eighty metres away")
    results = find_duplicates(world.db, world.road_damage.category_id, BASE_LAT, BASE_LNG)
    assert [complaint.complaint_id for complaint, _ in results] == [
        near.complaint_id,
        edge.complaint_id,
    ]
    assert results[0][1] == pytest.approx(30, abs=2)
    assert results[1][1] == pytest.approx(49, abs=2)


def test_duplicates_exclude_other_category_and_closed_states(world):
    _make_complaint(world, category=world.garbage, latitude=_north(10))
    for closed_status in (
        ComplaintStatus.CLOSED,
        ComplaintStatus.RESOLVED,
        ComplaintStatus.REJECTED,
        ComplaintStatus.VERIFIED,
    ):
        _make_complaint(world, status=closed_status, latitude=_north(10))
    open_one = _make_complaint(
        world, status=ComplaintStatus.REOPENED, latitude=_north(10)
    )
    results = find_duplicates(world.db, world.road_damage.category_id, BASE_LAT, BASE_LNG)
    assert [complaint.complaint_id for complaint, _ in results] == [open_one.complaint_id]


def test_duplicates_nearest_first_and_exclude_following_child(world):
    far = _make_complaint(world, latitude=_north(45), title="Farther parent")
    near = _make_complaint(world, latitude=_north(15), title="Nearer parent")
    child = _make_complaint(
        world, owner=world.citizen2, latitude=_north(5), title="Following child"
    )
    _link(world, near, child)
    results = find_duplicates(world.db, world.road_damage.category_id, BASE_LAT, BASE_LNG)
    assert [complaint.complaint_id for complaint, _ in results] == [
        near.complaint_id,
        far.complaint_id,
    ]


def test_postgis_distance_agrees_with_haversine(world):
    target_lat, target_lng = _north(37), BASE_LNG + 0.0002
    _make_complaint(world, latitude=target_lat, longitude=target_lng)
    results = find_duplicates(world.db, world.road_damage.category_id, BASE_LAT, BASE_LNG)
    assert len(results) == 1
    expected = haversine_m(BASE_LAT, BASE_LNG, target_lat, target_lng)
    assert abs(results[0][1] - expected) < 1.0


def test_check_duplicates_endpoint_shape_and_thumbnail(client, world):
    parent = _make_complaint(world, latitude=_north(20), with_image=True)
    response = _check_duplicates(client, world)
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["page"] == 1
    assert body["page_size"] == 1
    item = body["items"][0]
    assert set(item) == {
        "complaint_id",
        "reference",
        "title",
        "status",
        "category_id",
        "category_name",
        "latitude",
        "longitude",
        "distance_m",
        "created_at",
        "thumbnail_image_id",
    }
    assert item["complaint_id"] == parent.complaint_id
    assert item["reference"] == parent.reference
    assert item["latitude"] == pytest.approx(parent.latitude)
    assert item["longitude"] == pytest.approx(parent.longitude)
    assert isinstance(item["distance_m"], int)
    assert item["distance_m"] == pytest.approx(20, abs=2)
    image = world.db.scalar(select(ComplaintImage))
    assert item["thumbnail_image_id"] == image.image_id
    # Reporter privacy: no name/email/phone anywhere in the payload.
    assert "citizen1@civictrack.test" not in response.text
    assert "Citizen One" not in response.text


def test_check_duplicates_is_citizen_only(client, world):
    for user in (world.officer_roads, world.admin, world.worker_roads):
        assert _check_duplicates(client, world, user=user).status_code == 403
    unauthenticated = client.get(
        "/api/v1/complaints/check-duplicates",
        params={
            "category_id": world.road_damage.category_id,
            "latitude": BASE_LAT,
            "longitude": BASE_LNG,
        },
    )
    assert unauthenticated.status_code == 401


@pytest.mark.parametrize(
    "params",
    [
        {"latitude": 91},
        {"latitude": -90.1},
        {"longitude": 181},
        {"longitude": -180.5},
        {"category_id": 999999},
    ],
)
def test_check_duplicates_invalid_input_422(client, world, params):
    assert _check_duplicates(client, world, **params).status_code == 422


def test_check_duplicates_inactive_category_422(client, world):
    response = _check_duplicates(
        client, world, category_id=world.inactive_category.category_id
    )
    assert response.status_code == 422


# --- Categories --------------------------------------------------------------


def test_categories_active_only_any_role(client, world):
    for user in (world.citizen1, world.officer_roads, world.admin, world.worker_roads):
        response = client.get("/api/v1/categories", headers=_headers(user))
        assert response.status_code == 200
        body = response.json()
        names = [item["category_name"] for item in body["items"]]
        assert names == ["Garbage overflow", "Other issue", "Road damage"]
        assert body["total"] == 3
        road = next(i for i in body["items"] if i["category_name"] == "Road damage")
        assert road == {
            "category_id": world.road_damage.category_id,
            "category_name": "Road damage",
            "department_id": world.roads.department_id,
            "department_name": "Roads and Public Works",
            "sla_hours": 168,
            "is_active": True,
        }
        unmapped = next(i for i in body["items"] if i["category_name"] == "Other issue")
        assert unmapped["department_id"] is None
        assert unmapped["department_name"] is None
    assert client.get("/api/v1/categories").status_code == 401


# --- Submission --------------------------------------------------------------


def test_valid_submission_stores_everything(client, world, upload_dir):
    files = [
        ("images", ("holiday-photo.jpg", _image_bytes(exif=True), "image/jpeg")),
        ("images", ("second.png", _image_bytes("PNG"), "image/png")),
    ]
    before = datetime.now(UTC)
    response = _submit(client, world, files=files)
    after = datetime.now(UTC)
    assert response.status_code == 201, response.text
    body = response.json()
    assert re.fullmatch(r"CT-\d{6}", body["reference"])
    assert body["status"] == "SUBMITTED"
    assert body["category_name"] == "Road damage"
    assert body["department_id"] == world.roads.department_id
    assert body["department_name"] == "Roads and Public Works"
    assert body["is_overdue"] is False
    assert body["reopen_count"] == 0
    assert body["linked_to"] is None
    assert body["linked_reports_count"] == 0
    assert body["current_assignment"] is None
    assert len(body["images"]) == 2
    assert all(image["image_type"] == "BEFORE" for image in body["images"])
    assert len(body["timeline"]) == 1
    assert body["timeline"][0]["old_status"] is None
    assert body["timeline"][0]["new_status"] == "SUBMITTED"
    assert body["timeline"][0]["actor_id"] == world.citizen1.user_id
    assert body["timeline"][0]["actor_role"] == "CITIZEN"
    # SLA deadline = submission time + category sla_hours (snapshot).
    sla_deadline = datetime.fromisoformat(body["sla_deadline"])
    assert before + timedelta(hours=168) <= sla_deadline <= after + timedelta(hours=168)
    # No reporter details leak in the representation.
    assert "citizen1@civictrack.test" not in response.text

    complaint = world.db.scalar(select(Complaint))
    assert complaint.complaint_id == body["complaint_id"]
    stored_images = list(world.db.scalars(select(ComplaintImage)))
    assert len(stored_images) == 2
    for stored in stored_images:
        # Generated uuid filename under <complaint_id>/, never the original.
        assert re.fullmatch(
            rf"{complaint.complaint_id}/[0-9a-f]{{32}}\.(jpg|png)", stored.image_url
        )
        assert (upload_dir / stored.image_url).is_file()

    citizen_notes = _notifications_for(world, world.citizen1)
    assert len(citizen_notes) == 1
    assert body["reference"] in citizen_notes[0].message
    officer_notes = _notifications_for(world, world.officer_roads)
    assert len(officer_notes) == 1
    assert body["reference"] in officer_notes[0].message
    assert _notifications_for(world, world.officer_sanitation) == []
    assert _notifications_for(world, world.admin) == []


def test_submission_strips_exif_from_stored_file(client, world, upload_dir):
    original = _image_bytes(exif=True)
    assert b"SecretCameraMake" in original
    response = _submit(
        client, world, files=[("images", ("gps-photo.jpg", original, "image/jpeg"))]
    )
    assert response.status_code == 201
    stored = world.db.scalar(select(ComplaintImage))
    stored_bytes = (upload_dir / stored.image_url).read_bytes()
    assert b"SecretCameraMake" not in stored_bytes
    assert b"Secret Photographer" not in stored_bytes
    with Image.open(io.BytesIO(stored_bytes)) as reopened:
        assert dict(reopened.getexif()) == {}


def test_two_submissions_at_same_spot_both_succeed(client, world):
    first = _submit(client, world)
    second = _submit(client, world, user=world.citizen2)
    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["complaint_id"] != second.json()["complaint_id"]


def test_create_is_citizen_only(client, world):
    for user in (world.officer_roads, world.admin, world.worker_roads):
        assert _submit(client, world, user=user).status_code == 403
    assert world.db.scalar(select(func.count()).select_from(Complaint)) == 0


def test_unmapped_category_null_department_and_admin_notified(client, world):
    response = _submit(client, world, category_id=world.unmapped.category_id)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["department_id"] is None
    assert body["department_name"] is None
    admin_notes = _notifications_for(world, world.admin)
    assert len(admin_notes) == 1
    assert body["reference"] in admin_notes[0].message
    assert _notifications_for(world, world.officer_roads) == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"title": "ab"},
        {"title": "x" * 121},
        {"title": "   "},
        {"description": "too short"},
        {"description": "x" * 2001},
        {"address_landmark": "x" * 256},
        {"latitude": 90.1},
        {"latitude": -91},
        {"longitude": 180.1},
        {"longitude": -181},
        {"category_id": 999999},
    ],
)
def test_submission_validation_422(client, world, overrides):
    response = _submit(client, world, **overrides)
    assert response.status_code == 422
    assert world.db.scalar(select(func.count()).select_from(Complaint)) == 0


def test_submission_inactive_category_422(client, world):
    response = _submit(client, world, category_id=world.inactive_category.category_id)
    assert response.status_code == 422


def test_submission_no_image_422(client, world):
    response = client.post(
        "/api/v1/complaints",
        data={
            "title": "No photo attached here",
            "description": "This submission has no image at all.",
            "category_id": str(world.road_damage.category_id),
            "latitude": str(BASE_LAT),
            "longitude": str(BASE_LNG),
        },
        headers=_headers(world.citizen1),
    )
    assert response.status_code == 422


def test_submission_too_many_images_422(client, world):
    files = [
        ("images", (f"photo{i}.jpg", _image_bytes(), "image/jpeg")) for i in range(6)
    ]
    assert _submit(client, world, files=files).status_code == 422


@pytest.mark.parametrize(
    "filename,content,content_type",
    [
        ("notes.txt", b"plain text, not an image", "text/plain"),
        ("photo.jpg", b"plain text wearing a .jpg name", "image/jpeg"),
        ("photo.jpg", _image_bytes("PNG"), "image/jpeg"),  # PNG bytes, JPEG name
        ("photo.png", _image_bytes("JPEG"), "image/png"),  # JPEG bytes, PNG name
        ("photo.gif", _image_bytes("GIF"), "image/gif"),
        ("photo.jpg", b"", "image/jpeg"),
    ],
)
def test_submission_wrong_image_type_422(client, world, filename, content, content_type):
    response = _submit(client, world, files=[("images", (filename, content, content_type))])
    assert response.status_code == 422
    assert world.db.scalar(select(func.count()).select_from(Complaint)) == 0


def test_submission_oversized_image_422(client, world):
    # Incompressible noise PNG comfortably over the 5 MB cap.
    noise = Image.frombytes("RGB", (1600, 1200), os.urandom(1600 * 1200 * 3))
    buffer = io.BytesIO()
    noise.save(buffer, format="PNG")
    assert len(buffer.getvalue()) > 5 * 1024 * 1024
    response = _submit(
        client, world, files=[("images", ("huge.png", buffer.getvalue(), "image/png"))]
    )
    assert response.status_code == 422
    assert world.db.scalar(select(func.count()).select_from(Complaint)) == 0


def test_submission_webp_and_rgba_png_accepted(client, world):
    rgba = Image.new("RGBA", (32, 32), (10, 20, 30, 128))
    buffer = io.BytesIO()
    rgba.save(buffer, format="PNG")
    files = [
        ("images", ("a.webp", _image_bytes("WEBP"), "image/webp")),
        ("images", ("b.png", buffer.getvalue(), "image/png")),
    ]
    assert _submit(client, world, files=files).status_code == 201


def test_forced_failure_leaves_no_rows_or_files(client, world, upload_dir, monkeypatch):
    import app.routers.complaints as complaints_router

    def explode(*args, **kwargs):
        raise RuntimeError("forced notification failure")

    monkeypatch.setattr(complaints_router, "notify", explode)
    world.db.commit()  # setup data is committed, as it would be in production
    response = _submit(client, world)
    assert response.status_code == 500
    assert response.json() == {
        "detail": "Could not submit the complaint. Please try again."
    }
    assert world.db.scalar(select(func.count()).select_from(Complaint)) == 0
    assert world.db.scalar(select(func.count()).select_from(ComplaintImage)) == 0
    assert world.db.scalar(select(func.count()).select_from(StatusHistory)) == 0
    assert world.db.scalar(select(func.count()).select_from(Notification)) == 0
    assert [path for path in upload_dir.rglob("*") if path.is_file()] == []
    # The rollback undid only the submission, not pre-existing data.
    assert world.db.scalar(select(func.count()).select_from(User)) == 6
    assert world.db.scalar(select(func.count()).select_from(ComplaintCategory)) == 4


# --- Linking via the API -----------------------------------------------------


def test_linking_creates_row_and_hides_child_from_officer_queue(client, world):
    parent = _make_complaint(world, owner=world.citizen1, latitude=_north(10))
    response = _submit(
        client, world, user=world.citizen2, link_to_complaint_id=parent.complaint_id
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["linked_to"] == {
        "complaint_id": parent.complaint_id,
        "reference": parent.reference,
        "status": "SUBMITTED",
    }
    link = world.db.scalar(select(ComplaintLink))
    assert link.parent_complaint_id == parent.complaint_id
    assert link.linked_complaint_id == body["complaint_id"]
    assert link.created_by == world.citizen2.user_id

    # Officer queue: parent visible with a linked count, child excluded.
    officer_list = client.get("/api/v1/complaints", headers=_headers(world.officer_roads))
    assert officer_list.status_code == 200
    items = officer_list.json()["items"]
    assert [item["complaint_id"] for item in items] == [parent.complaint_id]
    assert items[0]["linked_reports_count"] == 1
    assert items[0]["linked_to"] is None

    # The linked citizen still sees their own report, with linked_to set.
    citizen_list = client.get("/api/v1/complaints", headers=_headers(world.citizen2))
    citizen_items = citizen_list.json()["items"]
    assert [item["complaint_id"] for item in citizen_items] == [body["complaint_id"]]
    assert citizen_items[0]["linked_to"]["complaint_id"] == parent.complaint_id

    # Admin sees both.
    admin_list = client.get("/api/v1/complaints", headers=_headers(world.admin))
    assert admin_list.json()["total"] == 2

    # Linked citizen + officers notified about the duplicate link.
    citizen_notes = _notifications_for(world, world.citizen2)
    assert any(parent.reference in note.message for note in citizen_notes)
    officer_notes = _notifications_for(world, world.officer_roads)
    assert any(parent.reference in note.message for note in officer_notes)


@pytest.mark.parametrize(
    "parent_status",
    [ComplaintStatus.CLOSED, ComplaintStatus.RESOLVED, ComplaintStatus.REJECTED],
)
def test_link_to_closed_parent_422(client, world, parent_status):
    parent = _make_complaint(world, status=parent_status)
    response = _submit(
        client, world, user=world.citizen2, link_to_complaint_id=parent.complaint_id
    )
    assert response.status_code == 422
    assert world.db.scalar(select(func.count()).select_from(ComplaintLink)) == 0


def test_link_to_different_category_422(client, world):
    parent = _make_complaint(world, category=world.garbage)
    response = _submit(
        client, world, user=world.citizen2, link_to_complaint_id=parent.complaint_id
    )
    assert response.status_code == 422


def test_link_to_missing_or_following_complaint_422(client, world):
    assert (
        _submit(client, world, link_to_complaint_id=999999).status_code == 422
    )
    parent = _make_complaint(world, owner=world.citizen1)
    child = _make_complaint(world, owner=world.citizen2)
    _link(world, parent, child)
    response = _submit(
        client, world, user=world.citizen1, link_to_complaint_id=child.complaint_id
    )
    assert response.status_code == 422


# --- Lists, scope, detail, history -------------------------------------------


def test_list_scope_per_role(client, world):
    mine = _make_complaint(world, owner=world.citizen1, title="Citizen one road issue")
    _make_complaint(world, owner=world.citizen2, title="Citizen two road issue")
    _make_complaint(
        world, owner=world.citizen2, category=world.garbage, title="Garbage pile"
    )

    citizen = client.get("/api/v1/complaints", headers=_headers(world.citizen1)).json()
    assert [item["complaint_id"] for item in citizen["items"]] == [mine.complaint_id]

    officer = client.get(
        "/api/v1/complaints", headers=_headers(world.officer_roads)
    ).json()
    assert officer["total"] == 2
    assert all(item["department_id"] == world.roads.department_id for item in officer["items"])

    sanitation = client.get(
        "/api/v1/complaints", headers=_headers(world.officer_sanitation)
    ).json()
    assert sanitation["total"] == 1

    admin = client.get("/api/v1/complaints", headers=_headers(world.admin)).json()
    assert admin["total"] == 3

    worker = client.get("/api/v1/complaints", headers=_headers(world.worker_roads)).json()
    assert worker["total"] == 0
    world.db.add(
        Assignment(
            complaint_id=mine.complaint_id,
            officer_id=world.officer_roads.user_id,
            worker_id=world.worker_roads.user_id,
            is_current=False,  # past assignments still grant visibility
        )
    )
    world.db.flush()
    worker = client.get("/api/v1/complaints", headers=_headers(world.worker_roads)).json()
    assert [item["complaint_id"] for item in worker["items"]] == [mine.complaint_id]
    assert client.get("/api/v1/complaints").status_code == 401


def test_list_filters_search_and_pagination(client, world):
    first = _make_complaint(world, title="Pothole Alpha", status=ComplaintStatus.SUBMITTED)
    second = _make_complaint(
        world, title="Pothole Beta", status=ComplaintStatus.ASSIGNED, is_overdue=True
    )
    third = _make_complaint(
        world, title="Garbage Gamma", category=world.garbage,
        status=ComplaintStatus.IN_PROGRESS,
    )
    headers = _headers(world.admin)

    def get(**params):
        response = client.get("/api/v1/complaints", params=params, headers=headers)
        assert response.status_code == 200, response.text
        return response.json()

    # Repeatable status filter.
    body = client.get(
        "/api/v1/complaints?status=SUBMITTED&status=ASSIGNED", headers=headers
    ).json()
    assert {item["complaint_id"] for item in body["items"]} == {
        first.complaint_id,
        second.complaint_id,
    }
    assert get(status="IN_PROGRESS")["total"] == 1
    assert get(category_id=world.garbage.category_id)["items"][0]["complaint_id"] == (
        third.complaint_id
    )
    assert get(is_overdue="true")["items"][0]["complaint_id"] == second.complaint_id
    assert get(is_overdue="false")["total"] == 2
    # Search by title (case-insensitive) and by reference / bare digits.
    assert get(search="pothole")["total"] == 2
    assert get(search=first.reference)["items"][0]["complaint_id"] == first.complaint_id
    assert get(search=str(second.complaint_id))["items"][0]["complaint_id"] == (
        second.complaint_id
    )
    assert get(search="no such thing")["total"] == 0
    # Pagination: newest first, stable envelope.
    page1 = get(page=1, page_size=2)
    assert page1["total"] == 3 and page1["page"] == 1 and page1["page_size"] == 2
    assert [item["complaint_id"] for item in page1["items"]] == [
        third.complaint_id,
        second.complaint_id,
    ]
    page2 = get(page=2, page_size=2)
    assert [item["complaint_id"] for item in page2["items"]] == [first.complaint_id]

    invalid = client.get(
        "/api/v1/complaints", params={"status": "BOGUS"}, headers=headers
    )
    assert invalid.status_code == 422
    too_big = client.get(
        "/api/v1/complaints", params={"page_size": 101}, headers=headers
    )
    assert too_big.status_code == 422


def test_detail_and_history_scope_404s(client, world):
    complaint = _make_complaint(world, owner=world.citizen1, with_image=True)
    world.db.add(
        StatusHistory(
            complaint_id=complaint.complaint_id,
            old_status=None,
            new_status=ComplaintStatus.SUBMITTED,
            updated_by=world.citizen1.user_id,
            remarks="Complaint submitted.",
        )
    )
    world.db.flush()

    detail = client.get(
        f"/api/v1/complaints/{complaint.complaint_id}", headers=_headers(world.citizen1)
    )
    assert detail.status_code == 200
    body = detail.json()
    assert body["reference"] == complaint.reference
    assert len(body["images"]) == 1
    assert body["timeline"][0]["new_status"] == "SUBMITTED"
    assert body["timeline"][0]["actor_name"] == "Citizen One"

    history = client.get(
        f"/api/v1/complaints/{complaint.complaint_id}/history",
        headers=_headers(world.officer_roads),
    )
    assert history.status_code == 200
    assert history.json()["total"] == 1
    assert history.json()["items"][0]["actor_role"] == "CITIZEN"

    # Another citizen and an officer of another department: 404, not 403.
    for user in (world.citizen2, world.officer_sanitation, world.worker_roads):
        assert (
            client.get(
                f"/api/v1/complaints/{complaint.complaint_id}", headers=_headers(user)
            ).status_code
            == 404
        )
        assert (
            client.get(
                f"/api/v1/complaints/{complaint.complaint_id}/history",
                headers=_headers(user),
            ).status_code
            == 404
        )
    assert (
        client.get("/api/v1/complaints/999999", headers=_headers(world.admin)).status_code
        == 404
    )
    assert client.get(f"/api/v1/complaints/{complaint.complaint_id}").status_code == 401


def test_detail_current_assignment_summary(client, world):
    complaint = _make_complaint(world, status=ComplaintStatus.ASSIGNED)
    assignment = Assignment(
        complaint_id=complaint.complaint_id,
        officer_id=world.officer_roads.user_id,
        worker_id=world.worker_roads.user_id,
        is_current=True,
    )
    world.db.add(assignment)
    world.db.flush()
    body = client.get(
        f"/api/v1/complaints/{complaint.complaint_id}", headers=_headers(world.admin)
    ).json()
    assert body["current_assignment"] == {
        "assignment_id": assignment.assignment_id,
        "officer_id": world.officer_roads.user_id,
        "officer_name": "Roads Officer",
        "worker_id": world.worker_roads.user_id,
        "worker_name": "Roads Worker",
        "assigned_at": body["current_assignment"]["assigned_at"],
    }


# --- Images endpoint ---------------------------------------------------------


def test_image_serving_scope_and_auth(client, world, upload_dir):
    response = _submit(client, world)
    assert response.status_code == 201
    image_id = response.json()["images"][0]["image_id"]

    ok = client.get(f"/api/v1/images/{image_id}", headers=_headers(world.citizen1))
    assert ok.status_code == 200
    assert ok.headers["content-type"].startswith("image/jpeg")
    assert ok.content.startswith(b"\xff\xd8\xff")

    officer_ok = client.get(
        f"/api/v1/images/{image_id}", headers=_headers(world.officer_roads)
    )
    assert officer_ok.status_code == 200

    assert client.get(f"/api/v1/images/{image_id}").status_code == 401
    for user in (world.citizen2, world.officer_sanitation, world.worker_roads):
        assert (
            client.get(f"/api/v1/images/{image_id}", headers=_headers(user)).status_code
            == 404
        )
    assert (
        client.get("/api/v1/images/999999", headers=_headers(world.admin)).status_code
        == 404
    )

    # File missing on disk -> 404, no path leaked.
    stored = world.db.scalar(select(ComplaintImage))
    (upload_dir / stored.image_url).unlink()
    missing = client.get(f"/api/v1/images/{image_id}", headers=_headers(world.admin))
    assert missing.status_code == 404
    assert str(upload_dir) not in missing.text


# --- Admin routing -----------------------------------------------------------


def test_unrouted_queue_and_admin_routing(client, world):
    response = _submit(client, world, category_id=world.unmapped.category_id)
    assert response.status_code == 201
    complaint_id = response.json()["complaint_id"]
    reference = response.json()["reference"]

    queue = client.get(
        "/api/v1/complaints",
        params={"unrouted": "true"},
        headers=_headers(world.admin),
    )
    assert queue.status_code == 200
    assert [item["complaint_id"] for item in queue.json()["items"]] == [complaint_id]
    for user in (world.citizen1, world.officer_roads, world.worker_roads):
        forbidden = client.get(
            "/api/v1/complaints", params={"unrouted": "true"}, headers=_headers(user)
        )
        assert forbidden.status_code == 403

    # Non-admins cannot route.
    for user in (world.citizen1, world.officer_roads, world.worker_roads):
        assert (
            client.patch(
                f"/api/v1/complaints/{complaint_id}/department",
                json={"department_id": world.roads.department_id},
                headers=_headers(user),
            ).status_code
            == 403
        )

    routed = client.patch(
        f"/api/v1/complaints/{complaint_id}/department",
        json={"department_id": world.roads.department_id},
        headers=_headers(world.admin),
    )
    assert routed.status_code == 200, routed.text
    assert routed.json()["department_id"] == world.roads.department_id
    assert routed.json()["department_name"] == "Roads and Public Works"
    assert routed.json()["status"] == "SUBMITTED"

    audit = world.db.scalar(select(AuditLog))
    assert audit.action == "complaint.route_department"
    assert audit.entity_type == "complaint"
    assert audit.entity_id == complaint_id
    assert audit.user_id == world.admin.user_id
    assert audit.details["old_department_id"] is None
    assert audit.details["new_department_id"] == world.roads.department_id

    timeline = routed.json()["timeline"]
    routing_rows = [row for row in timeline if row["remarks"] and "Routed to" in row["remarks"]]
    assert len(routing_rows) == 1
    assert routing_rows[0]["old_status"] == routing_rows[0]["new_status"] == "SUBMITTED"
    assert routing_rows[0]["actor_id"] == world.admin.user_id

    officer_notes = _notifications_for(world, world.officer_roads)
    assert len(officer_notes) == 1
    assert reference in officer_notes[0].message

    # Queue is now empty and the officer can see the complaint.
    queue = client.get(
        "/api/v1/complaints",
        params={"unrouted": "true"},
        headers=_headers(world.admin),
    )
    assert queue.json()["total"] == 0
    officer_list = client.get("/api/v1/complaints", headers=_headers(world.officer_roads))
    assert officer_list.json()["total"] == 1


def test_routing_validation(client, world):
    complaint = _make_complaint(world, category=world.unmapped)
    for department_id in (999999, world.inactive_dept.department_id):
        response = client.patch(
            f"/api/v1/complaints/{complaint.complaint_id}/department",
            json={"department_id": department_id},
            headers=_headers(world.admin),
        )
        assert response.status_code == 422
    missing = client.patch(
        "/api/v1/complaints/999999/department",
        json={"department_id": world.roads.department_id},
        headers=_headers(world.admin),
    )
    assert missing.status_code == 404
