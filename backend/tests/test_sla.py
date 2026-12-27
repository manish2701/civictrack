"""Step 8 tests: SLA monitoring and escalation (plan Section 10.4).

Covers the SLA job (flagging, exactly-one escalation, officer/admin
notifications, idempotency, per-complaint failure isolation, unrouted
and linked-report handling), the resolve/reject/reassign/reopen hooks,
the ``GET /api/v1/escalations`` contract and scoping, complaint-detail
escalation visibility by role, the CLI entry point, scheduler
registration, the FastAPI lifespan wiring, and settings defaults.
Overdue test data is created by writing a past ``sla_deadline`` directly.
"""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

import app.jobs.sla_job as sla_job
import app.main as main_module
from app.core.config import Settings, get_settings
from app.core.security import create_access_token, hash_password
from app.jobs.sla_job import main, run_sla_check, start_scheduler, stop_scheduler
from app.models import (
    Assignment,
    Complaint,
    ComplaintCategory,
    ComplaintLink,
    ComplaintStatus,
    Department,
    Escalation,
    Notification,
    User,
    UserRole,
)
from app.services.geo import make_point
from app.services.workflow import change_status

_PASSWORD_HASH = hash_password("Demo@1234")

ESCALATION_ITEM_KEYS = {
    "id",
    "complaint_id",
    "complaint_reference",
    "complaint_title",
    "complaint_status",
    "department_id",
    "department_name",
    "category_name",
    "current_worker_name",
    "escalated_at",
    "sla_deadline",
    "overdue_by_hours",
    "resolved_at",
    "resolved_by_name",
    "is_active",
    "reopen_count",
}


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
        category_name="Other issue", department_id=None, sla_hours=72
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
        admin2=_user(db_session, "Admin Two", "admin2@civictrack.test", UserRole.ADMIN),
        inactive_admin=_user(
            db_session, "Inactive Admin", "inactive.admin@civictrack.test",
            UserRole.ADMIN, is_active=False,
        ),
        officer_roads=_user(
            db_session, "Roads Officer", "officer.roads@civictrack.test",
            UserRole.OFFICER, roads.department_id,
        ),
        officer_roads2=_user(
            db_session, "Roads Officer Two", "officer.roads2@civictrack.test",
            UserRole.OFFICER, roads.department_id,
        ),
        inactive_officer=_user(
            db_session, "Inactive Officer", "inactive.officer@civictrack.test",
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
        citizen1=_user(db_session, "Citizen One", "citizen1@civictrack.test",
                       UserRole.CITIZEN),
        citizen2=_user(db_session, "Citizen Two", "citizen2@civictrack.test",
                       UserRole.CITIZEN),
    )


def _headers(user):
    return {"Authorization": f"Bearer {create_access_token(user.user_id, user.role)}"}


def _make_complaint(world, *, status=ComplaintStatus.SUBMITTED, department="roads",
                    deadline_hours=-1.0, title="Large pothole", reopen_count=0):
    if department == "roads":
        department_id, category = world.roads.department_id, world.road_damage
    elif department == "sanitation":
        department_id, category = world.sanitation.department_id, world.garbage
    else:
        department_id, category = None, world.unmapped
    complaint = Complaint(
        user_id=world.citizen1.user_id,
        category_id=category.category_id,
        department_id=department_id,
        title=title,
        description="A detailed description of the reported issue.",
        latitude=27.7172,
        longitude=85.3240,
        location=make_point(27.7172, 85.3240),
        status=status,
        sla_deadline=datetime.now(UTC) + timedelta(hours=deadline_hours),
        reopen_count=reopen_count,
    )
    world.db.add(complaint)
    world.db.flush()
    return complaint


def _assign(world, complaint, worker, officer=None):
    assignment = Assignment(
        complaint_id=complaint.complaint_id,
        officer_id=(officer or world.officer_roads).user_id,
        worker_id=worker.user_id,
        is_current=True,
    )
    world.db.add(assignment)
    world.db.flush()
    return assignment


