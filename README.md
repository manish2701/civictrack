# CivicTrack

**Smart Public Infrastructure Complaint and Resolution Management System**

CivicTrack is a full-stack web application where citizens report public
infrastructure problems (potholes, garbage overflow, broken streetlights,
water leakage, drainage problems) with a map location and photographs.
Complaints are routed to the responsible municipal department, assigned by
department officers to field workers, resolved with before/after photographic
evidence, and verified or reopened by the citizen. The system includes
geospatial duplicate detection (same category, open status, within 50 m),
SLA deadlines with overdue escalation, in-app notifications, and
role-based dashboards.

- **Academic context:** Semester 6 Software Engineering mini project
- **Documentation:** see `docs/` (diagrams, user manual, test plan, demo script)

## Tech stack

| Layer | Choice |
|---|---|
| Frontend | React 18 + TypeScript (Vite), Tailwind CSS 3, react-router-dom 6, axios, Leaflet/react-leaflet, Recharts |
| Backend | Python 3.11+, FastAPI, Uvicorn, Pydantic v2, SQLAlchemy 2.x, Alembic |
| Database | PostgreSQL 16 + PostGIS 3.4 (Docker Compose, database only) |
| Auth | Google Sign-In (ID token verified server-side with google-auth) + JWT (PyJWT) |
| Testing / quality | pytest, ESLint/Prettier, Ruff, GitHub Actions CI |

## Prerequisites

- Python 3.11–3.13 (the pinned backend dependencies do not yet support
  Python 3.14+; on the development Mac use `python3.11`, which
  `verify-step1.sh` selects automatically)
- Node.js 20 or newer (with npm)
- Git
- Docker with Docker Compose — used to run PostgreSQL + PostGIS locally.
  Docker is already installed on the development Mac; before first run,
  open Docker Desktop and verify in Terminal:

  ```bash
  docker --version
  docker compose version
  ```

  If the commands are not found, Docker Desktop may not be running or its
  CLI may not be on the PATH visible to your terminal.

## Setup

> **Quick verification (macOS):** from this folder run
> `bash verify-step10.sh` (final delivery; includes the Step 0–9 checks
> plus demo-seed safety behaviour). Earlier scripts (`verify-step1.sh` …
> `verify-step9.sh`) still work for their steps. It checks tool versions,
> starts the database, runs the migration and seed (twice), runs backend
> tests/lint and the frontend build/lint, runs a live end-to-end smoke
> test, and prints a PASS/FAIL summary. It never wipes your complaints.
> The manual steps below do the same things one by one.

### 1. Database (PostgreSQL + PostGIS)

```bash
cp .env.example .env        # optional: adjust local-dev credentials
docker compose up -d
docker compose ps           # wait until the db service is healthy
```

This starts one pinned `postgis/postgis:16-3.4` container with a named
volume, database `civictrack` on port 5432, and creates the
`civictrack_test` database via `docker/initdb/`.

Verify PostGIS:

```bash
docker compose exec db psql -U civictrack -d civictrack -c "SELECT PostGIS_Version();"
```

### 2. Backend

```bash
cd backend
python3.11 -m venv .venv   # Python 3.11-3.13; not 3.14+ (see Prerequisites)
source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
cp .env.example .env        # adjust DATABASE_URL/JWT_SECRET if needed
alembic upgrade head
python seed.py              # idempotent: safe to run twice
python seed_demo.py --reset # optional demo complaints (see below)
uvicorn app.main:app --reload
```

Backend API: http://localhost:8000 — health check:
http://localhost:8000/api/v1/health

### 3. Frontend

```bash
cd frontend
npm install
cp .env.example .env
npm run dev
```

Frontend: http://localhost:5173 — the home page shows backend/database
health status and a "Continue with Google" login link. After login each role lands
on its own dashboard shell (`/citizen`, `/admin`, `/officer`, `/worker`);
`/profile` lets a user update their name and phone.

## Tests and quality checks

```bash
# Backend (from backend/, venv active)
pytest
ruff check .

# Frontend (from frontend/)
npm run lint
npm run build
```

## Authentication (Google login only)

There is **no password login and no registration form**. Sign-in is
Google-only:

> **Upgrading an existing checkout:** stop the backend first, then run
> `pip install -r requirements.txt` (installs `google-auth`) and
> `alembic upgrade head` (applies migration `0002_google_auth`) in
> `backend/` with the venv active before restarting uvicorn. Skipping
> the install gives `ModuleNotFoundError: No module named 'google'`.

