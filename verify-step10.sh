#!/usr/bin/env bash
# CivicTrack Step 10 final verification for macOS (includes the Step 0-9 checks).
# Run from the civictrack folder:  bash verify-step10.sh
#
# Checks: tool versions, Docker/PostGIS startup, PostGIS version,
# backend install + Alembic migration + seed (twice) + pytest + ruff,
# frontend install + build + lint, the live health endpoint, and a live
# authentication smoke test (Google-only: /auth/login and /auth/register
# 404, invalid Google credential 401/503, /auth/me role check for each
# seeded role using a locally minted JWT — no password login exists and
# no app backdoor is added; real Google sign-in is verified manually),
# a complaint smoke test (categories, submit with photo, duplicate
# check near/far, detail/history/image access, linking, officer queue),
# an officer smoke test (workers list, assign, reassign, citizen
# timeline, reject with reason, other-department officer 404), and a
# worker smoke test (former worker 403, start, note, resolve with AFTER
# photo, citizen merged timeline, worker privacy), a citizen verify/
# reopen/feedback smoke test, and an admin configuration smoke test
# (create department + category, submit into it, create officer/worker,
# busy-worker deactivation 409, resolve, deactivate, audit log), and an
# SLA escalation smoke test (submit + assign, backdate the deadline in
# the database, run the SLA CLI, officer/admin escalation lists,
# other-department exclusion, citizen 403, second CLI run creates no
# duplicates, worker resolve clears the escalation), and a notifications/
# analytics smoke test (unread count/list, mark read, read-all, other
# user's notification 404, role-scoped analytics summary/category/
# department/trend/workers/map, citizen 403 on staff analytics, public
# stats aggregates only). The verification
# server runs with ENABLE_SCHEDULER=false; the CLI path is exercised.
# The admin smoke uses unique names/emails per run, so reruns pass.
# Prints PASS/FAIL per check and exits non-zero if anything failed.

set -u

cd "$(dirname "$0")" || exit 1

PASS_COUNT=0
FAIL_COUNT=0
FAILED_CHECKS=""

pass() {
  PASS_COUNT=$((PASS_COUNT + 1))
  printf 'PASS: %s\n' "$1"
}

fail() {
  FAIL_COUNT=$((FAIL_COUNT + 1))
  FAILED_CHECKS="${FAILED_CHECKS}
  - $1"
  printf 'FAIL: %s\n' "$1"
}

# run_check "label" command args...
run_check() {
  label="$1"
  shift
  printf '\n=== %s ===\n' "$label"
  if "$@"; then
    pass "$label"
  else
    fail "$label"
  fi
}

UVICORN_PID=""
cleanup() {
  if [ -n "$UVICORN_PID" ]; then
    kill "$UVICORN_PID" 2>/dev/null
    wait "$UVICORN_PID" 2>/dev/null
  fi
}
trap cleanup EXIT INT TERM

printf 'CivicTrack Step 10 final verification (includes Step 0-9 checks)\n'
printf 'Folder: %s\n' "$(pwd)"

# --- Tool versions -------------------------------------------------------
# Docker Desktop installs its CLI here; add it if `docker` is not on PATH.
if ! command -v docker >/dev/null 2>&1; then
  if [ -x "/Applications/Docker.app/Contents/Resources/bin/docker" ]; then
    PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"
    export PATH
    printf 'Note: added Docker Desktop CLI folder to PATH for this run.\n'
  fi
fi

# The pinned backend dependencies support Python 3.11-3.13. Newer Pythons
# (for example 3.15) have no wheels for psycopg2-binary/pydantic-core and
# fail to build them, so pick a compatible interpreter explicitly.
PYTHON_BIN=""
for candidate in python3.11 python3.12 python3.13 python3; do
  if command -v "$candidate" >/dev/null 2>&1 && \
     "$candidate" -c 'import sys; raise SystemExit(0 if (3, 11) <= sys.version_info[:2] < (3, 14) else 1)' 2>/dev/null; then
    PYTHON_BIN="$candidate"
    break
  fi
done

printf '\n=== Tool versions ===\n'
docker --version || fail "docker --version (is Docker Desktop running?)"
docker compose version || fail "docker compose version"
if [ -n "$PYTHON_BIN" ]; then
  printf 'Using %s: ' "$PYTHON_BIN"
  "$PYTHON_BIN" --version
else
  fail "compatible Python 3.11-3.13 not found (install with: brew install python@3.11)"
  printf '\nSummary: %s passed, %s failed\n' "$PASS_COUNT" "$FAIL_COUNT"
  exit 1
fi
node --version || fail "node --version"
npm --version || fail "npm --version"

if ! command -v docker >/dev/null 2>&1; then
  printf '\nDocker CLI not found. Open Docker Desktop, wait until it says\n'
  printf 'it is running, then run this script again.\n'
  printf '\nSummary: %s passed, %s failed\n' "$PASS_COUNT" "$FAIL_COUNT"
  exit 1
fi

# --- Environment files ---------------------------------------------------
for pair in ".env.example:.env" "backend/.env.example:backend/.env" \
            "frontend/.env.example:frontend/.env"; do
  src="${pair%%:*}"
  dst="${pair##*:}"
  if [ ! -f "$dst" ] && [ -f "$src" ]; then
    cp "$src" "$dst"
    printf 'Created %s from %s\n' "$dst" "$src"
  fi
done

# --- Database ------------------------------------------------------------
run_check "docker compose up -d" docker compose up -d

printf '\n=== Waiting for database to become healthy (up to 90s) ===\n'
DB_HEALTHY=0
i=0
while [ "$i" -lt 18 ]; do
  status="$(docker inspect -f '{{.State.Health.Status}}' civictrack-db 2>/dev/null || echo unknown)"
  printf '  db health: %s\n' "$status"
  if [ "$status" = "healthy" ]; then
    DB_HEALTHY=1
    break
  fi
  i=$((i + 1))
  sleep 5
done
if [ "$DB_HEALTHY" -eq 1 ]; then
  pass "database container healthy"
else
  fail "database container healthy"
fi

printf '\n=== PostGIS version ===\n'
# The extension is created by the Alembic migration, which has not run yet
# on a fresh database, so create it here first (idempotent).
if docker compose exec -T db psql -U civictrack -d civictrack \
     -v ON_ERROR_STOP=1 \
     -c "CREATE EXTENSION IF NOT EXISTS postgis;" \
     -t -c "SELECT PostGIS_Version();"; then
  pass "SELECT PostGIS_Version()"
else
  fail "SELECT PostGIS_Version()"
fi

