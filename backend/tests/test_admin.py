"""Step 7 tests: administrator configuration.

Covers admin-only guards on every new endpoint, user create/update
rules (staff department requirement, duplicate email, password policy,
busy-worker 409, self/last-admin protection, deactivation invalidating
login + existing tokens, reactivation), department/category CRUD with
duplicate-name 409 and positive-SLA validation, configuration changes
affecting future complaints only, inactive categories hidden from
citizens, audit rows for every admin action (incl. routing fixes), and
audit-log pagination/filters. No response ever contains a password hash.
"""

import io
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from PIL import Image
from sqlalchemy import select

from app.core.config import get_settings
from app.core.security import create_access_token, hash_password
from app.models import (
    Assignment,
    AuditLog,
    Complaint,
    ComplaintCategory,
    ComplaintStatus,
    Department,
    User,
    UserRole,
)
from app.services.geo import make_point

_PASSWORD_HASH = hash_password("Demo@1234")
STRONG = "Strong@123"


@pytest.fixture(autouse=True)
def upload_dir(tmp_path, monkeypatch):
    root = tmp_path / "uploads"
    root.mkdir()
    monkeypatch.setattr(get_settings(), "upload_dir", str(root))
    return root


def _user(db, name, email, role, department_id=None, phone=None, is_active=True):
    user = User(
        name=name,
        email=email,
        password_hash=_PASSWORD_HASH,
        role=role,
        department_id=department_id,
        phone=phone,
        is_active=is_active,
    )
    db.add(user)
    db.flush()
    return user