| Endpoint | Description |
|---|---|
| `POST /api/v1/auth/google` | Body `{credential: <Google ID token>}`. The backend verifies the token server-side with `google-auth` (signature, expiry, audience = `GOOGLE_CLIENT_ID`, issuer), then maps the verified email to a role (below) and returns a CivicTrack JWT + user. Invalid/expired token `401`; unverified Google email `403`; missing `GOOGLE_CLIENT_ID` config `503`; inactive user `403`; Google account linked to a different email (or vice versa) `409`. |
| `GET /api/v1/auth/me` | Current user from the Bearer JWT. Missing/invalid/expired token `401`; deactivated user `403` (user is reloaded from the DB on every request, so deactivation is immediate). |
| `PATCH /api/v1/users/me` | Update own name/phone. Role/email/department/is_active cannot be changed here (`422`). |
| `POST /api/v1/auth/login`, `POST /api/v1/auth/register` | **Removed** — both return `404`. |

Role mapping is configured in `backend/.env` (see `backend/.env.example`
and `START_HERE.md` for Google Cloud Console setup):

- `GOOGLE_ADMIN_EMAIL` → **ADMIN** (no department)
- `GOOGLE_OFFICER_EMAIL` → **OFFICER** in `GOOGLE_STAFF_DEPARTMENT_NAME`
- `GOOGLE_WORKER_EMAIL` → **WORKER** in `GOOGLE_STAFF_DEPARTMENT_NAME`
  (default `Roads and Public Works`; the department must exist and be
  active, else staff sign-in returns `503` with a config message)
- Any other verified Google email → **CITIZEN**, auto-provisioned on
  first sign-in (name from the Google profile, no password).

Rules: configured staff emails are enforced/promoted to their role +
department on every Google sign-in (changes are audit-logged as
`user.google_role_sync`), so a citizen later added as the officer email
becomes an officer on next sign-in. Existing users are **never
auto-demoted**: removing an email from the config does not strip a role
— an admin must change it manually. This also protects staff accounts
an admin provisioned in the Users page (admin-created users have no
password; they sign in with Google using that email and keep the
admin-set role unless the email is one of the three configured ones).
The Google subject id (`google_sub`) is stored on first sign-in and
must keep matching that email.

- JWT payload holds `sub` (user_id) and `role`; expiry 480 minutes
  (`JWT_EXPIRE_MINUTES`). There is no server-side logout or refresh
  token in v1 — the client discards the token and disables Google
  auto-select.
- The frontend stores the token in `localStorage` — an accepted,
  documented trade-off for this local demo scope, mitigated by the
  8-hour expiry and React's default output escaping.
- Google sign-in needs internet access (Google Identity Services script
  + token verification) and a Google OAuth Client ID in both
  `backend/.env` (`GOOGLE_CLIENT_ID`) and `frontend/.env`
  (`VITE_GOOGLE_CLIENT_ID`). Without it the login page shows a setup
  message and the backend returns `503`.

## Complaints, duplicate detection, and workflow (Step 3)

| Endpoint | Description |
|---|---|
| `GET /api/v1/categories` | Active categories with department name and SLA hours (any signed-in role). Admins may add `?include_inactive=true` (Step 7); non-admins asking for it get `403`. |
| `GET /api/v1/complaints/check-duplicates?category_id=&latitude=&longitude=` | Citizen only. Same-category complaints in an eligible open status (`SUBMITTED`, `ASSIGNED`, `IN_PROGRESS`, `REOPENED`) within `DUPLICATE_RADIUS_METERS` (50 m), via PostGIS `ST_DWithin`, nearest first, with distance, thumbnail image id, and coordinates for map markers. Advisory only; never exposes reporter details. |
| `POST /api/v1/complaints` | Citizen only, multipart: title (3–120), description (10–2000), `category_id`, latitude/longitude, optional `address_landmark`, 1–5 `images`, optional `link_to_complaint_id`. Returns `201` with the complaint detail and its `CT-000042`-style reference. |
| `GET /api/v1/complaints` | Scoped, paginated list (`{items, total, page, page_size}`). Filters: repeatable `status`, `category_id`, `is_overdue`, `search` (title/reference), `unrouted=true` (admin only). Citizens see their own, officers their department (linked reports following an open parent are excluded — the parent shows a linked count), workers assigned, admins all. |
| `GET /api/v1/complaints/{id}` | Scoped detail (`404` out of scope): category/department, coordinates, landmark, images, current assignment, timeline, linked info, SLA deadline. |
| `GET /api/v1/complaints/{id}/history` | Timeline, oldest first, with actor name/role (null for system transitions). |
| `GET /api/v1/images/{image_id}` | Streams an evidence image after authentication (`401`) and scope check (`404`). There is no static mount for `uploads/`. |
| `PATCH /api/v1/complaints/{id}/department` | Admin only: route/fix routing. Writes an audit-log row and a history remark, notifies the department's officers. |

- **Report wizard** (citizen): Details → Location (Leaflet map pin,
  "Use my location" with manual fallback, landmark) + photos →
  Possible duplicates (numbered map markers + cards; link your report
  or submit separately; skipped when there are no matches; a failed
  check warns but never blocks) → Review and submit.
