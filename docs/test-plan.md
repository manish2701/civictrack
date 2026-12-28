# CivicTrack — Test Plan and Traceability

Backend tests are pytest API/integration tests against a real PostgreSQL +
PostGIS test database (`civictrack_test`), with per-test transaction
rollback. Frontend quality gates are TypeScript build + ESLint. Live
end-to-end smoke checks run through the `verify-step*.sh` scripts.

## How to run

```bash
docker compose up -d                 # PostgreSQL + PostGIS (creates test DB)
cd backend && source .venv/bin/activate
pytest -q                            # full backend suite
ruff check .
cd ../frontend && npm run lint && npm run build
```

On the Mac, `bash verify-step10.sh` runs everything plus a live smoke
test and prints a PASS/FAIL summary. GitHub Actions CI
(`.github/workflows/ci.yml`) runs ruff, migration, seed-twice, and pytest
against a PostGIS service, plus frontend lint/build.

## Requirement → test mapping (plan Section 14.4)

| Requirement | Verified by (test file → representative tests) |
|---|---|
| FR-01 Authentication (Google-only) | `test_auth.py` (verifier mocked) → configured admin/officer/worker email mapping + department, new email auto-provisioned CITIZEN, returning citizen same user, citizen promoted when email configured as officer (audited), admin-provisioned staff not demoted, invalid token 401, unverified email 403, missing config 503, duplicate role email 503, missing staff department 503, inactive 403, google_sub stored/backfilled/conflicts 409, `/auth/login` + `/auth/register` 404, expired/invalid token 401, deactivated token rejected. Real Google sign-in is manual (needs Client ID). |
| FR-02 Role-based access | All files: wrong role 403, out-of-scope 404, unauthenticated 401 cases per endpoint (officer/worker/citizen/admin/analytics/escalations/notifications) |
| FR-03 Complaint submission | `test_complaints.py` → submit with photos/landmark, unique `CT-` reference, validation 422s, image type/size/EXIF rules, rollback leaves no rows/files |
| FR-04 Duplicate detection | `test_complaints.py` → 30 m/49 m in, 80 m out, other-category/closed excluded, nearest-first, PostGIS vs haversine agreement, linking + officer-queue exclusion |
| FR-05 Routing | `test_complaints.py` + `test_admin.py` → category→department routing, unmapped category review queue, admin routing fix audited, remap affects future complaints only |
| FR-06 Assignment | `test_officer.py` → assign/reassign/reject rules, invalid worker 422, linked child 409, conflicting actions 409, assignment history, notifications |
| FR-07 Field work | `test_worker.py` → start/note/resolve rules, former worker view-only 403, AFTER images + EXIF, merged timeline, worker privacy (no reporter data) |
| FR-08 Verification | `test_verification.py` → verify VERIFIED→CLOSED two history rows, feedback rules, reopen SLA reset/count, closed cannot reopen, second full cycle |
| FR-09 SLA and escalation | `test_sla.py` → flagging eligible statuses only, run-twice idempotency, resolve/reject clearing, reopen re-escalation, unrouted admins-only, linked child skipped, list scoping |
| FR-10 Notifications | `test_analytics.py` → list/pagination/unread filter, unread count, read/read-all scoping, lifecycle events visible via API; per-step files assert notification rows |
| FR-11 Dashboards/analytics | `test_analytics.py` → known-fixture summary/by-category/by-department exact, role scoping, trend zero-fill + boundary, avg/median resolution, worker performance, map points, public stats aggregates only |
| FR-12 Administration | `test_admin.py` → user/department/category CRUD rules, busy-worker 409, self/last-admin guards, duplicate 409, SLA positive, inactive category hidden |
| FR-13 Auditability | `test_admin.py` → audit rows for every admin action + routing, old→new details, pagination/filters; history asserted in complaints/officer/worker/verification/lifecycle tests |
| Schema/seed | `test_schema.py`, `test_seed.py`, `test_health.py` → 13 tables/constraints, seed idempotency, health endpoint |
| Demo data | `test_seed_demo.py` → ~40 complaints, all statuses/categories, overdue escalated, linked pair, feedback, images on disk, `--reset` clears, no-reset safe |
| Full lifecycle | `test_lifecycle.py` → submit→assign→start/note/resolve→reopen→reassign→resolve→verify→CLOSED with exact history + notifications; duplicate-link variant |
| Edge cases (§14.3) | `test_edge_cases.py` → named test per edge case (table below) |

## Section 14.3 edge cases

| Edge case | Test |
|---|---|
| Full lifecycle incl. reopen + duplicate-link variants | `test_lifecycle.py` (both tests) |
| Missing/invalid coordinates | `test_edge_cases.py` coordinate tests |
| No image; bad/oversized/mislabelled image; EXIF stripping | `test_edge_cases.py` image tests (+ `test_complaints.py`, `test_worker.py`) |
| Several duplicate candidates; two near-simultaneous reports | `test_edge_cases.py` duplicate tests (+ `test_complaints.py`) |
| No department mapped; inactive worker assignment; deactivating busy worker | `test_edge_cases.py` (+ `test_admin.py`, `test_officer.py`) |
| Overdue more than once after reopen; reopening non-resolved | `test_edge_cases.py` (+ `test_sla.py`, `test_verification.py`) |
| Reading another citizen's complaint; worker verifying own resolution | `test_edge_cases.py` (+ scope tests in `test_complaints.py`) |
| Failure during upload leaves no rows/files | `test_edge_cases.py` (+ forced-failure tests in `test_complaints.py`/`test_worker.py`) |
| Simultaneous conflicting transitions: exactly one succeeds | `test_edge_cases.py` conflict tests (row-lock + stale-state 409) |
| Frontend build/type-check/lint; 375 px citizen/worker flows | CI + `npm run build`/`lint`; responsive classes checked per step, manual check on demo machine |

## Coverage summary

At v1.0 delivery (27 Dec 2026, live PostgreSQL 16 + PostGIS 3.4):
**`pytest -q` = 434 passed** (375 through Step 9 + 59 new in Step 10:
lifecycle 2, edge cases/hardening 45, seed_demo 12; parametrized cases
expand the 243 test functions). `ruff check .` clean; frontend
`npm run lint` + `npm run build` pass (chunk-size warning only).
Test functions per file: complaints 44, officer 27, sla 27, admin 26,
edge_cases 25, worker 25, auth 22, verification 17, analytics 14,
seed_demo 7, schema 4, health 2, lifecycle 2, seed 1. Every endpoint has
permission-denied coverage (401/403/404) in its step file.
