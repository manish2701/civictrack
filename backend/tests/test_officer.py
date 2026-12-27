"""Step 4 tests: officer workers list, assign/reassign, reject.

Covers the plan's Step 4 test list plus the task requirements: role/scope
enforcement (403 wrong role, 404 other department, 401 unauthenticated),
worker validation (422), invalid status (409), linked-child handling,
parent rejection freeing linked reports into the queue, reporter-name-only
detail privacy, and conflicting assign/reject (second action gets 409;
true two-transaction concurrency cannot run inside the rolled-back test
session, so row locking is also asserted directly on change_status).
"""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.core.security import create_access_token, hash_password
from app.models import (
    Assignment,
    Complaint,
    ComplaintCategory,
    ComplaintLink,
    ComplaintStatus,
    Department,
    Notification,
    StatusHistory,
    User,
    UserRole,
)
from app.services.geo import make_point
from app.services.workflow import change_status

BASE_LAT, BASE_LNG = 27.7172, 85.3240
_PASSWORD_HASH = hash_password("Demo@1234")
REASON = "This issue is outside municipal jurisdiction."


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
        worker_roads_inactive=_user(
            db_session, "Inactive Roads Worker", "worker.roads3@civictrack.test",
            UserRole.WORKER, roads.department_id, is_active=False,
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
                    status=ComplaintStatus.SUBMITTED, title="Large pothole"):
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
        is_overdue=False,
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


def _history(world, complaint):
    return list(
        world.db.scalars(
            select(StatusHistory)
            .where(StatusHistory.complaint_id == complaint.complaint_id)
            .order_by(StatusHistory.history_id)
        )
    )


def _assign(client, world, complaint, worker=None, user=None, **body):
    payload = {"worker_id": (worker or world.worker_roads1).user_id}
    payload.update(body)
    return client.post(
        f"/api/v1/complaints/{complaint.complaint_id}/assign",
        json=payload,
        headers=_headers(user or world.officer_roads),
    )


def _reject(client, world, complaint, user=None, reason=REASON):
    return client.post(
        f"/api/v1/complaints/{complaint.complaint_id}/reject",
        json={"reason": reason},
        headers=_headers(user or world.officer_roads),
    )


# --- Workers list -------------------------------------------------------------


def test_workers_list_own_department_active_only(client, world):
    response = client.get(
        "/api/v1/departments/me/workers", headers=_headers(world.officer_roads)
    )
    assert response.status_code == 200
    body = response.json()
    names = [item["name"] for item in body["items"]]
    assert names == ["Roads Worker One", "Roads Worker Two"]  # inactive excluded
    assert body["total"] == 2
    for item in body["items"]:
        assert item["department_id"] == world.roads.department_id
        assert "email" not in item and "phone" not in item


@pytest.mark.parametrize("role_attr", ["citizen1", "admin", "worker_roads1"])
def test_workers_list_officer_only(client, world, role_attr):
    response = client.get(
        "/api/v1/departments/me/workers", headers=_headers(getattr(world, role_attr))
    )
    assert response.status_code == 403


def test_workers_list_unauthenticated_401(client, world):
    assert client.get("/api/v1/departments/me/workers").status_code == 401


def test_workers_list_other_department_officer_sees_own(client, world):
    response = client.get(
        "/api/v1/departments/me/workers", headers=_headers(world.officer_sanitation)
    )
    assert [i["name"] for i in response.json()["items"]] == ["Sanitation Worker"]


# --- Assign happy paths -------------------------------------------------------


def test_assign_happy_path(client, world):
    complaint = _make_complaint(world)
    response = _assign(client, world, complaint)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "ASSIGNED"
    assert body["current_assignment"]["worker_id"] == world.worker_roads1.user_id
    assert body["current_assignment"]["worker_name"] == "Roads Worker One"
    assert body["assignments"][0]["is_current"] is True
    assert body["reporter_name"] == "Citizen One"

    world.db.refresh(complaint)
    assert complaint.status is ComplaintStatus.ASSIGNED
    history = _history(world, complaint)
    assert history[-1].old_status is ComplaintStatus.SUBMITTED
    assert history[-1].new_status is ComplaintStatus.ASSIGNED
    assert "Assigned to Roads Worker One" in history[-1].remarks
    assert history[-1].updated_by == world.officer_roads.user_id

    worker_notes = _notifications_for(world, world.worker_roads1)
    assert any(complaint.reference in n.message for n in worker_notes)
    citizen_notes = _notifications_for(world, world.citizen1)
    assert any("assigned to Roads Worker One" in n.message for n in citizen_notes)