- **Linking:** a linked report is created in full with its own
  reference, evidence, and history, but while the parent is open it is
  not routed for separate assignment and does not appear in the officer
  queue; the parent shows a linked-reports count. The linked owner is
  notified when the parent changes status. If the parent is resolved,
  the linked report moves to `RESOLVED` too; if the parent is rejected
  (or the linked report is later reopened), it becomes independent
  with a fresh SLA period.
- **Routing and SLA:** department and `sla_deadline = created_at +
  category.sla_hours` are snapshotted at creation. A category with no
  department leaves the complaint unrouted in the admin review queue.
- **Images:** JPEG/PNG/WebP only, validated by extension, magic bytes,
  and Pillow format; max `MAX_IMAGE_MB` (5) each, dimension guards;
  EXIF/GPS stripped by re-encoding; saved as
  `backend/uploads/<complaint_id>/<uuid>.<ext>` (original filename never
  used). Creation is one transaction — on failure the database rolls
  back and written files are deleted.
- **Workflow engine:** `services/workflow.py` holds the full
  Section 6 transition table; `change_status()` is the only
  status-change path (row lock, `409` on invalid transition, history
  row, linked/escalation hooks, caller commits).
- **Map centre** is a configurable placeholder
  (`VITE_MAP_CENTER_LAT/LNG/ZOOM` in `frontend/.env`); set it to the
  demo city.
- Verify on the Mac with `bash verify-step3.sh` (includes Step 0–2
  checks plus a live complaint smoke test; verify scripts pick a free
  port per run so a leftover server cannot answer with older code).

## Officer workflow (Step 4)

| Endpoint | Description |
|---|---|
| `GET /api/v1/departments/me/workers` | Officer only. Active field workers in the officer's department (id + name only, no email/phone). |
| `POST /api/v1/complaints/{id}/assign` | Officer of the complaint's department only (other-department officer `404`; citizen/worker/admin `403`). Body `{worker_id, note?}`. Valid from `SUBMITTED`, `REOPENED`, `ASSIGNED`, `IN_PROGRESS` (reassign). Worker must be active, a field worker, and in the same department (else `422`); assigning the current worker again is `422`. Previous assignment's `is_current` is cleared, the transition goes through `change_status` with an "Assigned/Reassigned to …" history remark, and the worker, previous worker (on reassign), and citizen are notified. |
| `POST /api/v1/complaints/{id}/reject` | Officer of the department only. Body `{reason}` (at least 10 characters, else `422`). Valid from `SUBMITTED`, `ASSIGNED`, `REOPENED` (else `409`). The reason becomes the history remark and is sent to the citizen; any current assignment is cleared; linked reports become independent in the queue with a fresh SLA (Section 6). |

- **Queues:** the officer UI has Incoming (`SUBMITTED`), Active
  (`ASSIGNED` + `IN_PROGRESS`), Reopened, and All-department tabs, with
  linked/overdue badges and the current assignee per row; the officer
  dashboard shows queue counts. The complaint details page has an
  assign/reassign panel (worker dropdown + optional note) and a reject
  modal requiring a reason.
- **Privacy:** complaint detail includes `reporter_name` for the owner,
  admins, and the department officer only — never email/phone, never in
  lists, and `null` for worker viewers. Detail also carries the full
  assignment history and linked-report references.
- **Linked reports** following an open parent cannot be assigned or
  rejected separately (`409`); act on the parent instead.
- **Concurrency:** assign/reject lock the complaint row and re-check
  status under the lock, so simultaneous conflicting actions cannot
  both succeed — the second gets `409`.
- Verify on the Mac with `bash verify-step4.sh` (includes Step 0–3
  checks plus a live officer smoke test). To try it manually: submit a
  complaint as `citizen1@civictrack.test`, then log in as the matching
  department officer (e.g. `officer.roads@civictrack.test` for road
  damage), open Queues → Incoming → the complaint, assign
  `worker.roads1`, reassign to `worker.roads2`, and check the citizen
  timeline; reject a second complaint with a reason and check the
  citizen sees it.

## Field worker workflow (Step 5)

| Endpoint | Description |
|---|---|
| `POST /api/v1/complaints/{id}/start` | Currently assigned worker only (former worker `403`; never-assigned worker `404`; citizen/officer/admin `403`). Optional body `{note?}`. `ASSIGNED` → `IN_PROGRESS` via `change_status`; citizen and department officers are notified. Wrong status `409`. |
| `POST /api/v1/complaints/{id}/notes` | Currently assigned worker only. Body `{note}` (3–1000 characters, else `422`). Allowed while `ASSIGNED` or `IN_PROGRESS` (else `409`). Returns the created timeline item (`201`, `item_type: "NOTE"`). Work notes do not send notifications. |
| `POST /api/v1/complaints/{id}/resolve` | Currently assigned worker only, multipart: `resolution_notes` (at least 10 characters) and 1–5 `images` (AFTER evidence, same validation/EXIF stripping as report photos). Status must be `IN_PROGRESS` (else `409`). Transitions to `RESOLVED` with the notes as the history remark, notifies the citizen and department officers, and linked reports move to `RESOLVED` too (Section 6). One transaction; files are deleted on failure. |
| `GET /api/v1/complaints/{id}/history` | One merged timeline of status changes and work notes, oldest first; each item is typed `STATUS` or `NOTE`. The complaint detail `timeline` is the same merged list. |
| `GET /api/v1/complaints?current_only=true` | Only complaints whose current assignment is the caller (used by the worker My tasks tabs). Without it, a worker sees current and past assignments; past assignments are view-only. |

