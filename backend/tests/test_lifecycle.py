"""Step 10 full-lifecycle tests (plan Sections 13 Step 10, 14.3).

Two end-to-end API journeys, asserting the exact status-history sequence
(from the history endpoint timeline) and the exact notifications each
party receives at every stage:

1. Citizen submits -> officer assigns worker 1 -> worker starts, notes,
   resolves with AFTER photo -> citizen reopens with reason + photo ->
   officer reassigns worker 2 -> worker 2 starts and resolves -> citizen
   verifies with rating + comments -> CLOSED.
2. Duplicate-link variant: citizen 2 links to citizen 1's parent
   complaint, the parent resolves, the linked child becomes RESOLVED,
   and each owner verifies independently -> both CLOSED.
"""

import io
from types import SimpleNamespace

import pytest
from PIL import Image
from sqlalchemy import select

from app.core.config import get_settings
from app.core.security import create_access_token, hash_password
from app.models import (
    ComplaintCategory,
    Department,
    Feedback,
    Notification,
    User,
    UserRole,
)

BASE_LAT, BASE_LNG = 23.0225, 72.5714
_PASSWORD_HASH = hash_password("Demo@1234")


@pytest.fixture(autouse=True)
def upload_dir(tmp_path, monkeypatch):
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
        road_damage=road_damage,
        admin=_user(db_session, "Admin", "admin@civictrack.test", UserRole.ADMIN),
        officer=_user(
            db_session, "Roads Officer", "officer.roads@civictrack.test",
            UserRole.OFFICER, roads.department_id,
        ),
        officer_other=_user(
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
        citizen1=_user(
            db_session, "Citizen One", "citizen1@civictrack.test", UserRole.CITIZEN
        ),
        citizen2=_user(
            db_session, "Citizen Two", "citizen2@civictrack.test", UserRole.CITIZEN
        ),
    )


def _headers(user):
    return {"Authorization": f"Bearer {create_access_token(user.user_id, user.role)}"}


def _image_bytes(color=(200, 40, 40)):
    buffer = io.BytesIO()
    Image.new("RGB", (64, 48), color).save(buffer, format="JPEG")
    return buffer.getvalue()


def _messages(world, user):
    return [
        n.message
        for n in world.db.scalars(
            select(Notification)
            .where(Notification.user_id == user.user_id)
            .order_by(Notification.notification_id)
        )
    ]


def _submit(client, world, user=None, title="Large pothole near the junction",
            **extra):
    data = {
        "title": title,
        "description": "A deep pothole is causing vehicles to swerve suddenly.",
        "category_id": str(world.road_damage.category_id),
        "latitude": str(BASE_LAT),
        "longitude": str(BASE_LNG),
        "address_landmark": "Near the bus stop",
    }
    data.update({key: str(value) for key, value in extra.items()})
    return client.post(
        "/api/v1/complaints",
        data=data,
        files=[("images", ("before.jpg", _image_bytes(), "image/jpeg"))],
        headers=_headers(user or world.citizen1),
    )


def _post(client, world, complaint_id, action, user, **kwargs):
    return client.post(
        f"/api/v1/complaints/{complaint_id}/{action}",
        headers=_headers(user),
        **kwargs,
    )


def _assign(client, world, complaint_id, worker):
    return _post(client, world, complaint_id, "assign", world.officer,
                 json={"worker_id": worker.user_id})


def _resolve(client, world, complaint_id, worker, notes):
    return _post(
        client, world, complaint_id, "resolve", worker,
        data={"resolution_notes": notes},
        files=[("images", ("after.jpg", _image_bytes((40, 160, 40)),
                           "image/jpeg"))],
    )


def _history(client, world, complaint_id, user=None):
    response = client.get(
        f"/api/v1/complaints/{complaint_id}/history",
        headers=_headers(user or world.citizen1),
    )
    assert response.status_code == 200, response.text
    return response.json()["items"]


def _status_sequence(items):
    return [
        (item["old_status"], item["new_status"])
        for item in items
        if item["item_type"] == "STATUS"
    ]