# --- Backend -------------------------------------------------------------
printf '\n=== Backend virtual environment ===\n'
SELECTED_PY_VERSION="$("$PYTHON_BIN" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
if [ -x "backend/.venv/bin/python" ]; then
  VENV_PY_VERSION="$(backend/.venv/bin/python -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")' 2>/dev/null || echo unknown)"
  if [ "$VENV_PY_VERSION" != "$SELECTED_PY_VERSION" ]; then
    printf 'Existing backend/.venv uses Python %s, selected Python is %s; recreating it.\n' \
      "$VENV_PY_VERSION" "$SELECTED_PY_VERSION"
    rm -rf backend/.venv
  fi
fi
if [ ! -x "backend/.venv/bin/python" ]; then
  if "$PYTHON_BIN" -m venv backend/.venv; then
    pass "create backend/.venv (Python $SELECTED_PY_VERSION)"
  else
    fail "create backend/.venv (Python $SELECTED_PY_VERSION)"
  fi
else
  printf 'backend/.venv already exists (Python %s)\n' "$SELECTED_PY_VERSION"
  pass "create backend/.venv (Python $SELECTED_PY_VERSION)"
fi

run_check "pip install backend requirements" \
  backend/.venv/bin/pip install -r backend/requirements.txt -r backend/requirements-dev.txt

printf '\n=== Alembic migration ===\n'
if (cd backend && .venv/bin/alembic upgrade head); then
  pass "alembic upgrade head"
else
  fail "alembic upgrade head"
fi

printf '\n=== Seed data (run twice: must be idempotent) ===\n'
if (cd backend && .venv/bin/python seed.py); then
  pass "seed.py first run"
else
  fail "seed.py first run"
fi
if (cd backend && .venv/bin/python seed.py); then
  pass "seed.py second run (idempotent)"
else
  fail "seed.py second run (idempotent)"
fi

printf '\n=== Backend tests and lint ===\n'
if (cd backend && .venv/bin/python -m pytest -q); then
  pass "pytest -q"
else
  fail "pytest -q"
fi
if (cd backend && .venv/bin/ruff check .); then
  pass "ruff check ."
else
  fail "ruff check ."
fi

# --- Frontend ------------------------------------------------------------
printf '\n=== Frontend install, build, lint ===\n'
if (cd frontend && npm install); then
  pass "npm install"
else
  fail "npm install"
fi
if (cd frontend && npm run build); then
  pass "npm run build"
else
  fail "npm run build"
fi
if (cd frontend && npm run lint); then
  pass "npm run lint"
else
  fail "npm run lint"
fi

# --- Live health + authentication smoke ----------------------------------
printf '\n=== Live health and authentication smoke ===\n'
# Pick a free port for this run and exec uvicorn so $! is the server
# itself. A fixed port + subshell PID let a previous run's server survive
# cleanup and answer later runs with older code (health/auth OK, new
# routes 404).
VERIFY_PORT="$("$PYTHON_BIN" -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()')"
export CIVICTRACK_VERIFY_PORT="$VERIFY_PORT"
printf '  verification server port: %s
' "$VERIFY_PORT"
(cd backend && ENABLE_SCHEDULER=false exec .venv/bin/uvicorn app.main:app --port "$VERIFY_PORT" >/tmp/civictrack-uvicorn.log 2>&1) &
UVICORN_PID=$!
HEALTH_OK=0
i=0
while [ "$i" -lt 15 ]; do
  body="$(curl -s --noproxy '*' "http://127.0.0.1:${VERIFY_PORT}/api/v1/health" || true)"
  printf '  health response: %s\n' "${body:-<no response yet>}"
  case "$body" in
    *'"database":"connected"'*|*'"database": "connected"'*)
      HEALTH_OK=1
      break
      ;;
  esac
  i=$((i + 1))
  sleep 2
done
if [ "$HEALTH_OK" -eq 1 ]; then
  pass "GET /api/v1/health returns database connected"
else
  fail "GET /api/v1/health returns database connected (see /tmp/civictrack-uvicorn.log)"
fi

if [ "$HEALTH_OK" -eq 1 ]; then
  if backend/.venv/bin/python - <<'PYEOF2'
import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE = f"http://127.0.0.1:{os.environ['CIVICTRACK_VERIFY_PORT']}/api/v1"
failures = []
# Never route localhost verification traffic through a proxy from the
# environment; that can make every auth request fail while curl works.
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def req(method, path, body=None, token=None):
    request = urllib.request.Request(
        BASE + path,
        method=method,
        data=json.dumps(body).encode() if body else None,
        headers={
            "Content-Type": "application/json",
            **({"Authorization": f"Bearer {token}"} if token else {}),
        },
    )
    try:
        with opener.open(request, timeout=10) as response:
            return response.status, json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as error:
        try:
            return error.code, json.loads(error.read() or b"{}")
        except (ValueError, UnicodeDecodeError):
            return error.code, {}
    except Exception as error:  # connection refused, timeout, DNS, ...
        return 0, {"error": f"{type(error).__name__}: {error}"}


def check(label, condition, detail=""):
    suffix = "" if condition or not detail else f"  [got: {detail}]"
    print(("  ok: " if condition else "  FAILED: ") + label + suffix)
    if not condition:
        failures.append(label)


# Google-only auth: there is no password login to smoke-test, and real
# Google sign-in needs a browser + Client ID. For authenticated endpoint
# checks we mint CivicTrack JWTs locally for seeded users using the same
# backend code/secret the server uses (read from backend/.env). This is
# local verification only; the app itself has no such backdoor.
import sys as _sys

for _line in open("backend/.env") if os.path.exists("backend/.env") else []:
    _line = _line.strip()
    if _line and not _line.startswith("#") and "=" in _line:
        _key, _value = _line.split("=", 1)
        os.environ.setdefault(_key.strip(), _value.strip())
_sys.path.insert(0, "backend")
from sqlalchemy import select as _select  # noqa: E402

from app.core.security import create_access_token as _create_token  # noqa: E402
from app.core.database import SessionLocal as _SessionLocal  # noqa: E402
from app.models import User as _User  # noqa: E402


def mint_token(email):
    with _SessionLocal() as session:
        user = session.scalar(_select(_User).where(_User.email == email))
        if user is None:
            return None
        return _create_token(user.user_id, user.role)


for email, role in [
    ("admin@civictrack.test", "ADMIN"),
    ("officer.roads@civictrack.test", "OFFICER"),
    ("worker.roads1@civictrack.test", "WORKER"),
    ("citizen1@civictrack.test", "CITIZEN"),
]:
    token = mint_token(email)
    check(f"mint JWT for seeded {email}", bool(token))
    if token:
        me_status, me = req("GET", "/auth/me", token=token)
        check(f"/auth/me for {email} -> {role}",
              me_status == 200 and me["role"] == role,
              f"status={me_status} body={me}")