def test_assign_with_note_recorded_in_history(client, world):
    complaint = _make_complaint(world)
    response = _assign(client, world, complaint, note="Priority: near school")
    assert response.status_code == 200
    assert "Priority: near school" in _history(world, complaint)[-1].remarks


@pytest.mark.parametrize(
    "from_status", [ComplaintStatus.ASSIGNED, ComplaintStatus.IN_PROGRESS]
)
def test_reassign_clears_previous_and_notifies(client, world, from_status):
    complaint = _make_complaint(world, status=from_status)
    old_row = _assign_row(world, complaint, world.worker_roads1)
    response = _assign(client, world, complaint, worker=world.worker_roads2)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "ASSIGNED"

    world.db.refresh(old_row)
    assert old_row.is_current is False
    rows = list(
        world.db.scalars(
            select(Assignment).where(Assignment.complaint_id == complaint.complaint_id)
        )
    )
    current = [row for row in rows if row.is_current]
    assert len(rows) == 2 and len(current) == 1
    assert current[0].worker_id == world.worker_roads2.user_id

    history = _history(world, complaint)
    assert "Reassigned to Roads Worker Two" in history[-1].remarks
    assert any(
        "assigned" in n.message
        for n in _notifications_for(world, world.worker_roads2)
    )
    assert any(
        "no longer assigned" in n.message
        for n in _notifications_for(world, world.worker_roads1)
    )
    assert any(
        "assigned to Roads Worker Two" in n.message
        for n in _notifications_for(world, world.citizen1)
    )


def test_assign_from_reopened(client, world):
    complaint = _make_complaint(world, status=ComplaintStatus.REOPENED)
    response = _assign(client, world, complaint)
    assert response.status_code == 200
    assert response.json()["status"] == "ASSIGNED"


def test_assign_same_worker_again_422(client, world):
    complaint = _make_complaint(world, status=ComplaintStatus.ASSIGNED)
    _assign_row(world, complaint, world.worker_roads1)
    response = _assign(client, world, complaint, worker=world.worker_roads1)
    assert response.status_code == 422


# --- Assign validation / authorization ----------------------------------------


@pytest.mark.parametrize(
    "worker_attr",
    ["worker_sanitation", "worker_roads_inactive", "officer_roads", "citizen1"],
)
def test_assign_invalid_worker_422(client, world, worker_attr):
    complaint = _make_complaint(world)
    response = _assign(client, world, complaint, worker=getattr(world, worker_attr))
    assert response.status_code == 422
    world.db.refresh(complaint)
    assert complaint.status is ComplaintStatus.SUBMITTED


def test_assign_nonexistent_worker_422(client, world):
    complaint = _make_complaint(world)
    response = client.post(
        f"/api/v1/complaints/{complaint.complaint_id}/assign",
        json={"worker_id": 999999},
        headers=_headers(world.officer_roads),
    )
    assert response.status_code == 422


@pytest.mark.parametrize("role_attr", ["citizen1", "worker_roads1", "admin"])
def test_assign_wrong_role_403(client, world, role_attr):
    complaint = _make_complaint(world)
    response = _assign(client, world, complaint, user=getattr(world, role_attr))
    assert response.status_code == 403


def test_assign_unauthenticated_401(client, world):
    complaint = _make_complaint(world)
    response = client.post(
        f"/api/v1/complaints/{complaint.complaint_id}/assign",
        json={"worker_id": world.worker_roads1.user_id},
    )
    assert response.status_code == 401


def test_other_department_officer_404_on_detail_assign_reject(client, world):
    complaint = _make_complaint(world)
    headers = _headers(world.officer_sanitation)
    assert client.get(
        f"/api/v1/complaints/{complaint.complaint_id}", headers=headers
    ).status_code == 404
    assert _assign(
        client, world, complaint, user=world.officer_sanitation
    ).status_code == 404
    assert _reject(client, world, complaint, user=world.officer_sanitation).status_code == 404
    world.db.refresh(complaint)
    assert complaint.status is ComplaintStatus.SUBMITTED


@pytest.mark.parametrize(
    "from_status",
    [
        ComplaintStatus.RESOLVED,
        ComplaintStatus.VERIFIED,
        ComplaintStatus.CLOSED,
        ComplaintStatus.REJECTED,
    ],
)
def test_assign_invalid_status_409(client, world, from_status):
    complaint = _make_complaint(world, status=from_status)
    assert _assign(client, world, complaint).status_code == 409