- **My tasks:** the worker UI has Assigned, In progress, and Completed
  (`RESOLVED`/`VERIFIED`/`CLOSED`) tabs plus dashboard count cards. The
  task details page shows the description, landmark, before photos,
  read-only map with an "Open in OpenStreetMap" link, resolution
  evidence, and the merged timeline, with a Start work / Add note /
  Submit resolution action panel. A former (reassigned-away) worker can
  still view the complaint but gets no actions.
- **Privacy:** worker detail/list/history responses contain no reporter
  name, email, or phone.
- Verify on the Mac with `bash verify-step5.sh` (includes Step 0–4
  checks plus a live worker smoke test). To try it manually: submit a
  road complaint as `citizen1@civictrack.test`, assign it as
  `officer.roads@civictrack.test` to `worker.roads1`, then log in as
  `worker.roads1@civictrack.test` → My tasks → Assigned → open it →
  Start work → Add note → Submit resolution with an after photo; log
  back in as the citizen to see `RESOLVED`, the after photo, and the
  note in the timeline.

## Citizen verification, reopening, and feedback (Step 6 — MVP checkpoint)

| Endpoint | Description |
|---|---|
| `POST /api/v1/complaints/{id}/verify` | Owning citizen only (another citizen `404`; worker/officer/admin `403`), status `RESOLVED` (else `409`). Optional body `{rating?, comments?}`: rating 1–5, comments require a rating (else `422`). One transaction: `RESOLVED` → `VERIFIED`, feedback row inserted if a rating is given (at most one per complaint), then `VERIFIED` → `CLOSED` — two history rows. Department officers and the current worker are notified. |
| `POST /api/v1/complaints/{id}/reopen` | Owning citizen only, multipart: `reason` (at least 10 characters) and optional 0–5 `images` saved as new BEFORE evidence. Status must be `RESOLVED` (else `409`; `CLOSED` cannot be reopened). Increments `reopen_count`, starts a fresh SLA period, clears `is_overdue`, clears the current assignment (an officer reassigns from `REOPENED`), and notifies officers and the previous worker. Reopening a linked report makes it independent. Earlier photos, notes, and history are always kept. |
| `POST /api/v1/complaints/{id}/feedback` | Owning citizen only, complaint `CLOSED` with no existing feedback (else `409`). Body `{rating, comments?}`. For citizens who skipped feedback during verification. Officers and the worker are notified. |

- **Resolution comparison:** when a complaint is `RESOLVED`, the details
  page shows BEFORE beside AFTER photos with dates and the worker's
  resolution notes, with Verify (optional star rating + comments) and
  Reopen (reason + optional photos) actions for the owning citizen.
  After closure, feedback is shown read-only (visible to owner, officers,
  and admins; never to workers), with an Add feedback action if none was
  given. `REOPENED` complaints show a banner with the reason; the officer
  reopened queue shows the reason and a "Reopened xN" badge.
- **MVP demo walkthrough:** submit a road complaint as
  `citizen1@civictrack.test` → assign as `officer.roads@civictrack.test`
  to `worker.roads1` → as `worker.roads1@civictrack.test` start, add a
  note, resolve with an after photo → back as the citizen, compare
  before/after and Verify with a rating (complaint closes), or Reopen
  with a reason and watch it return to the officer's Reopened queue for a
  second cycle. Verify on the Mac with `bash verify-step6.sh` (includes
  Step 0–5 checks plus the full MVP lifecycle smoke test).

## Administrator configuration (Step 7)

All endpoints below are admin only (non-admin `403`, unauthenticated
`401`), and every change writes an audit-log row in the same transaction
as the change itself. Credentials never appear in any response or
audit record.