def _make_escalation(world, complaint, *, escalated_at, resolved_at=None,
                     resolved_by=None):
    escalation = Escalation(
        complaint_id=complaint.complaint_id,
        escalated_at=escalated_at,
        reason="SLA deadline breached.",
        resolved_at=resolved_at,
        resolved_by=resolved_by,
    )
    complaint.is_overdue = resolved_at is None
    world.db.add(escalation)
    world.db.flush()
    return escalation


def _escalations(world, complaint=None):
    query = select(Escalation).order_by(Escalation.escalation_id)
    if complaint is not None:
        query = query.where(Escalation.complaint_id == complaint.complaint_id)
    return list(world.db.scalars(query))


def _notifications(world, complaint=None):
    query = select(Notification).order_by(Notification.notification_id)
    if complaint is not None:
        query = query.where(Notification.complaint_id == complaint.complaint_id)
    return list(world.db.scalars(query))


def _fresh(world, complaint):
    world.db.expire_all()
    return world.db.get(Complaint, complaint.complaint_id)


# --- The job ---------------------------------------------------------------


def test_past_deadline_flagged_escalated_and_notified(world):
    complaint = _make_complaint(world, deadline_hours=-2)
    complaint_id, reference = complaint.complaint_id, complaint.reference

    summary = run_sla_check(world.db)

    # 2 active roads officers + 2 active admins; inactive staff excluded.
    assert summary == {
        "checked": 1, "flagged": 1, "escalated": 1, "notified": 4, "errors": 0,
    }
    complaint = _fresh(world, complaint)
    assert complaint.is_overdue is True
    assert complaint.status is ComplaintStatus.SUBMITTED  # status unchanged
    escalations = _escalations(world, complaint)
    assert len(escalations) == 1
    assert escalations[0].resolved_at is None
    assert reference in escalations[0].reason

    notifications = _notifications(world, complaint)
    assert {n.user_id for n in notifications} == {
        world.officer_roads.user_id,
        world.officer_roads2.user_id,
        world.admin.user_id,
        world.admin2.user_id,
    }
    assert all(reference in n.message and "escalated" in n.message
               for n in notifications)
    assert complaint_id == complaint.complaint_id


def test_all_eligible_statuses_are_flagged(world):
    complaints = [
        _make_complaint(world, status=status, title=f"Issue {status.value}")
        for status in (
            ComplaintStatus.SUBMITTED,
            ComplaintStatus.ASSIGNED,
            ComplaintStatus.IN_PROGRESS,
            ComplaintStatus.REOPENED,
        )
    ]
    summary = run_sla_check(world.db)
    assert summary["checked"] == 4
    assert summary["flagged"] == 4
    assert summary["escalated"] == 4
    assert summary["errors"] == 0
    for complaint in complaints:
        assert _fresh(world, complaint).is_overdue is True
        assert len(_escalations(world, complaint)) == 1


@pytest.mark.parametrize(
    "status",
    [
        ComplaintStatus.RESOLVED,
        ComplaintStatus.VERIFIED,
        ComplaintStatus.CLOSED,
        ComplaintStatus.REJECTED,
    ],
)
def test_resolved_and_terminal_statuses_not_flagged(world, status):
    complaint = _make_complaint(world, status=status, deadline_hours=-48)
    summary = run_sla_check(world.db)
    assert summary == {
        "checked": 0, "flagged": 0, "escalated": 0, "notified": 0, "errors": 0,
    }
    assert _fresh(world, complaint).is_overdue is False
    assert _escalations(world, complaint) == []
    assert _notifications(world, complaint) == []


def test_not_yet_due_not_flagged(world):
    complaint = _make_complaint(world, deadline_hours=5)
    summary = run_sla_check(world.db)
    assert summary["checked"] == 0
    assert _fresh(world, complaint).is_overdue is False
    assert _escalations(world) == []