@pytest.fixture()
def world(db_session):
    roads = Department(department_name="Roads and Public Works")
    sanitation = Department(department_name="Sanitation")
    inactive_dept = Department(department_name="Old Department", is_active=False)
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
    retired = ComplaintCategory(
        category_name="Retired category",
        department_id=roads.department_id,
        sla_hours=48,
        is_active=False,
    )
    db_session.add_all([road_damage, garbage, retired])
    db_session.flush()
    return SimpleNamespace(
        db=db_session,
        roads=roads,
        sanitation=sanitation,
        inactive_dept=inactive_dept,
        road_damage=road_damage,
        garbage=garbage,
        retired=retired,
        admin=_user(db_session, "Admin", "admin@civictrack.test", UserRole.ADMIN),
        officer_roads=_user(
            db_session, "Roads Officer", "officer.roads@civictrack.test",
            UserRole.OFFICER, roads.department_id,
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


def _admin(world):
    return _headers(world.admin)


def _audit_rows(world, action=None):
    query = select(AuditLog).order_by(AuditLog.log_id)
    if action:
        query = query.where(AuditLog.action == action)
    return list(world.db.scalars(query))


def _make_complaint(world, *, status=ComplaintStatus.SUBMITTED, category=None,
                    department_id="roads", sla_hours=168):
    dept_id = (
        world.roads.department_id if department_id == "roads" else department_id
    )
    complaint = Complaint(
        user_id=world.citizen1.user_id,
        category_id=(category or world.road_damage).category_id,
        department_id=dept_id,
        title="Large pothole",
        description="A detailed description of the reported issue.",
        latitude=27.7172,
        longitude=85.3240,
        location=make_point(27.7172, 85.3240),
        status=status,
        sla_deadline=datetime.now(UTC) + timedelta(hours=sla_hours),
    )
    world.db.add(complaint)
    world.db.flush()
    return complaint


def _assign(world, complaint, worker, is_current=True):
    assignment = Assignment(
        complaint_id=complaint.complaint_id,
        officer_id=world.officer_roads.user_id,
        worker_id=worker.user_id,
        is_current=is_current,
    )
    world.db.add(assignment)
    world.db.flush()
    return assignment


def _jpeg():
    buffer = io.BytesIO()
    Image.new("RGB", (64, 48), (180, 60, 40)).save(buffer, format="JPEG")
    return buffer.getvalue()


def _submit(client, world, category_id):
    return client.post(
        "/api/v1/complaints",
        headers=_headers(world.citizen1),
        data={
            "title": "Broken streetlight",
            "description": "The streetlight has not worked for a week.",
            "category_id": str(category_id),
            "latitude": "27.7172",
            "longitude": "85.3240",
        },
        files=[("images", ("photo.jpg", _jpeg(), "image/jpeg"))],
    )


# --- Guards -----------------------------------------------------------------

ADMIN_CALLS = [
    ("get", "/api/v1/admin/users", None),
    ("post", "/api/v1/admin/users", {"name": "X Y", "email": "x@civictrack.test",
                                     "password": STRONG}),
    ("patch", "/api/v1/admin/users/1", {"name": "New Name"}),
    ("get", "/api/v1/admin/audit-log", None),
    ("get", "/api/v1/departments", None),
    ("post", "/api/v1/departments", {"department_name": "Parks"}),
    ("patch", "/api/v1/departments/1", {"description": "x"}),
    ("post", "/api/v1/categories", {"category_name": "Parks issue", "sla_hours": 24}),
    ("patch", "/api/v1/categories/1", {"sla_hours": 12}),
]


@pytest.mark.parametrize("method,url,payload", ADMIN_CALLS)
@pytest.mark.parametrize("role", ["citizen1", "officer_roads", "worker_roads1"])
def test_non_admin_forbidden(client, world, method, url, payload, role):
    kwargs = {"headers": _headers(getattr(world, role))}
    if payload is not None:
        kwargs["json"] = payload
    response = getattr(client, method)(url, **kwargs)
    assert response.status_code == 403


@pytest.mark.parametrize("method,url,payload", ADMIN_CALLS)
def test_unauthenticated_401(client, world, method, url, payload):
    kwargs = {"json": payload} if payload is not None else {}
    response = getattr(client, method)(url, **kwargs)
    assert response.status_code == 401


def test_include_inactive_categories_admin_only(client, world):
    url = "/api/v1/categories?include_inactive=true"
    assert client.get(url, headers=_headers(world.citizen1)).status_code == 403
    assert client.get(url, headers=_headers(world.officer_roads)).status_code == 403
    response = client.get(url, headers=_admin(world))
    assert response.status_code == 200
    names = [item["category_name"] for item in response.json()["items"]]
    assert "Retired category" in names


# --- Users: list ------------------------------------------------------------


def test_list_users_filters_search_pagination_no_hash(client, world):
    response = client.get("/api/v1/admin/users", headers=_admin(world))
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 6
    assert "password" not in response.text
    assert _PASSWORD_HASH not in response.text
    officer = next(i for i in body["items"] if i["role"] == "OFFICER")
    assert officer["department_name"] == "Roads and Public Works"

    by_role = client.get(
        "/api/v1/admin/users?role=WORKER", headers=_admin(world)
    ).json()
    assert by_role["total"] == 2
    by_dept = client.get(
        f"/api/v1/admin/users?department_id={world.sanitation.department_id}",
        headers=_admin(world),
    ).json()
    assert by_dept["total"] == 0
    by_search = client.get(
        "/api/v1/admin/users?search=citizen1@", headers=_admin(world)
    ).json()
    assert [i["email"] for i in by_search["items"]] == ["citizen1@civictrack.test"]
    by_name = client.get(
        "/api/v1/admin/users?search=worker%20two", headers=_admin(world)
    ).json()
    assert by_name["total"] == 1
    page = client.get(
        "/api/v1/admin/users?page=2&page_size=4", headers=_admin(world)
    ).json()
    assert page["total"] == 6 and len(page["items"]) == 2
    bad = client.get("/api/v1/admin/users?page=0", headers=_admin(world))
    assert bad.status_code == 422


# --- Users: create ----------------------------------------------------------


def test_create_officer_and_worker_with_department(client, world):
    response = client.post(
        "/api/v1/admin/users",
        headers=_admin(world),
        json={
            "name": "New Officer",
            "email": "Officer.New@CivicTrack.test",
            "password": STRONG,
            "role": "OFFICER",
            "department_id": world.sanitation.department_id,
        },
    )
    assert response.status_code == 201
    body = response.json()
    assert body["email"] == "officer.new@civictrack.test"
    assert body["department_name"] == "Sanitation"
    assert "password" not in response.text
    # The new officer can log in immediately.
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "officer.new@civictrack.test", "password": STRONG},
    )
    assert login.status_code == 200
    rows = _audit_rows(world, "user.create")
    assert len(rows) == 1
    assert rows[0].entity_type == "user"
    assert rows[0].entity_id == body["user_id"]
    assert rows[0].user_id == world.admin.user_id
    assert rows[0].details["new"]["role"] == "OFFICER"
    assert "password" not in str(rows[0].details)