| Endpoint | Description |
|---|---|
| `GET /api/v1/admin/users` | Paginated users with department name. Filters: `role`, `department_id`, `is_active`, `search` (name/email). |
| `POST /api/v1/admin/users` | Create a user of any role. Officers/workers require an active department (else `422`); citizens/admins must not have one (else `422`). Duplicate email `409`. No password field — the user signs in with Google using that email. |
| `PATCH /api/v1/admin/users/{id}` | Update name/phone/role/department/`is_active`. Email is the login identity and is not editable (`422`). Deactivating, moving, or re-roling a worker with a current assignment on an `ASSIGNED`/`IN_PROGRESS` complaint is `409`. An admin cannot deactivate/demote themselves, and the last active admin cannot be removed (`409`). Deactivation blocks login and existing tokens immediately; reactivation restores access. |
| `GET /api/v1/departments` | All departments incl. inactive (`is_active`/`search` filters). |
| `POST /api/v1/departments`, `PATCH /api/v1/departments/{id}` | Create/update name, description, active flag. Duplicate name (case-insensitive) `409`. Deactivating a department with staff/categories/open complaints is allowed: existing work continues, but nothing new can be routed, mapped, or staffed into it. |
| `POST /api/v1/categories`, `PATCH /api/v1/categories/{id}` | Create/update name, department mapping (`null` = admin review queue), `sla_hours` (must be positive, else `422`), active flag. Duplicate name `409`; mapping requires an existing active department (`422`). Changes affect future complaints only — existing complaints keep their snapshotted department and deadline. Inactive categories disappear from the citizen list and are rejected on submission. |
| `GET /api/v1/admin/audit-log` | Paginated, newest first; filters `action`, `entity_type`, `entity_id`, `actor_id`. Entries show actor, action, entity, and old → new values (creates record the new values; updates record only changed fields; a no-op update writes no row). Complaint routing fixes are audited here too. |

- **Admin pages:** Users (filters/search, create/edit modals with the
  department dropdown shown only for Officer/Worker, busy-worker `409`
  surfaced in the modal), Departments, Categories & SLA, and Audit log,
  linked from the sidebar and admin dashboard cards. The review-queue
  routing dropdown now uses the real departments endpoint (active
  departments only). Tables scroll horizontally on small screens.
- **Try it:** log in as `admin@civictrack.test` → Departments → create
  "Parks and Gardens" → Categories & SLA → create "Park maintenance"
  (SLA 96, Parks and Gardens) → Users → create an officer and a worker
  in that department → as `citizen1@civictrack.test` report a park
  complaint (it routes to Parks with a 96-hour deadline) → as the new
  officer assign the new worker → back as admin, try deactivating the
  worker (blocked `409` while assigned) → worker resolves → admin
  deactivates the worker (login now fails) → Audit log shows every step.
  Verify on the Mac with `bash verify-step7.sh` (includes Step 0–6
  checks plus the admin configuration smoke; it creates uniquely named
  department/category/users per run, so reruns pass).

## SLA monitoring and escalation (Step 8)

A scheduled job flags complaints that breach their SLA deadline and
creates exactly one active escalation per complaint per overdue period.
Escalation is independent of complaint status.

- **Job:** `run_sla_check(db)` in `backend/app/jobs/sla_job.py` selects
  complaints in `SUBMITTED`/`ASSIGNED`/`IN_PROGRESS`/`REOPENED` with
  `sla_deadline < now` and `is_overdue = false`, excluding linked
  reports following an open parent (the parent carries the deadline).
  Per complaint, in its own transaction: set `is_overdue`, insert the
  escalation (a partial unique index guarantees one active escalation;
  duplicates are skipped quietly), and notify the department's active
  officers plus all active admins (admins only if unrouted). One
  failing complaint never stops the batch. Repeated runs never create
  duplicate escalations or notifications.
- **Scheduler:** APScheduler runs the check from the FastAPI lifespan
  every `SLA_CHECK_INTERVAL_MINUTES` (default 15) when
  `ENABLE_SCHEDULER=true` (default). Run a single Uvicorn worker so the
  job does not run twice; set `ENABLE_SCHEDULER=false` on extra workers
  and in tests.
- **Manual CLI (demos):** from `backend/` with the venv active,
  `python -m app.jobs.sla_job` runs one check immediately and prints
  `checked/flagged/escalated/notified/errors` counts.
- **Resolution:** moving to `RESOLVED` or `REJECTED` resolves the
  active escalation and clears `is_overdue`. Reassigning does not.
  A reopened complaint starts a fresh SLA period and can escalate
  again.
- **API:** `GET /api/v1/escalations` — officer sees own department,
  admin sees all (citizen/worker `403`); filters `active=true|false`
  (omit for all) and admin-only `department_id` (officer passing it
  gets `403`); paginated, newest first; items include reference,
  title, status, department, category, current worker, escalated_at,
  sla_deadline, overdue_by_hours, resolved info, reopen_count.
  Complaint detail adds `active_escalation` + `escalation_history`
  for officers/admins only; citizens/workers see the deadline and the
  red Overdue badge.
- **Frontend:** red Overdue badge on lists/details; escalation banner
  and history on details (officer/admin); officer **Escalated
  complaints** page (`/officer/escalations`); admin **Escalation
  dashboard** (`/admin/escalations`) with department filter and
  active/resolved toggle; dashboard overdue counts use real
  `is_overdue` data for every role.
