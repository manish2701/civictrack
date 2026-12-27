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
- **Deadline:** TBD
- **Team:** TBD
- **Planning document:** `CivicTrack_Complete_Project_Plan.md` (single source of truth)

## Tech stack

| Layer | Choice |
|---|---|
| Frontend | React 18 + TypeScript (Vite), Tailwind CSS 3, react-router-dom 6, axios, Leaflet/react-leaflet, Recharts |
| Backend | Python 3.11+, FastAPI, Uvicorn, Pydantic v2, SQLAlchemy 2.x, Alembic |
| Database | PostgreSQL 16 + PostGIS 3.4 (Docker Compose, database only) |
| Auth | JWT (PyJWT) + bcrypt password hashing |
| Testing / quality | pytest, ESLint/Prettier, Ruff, GitHub Actions CI |

## Prerequisites

- Python 3.11 or newer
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
> `bash verify-step1.sh`. It checks tool versions, starts the database,
> runs the migration and seed (twice), runs backend tests/lint and the
> frontend build/lint, checks the live health endpoint, and prints a
> PASS/FAIL summary. The manual steps below do the same things one by one.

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
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
cp .env.example .env        # adjust DATABASE_URL/JWT_SECRET if needed
alembic upgrade head
python seed.py              # idempotent: safe to run twice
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
health status.

## Tests and quality checks

```bash
# Backend (from backend/, venv active)
pytest
ruff check .

# Frontend (from frontend/)
npm run lint
npm run build
```

## Demo accounts (seed data)

All seeded users share the demo password **`Demo@1234`**. These are local
demonstration accounts only — never reuse this password elsewhere.

| Role | Email |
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

Built one step at a time following the consolidated plan. See
[`TASKS.md`](TASKS.md) for step status and verification evidence, and
[`docs/diagrams/`](docs/diagrams/) for design diagrams.

## Verification evidence

See `TASKS.md` for the authoritative per-step record. Summary for
Steps 0–1 (built 27 December 2026 in an environment without Docker or
PostgreSQL):

- Backend: pinned dependencies installed; `ruff check .` clean;
  `pytest -q` — 5 passed, 2 skipped (the 2 database-backed tests skip
  with a clear reason when no test database is reachable).
- Seed idempotency and bcrypt password hashing verified by an automated
  test (seed run twice: 5 departments, 5 categories, 18 users).
- Alembic initial migration verified in offline SQL mode: PostGIS
  extension, 3 enum types, 13 tables, GIST spatial index, partial unique
  indexes, and CHECK constraints are all emitted; downgrade SQL also
  generates cleanly.
- Health endpoint: returns a clean 503 when the database is unreachable
  (verified live with uvicorn); the 200 `connected` path is covered by a
  stubbed-session test and must be confirmed against the real database.
- Frontend: `npm run build` (type-check + Vite) and `npm run lint` pass;
  the home page shows backend/database health with loading/error states.
- **Still to verify on the development Mac / in CI:** `docker compose
  up -d`, `SELECT PostGIS_Version();`, `alembic upgrade head` and
  `python seed.py` (twice) against live PostgreSQL, full `pytest`
  including database-backed tests, and the health endpoint returning
  `connected`. Docker is installed on the development Mac — open Docker
  Desktop and verify `docker --version` and `docker compose version`
  in Terminal before running the setup above.