def test_run_twice_creates_one_escalation_no_duplicate_notifications(world):
    complaint = _make_complaint(world)
    first = run_sla_check(world.db)
    second = run_sla_check(world.db)
    assert first["escalated"] == 1
    assert second == {
        "checked": 0, "flagged": 0, "escalated": 0, "notified": 0, "errors": 0,
    }
    assert len(_escalations(world, complaint)) == 1
    assert len(_notifications(world, complaint)) == 4


def test_already_active_escalation_is_skipped_quietly(world):
    # Inconsistent state the partial unique index guards: an unresolved
    # escalation exists but the flag is clear. The job must not create a
    # second escalation, notify again, or count an error.
    complaint = _make_complaint(world)
    _make_escalation(world, complaint, escalated_at=datetime.now(UTC))
    complaint.is_overdue = False
    world.db.flush()

    summary = run_sla_check(world.db)

    assert summary == {
        "checked": 1, "flagged": 0, "escalated": 0, "notified": 0, "errors": 0,
    }
    assert len(_escalations(world, complaint)) == 1
    assert _notifications(world, complaint) == []


def test_one_bad_row_does_not_stop_the_batch(world, monkeypatch):
    good1 = _make_complaint(world, deadline_hours=-3, title="First issue")
    bad = _make_complaint(world, deadline_hours=-2, title="Bad issue")
    good2 = _make_complaint(world, deadline_hours=-1, title="Third issue")
    bad_id = bad.complaint_id
    real_notify_many = sla_job.notify_many

    def flaky_notify_many(db, user_ids, message, complaint_id=None):
        if complaint_id == bad_id:
            raise RuntimeError("simulated notification failure")
        return real_notify_many(db, user_ids, message, complaint_id)

    monkeypatch.setattr(sla_job, "notify_many", flaky_notify_many)
    summary = run_sla_check(world.db)

    assert summary == {
        "checked": 3, "flagged": 2, "escalated": 2, "notified": 8, "errors": 1,
    }
    for complaint in (good1, good2):
        assert _fresh(world, complaint).is_overdue is True
        assert len(_escalations(world, complaint)) == 1
    # The bad complaint was rolled back on its own: no flag, no escalation,
    # no notifications; a later run can retry it.
    assert _fresh(world, bad).is_overdue is False
    assert _escalations(world, bad) == []
    assert _notifications(world, bad) == []


def test_unrouted_overdue_notifies_admins_only(world):
    complaint = _make_complaint(world, department=None)
    summary = run_sla_check(world.db)
    assert summary["flagged"] == 1
    assert summary["notified"] == 2
    notifications = _notifications(world, complaint)
    assert {n.user_id for n in notifications} == {
        world.admin.user_id, world.admin2.user_id,
    }
    assert all("unrouted" in n.message for n in notifications)


def test_linked_child_not_escalated_parent_is(world):
    parent = _make_complaint(world, title="Parent pothole")
    child = _make_complaint(world, title="Same pothole reported again")
    world.db.add(
        ComplaintLink(
            parent_complaint_id=parent.complaint_id,
            linked_complaint_id=child.complaint_id,
            created_by=world.citizen1.user_id,
        )
    )
    world.db.flush()

    summary = run_sla_check(world.db)

    assert summary["checked"] == 1
    assert _fresh(world, parent).is_overdue is True
    assert len(_escalations(world, parent)) == 1
    assert _fresh(world, child).is_overdue is False
    assert _escalations(world, child) == []
    assert _notifications(world, child) == []


# --- Workflow hooks --------------------------------------------------------


def test_resolve_clears_escalation_and_flag(world):
    complaint = _make_complaint(world, status=ComplaintStatus.IN_PROGRESS)
    _assign(world, complaint, world.worker_roads1)
    run_sla_check(world.db)
    worker_id = world.worker_roads1.user_id

    complaint = _fresh(world, complaint)
    change_status(world.db, complaint, ComplaintStatus.RESOLVED,
                  user=world.worker_roads1, remarks="Fixed.")
    world.db.commit()

    complaint = _fresh(world, complaint)
    assert complaint.is_overdue is False
    escalations = _escalations(world, complaint)
    assert len(escalations) == 1
    assert escalations[0].resolved_at is not None
    assert escalations[0].resolved_by == worker_id