status, _ = req(
    "POST", "/auth/login", {"email": "citizen1@civictrack.test", "password": "Demo@1234"}
)
check("password login removed -> 404", status == 404, f"status={status}")

status, _ = req(
    "POST", "/auth/register",
    {"name": "Verify Citizen", "email": "verify@example.com", "password": "Strong@123"},
)
check("password register removed -> 404", status == 404, f"status={status}")

status, body = req("POST", "/auth/google", {"credential": "invalid-google-credential"})
check("invalid Google credential -> 401 (or 503 if GOOGLE_CLIENT_ID unset)",
      status in (401, 503), f"status={status} body={body}")

status, _ = req("GET", "/auth/me")
check("/auth/me without token -> 401", status == 401, f"status={status}")

# --- Step 3 complaint smoke -------------------------------------------
import io

import httpx
from PIL import Image

client = httpx.Client(base_url=BASE, trust_env=False, timeout=15)


def token_for(email):
    return mint_token(email)


citizen_token = token_for("citizen1@civictrack.test")
admin_token = token_for("admin@civictrack.test")
officer_token = token_for("officer.roads@civictrack.test")
check("tokens for complaint smoke", bool(citizen_token and admin_token and officer_token))
auth = {"Authorization": f"Bearer {citizen_token}"}

r = client.get("/categories", headers=auth)
categories = r.json().get("items", []) if r.status_code == 200 else []
check("GET /categories", r.status_code == 200 and len(categories) >= 5,
      f"status={r.status_code}")
road = next((c for c in categories if "road" in c["category_name"].lower()), categories[0] if categories else None)
if road is None:
    print("  FAILED: complaint smoke aborted (no categories returned; "
          "is an older server answering?)")
    sys.exit(1)

buf = io.BytesIO()
Image.new("RGB", (64, 48), (180, 60, 40)).save(buf, format="JPEG")
jpeg = buf.getvalue()
# Unique-ish location so repeated runs do not interfere with each other.
jitter = (int(time.time()) % 5000) * 0.00002
lat, lng = 23.0225 + jitter, 72.5714 + jitter


def submit(title, link_to=None):
    data = {
        "title": title,
        "description": "Verification complaint submitted by verify-step3.sh.",
        "category_id": str(road["category_id"]),
        "latitude": str(lat),
        "longitude": str(lng),
        "address_landmark": "Near verification landmark",
    }
    if link_to:
        data["link_to_complaint_id"] = str(link_to)
    return client.post(
        "/complaints", headers=auth, data=data,
        files=[("images", ("photo.jpg", jpeg, "image/jpeg"))],
    )


r = submit("Verify-step3 pothole")
complaint = r.json() if r.status_code == 201 else {}
check("submit complaint -> 201 SUBMITTED with reference",
      r.status_code == 201 and complaint.get("status") == "SUBMITTED"
      and str(complaint.get("reference", "")).startswith("CT-"),
      f"status={r.status_code} body={r.text[:200]}")
cid = complaint.get("complaint_id")
reference = complaint.get("reference")

r = client.get("/complaints/check-duplicates", headers=auth, params={
    "category_id": road["category_id"], "latitude": lat, "longitude": lng})
near_refs = [i["reference"] for i in r.json().get("items", [])] if r.status_code == 200 else []
check("duplicate check near finds complaint", reference in near_refs,
      f"status={r.status_code} refs={near_refs}")
r = client.get("/complaints/check-duplicates", headers=auth, params={
    "category_id": road["category_id"], "latitude": lat + 0.02, "longitude": lng})
far_refs = [i["reference"] for i in r.json().get("items", [])] if r.status_code == 200 else []
check("duplicate check far does not find complaint", reference not in far_refs,
      f"status={r.status_code} refs={far_refs}")

r = client.get(f"/complaints/{cid}", headers=auth)
detail = r.json() if r.status_code == 200 else {}
check("complaint detail with timeline + department",
      r.status_code == 200 and detail.get("department_name")
      and detail.get("timeline") and detail["timeline"][0]["new_status"] == "SUBMITTED",
      f"status={r.status_code}")
r = client.get(f"/complaints/{cid}/history", headers=auth)
check("complaint history", r.status_code == 200 and r.json().get("total", 0) >= 1,
      f"status={r.status_code}")

image_id = detail["images"][0]["image_id"] if detail.get("images") else None
r = client.get(f"/images/{image_id}", headers=auth)
check("image with token -> 200", r.status_code == 200
      and r.headers.get("content-type", "").startswith("image/"),
      f"status={r.status_code}")
r = client.get(f"/images/{image_id}")
check("image without token -> 401", r.status_code == 401, f"status={r.status_code}")

r = submit("Verify-step3 linked report", link_to=cid)
linked = r.json() if r.status_code == 201 else {}
check("linked report -> 201 with linked_to",
      r.status_code == 201 and (linked.get("linked_to") or {}).get("reference") == reference,
      f"status={r.status_code} body={r.text[:200]}")

r = client.get("/complaints", headers={"Authorization": f"Bearer {officer_token}"},
               params={"search": "Verify-step3", "page_size": 50})
officer_items = r.json().get("items", []) if r.status_code == 200 else []
officer_refs = [i["reference"] for i in officer_items]
parent_item = next((i for i in officer_items if i["reference"] == reference), {})
check("officer queue has parent, excludes linked child",
      reference in officer_refs and linked.get("reference") not in officer_refs
      and parent_item.get("linked_reports_count", 0) >= 1,
      f"status={r.status_code} refs={officer_refs}")

r = client.get("/complaints", headers={"Authorization": f"Bearer {admin_token}"},
               params={"search": reference})
check("admin list finds complaint",
      r.status_code == 200 and any(i["reference"] == reference for i in r.json().get("items", [])),
      f"status={r.status_code}")

# --- Step 4 officer smoke: workers, assign, reassign, reject ----------------
officer_auth = {"Authorization": f"Bearer {officer_token}"}
r = client.get("/departments/me/workers", headers=officer_auth)
workers = r.json().get("items", []) if r.status_code == 200 else []
check("officer lists department workers",
      r.status_code == 200 and len(workers) >= 2
      and all("email" not in w for w in workers),
      f"status={r.status_code} workers={workers}")
r = client.get("/departments/me/workers", headers=auth)
check("citizen cannot list workers -> 403", r.status_code == 403,
      f"status={r.status_code}")