@pytest.mark.parametrize("role", ["OFFICER", "WORKER"])
def test_create_staff_without_department_422(client, world, role):
    response = client.post(
        "/api/v1/admin/users",
        headers=_admin(world),
        json={"name": "No Dept", "email": "nodept@civictrack.test",
              "password": STRONG, "role": role},
    )
    assert response.status_code == 422


def test_create_staff_unknown_or_inactive_department_422(client, world):
    for dept_id in (99999, world.inactive_dept.department_id):
        response = client.post(
            "/api/v1/admin/users",
            headers=_admin(world),
            json={"name": "Bad Dept", "email": f"bad{dept_id}@civictrack.test",
                  "password": STRONG, "role": "WORKER", "department_id": dept_id},
        )
        assert response.status_code == 422


@pytest.mark.parametrize("role", ["CITIZEN", "ADMIN"])
def test_create_non_staff_with_department_422(client, world, role):
    response = client.post(
        "/api/v1/admin/users",
        headers=_admin(world),
        json={"name": "Has Dept", "email": "hasdept@civictrack.test",
              "password": STRONG, "role": role,
              "department_id": world.roads.department_id},
    )
    assert response.status_code == 422


def test_create_duplicate_email_409_and_weak_password_422(client, world):
    duplicate = client.post(
        "/api/v1/admin/users",
        headers=_admin(world),
        json={"name": "Copy Cat", "email": "CITIZEN1@civictrack.test",
              "password": STRONG},
    )
    assert duplicate.status_code == 409
    weak = client.post(
        "/api/v1/admin/users",
        headers=_admin(world),
        json={"name": "Weak Pass", "email": "weak@civictrack.test",
              "password": "weak"},
    )
    assert weak.status_code == 422


# --- Users: update ----------------------------------------------------------


def test_update_user_name_phone_role_department_audit(client, world):
    url = f"/api/v1/admin/users/{world.citizen2.user_id}"
    response = client.patch(
        url,
        headers=_admin(world),
        json={"name": "Citizen Two Updated", "role": "OFFICER",
              "department_id": world.sanitation.department_id},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["role"] == "OFFICER"
    assert body["department_name"] == "Sanitation"
    rows = _audit_rows(world, "user.update")
    assert len(rows) == 1
    assert rows[0].details["old"]["role"] == "CITIZEN"
    assert rows[0].details["new"]["role"] == "OFFICER"
    assert rows[0].details["new"]["department_id"] == world.sanitation.department_id
    assert "email" not in rows[0].details["new"]  # unchanged fields omitted


def test_promote_citizen_to_officer_without_department_422(client, world):
    response = client.patch(
        f"/api/v1/admin/users/{world.citizen2.user_id}",
        headers=_admin(world),
        json={"role": "OFFICER"},
    )
    assert response.status_code == 422


def test_demote_officer_to_citizen_clears_department(client, world):
    response = client.patch(
        f"/api/v1/admin/users/{world.officer_roads.user_id}",
        headers=_admin(world),
        json={"role": "CITIZEN"},
    )
    assert response.status_code == 200
    assert response.json()["department_id"] is None


def test_update_user_email_change_rejected_and_unknown_404(client, world):
    response = client.patch(
        f"/api/v1/admin/users/{world.citizen1.user_id}",
        headers=_admin(world),
        json={"email": "new@civictrack.test"},
    )
    assert response.status_code == 422
    missing = client.patch(
        "/api/v1/admin/users/99999", headers=_admin(world), json={"name": "Ghost"}
    )
    assert missing.status_code == 404


def test_deactivate_blocks_login_and_existing_token_then_reactivate(client, world):
    url = f"/api/v1/admin/users/{world.citizen1.user_id}"
    old_headers = _headers(world.citizen1)
    response = client.patch(url, headers=_admin(world), json={"is_active": False})
    assert response.status_code == 200
    assert response.json()["is_active"] is False
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "citizen1@civictrack.test", "password": "Demo@1234"},
    )
    assert login.status_code == 403
    me = client.get("/api/v1/auth/me", headers=old_headers)
    assert me.status_code == 403
    # Inactive filter sees them.
    inactive = client.get(
        "/api/v1/admin/users?is_active=false", headers=_admin(world)
    ).json()
    assert [i["email"] for i in inactive["items"]] == ["citizen1@civictrack.test"]
    # Reactivation restores login.
    assert client.patch(
        url, headers=_admin(world), json={"is_active": True}
    ).status_code == 200
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "citizen1@civictrack.test", "password": "Demo@1234"},
    )
    assert login.status_code == 200