def test_assign_linked_following_child_409(client, world):
    parent = _make_complaint(world, title="Parent pothole")
    child = _make_complaint(world, owner=world.citizen2, title="Same pothole")
    _link(world, parent, child)
    response = _assign(client, world, child)
    assert response.status_code == 409
    assert "linked" in response.json()["detail"].lower()
    # Rejecting the child directly is likewise blocked while following.
    assert _reject(client, world, child).status_code == 409


def test_assign_notifies_linked_report_owner(client, world):
    parent = _make_complaint(world, title="Parent pothole")
    child = _make_complaint(world, owner=world.citizen2, title="Same pothole")
    _link(world, parent, child)
    assert _assign(client, world, parent).status_code == 200
    assert any(
        parent.reference in n.message
        for n in _notifications_for(world, world.citizen2)
    )


# --- Reject -------------------------------------------------------------------


@pytest.mark.parametrize(
    "from_status",
    [ComplaintStatus.SUBMITTED, ComplaintStatus.ASSIGNED, ComplaintStatus.REOPENED],
)
def test_reject_with_reason(client, world, from_status):
    complaint = _make_complaint(world, status=from_status)
    row = None
    if from_status is ComplaintStatus.ASSIGNED:
        row = _assign_row(world, complaint, world.worker_roads1)
    response = _reject(client, world, complaint)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "REJECTED"
    assert response.json()["current_assignment"] is None

    world.db.refresh(complaint)
    assert complaint.status is ComplaintStatus.REJECTED
    history = _history(world, complaint)
    assert history[-1].new_status is ComplaintStatus.REJECTED
    assert history[-1].remarks == REASON
    citizen_notes = _notifications_for(world, world.citizen1)
    assert any(REASON in n.message for n in citizen_notes)
    if row is not None:
        world.db.refresh(row)
        assert row.is_current is False
        assert any(
            "rejected" in n.message
            for n in _notifications_for(world, world.worker_roads1)
        )


@pytest.mark.parametrize("reason", ["", "   ", "no", "too short"])
def test_reject_missing_or_short_reason_422(client, world, reason):
    complaint = _make_complaint(world)
    assert _reject(client, world, complaint, reason=reason).status_code == 422
    response = client.post(
        f"/api/v1/complaints/{complaint.complaint_id}/reject",
        json={},
        headers=_headers(world.officer_roads),
    )
    assert response.status_code == 422
    world.db.refresh(complaint)
    assert complaint.status is ComplaintStatus.SUBMITTED


@pytest.mark.parametrize("role_attr", ["citizen1", "worker_roads1", "admin"])
def test_reject_wrong_role_403(client, world, role_attr):
    complaint = _make_complaint(world)
    assert _reject(client, world, complaint, user=getattr(world, role_attr)).status_code == 403


def test_reject_unauthenticated_401(client, world):
    complaint = _make_complaint(world)
    response = client.post(
        f"/api/v1/complaints/{complaint.complaint_id}/reject",
        json={"reason": REASON},
    )
    assert response.status_code == 401


@pytest.mark.parametrize(
    "from_status",
    [
        ComplaintStatus.IN_PROGRESS,
        ComplaintStatus.RESOLVED,
        ComplaintStatus.CLOSED,
        ComplaintStatus.REJECTED,
    ],
)
def test_reject_invalid_status_409(client, world, from_status):
    complaint = _make_complaint(world, status=from_status)
    assert _reject(client, world, complaint).status_code == 409


def test_rejecting_parent_frees_linked_reports_into_queue(client, world):
    parent = _make_complaint(world, title="Parent pothole")
    child = _make_complaint(world, owner=world.citizen2, title="Same pothole")
    child.sla_deadline = datetime.now(UTC) - timedelta(hours=1)  # stale SLA
    child.is_overdue = True
    _link(world, parent, child)
    world.db.flush()

    # While following, the child is hidden from the officer queue.
    queue = client.get(
        "/api/v1/complaints", headers=_headers(world.officer_roads)
    ).json()
    refs = [item["reference"] for item in queue["items"]]
    assert parent.reference in refs and child.reference not in refs

    assert _reject(client, world, parent).status_code == 200

    world.db.refresh(child)
    assert child.status is ComplaintStatus.SUBMITTED
    assert child.is_overdue is False
    assert child.sla_deadline > datetime.now(UTC) + timedelta(hours=100)
    assert world.db.scalar(
        select(ComplaintLink).where(
            ComplaintLink.linked_complaint_id == child.complaint_id
        )
    ) is None
    assert any(
        "independent" in n.message
        for n in _notifications_for(world, world.citizen2)
    )

    queue = client.get(
        "/api/v1/complaints", headers=_headers(world.officer_roads)
    ).json()
    refs = [item["reference"] for item in queue["items"]]
    assert child.reference in refs  # freed into the queue
    # And it can now be assigned directly.
    assert _assign(client, world, child).status_code == 200