if len(workers) >= 2 and cid:
    worker1, worker2 = workers[0], workers[1]
    r = client.post(f"/complaints/{cid}/assign", headers=officer_auth,
                    json={"worker_id": worker1["user_id"]})
    assigned = r.json() if r.status_code == 200 else {}
    check("officer assigns complaint -> ASSIGNED",
          r.status_code == 200 and assigned.get("status") == "ASSIGNED"
          and (assigned.get("current_assignment") or {}).get("worker_id")
          == worker1["user_id"]
          and bool(assigned.get("reporter_name"))
          and "citizen1@civictrack.test" not in r.text,
          f"status={r.status_code} body={r.text[:200]}")

    r = client.post(f"/complaints/{cid}/assign", headers=officer_auth,
                    json={"worker_id": worker2["user_id"],
                          "note": "Verification reassignment"})
    reassigned = r.json() if r.status_code == 200 else {}
    current = [a for a in reassigned.get("assignments", []) if a["is_current"]]
    check("officer reassigns -> new current worker",
          r.status_code == 200 and len(current) == 1
          and current[0]["worker_id"] == worker2["user_id"]
          and len(reassigned.get("assignments", [])) >= 2,
          f"status={r.status_code} body={r.text[:200]}")

    r = client.get(f"/complaints/{cid}", headers=auth)
    citizen_detail = r.json() if r.status_code == 200 else {}
    remarks = [item.get("remarks") or "" for item in citizen_detail.get("timeline", [])]
    check("citizen sees ASSIGNED + reassignment in timeline",
          r.status_code == 200 and citizen_detail.get("status") == "ASSIGNED"
          and any("Reassigned" in remark for remark in remarks),
          f"status={r.status_code} remarks={remarks}")


    # --- Step 5 worker smoke: start, note, resolve -----------------------
    # cid is ASSIGNED to worker2 after the reassignment above; worker1 is
    # the former worker (view-only). Map seeded logins to user ids.
    worker_tokens = {}
    for email in ("worker.roads1@civictrack.test", "worker.roads2@civictrack.test"):
        wtoken = token_for(email)
        if wtoken:
            me = client.get("/auth/me",
                            headers={"Authorization": f"Bearer {wtoken}"})
            if me.status_code == 200:
                worker_tokens[me.json()["user_id"]] = wtoken
    current_token = worker_tokens.get(worker2["user_id"])
    former_token = worker_tokens.get(worker1["user_id"])
    check("worker tokens for worker smoke", bool(current_token and former_token))
    if current_token and former_token:
        worker_auth = {"Authorization": f"Bearer {current_token}"}
        former_auth = {"Authorization": f"Bearer {former_token}"}

        r = client.get(f"/complaints/{cid}", headers=worker_auth)
        check("worker detail has no reporter name/email",
              r.status_code == 200 and not r.json().get("reporter_name")
              and "citizen1@civictrack.test" not in r.text,
              f"status={r.status_code}")
        r = client.post(f"/complaints/{cid}/start", headers=former_auth, json={})
        check("former worker start -> 403", r.status_code == 403,
              f"status={r.status_code}")
        r = client.post(f"/complaints/{cid}/start", headers=worker_auth,
                        json={"note": "Verification work started"})
        check("worker starts -> IN_PROGRESS",
              r.status_code == 200 and r.json().get("status") == "IN_PROGRESS",
              f"status={r.status_code} body={r.text[:200]}")
        r = client.post(f"/complaints/{cid}/notes", headers=worker_auth,
                        json={"note": "Verification progress note: crew on site."})
        check("worker adds note -> 201 NOTE",
              r.status_code == 201 and r.json().get("item_type") == "NOTE",
              f"status={r.status_code} body={r.text[:200]}")
        r = client.post(f"/complaints/{cid}/resolve", headers=worker_auth,
                        data={"resolution_notes": "Verification resolution done."})
        check("resolve without image -> 422", r.status_code == 422,
              f"status={r.status_code}")
        r = client.post(
            f"/complaints/{cid}/resolve", headers=worker_auth,
            data={"resolution_notes": "Verification resolution: pothole filled."},
            files=[("images", ("after.jpg", jpeg, "image/jpeg"))],
        )
        resolved = r.json() if r.status_code == 200 else {}
        after_images = [i for i in resolved.get("images", [])
                        if i.get("image_type") == "AFTER"]
        check("worker resolves with AFTER photo -> RESOLVED",
              r.status_code == 200 and resolved.get("status") == "RESOLVED"
              and len(after_images) >= 1,
              f"status={r.status_code} body={r.text[:200]}")
        r = client.get(f"/complaints/{cid}", headers=auth)
        citizen_detail = r.json() if r.status_code == 200 else {}
        timeline = citizen_detail.get("timeline", [])
        check("citizen sees RESOLVED + NOTE + resolution in merged timeline",
              r.status_code == 200 and citizen_detail.get("status") == "RESOLVED"
              and any(i.get("item_type") == "NOTE" for i in timeline)
              and any("pothole filled" in (i.get("remarks") or "")
                      for i in timeline),
              f"status={r.status_code} timeline={len(timeline)}")
        r = client.get(f"/complaints/{cid}", headers=officer_auth)
        check("officer sees RESOLVED",
              r.status_code == 200 and r.json().get("status") == "RESOLVED",
              f"status={r.status_code}")


    # --- Step 6 citizen smoke: verify, reopen, second cycle, feedback -----
    # cid is RESOLVED (worker smoke above). Verify it with feedback.
    r = client.post(f"/complaints/{cid}/verify", headers=auth,
                    json={"rating": 6})
    check("verify rating 6 -> 422", r.status_code == 422,
          f"status={r.status_code}")
    r = client.post(f"/complaints/{cid}/verify", headers=auth,
                    json={"rating": 5, "comments": "Verification: fixed well."})
    verified = r.json() if r.status_code == 200 else {}
    vstatuses = [i.get("new_status") for i in verified.get("timeline", [])]
    check("citizen verifies with feedback -> CLOSED",
          r.status_code == 200 and verified.get("status") == "CLOSED"
          and (verified.get("feedback") or {}).get("rating") == 5
          and vstatuses[-2:] == ["VERIFIED", "CLOSED"],
          f"status={r.status_code} body={r.text[:200]}")
    r = client.post(f"/complaints/{cid}/reopen", headers=auth,
                    data={"reason": "Verification: trying to reopen closed."})
    check("closed complaint cannot reopen -> 409", r.status_code == 409,
          f"status={r.status_code}")
    r = client.post(f"/complaints/{cid}/feedback", headers=auth,
                    json={"rating": 4})
    check("second feedback -> 409", r.status_code == 409,
          f"status={r.status_code}")

    # Second complaint: full reopen cycle.
    lat, lng = lat + 0.03, lng + 0.03
    r = submit("Verify-step6 reopen me")
    cycle = r.json() if r.status_code == 201 else {}
    cycle_id = cycle.get("complaint_id")
    check("submit complaint for reopen cycle", r.status_code == 201,
          f"status={r.status_code} body={r.text[:200]}")
    if cycle_id and worker_tokens:
        w1_auth = {"Authorization": f"Bearer {worker_tokens[worker1['user_id']] }"}
        w2_auth = {"Authorization": f"Bearer {worker_tokens[worker2['user_id']] }"}
        client.post(f"/complaints/{cycle_id}/assign", headers=officer_auth,
                    json={"worker_id": worker1["user_id"]})
        client.post(f"/complaints/{cycle_id}/start", headers=w1_auth, json={})
        r = client.post(
            f"/complaints/{cycle_id}/resolve", headers=w1_auth,
            data={"resolution_notes": "Verification first resolution."},
            files=[("images", ("after.jpg", jpeg, "image/jpeg"))],
        )
        check("reopen-cycle first resolve -> RESOLVED",
              r.status_code == 200 and r.json().get("status") == "RESOLVED",
              f"status={r.status_code} body={r.text[:200]}")
        r = client.post(f"/complaints/{cycle_id}/reopen", headers=auth,
                        data={"reason": "no"})
        check("reopen short reason -> 422", r.status_code == 422,
              f"status={r.status_code}")
        reopen_reason = "Verification reopen: issue is still present."
        r = client.post(
            f"/complaints/{cycle_id}/reopen", headers=auth,
            data={"reason": reopen_reason},
            files=[("images", ("still.jpg", jpeg, "image/jpeg"))],
        )
        reopened = r.json() if r.status_code == 200 else {}
        check("citizen reopens with reason + photo -> REOPENED",
              r.status_code == 200 and reopened.get("status") == "REOPENED"
              and reopened.get("reopen_count") == 1
              and reopened.get("latest_reopen_reason") == reopen_reason
              and reopened.get("current_assignment") is None,
              f"status={r.status_code} body={r.text[:200]}")
        r = client.get("/complaints", headers=officer_auth,
                       params={"status": "REOPENED", "search": "Verify-step6"})
        qitems = r.json().get("items", []) if r.status_code == 200 else []
        check("officer reopened queue shows reason + count",
              any(i.get("complaint_id") == cycle_id
                  and i.get("latest_reopen_reason") == reopen_reason
                  and i.get("reopen_count") == 1 for i in qitems),
              f"status={r.status_code} items={len(qitems)}")
        client.post(f"/complaints/{cycle_id}/assign", headers=officer_auth,
                    json={"worker_id": worker2["user_id"]})
        client.post(f"/complaints/{cycle_id}/start", headers=w2_auth, json={})
        r = client.post(
            f"/complaints/{cycle_id}/resolve", headers=w2_auth,
            data={"resolution_notes": "Verification second resolution."},
            files=[("images", ("after2.jpg", jpeg, "image/jpeg"))],
        )
        check("second cycle resolve -> RESOLVED",
              r.status_code == 200 and r.json().get("status") == "RESOLVED",
              f"status={r.status_code} body={r.text[:200]}")
        r = client.post(f"/complaints/{cycle_id}/verify", headers=auth)
        closed = r.json() if r.status_code == 200 else {}
        check("verify without feedback -> CLOSED, feedback null",
              r.status_code == 200 and closed.get("status") == "CLOSED"
              and closed.get("feedback") is None,
              f"status={r.status_code} body={r.text[:200]}")
        r = client.post(f"/complaints/{cycle_id}/feedback", headers=auth,
                        json={"rating": 4, "comments": "Better the second time."})
        check("feedback after closure -> stored",
              r.status_code == 200
              and (r.json().get("feedback") or {}).get("rating") == 4,
              f"status={r.status_code} body={r.text[:200]}")
        r = client.post(f"/complaints/{cycle_id}/feedback", headers=auth,
                        json={"rating": 4})
        check("feedback after closure only once -> 409",
              r.status_code == 409, f"status={r.status_code}")

    # Second complaint for the reject flow (far away, no duplicate link).
    lat, lng = lat + 0.05, lng + 0.05
    r = submit("Verify-step4 reject me")
    reject_target = r.json() if r.status_code == 201 else {}
    reject_id = reject_target.get("complaint_id")
    check("submit second complaint for reject flow", r.status_code == 201,
          f"status={r.status_code} body={r.text[:200]}")
    if reject_id:
        r = client.post(f"/complaints/{reject_id}/reject", headers=officer_auth,
                        json={"reason": "no"})
        check("reject with short reason -> 422", r.status_code == 422,
              f"status={r.status_code}")
        reason = "Verification rejection: outside municipal jurisdiction."
        r = client.post(f"/complaints/{reject_id}/reject", headers=officer_auth,
                        json={"reason": reason})
        check("officer rejects with reason -> REJECTED",
              r.status_code == 200 and r.json().get("status") == "REJECTED",
              f"status={r.status_code} body={r.text[:200]}")
        r = client.get(f"/complaints/{reject_id}", headers=auth)
        rejected_detail = r.json() if r.status_code == 200 else {}
        remarks = [item.get("remarks") or ""
                   for item in rejected_detail.get("timeline", [])]
        check("citizen sees REJECTED + reason in timeline",
              r.status_code == 200 and rejected_detail.get("status") == "REJECTED"
              and reason in remarks,
              f"status={r.status_code} remarks={remarks}")

    # --- Step 7 admin configuration smoke --------------------------------
    # Unique names/emails per run so reruns against the seeded DB pass.
    suffix = int(time.time())
    admin_auth = {"Authorization": f"Bearer {admin_token}"}
    r = client.get("/admin/users", headers=auth)
    check("citizen admin users -> 403", r.status_code == 403,
          f"status={r.status_code}")
    r = client.post("/departments", headers=admin_auth, json={
        "department_name": f"Verify Parks {suffix}",
        "description": "Created by verify-step7.sh"})
    new_dept = r.json() if r.status_code == 201 else {}
    check("admin creates department -> 201", r.status_code == 201,
          f"status={r.status_code} body={r.text[:200]}")
    r = client.post("/departments", headers=admin_auth, json={
        "department_name": f"verify parks {suffix}"})
    check("duplicate department name -> 409", r.status_code == 409,
          f"status={r.status_code}")
    r = client.post("/categories", headers=admin_auth, json={
        "category_name": f"Verify park issue {suffix}", "sla_hours": 10,
        "department_id": new_dept.get("department_id")})
    new_category = r.json() if r.status_code == 201 else {}
    check("admin creates category with SLA -> 201",
          r.status_code == 201 and new_category.get("sla_hours") == 10,
          f"status={r.status_code} body={r.text[:200]}")
    r = client.post("/categories", headers=admin_auth, json={
        "category_name": f"Verify bad SLA {suffix}", "sla_hours": 0})
    check("category SLA 0 -> 422", r.status_code == 422,
          f"status={r.status_code}")
    # Citizen submits in the new category: routed to the new department
    # with a deadline ~10 hours out.
    from datetime import datetime, timedelta, timezone
    before = datetime.now(timezone.utc)
    lat, lng = lat + 0.05, lng + 0.05
    r = client.post("/complaints", headers=auth, data={
        "title": "Verify-step7 park issue",
        "description": "Verification complaint in the new category.",
        "category_id": str(new_category.get("category_id")),
        "latitude": str(lat), "longitude": str(lng)},
        files=[("images", ("photo.jpg", jpeg, "image/jpeg"))])
    park = r.json() if r.status_code == 201 else {}
    deadline = None
    if park.get("sla_deadline"):
        deadline = datetime.fromisoformat(park["sla_deadline"])
    check("new category complaint routed to new department with SLA deadline",
          r.status_code == 201
          and park.get("department_id") == new_dept.get("department_id")
          and deadline is not None
          and before + timedelta(hours=9) < deadline < before + timedelta(hours=11),
          f"status={r.status_code} body={r.text[:200]}")
    park_id = park.get("complaint_id")
    # Admin creates officer + worker in the new department.
    r = client.post("/admin/users", headers=admin_auth, json={
        "name": "Verify Parks Officer",
        "email": f"verify.parks.officer.{suffix}@example.com", "role": "OFFICER"})
    check("officer without department -> 422", r.status_code == 422,
          f"status={r.status_code}")
    r = client.post("/admin/users", headers=admin_auth, json={
        "name": "Verify Parks Officer",
        "email": f"verify.parks.officer.{suffix}@example.com", "role": "OFFICER",
        "department_id": new_dept.get("department_id")})
    parks_officer = r.json() if r.status_code == 201 else {}
    check("admin creates officer in new department -> 201",
          r.status_code == 201, f"status={r.status_code} body={r.text[:200]}")
    worker_email = f"verify.parks.worker.{suffix}@example.com"
    r = client.post("/admin/users", headers=admin_auth, json={
        "name": "Verify Parks Worker", "email": worker_email, "role": "WORKER",
        "department_id": new_dept.get("department_id")})
    parks_worker = r.json() if r.status_code == 201 else {}
    check("admin creates worker in new department -> 201",
          r.status_code == 201 and "password" not in r.text,
          f"status={r.status_code} body={r.text[:200]}")
    parks_officer_token = None
    parks_worker_token = None
    parks_officer_token = mint_token(
        f"verify.parks.officer.{suffix}@example.com")
    parks_worker_token = mint_token(worker_email)
    check("new officer and worker exist (Google sign-in tested manually)",
          bool(parks_officer_token and parks_worker_token))
    if park_id and parks_officer_token and parks_worker_token:
        po_auth = {"Authorization": f"Bearer {parks_officer_token}"}
        pw_auth = {"Authorization": f"Bearer {parks_worker_token}"}
        r = client.post(f"/complaints/{park_id}/assign", headers=po_auth,
                        json={"worker_id": parks_worker["user_id"]})
        check("new officer assigns new worker", r.status_code == 200,
              f"status={r.status_code} body={r.text[:200]}")
        r = client.patch(f"/admin/users/{parks_worker['user_id']}",
                         headers=admin_auth, json={"is_active": False})
        check("deactivate busy worker -> 409", r.status_code == 409,
              f"status={r.status_code}")
        client.post(f"/complaints/{park_id}/start", headers=pw_auth, json={})
        r = client.post(f"/complaints/{park_id}/resolve", headers=pw_auth,
                        data={"resolution_notes": "Verification park fix done."},
                        files=[("images", ("after.jpg", jpeg, "image/jpeg"))])
        check("new worker resolves -> RESOLVED",
              r.status_code == 200 and r.json().get("status") == "RESOLVED",
              f"status={r.status_code} body={r.text[:200]}")
        r = client.patch(f"/admin/users/{parks_worker['user_id']}",
                         headers=admin_auth, json={"is_active": False})
        check("deactivate worker after resolution -> 200",
              r.status_code == 200 and r.json().get("is_active") is False,
              f"status={r.status_code} body={r.text[:200]}")
        r = client.get("/auth/me", headers=pw_auth)
        check("deactivated worker token -> 403", r.status_code == 403,
              f"status={r.status_code}")
    r = client.get("/admin/audit-log", headers=admin_auth,
                   params={"page": 1, "page_size": 50})
    audit_actions = [i.get("action") for i in r.json().get("items", [])] \
        if r.status_code == 200 else []
    check("audit log shows Step 7 admin actions",
          r.status_code == 200
          and {"department.create", "category.create", "user.create",
               "user.update"} <= set(audit_actions),
          f"status={r.status_code} actions={audit_actions[:10]}")
    r = client.get("/admin/audit-log", headers=auth)
    check("citizen audit log -> 403", r.status_code == 403,
          f"status={r.status_code}")
    r = client.get("/admin/users", headers=admin_auth,
                   params={"search": f"parks.worker.{suffix}"})
    check("admin user search finds created worker, no password hash",
          r.status_code == 200 and r.json().get("total") == 1
          and "password" not in r.text,
          f"status={r.status_code} total={r.json().get('total') if r.status_code == 200 else '?'}")

    # --- Step 8 SLA escalation smoke -------------------------------------------
    import re
    import subprocess

    r = submit("Verify-step8 SLA pothole")
    sla_complaint = r.json() if r.status_code == 201 else {}
    sla_id = sla_complaint.get("complaint_id")
    sla_ref = sla_complaint.get("reference")
    check("submit complaint for SLA smoke -> 201", r.status_code == 201 and bool(sla_id),
          f"status={r.status_code} body={r.text[:200]}")
    if sla_id and workers:
        r = client.post(f"/complaints/{sla_id}/assign", headers=officer_auth,
                        json={"worker_id": workers[0]["user_id"]})
        check("officer assigns SLA complaint", r.status_code == 200,
              f"status={r.status_code} body={r.text[:200]}")
        # Backdate the deadline directly in the database (no API for this;
        # same technique the plan prescribes for overdue test data).
        db_url = "postgresql://civictrack:civictrack@localhost:5432/civictrack"
        try:
            for line in open("backend/.env"):
                if line.strip().startswith("DATABASE_URL="):
                    db_url = line.strip().split("=", 1)[1].strip().strip('"').strip("'")
                db_url = db_url.replace("postgresql+psycopg2://", "postgresql://")
        except OSError:
            pass
        import psycopg2
        conn = psycopg2.connect(db_url)
        with conn, conn.cursor() as cur:
            cur.execute(
                "UPDATE complaints SET sla_deadline = now() - interval '2 hours',"
                " is_overdue = false WHERE complaint_id = %s", (sla_id,))
            updated = cur.rowcount
        conn.close()
        check("backdated SLA deadline in database", updated == 1, f"rows={updated}")

        def run_sla_cli():
            proc = subprocess.run(
                [sys.executable, "-m", "app.jobs.sla_job"],
                cwd="backend", capture_output=True, text=True, timeout=60)
            counts = {k: int(v) for k, v in
                      re.findall(r"^(checked|flagged|escalated|notified|errors): (\d+)$",
                                 proc.stdout, re.M)}
            return proc, counts

        proc, counts = run_sla_cli()
        check("SLA CLI runs and escalates overdue complaint",
              proc.returncode == 0 and "SLA check complete" in proc.stdout
              and counts.get("escalated", 0) >= 1 and counts.get("errors") == 0,
              f"rc={proc.returncode} counts={counts} out={proc.stdout[:200]} err={proc.stderr[:200]}")

        r = client.get("/escalations", headers=officer_auth,
                       params={"active": "true", "page_size": 50})
        esc_items = r.json().get("items", []) if r.status_code == 200 else []
        mine = next((i for i in esc_items if i["complaint_reference"] == sla_ref), {})
        check("officer escalations list contains complaint, overdue ~2h",
              r.status_code == 200 and bool(mine) and mine.get("is_active") is True
              and mine.get("overdue_by_hours", 0) >= 1.9,
              f"status={r.status_code} item={mine}")
        r = client.get("/escalations", headers=admin_auth,
                       params={"active": "true", "page_size": 50})
        check("admin escalations list contains complaint",
              r.status_code == 200 and any(
                  i["complaint_reference"] == sla_ref for i in r.json().get("items", [])),
              f"status={r.status_code}")
        sanitation_esc_token = token_for("officer.sanitation@civictrack.test")
        r = client.get("/escalations",
                       headers={"Authorization": f"Bearer {sanitation_esc_token}"},
                       params={"active": "true", "page_size": 50})
        check("other-department officer escalations exclude complaint",
              r.status_code == 200 and all(
                  i["complaint_reference"] != sla_ref for i in r.json().get("items", [])),
              f"status={r.status_code}")
        r = client.get("/escalations", headers=auth)
        check("citizen escalations -> 403", r.status_code == 403,
              f"status={r.status_code}")
        r = client.get(f"/complaints/{sla_id}", headers=officer_auth)
        od = r.json() if r.status_code == 200 else {}
        check("officer detail shows active escalation + overdue",
              od.get("is_overdue") is True and bool(od.get("active_escalation")),
              f"status={r.status_code} active={od.get('active_escalation')}")
        r = client.get(f"/complaints/{sla_id}", headers=auth)
        cd = r.json() if r.status_code == 200 else {}
        check("citizen detail overdue only, no escalation internals",
              cd.get("is_overdue") is True and cd.get("active_escalation") is None
              and cd.get("escalation_history") == [],
              f"status={r.status_code} active={cd.get('active_escalation')}")

        proc, counts = run_sla_cli()
        check("second SLA CLI run creates no duplicates",
              proc.returncode == 0 and counts.get("escalated") == 0
              and counts.get("flagged") == 0,
              f"rc={proc.returncode} counts={counts}")

        # Resolve via the assigned worker: identify them by name via /auth/me.
        assignee_name = (od.get("current_assignment") or {}).get("worker_name") \
            or mine.get("current_worker_name")
        sla_worker_auth = None
        for email in ("worker.roads1@civictrack.test", "worker.roads2@civictrack.test"):
            tok = token_for(email)
            me = client.get("/auth/me", headers={"Authorization": f"Bearer {tok}"})
            if me.status_code == 200 and me.json().get("name") == assignee_name:
                sla_worker_auth = {"Authorization": f"Bearer {tok}"}
                break
        check("identified assigned worker for resolve", sla_worker_auth is not None,
              f"assignee={assignee_name}")
        if sla_worker_auth:
            client.post(f"/complaints/{sla_id}/start", headers=sla_worker_auth, json={})
            r = client.post(f"/complaints/{sla_id}/resolve", headers=sla_worker_auth,
                            data={"resolution_notes": "Verification SLA fix done."},
                            files=[("images", ("after.jpg", jpeg, "image/jpeg"))])
            check("worker resolves overdue complaint, flag cleared",
                  r.status_code == 200 and r.json().get("status") == "RESOLVED"
                  and r.json().get("is_overdue") is False,
                  f"status={r.status_code} body={r.text[:200]}")
            r = client.get("/escalations", headers=officer_auth,
                           params={"active": "true", "page_size": 50})
            check("resolved complaint leaves active escalations",
                  r.status_code == 200 and all(
                      i["complaint_reference"] != sla_ref
                      for i in r.json().get("items", [])),
                  f"status={r.status_code}")
            r = client.get("/escalations", headers=officer_auth,
                           params={"active": "false", "page_size": 50})
            resolved_items = [i for i in r.json().get("items", [])
                              if i["complaint_reference"] == sla_ref] \
                if r.status_code == 200 else []
            check("escalation appears resolved with resolved_at",
                  len(resolved_items) == 1
                  and resolved_items[0].get("resolved_at") is not None
                  and resolved_items[0].get("is_active") is False,
                  f"status={r.status_code} items={resolved_items}")
            r = client.get(f"/complaints/{sla_id}", headers=officer_auth)
            od = r.json() if r.status_code == 200 else {}
            check("officer detail escalation history shows resolved entry",
                  od.get("active_escalation") is None
                  and len(od.get("escalation_history", [])) >= 1
                  and od["escalation_history"][0].get("is_active") is False,
                  f"status={r.status_code} history={od.get('escalation_history')}")

    sanitation_token = token_for("officer.sanitation@civictrack.test")
    other_auth = {"Authorization": f"Bearer {sanitation_token}"}
    r = client.get(f"/complaints/{cid}", headers=other_auth)
    check("other-department officer detail -> 404", r.status_code == 404,
          f"status={r.status_code}")
    r = client.post(f"/complaints/{cid}/assign", headers=other_auth,
                    json={"worker_id": worker1["user_id"]})
    check("other-department officer assign -> 404", r.status_code == 404,
          f"status={r.status_code}")