def test_deactivate_busy_worker_409_until_work_done(client, world):
    complaint = _make_complaint(world, status=ComplaintStatus.IN_PROGRESS)
    _assign(world, complaint, world.worker_roads1)
    url = f"/api/v1/admin/users/{world.worker_roads1.user_id}"
    assert client.patch(
        url, headers=_admin(world), json={"is_active": False}
    ).status_code == 409
    # Moving department or changing role is blocked too.
    assert client.patch(
        url, headers=_admin(world),
        json={"department_id": world.sanitation.department_id},
    ).status_code == 409
    assert client.patch(
        url, headers=_admin(world), json={"role": "CITIZEN"}
    ).status_code == 409
    # Name edits still work while busy.
    assert client.patch(
        url, headers=_admin(world), json={"name": "Busy Worker"}
    ).status_code == 200
    # Once resolved (assignment no longer open), deactivation succeeds.
    complaint.status = ComplaintStatus.RESOLVED
    world.db.flush()
    assert client.patch(
        url, headers=_admin(world), json={"is_active": False}
    ).status_code == 200


def test_deactivate_worker_after_reassignment(client, world):
    complaint = _make_complaint(world, status=ComplaintStatus.ASSIGNED)
    _assign(world, complaint, world.worker_roads1, is_current=False)
    _assign(world, complaint, world.worker_roads2, is_current=True)
    response = client.patch(
        f"/api/v1/admin/users/{world.worker_roads1.user_id}",
        headers=_admin(world),
        json={"is_active": False},
    )
    assert response.status_code == 200


def test_admin_cannot_deactivate_or_demote_self(client, world):
    url = f"/api/v1/admin/users/{world.admin.user_id}"
    assert client.patch(
        url, headers=_admin(world), json={"is_active": False}
    ).status_code == 409
    assert client.patch(
        url, headers=_admin(world), json={"role": "CITIZEN"}
    ).status_code == 409
    # With a second admin, demoting the *other* admin works.
    other = _user(world.db, "Admin Two", "admin2@civictrack.test", UserRole.ADMIN)
    response = client.patch(
        f"/api/v1/admin/users/{other.user_id}",
        headers=_admin(world),
        json={"role": "CITIZEN"},
    )
    assert response.status_code == 200


def test_noop_update_writes_no_audit_row(client, world):
    response = client.patch(
        f"/api/v1/admin/users/{world.citizen1.user_id}",
        headers=_admin(world),
        json={"name": "Citizen One"},
    )
    assert response.status_code == 200
    assert _audit_rows(world) == []


# --- Departments ------------------------------------------------------------


def test_department_crud_duplicate_and_audit(client, world):
    created = client.post(
        "/api/v1/departments",
        headers=_admin(world),
        json={"department_name": "Parks and Gardens", "description": "Parks"},
    )
    assert created.status_code == 201
    dept_id = created.json()["department_id"]
    duplicate = client.post(
        "/api/v1/departments",
        headers=_admin(world),
        json={"department_name": "parks and gardens"},
    )
    assert duplicate.status_code == 409
    rename_clash = client.patch(
        f"/api/v1/departments/{dept_id}",
        headers=_admin(world),
        json={"department_name": "Sanitation"},
    )
    assert rename_clash.status_code == 409
    updated = client.patch(
        f"/api/v1/departments/{dept_id}",
        headers=_admin(world),
        json={"description": "Parks and trees", "is_active": False},
    )
    assert updated.status_code == 200
    assert updated.json()["is_active"] is False
    # Inactive departments still listed for admin; filter works.
    all_depts = client.get("/api/v1/departments", headers=_admin(world)).json()
    assert all_depts["total"] == 4
    active = client.get(
        "/api/v1/departments?is_active=true", headers=_admin(world)
    ).json()
    assert active["total"] == 2
    missing = client.patch(
        "/api/v1/departments/99999", headers=_admin(world), json={"description": "x"}
    )
    assert missing.status_code == 404
    actions = [row.action for row in _audit_rows(world)]
    assert actions == ["department.create", "department.update"]
    update_row = _audit_rows(world, "department.update")[0]
    assert update_row.details["old"]["is_active"] is True
    assert update_row.details["new"]["is_active"] is False