- **Demo recipe:** submit a complaint as `citizen1@civictrack.test`,
  note its reference, then backdate its deadline in the database and
  run the CLI (from the project root):

  ```bash
  docker compose exec db psql -U civictrack -d civictrack -c \
    "UPDATE complaints SET sla_deadline = now() - interval '2 hours', is_overdue = false WHERE reference = 'CT-000001';"
  cd backend && source .venv/bin/activate && python -m app.jobs.sla_job
  ```

  Replace `CT-000001` with your reference. Then log in as the
  department officer (Escalated complaints) or admin (Escalation
  dashboard) to see it; resolve it as the worker and it leaves the
  active list. Or simply leave the app running — the scheduler flags
  it within one interval. Verify on the Mac with
  `bash verify-step8.sh` (includes Step 0–7 checks plus the SLA
  escalation smoke; the verification server runs with the scheduler
  disabled and exercises the CLI path).

## Notifications, dashboards, and analytics (Step 9)

- **Notification coverage (plan Section 10.5):** audited in Step 9 — every
  event already created notification rows in Steps 3-8, so no gaps needed
  filling: complaint submitted (citizen + department officers, or admins
  if unrouted), duplicate linked (reporter + staff), assigned/reassigned
  (worker, previous worker, citizen), rejected with reason (citizen +
  previous worker), work started (citizen + officers), resolution
  submitted (citizen + officers), verified/closed (officers + worker),
  reopened (officers + previous worker), parent status change (linked-
  report owners), and SLA escalation (department officers + admins).
  Admin routing fixes and feedback also notify. Work notes deliberately
  do not notify (Step 5 decision).
- **Notifications API:** `GET /api/v1/notifications` (own only, paginated,
  newest first, `unread_only` filter; items carry `complaint_id` +
  `complaint_reference` for deep links), `GET
  /api/v1/notifications/unread-count`, `POST
  /api/v1/notifications/{id}/read` (own only — another user's id is
  `404`; idempotent), `POST /api/v1/notifications/read-all` (returns how
  many were marked). Unauthenticated requests are `401`.
- **Bell UI:** the sidebar bell polls the unread count every 30 seconds
  while signed in, shows the latest 10 in a dropdown (unread highlighted),
  clicking one marks it read and opens the complaint; **Mark all read**
  and **View all** lead to the full notifications page (`/notifications`,
  paginated, unread filter) available to every role.
- **Analytics API (Section 10.6 definitions):** `GET
  /api/v1/analytics/summary?days=30`, `/by-category`, and `/trend?days=30`
  are available to every role, scoped to the viewer (admin = all, officer
  = own department, citizen = own complaints, worker = currently assigned
  tasks). `GET /api/v1/analytics/by-department` (admin: all departments +
  unrouted row; officer: own department only), `/workers` (worker
  performance: current/in-progress/overdue/completed tasks), and `/map`
  (complaint points, newest first, `limit` capped at 1000) are
  officer+admin only (citizen/worker `403`). Average/median resolution
  time is `created_at` to the *first* `RESOLVED` transition for complaints
  first resolved in the period — rejected complaints never reach RESOLVED
  and a reopened complaint counts once, at first resolution. The trend is
  submitted vs first-resolved per UTC day, zero-filled. Overdue means
  `is_overdue = true`; escalated means an unresolved escalation exists.
- **Dashboards:** every role dashboard now includes an analytics panel —
  stat cards (total/open/overdue/average resolution/citizen rating/
  resolved/closed/rejected), status and category charts, the 30-day
  trend, and for officers/admins a department chart, worker-performance
  table, and a status-coloured complaint map whose popups link to the
  complaint. Loading, empty, and error states included.
- **Public stats:** `GET /api/v1/public/stats` needs no login and returns
  aggregates only (totals, resolved/closed, open, per-category counts,
  average resolution hours, average rating) — no names, emails, titles,
  references, or coordinates. The landing page shows them as "CivicTrack
  in numbers" next to the "Continue with Google" button and backend health.
- **Try it:** log in as `citizen1@civictrack.test`, submit a complaint,
  then (as the officer) assign it and (as the worker) resolve it — each
  step lights the citizen's bell within 30 seconds; click a notification
  to jump to the complaint. Open each role's dashboard to compare the
  scoped analytics (admin sees everything, the officer only their
  department, the citizen only their own, the worker only current tasks),
  and log out to see the public stats on the landing page. Verify on the
  Mac with `bash verify-step9.sh` (includes Step 0-8 checks plus the
  notifications/analytics smoke).

## Demo data (Step 10)

`backend/seed_demo.py` loads about 40 realistic complaints around the
configured map centre across all categories and statuses, backdated over
30 days, with feedback, reopened cases, overdue/escalated cases, a
linked-duplicate pair, unrouted complaints for the review queue, and
generated placeholder BEFORE/AFTER images.

```bash
cd backend && source .venv/bin/activate
python seed.py               # departments, categories, demo users
python seed_demo.py          # safe: refuses/skips if complaints already exist
python seed_demo.py --reset  # WARNING: wipes ALL complaints + uploads, reloads demo data
```