else:
    check("officer smoke prerequisites (workers + complaint)", False,
          f"workers={len(workers)} complaint_id={cid}")


# --- Step 9 notifications + analytics smoke --------------------------------
admin_auth = {"Authorization": f"Bearer {admin_token}"}
r = client.get("/notifications/unread-count", headers=auth)
unread_before = r.json().get("unread_count", 0) if r.status_code == 200 else 0
check("citizen unread-count from lifecycle events > 0",
      r.status_code == 200 and unread_before > 0,
      f"status={r.status_code} unread={unread_before}")
r = client.get("/notifications", headers=auth, params={"page_size": 10})
notif_items = r.json().get("items", []) if r.status_code == 200 else []
check("citizen notifications list with deep links",
      r.status_code == 200 and len(notif_items) >= 1
      and all("message" in i and "is_read" in i for i in notif_items)
      and any(i.get("complaint_reference") for i in notif_items),
      f"status={r.status_code} items={len(notif_items)}")
r = client.get("/notifications", headers=admin_auth, params={"page_size": 1})
admin_items = r.json().get("items", []) if r.status_code == 200 else []
if admin_items:
    r = client.post(f"/notifications/{admin_items[0]['id']}/read", headers=auth)
    check("mark another user's notification read -> 404",
          r.status_code == 404, f"status={r.status_code}")
