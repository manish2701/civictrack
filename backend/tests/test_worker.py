"""Step 5 tests: worker start, progress notes, resolve, merged timeline.

Covers the Step 5 contract: only the currently assigned worker may act
(former assignee 403 but can still view, never-assigned 404, wrong role
403, unauthenticated 401), status guards (409), note/resolution validation
(422), AFTER-photo storage with EXIF stripping, transactional cleanup on
forced failure, linked-child resolution, the merged STATUS/NOTE timeline,
worker privacy (no reporter name/email/phone anywhere), and the
``current_only`` list filter.
"""

import io
import re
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
    ImageType,
    Notification,
    StatusHistory,
    User,
    UserRole,
    WorkNote,
)
from app.services.geo import make_point

BASE_LAT, BASE_LNG = 27.7172, 85.3240
_PASSWORD_HASH = hash_password("Demo@1234")
RESOLUTION = "Pothole filled, compacted, and resurfaced."


@pytest.fixture(autouse=True)
def upload_dir(tmp_path, monkeypatch):
    """Point uploads at a per-test temp dir (settings are read per call)."""
    root = tmp_path / "uploads"
    root.mkdir()
    monkeypatch.setattr(get_settings(), "upload_dir", str(root))
    return root


def _user(db, name, email, role, department_id=None, is_active=True, phone=None):
    user = User(
        name=name,
        email=email,
        password_hash=_PASSWORD_HASH,
        role=role,
        department_id=department_id,
        is_active=is_active,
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
    garbage = ComplaintCategory(
        category_name="Garbage overflow",
        department_id=sanitation.department_id,
        sla_hours=24,
    )
    db_session.add_all([road_damage, garbage])
    db_session.flush()
    return SimpleNamespace(
        db=db_session,
        roads=roads,
        sanitation=sanitation,
        road_damage=road_damage,
        garbage=garbage,
        admin=_user(db_session, "Admin", "admin@civictrack.test", UserRole.ADMIN),
        officer_roads=_user(
            db_session, "Roads Officer", "officer.roads@civictrack.test",
            UserRole.OFFICER, roads.department_id,
        ),
        officer_roads2=_user(
            db_session, "Second Roads Officer", "officer.roads2@civictrack.test",
            UserRole.OFFICER, roads.department_id,
        ),
        officer_roads_inactive=_user(
            db_session, "Inactive Roads Officer", "officer.roads3@civictrack.test",
            UserRole.OFFICER, roads.department_id, is_active=False,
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
            db_session, "Sanitation Worker", "worker.sanitation1@civictrack.test",
            UserRole.WORKER, sanitation.department_id,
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


def _make_complaint(world, *, owner=None, category=None,
                    status=ComplaintStatus.SUBMITTED, title="Large pothole",
                    is_overdue=False):
    category = category or world.road_damage
    complaint = Complaint(
        user_id=(owner or world.citizen1).user_id,
        category_id=category.category_id,
        department_id=category.department_id,
        title=title,
        description="A detailed description of the reported issue.",
        address_landmark="Near the bus stop",
        latitude=BASE_LAT,
        longitude=BASE_LNG,
        location=make_point(BASE_LAT, BASE_LNG),
        status=status,
        sla_deadline=datetime.now(UTC) + timedelta(hours=category.sla_hours),
        is_overdue=is_overdue,
        reopen_count=0,
    )
    world.db.add(complaint)
    world.db.flush()
    return complaint


def _assign_row(world, complaint, worker, officer=None, is_current=True):
    row = Assignment(
        complaint_id=complaint.complaint_id,
        officer_id=(officer or world.officer_roads).user_id,
        worker_id=worker.user_id,
        is_current=is_current,
    )
    world.db.add(row)
    world.db.flush()
    return row


def _assigned(world, status=ComplaintStatus.ASSIGNED, worker=None, **kwargs):
    """Complaint in ``status`` currently assigned to worker_roads1."""
    complaint = _make_complaint(world, status=status, **kwargs)
    _assign_row(world, complaint, worker or world.worker_roads1)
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


def _image_bytes(fmt="JPEG", size=(64, 48), color=(40, 160, 40), exif=False):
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


def _start(client, world, complaint, user=None, **kwargs):
    return client.post(
        f"/api/v1/complaints/{complaint.complaint_id}/start",
        headers=_headers(user or world.worker_roads1),
        **kwargs,
    )


def _note(client, world, complaint, user=None, payload=None):
    return client.post(
        f"/api/v1/complaints/{complaint.complaint_id}/notes",
        json=payload if payload is not None else {"note": "Crew is on site."},
        headers=_headers(user or world.worker_roads1),
    )


def _resolve(client, world, complaint, user=None, notes=RESOLUTION, files=None):
    if files is None:
        files = [("images", ("after.jpg", _image_bytes(), "image/jpeg"))]
    return client.post(
        f"/api/v1/complaints/{complaint.complaint_id}/resolve",
        data={"resolution_notes": notes},
        files=files,
        headers=_headers(user or world.worker_roads1),
    )


# --- Start --------------------------------------------------------------------


def test_start_happy_path_with_note(client, world):
    complaint = _assigned(world)
    response = _start(client, world, complaint, json={"note": "Crew on site."})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "IN_PROGRESS"
    assert body["reporter_name"] is None
    last = body["timeline"][-1]
    assert last["item_type"] == "STATUS"
    assert last["note_id"] is None
    assert last["old_status"] == "ASSIGNED"
    assert last["new_status"] == "IN_PROGRESS"
    assert last["remarks"] == "Work started. Crew on site."
    assert last["actor_id"] == world.worker_roads1.user_id
    assert last["actor_name"] == "Roads Worker One"
    assert last["actor_role"] == "WORKER"

    world.db.refresh(complaint)
    assert complaint.status is ComplaintStatus.IN_PROGRESS
    citizen_notes = _notifications_for(world, world.citizen1)
    assert any(
        complaint.reference in n.message and "started" in n.message
        for n in citizen_notes
    )
    for officer in (world.officer_roads, world.officer_roads2):
        assert any(
            complaint.reference in n.message
            for n in _notifications_for(world, officer)
        )
    # Other department, inactive officer, and admin are not notified.
    assert _notifications_for(world, world.officer_sanitation) == []
    assert _notifications_for(world, world.officer_roads_inactive) == []
    assert _notifications_for(world, world.admin) == []


def test_start_no_body(client, world):
    complaint = _assigned(world)
    response = _start(client, world, complaint)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "IN_PROGRESS"
    assert _history_rows(world, complaint)[-1].remarks == "Work started."


@pytest.mark.parametrize("payload", [{}, {"note": None}, {"note": "   "}])
def test_start_empty_or_blank_note(client, world, payload):
    complaint = _assigned(world)
    response = _start(client, world, complaint, json=payload)
    assert response.status_code == 200, response.text
    assert _history_rows(world, complaint)[-1].remarks == "Work started."


@pytest.mark.parametrize("payload", [{"note": "x" * 501}, {"note": "ok", "extra": 1}])
def test_start_invalid_body_422(client, world, payload):
    complaint = _assigned(world)
    assert _start(client, world, complaint, json=payload).status_code == 422
    world.db.refresh(complaint)
    assert complaint.status is ComplaintStatus.ASSIGNED


@pytest.mark.parametrize(
    "from_status",
    [
        ComplaintStatus.SUBMITTED,
        ComplaintStatus.IN_PROGRESS,
        ComplaintStatus.RESOLVED,
        ComplaintStatus.REOPENED,
        ComplaintStatus.REJECTED,
    ],
)
def test_start_wrong_status_409(client, world, from_status):
    complaint = _assigned(world, status=from_status)
    assert _start(client, world, complaint).status_code == 409
    world.db.refresh(complaint)
    assert complaint.status is from_status


# --- Acting authorization: former / never assigned / wrong role / unauth ------


def test_former_worker_can_view_but_not_act(client, world):
    complaint = _make_complaint(world, status=ComplaintStatus.IN_PROGRESS)
    _assign_row(world, complaint, world.worker_roads1, is_current=False)
    _assign_row(world, complaint, world.worker_roads2, is_current=True)

    detail = client.get(
        f"/api/v1/complaints/{complaint.complaint_id}",
        headers=_headers(world.worker_roads1),
    )
    assert detail.status_code == 200
    assert _start(client, world, complaint).status_code == 403
    assert _note(client, world, complaint).status_code == 403
    assert _resolve(client, world, complaint).status_code == 403
    world.db.refresh(complaint)
    assert complaint.status is ComplaintStatus.IN_PROGRESS
    assert world.db.scalar(select(func.count()).select_from(WorkNote)) == 0


def test_never_assigned_worker_404_on_all_actions(client, world):
    complaint = _assigned(world, status=ComplaintStatus.IN_PROGRESS)
    stranger = world.worker_roads2  # same department, never assigned
    assert _start(client, world, complaint, user=stranger).status_code == 404
    assert _note(client, world, complaint, user=stranger).status_code == 404
    assert _resolve(client, world, complaint, user=stranger).status_code == 404
    assert client.get(
        f"/api/v1/complaints/{complaint.complaint_id}", headers=_headers(stranger)
    ).status_code == 404


@pytest.mark.parametrize("role_attr", ["citizen1", "officer_roads", "admin"])
def test_worker_actions_wrong_role_403(client, world, role_attr):
    complaint = _assigned(world, status=ComplaintStatus.IN_PROGRESS)
    user = getattr(world, role_attr)
    assert _start(client, world, complaint, user=user).status_code == 403
    assert _note(client, world, complaint, user=user).status_code == 403
    assert _resolve(client, world, complaint, user=user).status_code == 403
    world.db.refresh(complaint)
    assert complaint.status is ComplaintStatus.IN_PROGRESS


def test_worker_actions_unauthenticated_401(client, world):
    complaint = _assigned(world, status=ComplaintStatus.IN_PROGRESS)
    base = f"/api/v1/complaints/{complaint.complaint_id}"
    assert client.post(f"{base}/start", json={}).status_code == 401
    assert client.post(f"{base}/notes", json={"note": "Crew on site."}).status_code == 401
    assert client.post(
        f"{base}/resolve",
        data={"resolution_notes": RESOLUTION},
        files=[("images", ("after.jpg", _image_bytes(), "image/jpeg"))],
    ).status_code == 401


# --- Notes --------------------------------------------------------------------


@pytest.mark.parametrize(
    "from_status", [ComplaintStatus.ASSIGNED, ComplaintStatus.IN_PROGRESS]
)
def test_note_happy_path_201_note_item_no_notifications(client, world, from_status):
    complaint = _assigned(world, status=from_status)
    response = _note(
        client, world, complaint, payload={"note": "  Dug up the damaged section.  "}
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["item_type"] == "NOTE"
    assert isinstance(body["note_id"], int)
    assert body["history_id"] is None
    assert body["old_status"] is None
    assert body["new_status"] is None
    assert body["remarks"] == "Dug up the damaged section."  # stripped
    assert body["actor_id"] == world.worker_roads1.user_id
    assert body["actor_name"] == "Roads Worker One"
    assert body["actor_role"] == "WORKER"
    assert body["updated_at"]

    stored = world.db.scalar(select(WorkNote))
    assert stored.note == "Dug up the damaged section."
    assert stored.user_id == world.worker_roads1.user_id
    # Notes send no notifications, to anyone.
    assert world.db.scalar(select(func.count()).select_from(Notification)) == 0


@pytest.mark.parametrize(
    "payload",
    [
        {"note": "ab"},
        {"note": "  a  "},
        {"note": ""},
        {"note": "x" * 1001},
        {"note": "A perfectly fine note.", "extra": 1},
        {},
    ],
)
def test_note_validation_422(client, world, payload):
    complaint = _assigned(world)
    assert _note(client, world, complaint, payload=payload).status_code == 422
    assert world.db.scalar(select(func.count()).select_from(WorkNote)) == 0


@pytest.mark.parametrize(
    "from_status",
    [
        ComplaintStatus.SUBMITTED,
        ComplaintStatus.RESOLVED,
        ComplaintStatus.CLOSED,
        ComplaintStatus.REJECTED,
    ],
)
def test_note_wrong_status_409(client, world, from_status):
    complaint = _assigned(world, status=from_status)
    assert _note(client, world, complaint).status_code == 409


def test_note_visible_in_citizen_and_officer_history(client, world):
    complaint = _assigned(world, status=ComplaintStatus.IN_PROGRESS)
    assert _note(client, world, complaint).status_code == 201
    for viewer in (world.citizen1, world.officer_roads, world.admin):
        response = client.get(
            f"/api/v1/complaints/{complaint.complaint_id}/history",
            headers=_headers(viewer),
        )
        assert response.status_code == 200
        notes = [i for i in response.json()["items"] if i["item_type"] == "NOTE"]
        assert len(notes) == 1
        assert notes[0]["remarks"] == "Crew is on site."
        assert notes[0]["actor_name"] == "Roads Worker One"
    detail = client.get(
        f"/api/v1/complaints/{complaint.complaint_id}",
        headers=_headers(world.citizen1),
    ).json()
    assert [i["item_type"] for i in detail["timeline"]] == ["NOTE"]


# --- Merged timeline ------------------------------------------------------------


def test_merged_timeline_ordering_and_typing(client, world):
    complaint = _assigned(world, status=ComplaintStatus.IN_PROGRESS)
    base = datetime(2026, 12, 20, 10, 0, tzinfo=UTC)

    def history(old, new, actor, at, remarks):
        row = StatusHistory(
            complaint_id=complaint.complaint_id,
            old_status=old,
            new_status=new,
            updated_by=actor.user_id if actor else None,
            remarks=remarks,
            updated_at=at,
        )
        world.db.add(row)
        world.db.flush()
        return row

    def note(at, text):
        row = WorkNote(
            complaint_id=complaint.complaint_id,
            user_id=world.worker_roads1.user_id,
            note=text,
            created_at=at,
        )
        world.db.add(row)
        world.db.flush()
        return row

    created = history(None, ComplaintStatus.SUBMITTED, world.citizen1, base, "Submitted.")
    first_note = note(base + timedelta(hours=1), "First progress note.")
    started = history(
        ComplaintStatus.ASSIGNED, ComplaintStatus.IN_PROGRESS,
        world.worker_roads1, base + timedelta(hours=2), "Work started.",
    )
    # Same timestamp as the status row: STATUS sorts before NOTE on a tie.
    tied_note = note(base + timedelta(hours=2), "Tied progress note.")
    last_note = note(base + timedelta(hours=3), "Last progress note.")

    response = client.get(
        f"/api/v1/complaints/{complaint.complaint_id}/history",
        headers=_headers(world.citizen1),
    )
    assert response.status_code == 200
    items = response.json()["items"]
    assert [(i["item_type"], i["history_id"], i["note_id"]) for i in items] == [
        ("STATUS", created.history_id, None),
        ("NOTE", None, first_note.note_id),
        ("STATUS", started.history_id, None),
        ("NOTE", None, tied_note.note_id),
        ("NOTE", None, last_note.note_id),
    ]
    assert items[0]["new_status"] == "SUBMITTED"
    assert items[0]["actor_name"] == "Citizen One"
    assert items[1]["new_status"] is None and items[1]["old_status"] is None
    assert items[1]["remarks"] == "First progress note."
    assert items[2]["old_status"] == "ASSIGNED"
    assert items[2]["new_status"] == "IN_PROGRESS"

    # Detail timeline is the same merged list.
    detail = client.get(
        f"/api/v1/complaints/{complaint.complaint_id}",
        headers=_headers(world.citizen1),
    ).json()
    assert detail["timeline"] == items


# --- Resolve --------------------------------------------------------------------


def test_resolve_happy_path(client, world, upload_dir):
    complaint = _assigned(
        world, status=ComplaintStatus.IN_PROGRESS, is_overdue=True
    )
    files = [
        ("images", ("after-photo.jpg", _image_bytes(exif=True), "image/jpeg")),
        ("images", ("after2.png", _image_bytes("PNG"), "image/png")),
    ]
    response = _resolve(client, world, complaint, files=files)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "RESOLVED"
    assert body["is_overdue"] is False  # cleared by the workflow hook
    assert body["reporter_name"] is None
    after = [i for i in body["images"] if i["image_type"] == "AFTER"]
    assert len(after) == 2
    assert all(i["uploaded_by"] == world.worker_roads1.user_id for i in after)
    last = body["timeline"][-1]
    assert last["item_type"] == "STATUS"
    assert last["old_status"] == "IN_PROGRESS"
    assert last["new_status"] == "RESOLVED"
    assert last["remarks"] == RESOLUTION

    stored = list(
        world.db.scalars(
            select(ComplaintImage).where(
                ComplaintImage.image_type == ImageType.AFTER
            )
        )
    )
    assert len(stored) == 2
    for image in stored:
        assert re.fullmatch(
            rf"{complaint.complaint_id}/[0-9a-f]{{32}}\.(jpg|png)", image.image_url
        )
        assert (upload_dir / image.image_url).is_file()
    jpeg = next(i for i in stored if i.image_url.endswith(".jpg"))
    stored_bytes = (upload_dir / jpeg.image_url).read_bytes()
    assert b"SecretCameraMake" not in stored_bytes  # EXIF stripped
    with Image.open(io.BytesIO(stored_bytes)) as reopened:
        assert dict(reopened.getexif()) == {}

    world.db.refresh(complaint)
    assert complaint.status is ComplaintStatus.RESOLVED
    assert complaint.is_overdue is False
    citizen_notes = _notifications_for(world, world.citizen1)
    assert any(
        complaint.reference in n.message
        and "resolved" in n.message
        and "please verify" in n.message
        for n in citizen_notes
    )
    for officer in (world.officer_roads, world.officer_roads2):
        assert any(
            complaint.reference in n.message and "resolved" in n.message
            for n in _notifications_for(world, officer)
        )
    assert _notifications_for(world, world.officer_sanitation) == []
    assert _notifications_for(world, world.officer_roads_inactive) == []


def test_resolve_no_image_422(client, world):
    complaint = _assigned(world, status=ComplaintStatus.IN_PROGRESS)
    response = client.post(
        f"/api/v1/complaints/{complaint.complaint_id}/resolve",
        data={"resolution_notes": RESOLUTION},
        headers=_headers(world.worker_roads1),
    )
    assert response.status_code == 422
    world.db.refresh(complaint)
    assert complaint.status is ComplaintStatus.IN_PROGRESS


def test_resolve_too_many_images_422(client, world):
    complaint = _assigned(world, status=ComplaintStatus.IN_PROGRESS)
    files = [
        ("images", (f"after{i}.jpg", _image_bytes(), "image/jpeg")) for i in range(6)
    ]
    assert _resolve(client, world, complaint, files=files).status_code == 422
    world.db.refresh(complaint)
    assert complaint.status is ComplaintStatus.IN_PROGRESS
    assert world.db.scalar(select(func.count()).select_from(ComplaintImage)) == 0


@pytest.mark.parametrize(
    "filename,content,content_type",
    [
        ("after.jpg", b"this is not an image at all", "image/jpeg"),
        ("after.txt", _image_bytes(), "text/plain"),
        ("after.jpg", _image_bytes("PNG"), "image/jpeg"),  # content/extension mismatch
    ],
)
def test_resolve_invalid_image_422(client, world, filename, content, content_type):
    complaint = _assigned(world, status=ComplaintStatus.IN_PROGRESS)
    files = [("images", (filename, content, content_type))]
    assert _resolve(client, world, complaint, files=files).status_code == 422
    world.db.refresh(complaint)
    assert complaint.status is ComplaintStatus.IN_PROGRESS
    assert world.db.scalar(select(func.count()).select_from(ComplaintImage)) == 0


@pytest.mark.parametrize("notes", ["", "  fixed  ", "x" * 2001])
def test_resolve_invalid_notes_422(client, world, notes):
    complaint = _assigned(world, status=ComplaintStatus.IN_PROGRESS)
    assert _resolve(client, world, complaint, notes=notes).status_code == 422
    world.db.refresh(complaint)
    assert complaint.status is ComplaintStatus.IN_PROGRESS
    assert world.db.scalar(select(func.count()).select_from(ComplaintImage)) == 0


@pytest.mark.parametrize(
    "from_status",
    [
        ComplaintStatus.ASSIGNED,
        ComplaintStatus.SUBMITTED,
        ComplaintStatus.RESOLVED,
        ComplaintStatus.REJECTED,
    ],
)
def test_resolve_wrong_status_409(client, world, from_status):
    complaint = _assigned(world, status=from_status)
    assert _resolve(client, world, complaint).status_code == 409
    world.db.refresh(complaint)
    assert complaint.status is from_status
    assert world.db.scalar(select(func.count()).select_from(ComplaintImage)) == 0


def test_resolve_forced_failure_rolls_back_rows_and_files(
    client, world, upload_dir, monkeypatch
):
    import app.routers.complaints as complaints_router

    complaint = _assigned(world, status=ComplaintStatus.IN_PROGRESS)

    def explode(*args, **kwargs):
        raise RuntimeError("forced workflow failure after files were written")

    monkeypatch.setattr(complaints_router, "change_status", explode)
    world.db.commit()  # setup data is committed, as it would be in production
    response = _resolve(client, world, complaint)
    assert response.status_code == 500
    assert response.json() == {
        "detail": "Could not resolve the complaint. Please try again."
    }
    world.db.refresh(complaint)
    assert complaint.status is ComplaintStatus.IN_PROGRESS
    assert world.db.scalar(select(func.count()).select_from(ComplaintImage)) == 0
    assert world.db.scalar(select(func.count()).select_from(StatusHistory)) == 0
    assert world.db.scalar(select(func.count()).select_from(Notification)) == 0
    assert [p for p in upload_dir.rglob("*") if p.is_file()] == []


def test_resolve_save_failure_midway_cleans_written_files(
    client, world, upload_dir, monkeypatch
):
    import app.routers.complaints as complaints_router

    complaint = _assigned(world, status=ComplaintStatus.IN_PROGRESS)
    real_save = complaints_router.save_processed_image
    calls = {"count": 0}

    def flaky_save(complaint_id, processed):
        calls["count"] += 1
        if calls["count"] == 2:
            raise OSError("forced disk failure")
        return real_save(complaint_id, processed)

    monkeypatch.setattr(complaints_router, "save_processed_image", flaky_save)
    world.db.commit()
    files = [
        ("images", ("a.jpg", _image_bytes(), "image/jpeg")),
        ("images", ("b.jpg", _image_bytes(), "image/jpeg")),
    ]
    response = _resolve(client, world, complaint, files=files)
    assert response.status_code == 500
    world.db.refresh(complaint)
    assert complaint.status is ComplaintStatus.IN_PROGRESS
    assert world.db.scalar(select(func.count()).select_from(ComplaintImage)) == 0
    assert [p for p in upload_dir.rglob("*") if p.is_file()] == []


def test_resolving_parent_resolves_linked_child_and_notifies_owner(client, world):
    parent = _assigned(
        world, status=ComplaintStatus.IN_PROGRESS, title="Parent pothole"
    )
    child = _make_complaint(world, owner=world.citizen2, title="Same pothole")
    _link(world, parent, child)

    assert _resolve(client, world, parent).status_code == 200

    world.db.refresh(child)
    assert child.status is ComplaintStatus.RESOLVED
    child_history = _history_rows(world, child)
    assert child_history[-1].new_status is ComplaintStatus.RESOLVED
    assert child_history[-1].updated_by is None  # system transition
    assert any(
        child.reference in n.message and "resolved" in n.message
        for n in _notifications_for(world, world.citizen2)
    )


# --- Privacy and current_only ---------------------------------------------------


def test_worker_views_contain_no_reporter_identity(client, world):
    complaint = _assigned(world, status=ComplaintStatus.IN_PROGRESS)
    # Creation row acted by the reporter, plus a worker note.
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
    assert _note(client, world, complaint).status_code == 201

    headers = _headers(world.worker_roads1)
    detail = client.get(f"/api/v1/complaints/{complaint.complaint_id}", headers=headers)
    listing = client.get("/api/v1/complaints", headers=headers)
    history = client.get(
        f"/api/v1/complaints/{complaint.complaint_id}/history", headers=headers
    )
    for response in (detail, listing, history):
        assert response.status_code == 200
        assert "Citizen One" not in response.text
        assert "citizen1@civictrack.test" not in response.text
        assert "+977-9800000001" not in response.text
    assert detail.json()["reporter_name"] is None
    items = history.json()["items"]
    creation = next(i for i in items if i["new_status"] == "SUBMITTED")
    assert creation["actor_id"] is None
    assert creation["actor_name"] is None
    assert creation["actor_role"] is None
    note = next(i for i in items if i["item_type"] == "NOTE")
    assert note["actor_name"] == "Roads Worker One"


def test_current_only_list_filter(client, world):
    current_assigned = _assigned(world, title="Current assigned")
    former = _make_complaint(world, status=ComplaintStatus.ASSIGNED, title="Former")
    _assign_row(world, former, world.worker_roads1, is_current=False)
    _assign_row(world, former, world.worker_roads2, is_current=True)
    current_progress = _assigned(
        world, status=ComplaintStatus.IN_PROGRESS, title="Current in progress"
    )

    headers = _headers(world.worker_roads1)
    all_refs = {
        i["reference"]
        for i in client.get("/api/v1/complaints", headers=headers).json()["items"]
    }
    assert all_refs == {
        current_assigned.reference,
        former.reference,
        current_progress.reference,
    }

    current = client.get(
        "/api/v1/complaints", params={"current_only": "true"}, headers=headers
    ).json()
    assert {i["reference"] for i in current["items"]} == {
        current_assigned.reference,
        current_progress.reference,
    }
    assert current["total"] == 2

    # My-tasks tab combination: status + current_only.
    tab = client.get(
        "/api/v1/complaints",
        params={"current_only": "true", "status": "ASSIGNED"},
        headers=headers,
    ).json()
    assert [i["reference"] for i in tab["items"]] == [current_assigned.reference]

    # Non-workers are never the assigned worker: naturally empty.
    for viewer in (world.officer_roads, world.citizen1, world.admin):
        body = client.get(
            "/api/v1/complaints",
            params={"current_only": "true"},
            headers=_headers(viewer),
        ).json()
        assert body["items"] == [] and body["total"] == 0