# --- Conflicting actions / locking --------------------------------------------


def test_conflicting_assign_then_reject_second_gets_409(client, world):
    """Sequential conflict: after assign, reject is still valid from ASSIGNED,
    so use reject-then-assign and assign-from-final to prove the second
    conflicting transition is refused with 409 and state is unchanged."""
    complaint = _make_complaint(world)
    assert _reject(client, world, complaint).status_code == 200
    assert _assign(client, world, complaint).status_code == 409
    assert _reject(client, world, complaint).status_code == 409
    world.db.refresh(complaint)
    assert complaint.status is ComplaintStatus.REJECTED
    assert not list(
        world.db.scalars(
            select(Assignment).where(Assignment.complaint_id == complaint.complaint_id)
        )
    )


def test_change_status_locks_row_and_rechecks_status(world):
    """Unit-level lock check: change_status re-reads under SELECT FOR UPDATE,
    so a stale in-memory status cannot force an invalid transition.

    A true two-transaction race cannot run inside the rolled-back test
    session; production safety comes from the row lock in change_status
    plus the endpoint lock in _lock_officer_complaint.
    """
    complaint = _make_complaint(world)
    # Simulate a concurrent action having already rejected it.
    world.db.execute(
        Complaint.__table__.update()
        .where(Complaint.complaint_id == complaint.complaint_id)
        .values(status=ComplaintStatus.REJECTED)
    )
    world.db.flush()
    assert complaint.status is ComplaintStatus.SUBMITTED  # stale copy
    with pytest.raises(HTTPException) as excinfo:
        change_status(
            world.db, complaint, ComplaintStatus.ASSIGNED, user=world.officer_roads
        )
    assert excinfo.value.status_code == 409


# --- Detail privacy ------------------------------------------------------------


def test_officer_detail_reporter_name_only_no_contact(client, world):
    parent = _make_complaint(world, title="Parent pothole")
    child = _make_complaint(world, owner=world.citizen2, title="Same pothole")
    _link(world, parent, child)
    _assign_row(world, parent, world.worker_roads1, is_current=False)
    _assign_row(world, parent, world.worker_roads2, is_current=True)
    parent.status = ComplaintStatus.ASSIGNED
    world.db.flush()

    response = client.get(
        f"/api/v1/complaints/{parent.complaint_id}",
        headers=_headers(world.officer_roads),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["reporter_name"] == "Citizen One"
    assert "citizen1@civictrack.test" not in response.text
    assert "+977-9800000001" not in response.text
    assert [a["worker_name"] for a in body["assignments"]] == [
        "Roads Worker One",
        "Roads Worker Two",
    ]
    assert [a["is_current"] for a in body["assignments"]] == [False, True]
    assert body["linked_reports"] == [
        {
            "complaint_id": child.complaint_id,
            "reference": child.reference,
            "status": "SUBMITTED",
        }
    ]


@pytest.mark.parametrize(
    "viewer_attr,expected_name",
    [
        ("citizen1", "Citizen One"),
        ("admin", "Citizen One"),
        ("officer_roads", "Citizen One"),
        ("worker_roads1", None),
    ],
)
def test_detail_reporter_name_by_role_and_no_contact_anywhere(
    client, world, viewer_attr, expected_name
):
    complaint = _make_complaint(world, status=ComplaintStatus.ASSIGNED)
    _assign_row(world, complaint, world.worker_roads1)
    response = client.get(
        f"/api/v1/complaints/{complaint.complaint_id}",
        headers=_headers(getattr(world, viewer_attr)),
    )
    assert response.status_code == 200, response.text
    assert response.json()["reporter_name"] == expected_name
    assert "citizen1@civictrack.test" not in response.text
    assert "+977-9800000001" not in response.text
    # List items never carry reporter identity.
    listing = client.get(
        "/api/v1/complaints", headers=_headers(getattr(world, viewer_attr))
    )
    assert "Citizen One" not in listing.text
    assert "citizen1@civictrack.test" not in listing.text