def test_full_lifecycle_submit_reopen_reassign_verify_closed(client, world):
    # --- citizen submits -------------------------------------------------
    response = _submit(client, world)
    assert response.status_code == 201, response.text
    body = response.json()
    complaint_id, ref = body["complaint_id"], body["reference"]
    assert body["status"] == "SUBMITTED"
    assert _messages(world, world.citizen1) == [
        f"Your complaint {ref} has been submitted."
    ]
    assert _messages(world, world.officer) == [
        f"New complaint {ref} (Road damage) has been submitted."
    ]
    assert _messages(world, world.worker1) == []
    assert _messages(world, world.admin) == []
    assert _messages(world, world.officer_other) == []

    # --- officer assigns worker 1 ---------------------------------------
    response = _assign(client, world, complaint_id, world.worker1)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "ASSIGNED"
    assert _messages(world, world.worker1) == [
        f"You have been assigned complaint {ref}: "
        "Large pothole near the junction."
    ]
    assert _messages(world, world.citizen1)[-1] == (
        f"Your complaint {ref} has been assigned to Roads Worker One."
    )

    # --- worker 1 starts, notes, resolves with AFTER photo --------------
    response = _post(client, world, complaint_id, "start", world.worker1,
                     json={"note": "Crew has reached the spot."})
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "IN_PROGRESS"
    counts_before_note = {
        user.user_id: len(_messages(world, user))
        for user in (world.citizen1, world.officer, world.worker1)
    }
    response = _post(client, world, complaint_id, "notes", world.worker1,
                     json={"note": "Barricades placed; filling has started."})
    assert response.status_code == 201, response.text
    # Work notes deliberately send no notifications.
    assert {
        user.user_id: len(_messages(world, user))
        for user in (world.citizen1, world.officer, world.worker1)
    } == counts_before_note

    response = _resolve(
        client, world, complaint_id, world.worker1,
        "Pothole filled and levelled with the road surface.",
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "RESOLVED"
    assert _messages(world, world.citizen1)[-1] == (
        f"Your complaint {ref} has been resolved, please verify the work."
    )
    assert _messages(world, world.officer)[-1] == (
        f"Complaint {ref} has been resolved by Roads Worker One and is "
        "awaiting citizen verification."
    )

    # --- citizen reopens with reason + photo ----------------------------
    reason = "The filling has sunk again after one day of traffic."
    response = _post(
        client, world, complaint_id, "reopen", world.citizen1,
        data={"reason": reason},
        files=[("images", ("still-broken.jpg", _image_bytes((180, 60, 40)),
                           "image/jpeg"))],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "REOPENED"
    assert body["reopen_count"] == 1
    assert body["current_assignment"] is None
    assert _messages(world, world.officer)[-1] == (
        f"Complaint {ref} was reopened by the citizen: {reason}"
    )
    assert _messages(world, world.worker1)[-1] == (
        f"Complaint {ref} was reopened by the citizen: {reason}"
    )

    # --- officer reassigns worker 2, who starts and resolves ------------
    response = _assign(client, world, complaint_id, world.worker2)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "ASSIGNED"
    assert _messages(world, world.worker2) == [
        f"You have been assigned complaint {ref}: "
        "Large pothole near the junction."
    ]
    assert _messages(world, world.citizen1)[-1] == (
        f"Your complaint {ref} has been assigned to Roads Worker Two."
    )

    response = _post(client, world, complaint_id, "start", world.worker2,
                     json={"note": "Second crew on site with fresh material."})
    assert response.status_code == 200, response.text
    response = _resolve(
        client, world, complaint_id, world.worker2,
        "Repaired again with proper compaction and a new top layer.",
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "RESOLVED"

    # --- citizen verifies with rating + comments -> CLOSED --------------
    response = _post(
        client, world, complaint_id, "verify", world.citizen1,
        json={"rating": 5, "comments": "Fixed properly this time."},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "CLOSED"
    assert body["feedback"]["rating"] == 5
    assert body["feedback"]["comments"] == "Fixed properly this time."
    assert body["reopen_count"] == 1
    # Evidence from both cycles is kept: 2 BEFORE (submit + reopen),
    # 2 AFTER (one per resolution).
    image_types = [image["image_type"] for image in body["images"]]
    assert image_types.count("BEFORE") == 2
    assert image_types.count("AFTER") == 2
    assert [
        (a["worker_name"], a["is_current"]) for a in body["assignments"]
    ] == [("Roads Worker One", False), ("Roads Worker Two", True)]

    feedback = list(world.db.scalars(select(Feedback)))
    assert len(feedback) == 1
    assert feedback[0].rating == 5
    assert feedback[0].user_id == world.citizen1.user_id

    # --- exact history sequence from the history endpoint ---------------
    items = _history(client, world, complaint_id)
    assert _status_sequence(items) == [
        (None, "SUBMITTED"),
        ("SUBMITTED", "ASSIGNED"),
        ("ASSIGNED", "IN_PROGRESS"),
        ("IN_PROGRESS", "RESOLVED"),
        ("RESOLVED", "REOPENED"),
        ("REOPENED", "ASSIGNED"),
        ("ASSIGNED", "IN_PROGRESS"),
        ("IN_PROGRESS", "RESOLVED"),
        ("RESOLVED", "VERIFIED"),
        ("VERIFIED", "CLOSED"),
    ]
    # The separate work note is on the timeline. (Its exact position is
    # not asserted: inside the rolled-back test transaction every
    # server-default timestamp is the transaction start time, so the
    # STATUS-before-NOTE tie-break orders it after the status rows; in
    # production each request is its own transaction with real times.)
    note_items = [item for item in items if item["item_type"] == "NOTE"]
    assert len(note_items) == 1
    note_item = note_items[0]
    assert note_item["remarks"] == "Barricades placed; filling has started."
    assert note_item["actor_id"] == world.worker1.user_id
    actors = [
        item["actor_id"] for item in items if item["item_type"] == "STATUS"
    ]
    assert actors == [
        world.citizen1.user_id,   # submit
        world.officer.user_id,    # assign worker 1
        world.worker1.user_id,    # start
        world.worker1.user_id,    # resolve
        world.citizen1.user_id,   # reopen
        world.officer.user_id,    # assign worker 2
        world.worker2.user_id,    # start
        world.worker2.user_id,    # resolve
        world.citizen1.user_id,   # verify
        None,                     # system close
    ]

    # --- exact notifications per party over the whole lifecycle ---------
    assert _messages(world, world.citizen1) == [
        f"Your complaint {ref} has been submitted.",
        f"Your complaint {ref} has been assigned to Roads Worker One.",
        f"Work has started on your complaint {ref}.",
        f"Your complaint {ref} has been resolved, please verify the work.",
        f"Your complaint {ref} has been assigned to Roads Worker Two.",
        f"Work has started on your complaint {ref}.",
        f"Your complaint {ref} has been resolved, please verify the work.",
    ]
    assert _messages(world, world.officer) == [
        f"New complaint {ref} (Road damage) has been submitted.",
        f"Work has started on complaint {ref} (Roads Worker One).",
        f"Complaint {ref} has been resolved by Roads Worker One and is "
        "awaiting citizen verification.",
        f"Complaint {ref} was reopened by the citizen: {reason}",
        f"Work has started on complaint {ref} (Roads Worker Two).",
        f"Complaint {ref} has been resolved by Roads Worker Two and is "
        "awaiting citizen verification.",
        f"Complaint {ref} was verified by the citizen and is now closed.",
    ]
    assert _messages(world, world.worker1) == [
        f"You have been assigned complaint {ref}: "
        "Large pothole near the junction.",
        f"Complaint {ref} was reopened by the citizen: {reason}",
    ]
    assert _messages(world, world.worker2) == [
        f"You have been assigned complaint {ref}: "
        "Large pothole near the junction.",
        f"Complaint {ref} was verified by the citizen and is now closed. "
        "Thank you for the work.",
    ]
    assert _messages(world, world.admin) == []
    assert _messages(world, world.officer_other) == []
    assert _messages(world, world.citizen2) == []


def test_duplicate_link_lifecycle_parent_resolves_child_verifies(client, world):
    # Citizen 1 reports the pothole (the parent).
    response = _submit(client, world)
    assert response.status_code == 201, response.text
    parent_id, parent_ref = response.json()["complaint_id"], response.json()["reference"]

    # Citizen 2 checks duplicates at the same spot and sees the parent.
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
    candidates = response.json()["items"]
    assert [c["reference"] for c in candidates] == [parent_ref]
    assert candidates[0]["distance_m"] == 0

    # Citizen 2 submits linked to the parent instead of a duplicate job.
    response = _submit(
        client, world, user=world.citizen2,
        title="Same pothole reported again",
        link_to_complaint_id=parent_id,
    )
    assert response.status_code == 201, response.text
    child = response.json()
    child_id, child_ref = child["complaint_id"], child["reference"]
    assert child["status"] == "SUBMITTED"
    assert child["linked_to"] == {
        "complaint_id": parent_id,
        "reference": parent_ref,
        "status": "SUBMITTED",
    }
    # The officer queue shows the parent (with a linked count), not the child.
    queue = client.get(
        "/api/v1/complaints", headers=_headers(world.officer)
    ).json()["items"]
    assert [item["reference"] for item in queue] == [parent_ref]
    assert queue[0]["linked_reports_count"] == 1

    # Officer assigns and the worker starts/resolves the parent only.
    assert _assign(client, world, parent_id, world.worker1).status_code == 200
    assert _post(client, world, parent_id, "start", world.worker1).status_code == 200
    response = _resolve(
        client, world, parent_id, world.worker1,
        "Pothole filled and the road surface levelled.",
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "RESOLVED"

    # The linked child followed the parent to RESOLVED.
    child_detail = client.get(
        f"/api/v1/complaints/{child_id}", headers=_headers(world.citizen2)
    )
    assert child_detail.status_code == 200, child_detail.text
    assert child_detail.json()["status"] == "RESOLVED"
    child_items = _history(client, world, child_id, user=world.citizen2)
    assert _status_sequence(child_items) == [
        (None, "SUBMITTED"),
        ("SUBMITTED", "RESOLVED"),
    ]
    assert child_items[-1]["actor_id"] is None  # system transition
    assert parent_ref in child_items[-1]["remarks"]

    # Parent owner verifies -> parent CLOSED; child stays RESOLVED.
    response = _post(client, world, parent_id, "verify", world.citizen1,
                     json={"rating": 4, "comments": "Good repair."})
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "CLOSED"
    child_detail = client.get(
        f"/api/v1/complaints/{child_id}", headers=_headers(world.citizen2)
    )
    assert child_detail.json()["status"] == "RESOLVED"

    # Child owner verifies independently -> child CLOSED, own feedback.
    response = _post(client, world, child_id, "verify", world.citizen2,
                     json={"rating": 5, "comments": "Glad it is fixed."})
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "CLOSED"
    assert response.json()["feedback"]["rating"] == 5

    parent_items = _history(client, world, parent_id)
    assert _status_sequence(parent_items) == [
        (None, "SUBMITTED"),
        ("SUBMITTED", "ASSIGNED"),
        ("ASSIGNED", "IN_PROGRESS"),
        ("IN_PROGRESS", "RESOLVED"),
        ("RESOLVED", "VERIFIED"),
        ("VERIFIED", "CLOSED"),
    ]
    child_items = _history(client, world, child_id, user=world.citizen2)
    assert _status_sequence(child_items) == [
        (None, "SUBMITTED"),
        ("SUBMITTED", "RESOLVED"),
        ("RESOLVED", "VERIFIED"),
        ("VERIFIED", "CLOSED"),
    ]

    feedback = list(
        world.db.scalars(select(Feedback).order_by(Feedback.feedback_id))
    )
    assert [(f.complaint_id, f.user_id, f.rating) for f in feedback] == [
        (parent_id, world.citizen1.user_id, 4),
        (child_id, world.citizen2.user_id, 5),
    ]

    # Exact notifications: the linked owner follows every parent change.
    assert _messages(world, world.citizen2) == [
        f"Your complaint {child_ref} has been submitted and linked to "
        f"{parent_ref}. We will notify you as it progresses.",
        f"Complaint {parent_ref} changed from SUBMITTED to ASSIGNED; "
        f"your linked report {child_ref} is following it.",
        f"Complaint {parent_ref} changed from ASSIGNED to IN_PROGRESS; "
        f"your linked report {child_ref} is following it.",
        f"Complaint {parent_ref} has been resolved, so your linked "
        f"report {child_ref} is resolved too. Please verify or reopen it.",
        f"Complaint {parent_ref} changed from RESOLVED to VERIFIED; "
        f"your linked report {child_ref} is following it.",
        f"Complaint {parent_ref} changed from VERIFIED to CLOSED; "
        f"your linked report {child_ref} is following it.",
    ]
    assert _messages(world, world.citizen1) == [
        f"Your complaint {parent_ref} has been submitted.",
        f"Your complaint {parent_ref} has been assigned to Roads Worker One.",
        f"Work has started on your complaint {parent_ref}.",
        f"Your complaint {parent_ref} has been resolved, please verify "
        "the work.",
    ]
    assert _messages(world, world.officer) == [
        f"New complaint {parent_ref} (Road damage) has been submitted.",
        f"Duplicate report {child_ref} (Road damage) was linked to "
        f"{parent_ref}.",
        f"Work has started on complaint {parent_ref} (Roads Worker One).",
        f"Complaint {parent_ref} has been resolved by Roads Worker One "
        "and is awaiting citizen verification.",
        f"Complaint {parent_ref} was verified by the citizen and is "
        "now closed.",
        f"Complaint {child_ref} was verified by the citizen and is "
        "now closed.",
    ]
    # The worker is thanked for the parent only; the child had no assignee.
    assert _messages(world, world.worker1) == [
        f"You have been assigned complaint {parent_ref}: "
        "Large pothole near the junction.",
        f"Complaint {parent_ref} was verified by the citizen and is now "
        "closed. Thank you for the work.",
    ]
    assert _messages(world, world.worker2) == []
    assert _messages(world, world.admin) == []