def test_reject_clears_escalation_and_flag(client, world):
    complaint = _make_complaint(world)
    run_sla_check(world.db)
    officer_id, officer_name = world.officer_roads.user_id, world.officer_roads.name

    response = client.post(
        f"/api/v1/complaints/{complaint.complaint_id}/reject",
        headers=_headers(world.officer_roads),
        json={"reason": "Not a valid civic infrastructure issue."},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["is_overdue"] is False
    assert body["active_escalation"] is None
    assert len(body["escalation_history"]) == 1
    assert body["escalation_history"][0]["is_active"] is False
    assert body["escalation_history"][0]["resolved_by_name"] == officer_name
    escalations = _escalations(world, complaint)
    assert escalations[0].resolved_at is not None
    assert escalations[0].resolved_by == officer_id


def test_reassign_does_not_resolve_escalation(client, world):
    complaint = _make_complaint(world, status=ComplaintStatus.ASSIGNED)
    _assign(world, complaint, world.worker_roads1)
    run_sla_check(world.db)

    response = client.post(
        f"/api/v1/complaints/{complaint.complaint_id}/assign",
        headers=_headers(world.officer_roads),
        json={"worker_id": world.worker_roads2.user_id},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["is_overdue"] is True
    assert body["active_escalation"] is not None
    escalations = _escalations(world, complaint)
    assert len(escalations) == 1
    assert escalations[0].resolved_at is None


def test_reopened_complaint_escalates_again(world):
    complaint = _make_complaint(world, status=ComplaintStatus.IN_PROGRESS)
    _assign(world, complaint, world.worker_roads1)
    run_sla_check(world.db)
    notifications_before = len(_notifications(world, complaint))

    complaint = _fresh(world, complaint)
    change_status(world.db, complaint, ComplaintStatus.RESOLVED,
                  user=world.worker_roads1, remarks="Fixed.")
    world.db.commit()
    complaint = _fresh(world, complaint)
    change_status(world.db, complaint, ComplaintStatus.REOPENED,
                  user=world.citizen1, remarks="The pothole is back again.")
    world.db.commit()

    complaint = _fresh(world, complaint)
    assert complaint.reopen_count == 1
    assert complaint.is_overdue is False
    assert complaint.sla_deadline > datetime.now(UTC)  # fresh SLA period

    # The new period also lapses.
    complaint.sla_deadline = datetime.now(UTC) - timedelta(hours=1)
    world.db.commit()
    summary = run_sla_check(world.db)

    assert summary["flagged"] == 1
    assert summary["escalated"] == 1
    escalations = _escalations(world, complaint)
    assert len(escalations) == 2
    assert escalations[0].resolved_at is not None  # first period, resolved
    assert escalations[1].resolved_at is None  # second period, active
    assert _fresh(world, complaint).is_overdue is True
    assert len(_notifications(world, complaint)) == notifications_before + 4


def test_parent_rejection_frees_child_and_resolves_its_escalation(world):
    parent = _make_complaint(world, title="Parent pothole")
    child = _make_complaint(world, title="Linked pothole")
    world.db.add(
        ComplaintLink(
            parent_complaint_id=parent.complaint_id,
            linked_complaint_id=child.complaint_id,
            created_by=world.citizen1.user_id,
        )
    )
    # The child was escalated before it was linked.
    _make_escalation(world, child, escalated_at=datetime.now(UTC))
    world.db.flush()

    parent = _fresh(world, parent)
    change_status(world.db, parent, ComplaintStatus.REJECTED,
                  user=world.officer_roads, remarks="Duplicate of another report.")
    world.db.commit()

    child = _fresh(world, child)
    assert child.status is ComplaintStatus.SUBMITTED
    assert child.is_overdue is False
    assert child.sla_deadline > datetime.now(UTC)  # fresh SLA period
    escalations = _escalations(world, child)
    assert len(escalations) == 1
    assert escalations[0].resolved_at is not None
    assert escalations[0].resolved_by is None  # system transition


# --- GET /api/v1/escalations ------------------------------------------------


@pytest.fixture()
def escalated_world(world):
    """Escalations in roads / sanitation / unrouted, controlled times."""
    now = datetime.now(UTC)
    roads_complaint = _make_complaint(
        world, deadline_hours=-2.5, title="Roads pothole", reopen_count=2,
    )
    _assign(world, roads_complaint, world.worker_roads1)
    roads_escalation = _make_escalation(
        world, roads_complaint, escalated_at=now - timedelta(hours=1)
    )
    sanitation_complaint = _make_complaint(
        world, department="sanitation", deadline_hours=-10, title="Garbage pile",
    )
    sanitation_escalation = _make_escalation(
        world, sanitation_complaint, escalated_at=now - timedelta(hours=2)
    )
    unrouted_complaint = _make_complaint(
        world, department=None, deadline_hours=-1, title="Mystery issue",
    )
    unrouted_escalation = _make_escalation(
        world, unrouted_complaint, escalated_at=now - timedelta(minutes=30)
    )
    world.db.commit()
    return SimpleNamespace(
        world=world,
        roads_complaint=roads_complaint,
        roads_escalation=roads_escalation,
        sanitation_complaint=sanitation_complaint,
        sanitation_escalation=sanitation_escalation,
        unrouted_complaint=unrouted_complaint,
        unrouted_escalation=unrouted_escalation,
    )


def test_escalations_list_scoping_and_contract(client, escalated_world):
    world = escalated_world.world

    # Officer: own department only, exact item contract.
    response = client.get(
        "/api/v1/escalations", headers=_headers(world.officer_roads)
    )
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["page"] == 1
    assert body["page_size"] == 20
    item = body["items"][0]
    assert set(item.keys()) == ESCALATION_ITEM_KEYS
    assert item["id"] == escalated_world.roads_escalation.escalation_id
    assert item["complaint_id"] == escalated_world.roads_complaint.complaint_id
    assert item["complaint_reference"] == escalated_world.roads_complaint.reference
    assert item["complaint_title"] == "Roads pothole"
    assert item["complaint_status"] == "SUBMITTED"
    assert item["department_id"] == world.roads.department_id
    assert item["department_name"] == "Roads and Public Works"
    assert item["category_name"] == "Road damage"
    assert item["current_worker_name"] == "Roads Worker One"
    assert item["overdue_by_hours"] == pytest.approx(2.5, abs=0.05)
    assert item["resolved_at"] is None
    assert item["resolved_by_name"] is None
    assert item["is_active"] is True
    assert item["reopen_count"] == 2

    # Sanitation officer sees only sanitation; roads item is invisible.
    response = client.get(
        "/api/v1/escalations", headers=_headers(world.officer_sanitation)
    )
    items = response.json()["items"]
    assert [i["complaint_title"] for i in items] == ["Garbage pile"]
    assert items[0]["current_worker_name"] is None

    # Admin: all departments plus unrouted, newest first.
    response = client.get("/api/v1/escalations", headers=_headers(world.admin))
    body = response.json()
    assert body["total"] == 3
    assert [i["complaint_title"] for i in body["items"]] == [
        "Mystery issue", "Roads pothole", "Garbage pile",
    ]
    unrouted = body["items"][0]
    assert unrouted["department_id"] is None
    assert unrouted["department_name"] is None

    # Admin department filter.
    response = client.get(
        f"/api/v1/escalations?department_id={world.sanitation.department_id}",
        headers=_headers(world.admin),
    )
    assert [i["complaint_title"] for i in response.json()["items"]] == [
        "Garbage pile"
    ]


def test_escalations_officer_department_param_forbidden(client, escalated_world):
    world = escalated_world.world
    for department_id in (world.roads.department_id, world.sanitation.department_id):
        response = client.get(
            f"/api/v1/escalations?department_id={department_id}",
            headers=_headers(world.officer_roads),
        )
        assert response.status_code == 403


def test_escalations_active_filter_and_resolved_info(client, escalated_world):
    world = escalated_world.world
    escalation = world.db.get(
        Escalation, escalated_world.roads_escalation.escalation_id
    )
    escalation.resolved_at = datetime.now(UTC)
    escalation.resolved_by = world.admin.user_id
    world.db.commit()

    active = client.get(
        "/api/v1/escalations?active=true", headers=_headers(world.admin)
    ).json()
    assert active["total"] == 2
    assert all(i["is_active"] for i in active["items"])

    resolved = client.get(
        "/api/v1/escalations?active=false", headers=_headers(world.admin)
    ).json()
    assert resolved["total"] == 1
    item = resolved["items"][0]
    assert item["complaint_title"] == "Roads pothole"
    assert item["is_active"] is False
    assert item["resolved_at"] is not None
    assert item["resolved_by_name"] == "Admin"

    everything = client.get(
        "/api/v1/escalations", headers=_headers(world.admin)
    ).json()
    assert everything["total"] == 3


def test_escalations_roles_and_pagination(client, escalated_world):
    world = escalated_world.world
    assert client.get("/api/v1/escalations").status_code == 401
    assert client.get(
        "/api/v1/escalations", headers=_headers(world.citizen1)
    ).status_code == 403
    assert client.get(
        "/api/v1/escalations", headers=_headers(world.worker_roads1)
    ).status_code == 403

    page1 = client.get(
        "/api/v1/escalations?page=1&page_size=2", headers=_headers(world.admin)
    ).json()
    assert page1["total"] == 3
    assert page1["page"] == 1
    assert page1["page_size"] == 2
    assert len(page1["items"]) == 2
    page2 = client.get(
        "/api/v1/escalations?page=2&page_size=2", headers=_headers(world.admin)
    ).json()
    assert len(page2["items"]) == 1
    assert page1["items"][0]["id"] != page2["items"][0]["id"]

    assert client.get(
        "/api/v1/escalations?page=0", headers=_headers(world.admin)
    ).status_code == 422
    assert client.get(
        "/api/v1/escalations?page_size=101", headers=_headers(world.admin)
    ).status_code == 422


def test_overdue_by_hours_clamped_at_zero(client, world):
    # A resolved escalation whose complaint deadline is in the future
    # (e.g. after a reopen) reports 0.0, never a negative value.
    complaint = _make_complaint(world, deadline_hours=5)
    _make_escalation(
        world,
        complaint,
        escalated_at=datetime.now(UTC) - timedelta(days=1),
        resolved_at=datetime.now(UTC) - timedelta(hours=12),
        resolved_by=world.admin.user_id,
    )
    world.db.commit()
    body = client.get(
        "/api/v1/escalations?active=false", headers=_headers(world.admin)
    ).json()
    assert body["items"][0]["overdue_by_hours"] == 0.0


# --- Complaint detail visibility --------------------------------------------


def test_detail_escalation_visibility_by_role(client, world):
    complaint = _make_complaint(
        world, status=ComplaintStatus.IN_PROGRESS, deadline_hours=-3,
    )
    _assign(world, complaint, world.worker_roads1)
    run_sla_check(world.db)
    escalation_id = _escalations(world, complaint)[0].escalation_id
    url = f"/api/v1/complaints/{complaint.complaint_id}"

    for viewer in (world.officer_roads, world.admin):
        body = client.get(url, headers=_headers(viewer)).json()
        assert body["is_overdue"] is True
        assert set(body["active_escalation"].keys()) == {
            "id", "escalated_at", "sla_deadline", "overdue_by_hours",
        }
        assert body["active_escalation"]["id"] == escalation_id
        assert body["active_escalation"]["overdue_by_hours"] == pytest.approx(
            3.0, abs=0.05
        )
        assert len(body["escalation_history"]) == 1
        history = body["escalation_history"][0]
        assert set(history.keys()) == {
            "id", "escalated_at", "sla_deadline", "overdue_by_hours",
            "resolved_at", "resolved_by_name", "is_active",
        }
        assert history["is_active"] is True
        assert history["resolved_at"] is None
        assert history["resolved_by_name"] is None

    for viewer in (world.citizen1, world.worker_roads1):
        body = client.get(url, headers=_headers(viewer)).json()
        assert body["is_overdue"] is True  # overdue marker still visible
        assert body["active_escalation"] is None
        assert body["escalation_history"] == []


def test_detail_history_after_resolve(client, world):
    complaint = _make_complaint(world, status=ComplaintStatus.IN_PROGRESS)
    _assign(world, complaint, world.worker_roads1)
    run_sla_check(world.db)
    complaint = _fresh(world, complaint)
    change_status(world.db, complaint, ComplaintStatus.RESOLVED,
                  user=world.worker_roads1, remarks="Fixed.")
    world.db.commit()

    body = client.get(
        f"/api/v1/complaints/{complaint.complaint_id}",
        headers=_headers(world.officer_roads),
    ).json()
    assert body["active_escalation"] is None
    assert len(body["escalation_history"]) == 1
    history = body["escalation_history"][0]
    assert history["is_active"] is False
    assert history["resolved_at"] is not None
    assert history["resolved_by_name"] == "Roads Worker One"


# --- CLI, scheduler, lifespan, settings -------------------------------------


def test_cli_main_prints_summary(world, capsys):
    complaint = _make_complaint(world)
    assert main(world.db) == 0
    out = capsys.readouterr().out
    assert "SLA check complete" in out
    assert "checked: 1" in out
    assert "flagged: 1" in out
    assert "escalated: 1" in out
    assert "notified: 4" in out
    assert "errors: 0" in out
    assert _fresh(world, complaint).is_overdue is True


def test_scheduler_registration_and_shutdown():
    scheduler = start_scheduler(interval_minutes=0.5)
    try:
        assert scheduler.running
        job = scheduler.get_job(sla_job.JOB_ID)
        assert job is not None
        assert job.trigger.interval == timedelta(seconds=30)
        assert job.max_instances == 1
        assert job.coalesce is True
    finally:
        stop_scheduler(scheduler, wait=False)
    assert not scheduler.running


def test_scheduler_rejects_nonpositive_interval():
    with pytest.raises(ValueError, match="positive"):
        start_scheduler(interval_minutes=0)


def test_lifespan_starts_and_stops_scheduler_when_enabled(monkeypatch):
    calls = []
    sentinel = object()
    monkeypatch.setattr(
        main_module, "start_scheduler",
        lambda: calls.append("start") or sentinel,
    )
    monkeypatch.setattr(
        main_module, "stop_scheduler",
        lambda scheduler: calls.append(("stop", scheduler)),
    )
    monkeypatch.setattr(get_settings(), "enable_scheduler", True)

    with TestClient(main_module.app):
        assert calls == ["start"]
    assert calls == ["start", ("stop", sentinel)]


def test_lifespan_skips_scheduler_when_disabled(monkeypatch):
    calls = []
    monkeypatch.setattr(
        main_module, "start_scheduler", lambda: calls.append("start")
    )
    monkeypatch.setattr(get_settings(), "enable_scheduler", False)

    with TestClient(main_module.app):
        pass
    assert calls == []


def test_settings_defaults_without_env(monkeypatch):
    # An existing .env lacking the Step 8 keys must still work.
    monkeypatch.delenv("ENABLE_SCHEDULER", raising=False)
    monkeypatch.delenv("SLA_CHECK_INTERVAL_MINUTES", raising=False)
    settings = Settings(_env_file=None)
    assert settings.enable_scheduler is True
    assert settings.sla_check_interval_minutes == 15