if notif_items:
    first_unread = next((i for i in notif_items if not i["is_read"]), notif_items[0])
    r = client.post(f"/notifications/{first_unread['id']}/read", headers=auth)
    check("mark one notification read",
          r.status_code == 200 and r.json().get("is_read") is True,
          f"status={r.status_code}")
r = client.post("/notifications/read-all", headers=auth)
check("read-all marks remaining unread",
      r.status_code == 200 and r.json().get("unread_count") == 0,
      f"status={r.status_code} body={r.text[:160]}")
r = client.get("/notifications/unread-count", headers=auth)
check("unread-count is 0 after read-all",
      r.status_code == 200 and r.json().get("unread_count") == 0,
      f"status={r.status_code} body={r.text[:160]}")
check("notifications without token -> 401",
      client.get("/notifications").status_code == 401)

r = client.get("/analytics/summary", headers=admin_auth)
admin_summary = r.json() if r.status_code == 200 else {}
check("admin analytics summary sane",
      r.status_code == 200 and admin_summary.get("total", 0) >= 3
      and len(admin_summary.get("by_status", [])) == 8
      and sum(i["count"] for i in admin_summary["by_status"]) == admin_summary["total"],
      f"status={r.status_code} total={admin_summary.get('total')}")
r = client.get("/analytics/summary", headers=auth)
citizen_summary = r.json() if r.status_code == 200 else {}
check("citizen analytics summary scoped to own",
      r.status_code == 200 and 0 < citizen_summary.get("total", 0) <= admin_summary.get("total", 0),
      f"status={r.status_code} citizen={citizen_summary.get('total')} admin={admin_summary.get('total')}")