def test_deactivate_department_with_staff_and_categories_allowed(client, world):
    response = client.patch(
        f"/api/v1/departments/{world.roads.department_id}",
        headers=_admin(world),
        json={"is_active": False},
    )
    assert response.status_code == 200
    # Existing officer still logs in and lists workers.
    workers = client.get(
        "/api/v1/departments/me/workers", headers=_headers(world.officer_roads)
    )
    assert workers.status_code == 200
    assert workers.json()["total"] == 2
    # But nothing new maps into the inactive department.
    category = client.post(
        "/api/v1/categories",
        headers=_admin(world),
        json={"category_name": "Bridge damage", "sla_hours": 72,
              "department_id": world.roads.department_id},
    )
    assert category.status_code == 422


# --- Categories -------------------------------------------------------------


def test_category_crud_duplicate_sla_and_audit(client, world):
    created = client.post(
        "/api/v1/categories",
        headers=_admin(world),
        json={"category_name": "Park maintenance", "sla_hours": 96,
              "department_id": world.sanitation.department_id},
    )
    assert created.status_code == 201
    assert created.json()["department_name"] == "Sanitation"
    category_id = created.json()["category_id"]
    assert client.post(
        "/api/v1/categories", headers=_admin(world),
        json={"category_name": "park maintenance", "sla_hours": 10},
    ).status_code == 409
    assert client.patch(
        f"/api/v1/categories/{category_id}", headers=_admin(world),
        json={"category_name": "Road damage"},
    ).status_code == 409
    for bad_sla in (0, -5):
        assert client.post(
            "/api/v1/categories", headers=_admin(world),
            json={"category_name": f"Bad SLA {bad_sla}", "sla_hours": bad_sla},
        ).status_code == 422
        assert client.patch(
            f"/api/v1/categories/{category_id}", headers=_admin(world),
            json={"sla_hours": bad_sla},
        ).status_code == 422
    assert client.post(
        "/api/v1/categories", headers=_admin(world),
        json={"category_name": "Ghost dept", "sla_hours": 10,
              "department_id": 99999},
    ).status_code == 422
    updated = client.patch(
        f"/api/v1/categories/{category_id}", headers=_admin(world),
        json={"sla_hours": 120, "department_id": None},
    )
    assert updated.status_code == 200
    assert updated.json()["department_id"] is None
    assert client.patch(
        "/api/v1/categories/99999", headers=_admin(world), json={"sla_hours": 5}
    ).status_code == 404
    actions = [row.action for row in _audit_rows(world)]
    assert actions == ["category.create", "category.update"]
    update_row = _audit_rows(world, "category.update")[0]
    assert update_row.details["old"] == {
        "department_id": world.sanitation.department_id, "sla_hours": 96
    }
    assert update_row.details["new"] == {"department_id": None, "sla_hours": 120}


def test_category_remap_affects_future_complaints_only(client, world):
    existing = _make_complaint(world)  # roads, deadline +168h
    old_deadline = existing.sla_deadline
    response = client.patch(
        f"/api/v1/categories/{world.road_damage.category_id}",
        headers=_admin(world),
        json={"department_id": world.sanitation.department_id, "sla_hours": 24},
    )
    assert response.status_code == 200
    world.db.refresh(existing)
    assert existing.department_id == world.roads.department_id
    assert existing.sla_deadline == old_deadline
    # A new complaint uses the new mapping and SLA.
    before = datetime.now(UTC)
    submitted = _submit(client, world, world.road_damage.category_id)
    assert submitted.status_code == 201
    body = submitted.json()
    assert body["department_id"] == world.sanitation.department_id
    deadline = datetime.fromisoformat(body["sla_deadline"])
    assert before + timedelta(hours=23) < deadline < before + timedelta(hours=25)