`--reset` deletes complaint-related tables and the uploads folder contents
(users, departments, and categories are kept) and refuses to run against a
non-local database unless `--force-nonlocal` is given. Running without
`--reset` never duplicates or deletes existing complaints.

## Project structure

```text
civictrack/
  backend/            FastAPI app (app/routers, app/services, app/models),
                      Alembic migrations, seed.py, seed_demo.py, tests/
  frontend/           React + TypeScript SPA (src/pages, src/components)
  docs/               diagrams/, postman/, test-plan.md, user-manual.md,
                      demo-script.md
  docker/             PostGIS init scripts
  docker-compose.yml  PostgreSQL + PostGIS only
  verify-step*.sh     per-step Mac verification scripts (step10 = final)
  TASKS.md            step status + verification evidence
```

## Features by role

- **Citizen:** Google sign-in (auto-provisioned), report wizard with map/photos/landmark, 50 m
  duplicate warning with link option, tracking timeline, before/after
  comparison, verify/reopen, feedback, notifications, own dashboard.
- **Officer:** department queues (incoming/active/reopened/escalated),
  assign/reassign/reject with reason, escalation views, department
  dashboard with charts and map.
- **Worker:** my tasks, start work, progress notes, resolve with AFTER
  photos; reporter contact data is never exposed.
- **Admin:** all complaints, review queue routing, users/departments/
  categories/SLA configuration, escalation dashboard, audit log,
  system-wide analytics.
- **System:** SLA deadlines per category, scheduler + CLI escalation
  checks (exactly one active escalation per overdue period), in-app
  notifications with unread polling, public aggregate stats.

## Documentation

- [User manual](docs/user-manual.md) — one section per role.
- [Demo / viva script](docs/demo-script.md) — 10-minute walkthrough.
- [Test plan](docs/test-plan.md) — requirement → test traceability.
- [Diagrams](docs/diagrams/README.md) — use case, class, activity,
  sequence, state machine, ER, DFD, component, deployment (Mermaid).
- [Postman collection](docs/postman/) — import the collection +
  environment; run the login folder first.

## Known limitations and trade-offs

- JWT is stored in `localStorage` (documented demo-scope trade-off; 8-hour
  expiry, no refresh tokens or server-side logout in v1).
- Notifications are in-app only (no email/SMS/push); the bell polls every
  30 seconds rather than using websockets.
- The SLA scheduler is process-local: run a single Uvicorn worker.
- Images are stored on local disk and served through a permission-checked
  endpoint (no cloud object storage in v1).
- Map tiles come from OpenStreetMap and need internet; the rest is local.
  The default map centre (23.0225, 72.5714) is a configurable placeholder
  (`VITE_MAP_CENTER_*`), not a confirmed demo city.
- Frontend bundle exceeds Vite's 500 kB chunk warning (Recharts/Leaflet);
  build still passes. Route-level code splitting is future work.

## Demo data actors (seed data)

Seeded users exist as **data actors** who own the demo complaints,
assignments, and history. They have **no password and cannot sign in**
(Google-only auth; their `@civictrack.test` emails are not Google
accounts). To sign in, use the three configured Google role emails
(`GOOGLE_ADMIN_EMAIL` / `GOOGLE_OFFICER_EMAIL` / `GOOGLE_WORKER_EMAIL`)
or any other Google account for a citizen — see `START_HERE.md`.

| Role | Seeded email (data only, cannot log in) |
|---|---|
| Administrator | `admin@civictrack.test` |
| Officer — Roads and Public Works | `officer.roads@civictrack.test` |
| Officer — Sanitation | `officer.sanitation@civictrack.test` |
| Officer — Electrical / Streetlight | `officer.electrical@civictrack.test` |
| Officer — Water Supply | `officer.water@civictrack.test` |
| Officer — Drainage / Sewerage | `officer.drainage@civictrack.test` |
| Field workers (2 per department) | `worker.<department>1@civictrack.test`, `worker.<department>2@civictrack.test` |
| Citizens | `citizen1@civictrack.test`, `citizen2@civictrack.test` |

Worker department keys: `roads`, `sanitation`, `electrical`, `water`,
`drainage` (for example `worker.roads1@civictrack.test`).

## Project status

**v1.0 — all Steps 0–10 complete** (MVP checkpoint tagged `v0.1-mvp` at
Step 6, final delivery tagged `v1.0` at Step 10). Built one step at a time
following the consolidated plan. See [`TASKS.md`](TASKS.md) for step
status, verification evidence, and the final acceptance checklist, and
[`docs/diagrams/`](docs/diagrams/README.md) for design diagrams.

## Verification evidence

See `TASKS.md` for the authoritative per-step record. Summary for
Steps 0–4 (27 December 2026):

- Live database verification against PostgreSQL 16 + PostGIS 3.4 (same
  versions as the pinned Docker image): `PostGIS_Version()` = 3.4;
  `alembic upgrade head` applied the initial schema (13 tables, GIST
  spatial index, partial unique indexes, CHECK constraints confirmed in
  the live database); `python seed.py` run twice — counts stayed at
  5 departments, 5 categories, 18 users (idempotent).