r = client.get("/analytics/by-category", headers=admin_auth)
check("analytics by-category sums to total",
      r.status_code == 200 and len(r.json()) >= 5
      and sum(i["count"] for i in r.json()) == admin_summary.get("total"),
      f"status={r.status_code}")
r = client.get("/analytics/by-department", headers=admin_auth)
check("admin analytics by-department sums to total",
      r.status_code == 200 and len(r.json()) >= 5
      and sum(i["count"] for i in r.json()) == admin_summary.get("total"),
      f"status={r.status_code}")
r = client.get("/analytics/by-department", headers=officer_auth)
check("officer analytics by-department own only",
      r.status_code == 200 and len(r.json()) == 1,
      f"status={r.status_code}")
check("citizen staff analytics -> 403",
      client.get("/analytics/by-department", headers=auth).status_code == 403
      and client.get("/analytics/workers", headers=auth).status_code == 403
      and client.get("/analytics/map", headers=auth).status_code == 403)
r = client.get("/analytics/trend", headers=admin_auth)
trend_rows = r.json() if r.status_code == 200 else []
check("analytics trend 30 zero-filled days",
      r.status_code == 200 and len(trend_rows) == 30
      and sum(i["submitted"] for i in trend_rows) >= 1,
      f"status={r.status_code} days={len(trend_rows)}")