def test_inactive_category_hidden_and_rejected_on_submit(client, world):
    listed = client.get("/api/v1/categories", headers=_headers(world.citizen1))
    names = [item["category_name"] for item in listed.json()["items"]]
    assert "Retired category" not in names
    submitted = _submit(client, world, world.retired.category_id)
    assert submitted.status_code == 422
    # Deactivating a live category hides it immediately.
    client.patch(
        f"/api/v1/categories/{world.garbage.category_id}",
        headers=_admin(world),
        json={"is_active": False},
    )
    listed = client.get("/api/v1/categories", headers=_headers(world.citizen1))
    names = [item["category_name"] for item in listed.json()["items"]]
    assert "Garbage overflow" not in names


def test_new_category_usable_for_submission(client, world):
    created = client.post(
        "/api/v1/categories",
        headers=_admin(world),
        json={"category_name": "Streetlight failure", "sla_hours": 72,
              "department_id": world.roads.department_id},
    )
    assert created.status_code == 201
    submitted = _submit(client, world, created.json()["category_id"])
    assert submitted.status_code == 201
    assert submitted.json()["department_id"] == world.roads.department_id


# --- Audit log --------------------------------------------------------------


def test_audit_rows_for_every_admin_action_and_routing(client, world):
    client.post(
        "/api/v1/departments", headers=_admin(world),
        json={"department_name": "Parks and Gardens"},
    )
    client.patch(
        f"/api/v1/departments/{world.sanitation.department_id}",
        headers=_admin(world), json={"description": "Waste"},
    )
    client.post(
        "/api/v1/categories", headers=_admin(world),
        json={"category_name": "Park maintenance", "sla_hours": 96},
    )
    client.patch(
        f"/api/v1/categories/{world.garbage.category_id}",
        headers=_admin(world), json={"sla_hours": 12},
    )
    client.post(
        "/api/v1/admin/users", headers=_admin(world),
        json={"name": "New Citizen", "email": "new@civictrack.test",
              "password": STRONG},
    )
    client.patch(
        f"/api/v1/admin/users/{world.citizen2.user_id}",
        headers=_admin(world), json={"phone": "+977-9800000002"},
    )
    unrouted = _make_complaint(world, department_id=None)
    routed = client.patch(
        f"/api/v1/complaints/{unrouted.complaint_id}/department",
        headers=_admin(world),
        json={"department_id": world.roads.department_id},
    )
    assert routed.status_code == 200
    actions = [row.action for row in _audit_rows(world)]
    assert actions == [
        "department.create",
        "department.update",
        "category.create",
        "category.update",
        "user.create",
        "user.update",
        "complaint.route_department",
    ]
    routing = _audit_rows(world, "complaint.route_department")[0]
    assert routing.details["old"] == {"department_id": None}
    assert routing.details["new"] == {
        "department_id": world.roads.department_id
    }


def test_audit_log_pagination_filters_newest_first(client, world):
    for index in range(3):
        client.post(
            "/api/v1/departments", headers=_admin(world),
            json={"department_name": f"Department {index}"},
        )
    client.post(
        "/api/v1/categories", headers=_admin(world),
        json={"category_name": "Park maintenance", "sla_hours": 96},
    )
    page1 = client.get(
        "/api/v1/admin/audit-log?page=1&page_size=2", headers=_admin(world)
    ).json()
    assert page1["total"] == 4
    assert len(page1["items"]) == 2
    # Newest first: the category create is the most recent action.
    assert page1["items"][0]["action"] == "category.create"
    assert page1["items"][0]["actor_name"] == "Admin"
    assert page1["items"][0]["details"]["new"]["category_name"] == "Park maintenance"
    page2 = client.get(
        "/api/v1/admin/audit-log?page=2&page_size=2", headers=_admin(world)
    ).json()
    assert len(page2["items"]) == 2
    ids = [i["log_id"] for i in page1["items"] + page2["items"]]
    assert len(set(ids)) == 4
    by_action = client.get(
        "/api/v1/admin/audit-log?action=department.create", headers=_admin(world)
    ).json()
    assert by_action["total"] == 3
    by_entity = client.get(
        "/api/v1/admin/audit-log?entity_type=category", headers=_admin(world)
    ).json()
    assert by_entity["total"] == 1
    by_actor = client.get(
        f"/api/v1/admin/audit-log?actor_id={world.admin.user_id}",
        headers=_admin(world),
    ).json()
    assert by_actor["total"] == 4
    by_other_actor = client.get(
        f"/api/v1/admin/audit-log?actor_id={world.citizen1.user_id}",
        headers=_admin(world),
    ).json()
    assert by_other_actor["total"] == 0
