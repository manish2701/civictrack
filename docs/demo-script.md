# CivicTrack — 10-Minute Demo / Viva Script

Exact walkthrough for the project demonstration. Sign-in is **Google
only** (no passwords): use the three Google emails configured in
`backend/.env` for admin/officer/worker and any other Google account as
the citizen (see `START_HERE.md`). Seeded `@civictrack.test` users own
the demo data but cannot sign in. **Check Google sign-in works before
the viva — it needs internet access.**

## Before the demo (2 minutes, do in advance)

```bash
cd civictrack
docker compose up -d
cd backend && source .venv/bin/activate
alembic upgrade head
python seed.py
python seed_demo.py --reset   # WARNING: wipes complaints/uploads, loads ~40 demo complaints
uvicorn app.main:app --reload
```

Second terminal:

```bash
cd civictrack/frontend && npm run dev
```

Open http://localhost:5173. Have a sample photo (any JPEG) ready to upload.
Keep the backend terminal visible if you want to show the SLA CLI later.

## 1. Landing + citizen reports (2 min)

1. Show the landing page: “CivicTrack in numbers” public stats (aggregates
   only), backend health card. *Point: public transparency without personal
   data.*
2. Sign in with Google using a non-staff email (citizen). Show the citizen dashboard
   (own counts only, awaiting-verification callout).
3. *Report a complaint* → category **Road damage**, title/description →
   drop the pin near an existing demo complaint (or use the seeded linked
   pair area), add landmark + BEFORE photo.
4. **Duplicate warning appears** (same category, open, within 50 m —
   PostGIS `ST_DWithin`). Explain link vs submit separately; choose
   **submit separately** so the lifecycle below has its own complaint.
   Note the `CT-` reference. *Point: linking reduces duplicate assignment
   work; linked reports follow the parent.*

## 2. Officer assigns (1.5 min)

1. Log out, sign in with the configured officer Google email.
2. Dashboard: department-scoped counts/charts/map. *Incoming* queue → open
   the new complaint (reporter name visible, no contact details).
3. Assign to **Roads Worker 1** with a note. *Point: assignment =
   acceptance; no separate accepted status; citizen + worker notified.*

## 3. Worker resolves (2 min)

1. Sign in with the configured worker Google email → *My tasks → Assigned*.
2. Open the task: BEFORE photo, landmark, map, *Open in OpenStreetMap*.
   *Point: worker never sees reporter name/email/phone.*
3. **Start work** → **Add note** (“Reached site, patch excavated”) →
   **Submit resolution** with notes + AFTER photo.

## 4. Citizen verifies (1.5 min)

1. Back as `citizen1@civictrack.test`: the **bell** shows unread
   notifications (assigned → started → resolved); click one to deep-link.
2. Open the complaint: BEFORE/AFTER side by side, merged timeline
   (status changes + work note).
3. **Verify** with 5 stars + comment → complaint **CLOSED** with feedback.
   *Point: reopen path exists too — show a seeded REOPENED complaint in
   the officer queue with reason + “Reopened ×1” badge instead of
   reopening live.*

## 5. Escalation + admin (2 min)

1. Sign in with the configured admin Google email: system dashboard (department chart,
   worker performance, map, trend), **Escalation dashboard** with the
   seeded overdue complaints. *Point: scheduler flags overdue every
   15 minutes, exactly one escalation per period; manual trigger:*
   `python -m app.jobs.sla_job` *(run it — summary counts, no duplicates
   on re-run).*
2. **Review queue**: route the seeded unrouted complaint to a department.
3. **Categories & SLA**: change an SLA hour. *Point: future complaints
   only; existing deadlines unchanged.* **Audit log**: show the routing
   fix and SLA change with old → new values.
4. **Users**: try deactivating a worker with an open assignment → blocked
   with an explanation.

## 6. Close (1 min)

- Architecture in one breath: React SPA → FastAPI (one `change_status()`
  workflow path, backend role/ownership/department scoping) → PostgreSQL
  + PostGIS; Docker only for the database; APScheduler SLA job; images
  EXIF-stripped and served only via a permission-checked endpoint.
- Quality: full pytest suite (see `docs/test-plan.md` for the
  requirement → test mapping), Ruff/ESLint, GitHub Actions CI, verify
  scripts per step.
- Limitations/future work: localStorage JWT trade-off, in-app
  notifications only, single-worker scheduler/rate limiter, no native
  apps or government-system integration (plan Section 18).

## If something breaks

- Backend down: check `docker compose ps` (db healthy), backend terminal,
  http://localhost:8000/api/v1/health.
- Wrong data: re-run `python seed_demo.py --reset` (wipes complaints,
  restores the demo state; users/departments/categories are kept).
- Map tiles need internet; everything else is local. If offline, the pin
  picker still works on the blank grid.