r = client.get("/analytics/workers", headers=officer_auth)
check("officer worker performance",
      r.status_code == 200 and len(r.json()) >= 2
      and all("current_tasks" in i for i in r.json()),
      f"status={r.status_code}")
r = client.get("/analytics/map", headers=officer_auth)
map_rows = r.json() if r.status_code == 200 else []
check("officer complaint map points scoped",
      r.status_code == 200 and len(map_rows) >= 1
      and all("latitude" in i and "status" in i for i in map_rows),
      f"status={r.status_code} points={len(map_rows)}")
r = client.get("/public/stats")
public = r.json() if r.status_code == 200 else {}
check("public stats unauth aggregates only",
      r.status_code == 200 and public.get("total_complaints") == admin_summary.get("total")
      and "@" not in r.text and "CT-" not in r.text
      and "latitude" not in r.text,
      f"status={r.status_code} total={public.get('total_complaints')}")

sys.exit(1 if failures else 0)
PYEOF2
  then
    pass "live lifecycle + admin + SLA + notifications/analytics smoke (Steps 0-10)"
  else
    fail "live lifecycle + admin + SLA + notifications/analytics smoke (Steps 0-10)"
  fi
fi
cleanup
UVICORN_PID=""

# --- Step 10 demo-seed safety (never wipes existing complaints) ----------
# The smoke above created complaints, so seed_demo.py without --reset must
# skip safely (exit 0, clear message) and change nothing.
if [ -x "backend/.venv/bin/python" ]; then
  SEED_DEMO_OUT="$(cd backend && .venv/bin/python seed_demo.py 2>&1)"
  SEED_DEMO_RC=$?
  printf '%s\n' "$SEED_DEMO_OUT"
  if [ "$SEED_DEMO_RC" -eq 0 ] && printf '%s' "$SEED_DEMO_OUT" | grep -qi 'skip\|already\|existing'; then
    pass "seed_demo.py without --reset skips safely (no data wiped)"
  else
    fail "seed_demo.py without --reset skips safely (exit=$SEED_DEMO_RC)"
  fi
  run_check "seed_demo.py --help" bash -c 'cd backend && .venv/bin/python seed_demo.py --help >/dev/null'
else
  fail "seed_demo.py without --reset skips safely (no backend venv)"
fi

# --- Summary -------------------------------------------------------------
printf '\n========================================\n'
printf 'Summary: %s passed, %s failed\n' "$PASS_COUNT" "$FAIL_COUNT"
if [ "$FAIL_COUNT" -gt 0 ]; then
  printf 'Failed checks:%s\n' "$FAILED_CHECKS"
  exit 1
fi
printf 'All Step 10 checks passed. CivicTrack v1.0 verified end to end.\n'
exit 0