- Backend: `pytest -q` — 7 passed (including database-backed schema and
  PostGIS tests); `ruff check .` clean; live health endpoint returned
  `200 {"status":"ok","database":"connected"}`.
- Frontend: `npm run build` (type-check + Vite) and `npm run lint` pass;
  the home page shows backend/database health with loading/error states.
- **Confirmed on the development Mac (27 Dec 2026):** `bash
  verify-step1.sh` — all checks passed, including the Docker Compose
  PostGIS startup, migration, seed twice, backend tests/lint, frontend
  install/build/lint, and the live health endpoint. The script creates
  the local `.env` files from the examples if they are missing and
  selects a compatible Python 3.11–3.13 automatically.

- Step 2 (authentication and role shells): backend `pytest -q` — 38
  passed (register/login/me/profile, duplicate `409`, weak password
  `422`, role=ADMIN still CITIZEN, generic `401`, inactive `403`,
  missing/invalid/expired token `401`, wrong role `403`, deactivated
  token rejected, profile cannot escalate, rate limit `429`); Ruff
  clean; frontend build + lint pass; live uvicorn smoke logged in as
  admin/officer/worker/citizen seeded users with correct roles and
  department names, wrong password `401`. Verify on the Mac with
  `bash verify-step2.sh`.

- Step 3 (complaint submission, duplicate detection, workflow engine):
  backend `pytest -q` — 135 passed (97 new: every allowed and 22
  disallowed transitions, duplicates at 30 m/49 m in and 80 m /
  different-category / closed-states out, PostGIS vs haversine < 1 m,
  linking + officer-queue exclusion + parent resolved/rejected hooks,
  unmapped-category admin queue and routing audit, image validation
  and EXIF stripping, forced-failure rollback with no orphan files,
  scope `404`s, image `401`/`404`); Ruff clean; frontend build + lint
  pass; live smoke on port 8017 (25 checks): logins, categories,
  submit complaint with photo `201`, duplicate check near finds it /
  far does not, detail/history, image with token `200` / without
  `401`, linked report, officer queue parent-only with linked count,
  admin search. Verify on the Mac with `bash verify-step3.sh`.

- Step 4 (officer workflow): backend `pytest -q` — 186 passed (51 new:
  workers list scope/privacy, assign/reassign from `ASSIGNED` and
  `IN_PROGRESS`, assign from `REOPENED`, invalid worker `422`, wrong
  role `403`, other-department `404`, invalid status `409`, linked
  child `409`, parent rejection freeing linked reports into the queue,
  conflicting actions `409`, reporter-name-only detail); Ruff clean;
  frontend build + lint pass; live smoke 36/36 checks (Step 0–3 smoke
  plus workers list, assign, reassign, citizen timeline, reject with
  reason, other-department officer `404`). Verify on the Mac with
  `bash verify-step4.sh`.

- Steps 5–9 (worker, verification/MVP, admin, SLA escalation,
  notifications/analytics): each verified on the development Mac with
  `verify-step5.sh` … `verify-step9.sh`; test count grew 236 → 269 →
  331 → 361 → 375. See `TASKS.md` for per-step evidence.
- Step 10 (final delivery, v1.0): `pytest -q` = **434 passed** (lifecycle,
  Section 14.3 edge cases incl. true concurrency races, seed_demo,
  hardening); Ruff + frontend lint/build pass; `seed_demo.py --reset`
  verified on a throwaway database (40 complaints, all statuses/
  categories, 5 escalated, 67 placeholder images); Postman collection
  cross-checked against OpenAPI; diagrams finalised; fresh-clone setup
  tested from this README. Verify on the Mac with `bash verify-step10.sh`
  (includes Step 0–9 checks plus demo-seed safety; never wipes data).
- Google-login-only change (post-v1.0): password login/register removed
  (`404`), `POST /auth/google` with server-side ID-token verification
  and config-driven role mapping; migration `0002` (nullable
  `password_hash`, unique `google_sub`). Older `verify-step0.sh` …
  `verify-step9.sh` scripts are historical — their password-login smoke
  sections are superseded; use `bash verify-step10.sh`, whose smoke
  mints JWTs locally for seeded users (no app backdoor) and asserts the
  removed endpoints `404`. Backend `pytest -q` = **437 passed**
  (mocked Google verifier), Ruff + frontend lint/build pass, live
  smoke 12/12. **Real Google sign-in is pending verification on the
  development Mac (as of 28 Dec 2026):** with a real OAuth Client ID
  and the three role emails configured, sign in as admin, officer,
  worker, and a new citizen email (citizen should auto-provision and
  land on the Citizen dashboard), after
  `pip install -r requirements.txt` + `alembic upgrade head`
  (see `START_HERE.md` Step C).

## License

Released under the [MIT License](LICENSE).
