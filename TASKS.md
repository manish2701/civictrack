# CivicTrack — Task Tracker

One row per build step from `CivicTrack_Complete_Project_Plan.md`.
A step is DONE only when its acceptance checklist passes and the evidence
below records the actual commands run and their results.

| Step | Title | Status | Acceptance evidence | Next step |
|---|---|---|---|---|
| 0 | Decisions, scope freeze, and design start | DONE | Single consolidated plan adopted as source of truth (old drafts removed). Scope tiers, locked stack, and decision log are in the plan. Deadline/team: TBD (not invented). Diagrams drafted in `docs/diagrams/` (use case, ER with 13 tables, state machine, DFD Level 0/1). Git repo initialised; CI workflow added (`.github/workflows/ci.yml`). Commit `step-0: decisions and design start`. | Step 1 |
| 1 | Project setup and database | DONE | Verified live against PostgreSQL 16 + PostGIS 3.4 (local install in the build environment, same versions as the pinned Docker image): `SELECT PostGIS_Version()` = 3.4; `alembic upgrade head` applied `0001_initial_schema` (13 tables, GIST spatial index, partial unique indexes, CHECK constraints confirmed in the live DB); `python seed.py` run twice against PostgreSQL — counts stayed 5 departments, 5 categories, 18 users; `pytest -q` = 7 passed (including DB-backed schema/PostGIS tests); `ruff check .` clean; uvicorn `GET /api/v1/health` = `200 {"status":"ok","database":"connected"}`; frontend `npm run build` and `npm run lint` pass. Commits `step-1: project setup and database` and `step-1: add mac verification script`. Project delivered directly as files in the Mini Project folder (no zip). Remaining Mac-specific check: run `bash verify-step1.sh` from the civictrack folder to verify Docker Compose startup and the full flow on the Mac itself. | Step 2 |
| 2 | Authentication and role shells | DONE | Backend: `core/security.py` (bcrypt, JWT sub+role, 480-min expiry, password policy), `core/deps.py` (`get_current_user` reloads user from DB each request; `require_roles` → 403), in-memory login rate limiter (10 failed attempts / 5 min per IP+email → 429), `POST /auth/register` (always CITIZEN, duplicate 409, weak password 422), `POST /auth/login` (generic 401, inactive 403), `GET /auth/me`, `PATCH /users/me` (role/email/department/is_active rejected 422). Frontend: AuthContext + localStorage token, axios Bearer/401 interceptors, login/register pages, shared role-based sidebar layout, dashboard shells for Citizen/Admin/Officer/Worker, role route guards, profile page, home page with health + auth links. Evidence (27 Dec 2026, live PostgreSQL/PostGIS): `pytest -q` = 38 passed (incl. each seeded role login, wrong-role 403 via test-only route, deactivated token rejected, rate-limit 429); `ruff check .` clean; frontend `npm run build` + `npm run lint` pass; live uvicorn smoke: health connected, login admin/officer/worker/citizen → correct roles/departments, `/auth/me` 200, wrong password generic 401, no-token 401; `verify-step2.sh` auth-smoke section run live (14 checks ok) and `bash -n` clean. Commit `step-2: authentication and role shells`. Mac check: run `bash verify-step2.sh` in the civictrack folder. | Step 3 |
| 3 | Complaint submission, duplicate detection, and workflow engine | DONE | Backend: services workflow (full Section 6 transition table, change_status row-lock/409/history/linked+escalation hooks, no commit), scope (404 out-of-scope), notify, geo (PostGIS ST_DWithin 50 m + haversine), images (extension+magic+Pillow validation, EXIF strip, uuid names, rollback cleanup); endpoints GET /categories, GET /complaints/check-duplicates (citizen, before /{id}, incl. coordinates for map markers), POST /complaints multipart (link validation, department/SLA snapshot, notifications, one transaction), scoped GET list/detail/history, GET /images/{id} authorised streaming, admin PATCH department (audit+history+notify). Frontend: StatusBadge/AuthImage/MapPicker/MapView/Timeline/Pagination, 4-step report wizard with duplicate link/separate choice, my-complaints, details, citizen dashboard counts+latest five, admin all-complaints + review queue routing, officer read-only department list, role nav/guards, 375 px responsive. Evidence (27 Dec 2026, live PostgreSQL/PostGIS): pytest -q = 135 passed (97 new Step 3 tests); ruff clean; frontend build (160 modules) + lint pass; live smoke on port 8017 = 25/25 checks (submit 201, duplicates near/far, detail/history, image 200/401, linking, officer exclusion, admin search); verify-step3.sh bash -n clean. Commit step-3: complaint submission and duplicate detection. Mac check: run bash verify-step3.sh. | Step 4 |
| 4 | Officer workflow | DONE | Backend: GET /departments/me/workers (officer only, active same-department workers, id+name only), POST /complaints/{id}/assign (officer of department; SUBMITTED/REOPENED/ASSIGNED/IN_PROGRESS; worker active+same-department else 422; previous is_current cleared; change_status history remark; worker/previous-worker/citizen notified; linked-following child 409), POST /complaints/{id}/reject (reason >=10 chars else 422; SUBMITTED/ASSIGNED/REOPENED else 409; assignment cleared; citizen notified with reason; linked reports freed via workflow hook); row-lock + status re-check so conflicting assign/reject cannot both succeed; detail adds reporter_name (owner/admin/officer only, never email/phone, null for workers), full assignment history, linked references. Frontend: officer queues Incoming/Active/Reopened/All with linked+overdue badges and assignee, officer dashboard queue counts, details action panel (worker dropdown + note, reject reason modal), assignment history + reporter/linked display, 375px usable. Evidence (27 Dec 2026, live PostgreSQL/PostGIS): pytest -q = 186 passed (51 new Step 4 tests); ruff clean; frontend build + lint pass; live smoke 36/36 (Step 0-3 smoke plus workers, assign, reassign, citizen timeline, reject reason, other-department 404); verify-step4.sh bash -n clean (free-port + exec pattern). Commit step-4: officer workflow. Mac check: run bash verify-step4.sh. | Step 5 |
| 5 | Field worker workflow | DONE | Backend: POST /complaints/{id}/start (currently assigned worker only; former worker 403, never-assigned 404, wrong role 403; ASSIGNED->IN_PROGRESS via change_status, optional note, citizen+officers notified), POST /complaints/{id}/notes (note 3-1000 chars else 422; ASSIGNED/IN_PROGRESS only else 409; returns 201 NOTE timeline item; no notifications), POST /complaints/{id}/resolve (multipart resolution_notes >=10 chars + 1-5 AFTER images with Step 3 validation/EXIF stripping; IN_PROGRESS only else 409; RESOLVED via change_status with notes as history remark; citizen+officers notified; linked reports resolved via workflow hook; rollback+file deletion on failure), merged STATUS/NOTE timeline in detail + GET /history, list current_only filter, worker privacy (no reporter name/email/phone). Frontend: My tasks Assigned/In progress/Completed tabs (current_only), worker dashboard count cards, worker action panel (start, add note, submit resolution with image previews; former worker view-only), Timeline NOTE rendering, AFTER photos as resolution evidence, nav/route /worker/complaints, 375px usable. Evidence (27 Dec 2026, live PostgreSQL/PostGIS): pytest -q = 236 passed (50 new Step 5 tests); ruff clean; frontend build + lint pass; live smoke 46/46 (Step 0-4 smoke plus former-worker 403, start, note, resolve without image 422, resolve with AFTER photo, citizen merged timeline, officer RESOLVED, worker privacy); verify-step5.sh bash -n clean (free-port + exec pattern). Decisions: work note 3-1000 chars, notes only while ASSIGNED/IN_PROGRESS, no note notifications, no resolved_at column (history row is the record), overdue dashboard card links to Assigned tab. Commit step-5: field worker workflow. Mac check: run bash verify-step5.sh. | Step 6 |
| 6 | Citizen verification, reopening, and feedback (MVP checkpoint) | DONE | Backend: POST /complaints/{id}/verify (owning citizen only, other citizen 404, worker/officer/admin 403; RESOLVED else 409; optional rating 1-5 + comments, comments require rating else 422; one transaction RESOLVED->VERIFIED, feedback row if rating given (unique per complaint), VERIFIED->CLOSED, two history rows, officers+current worker notified), POST /complaints/{id}/reopen (multipart reason >=10 chars + optional 0-5 BEFORE photos with EXIF stripping; RESOLVED only, CLOSED cannot reopen; reopen_count++, fresh SLA period, is_overdue cleared, current assignment cleared so officer reassigns, officers+previous worker notified, linked report unlinked/independent, evidence/history kept, rollback+file deletion), POST /complaints/{id}/feedback (owner only, CLOSED + no existing feedback else 409, rating required; officers+worker notified), detail feedback (owner/officers/admins, null for workers) + latest_reopen_reason in list/detail. Frontend: resolution comparison (BEFORE beside AFTER with dates + resolution notes), citizen Verify modal (optional stars+comments) and Reopen modal (reason+photos), read-only feedback + Add feedback after closure, REOPENED banner with reason, officer reopened queue reason + Reopened xN badge, citizen dashboard awaiting-verification callout, 375px usable. Evidence (27 Dec 2026, live PostgreSQL 16 + PostGIS 3.4): pytest -q = 269 passed (33 new Step 6 tests incl. second full cycle and linked-child independence); ruff clean; frontend build + lint pass; live MVP smoke 59/59 (full lifecycle submit->assign->start/note/resolve->verify with feedback->CLOSED, closed-reopen 409, reopen cycle with photo->officer queue->reassign->resolve->verify no feedback->feedback after closure once-only, reject flow, cross-department 404); verify-step6.sh bash -n clean (free-port + exec pattern). Decisions: comments max 1000 chars, reopen reason max 1000, feedback-after-closure notifies officers+worker, reopen clears current assignment, feedback hidden from workers. Commit step-6: verification and reopening, tagged v0.1-mvp. Mac check: run bash verify-step6.sh. | Step 7 |
| 7 | Administrator configuration | DONE | Backend: GET/POST /admin/users + PATCH /admin/users/{id} (filters role/department/is_active/search, pagination, department name, never password hashes; staff require active department else 422, citizen/admin with department 422, duplicate email 409, password policy 422, email not editable 422, busy worker deactivate/move/re-role 409, self + last-admin protection 409, deactivation blocks login + existing tokens, reactivation restores), GET/POST /departments + PATCH /departments/{id} (admin only incl. inactive, duplicate name case-insensitive 409, deactivation with staff/categories/complaints allowed but nothing new routes/maps/staffs into it), POST/PATCH /categories + GET ?include_inactive=true admin-only (duplicate 409, sla_hours positive else 422, mapping needs active department, null = review queue, future complaints only — existing department/deadline snapshot untouched, inactive hidden from citizens + rejected on submit), GET /admin/audit-log (paginated newest-first, action/entity/actor filters, actor name, old->new details); services/audit.py writes one row in the same transaction for user/department/category create+update and complaint routing fixes (routing details keep old/new_department_id plus nested old/new). Frontend: Admin Users/Departments/Categories & SLA/Audit log pages + nav + dashboard cards, filters/search, create/edit modals (department dropdown only for Officer/Worker, busy-worker 409 surfaced), audit old->new rendering, review-queue routing dropdown now uses real GET /departments (active only), 375px tables scroll. Evidence (27 Dec 2026, live PostgreSQL 16 + PostGIS 3.4): pytest -q = 331 passed (62 new Step 7 tests: non-admin 403 + unauth 401 on all 9 admin calls, officer/worker without department 422, duplicate email/department/category 409, weak password 422, SLA 0/negative 422, remap future-only, busy worker 409 then success after resolve/reassign, deactivated login/token 403 + reactivation, self-demote/deactivate 409, audit rows for every admin action + routing, audit pagination/filters, inactive category hidden/rejected, no password hash anywhere); ruff clean; frontend build (174 modules) + lint pass; live smoke 77/77 (Step 0-6 smoke plus citizen admin 403, create department/category, duplicate 409, SLA 0 422, citizen submits into new category routed to new department with ~10h deadline, officer without department 422, create officer/worker + login, assign, busy deactivate 409, resolve, deactivate 200, login 403, audit log actions, user search no hash; unique names/emails per run); verify-step7.sh bash -n clean (free-port + exec pattern). Decisions: GET /departments admin-only; categories include_inactive admin-only; citizen/admin department rejected not cleared; email immutable; busy-worker block also covers move/re-role; self/last-admin guard; department deactivation allowed with dependents; no-op update writes no audit row. Commit step-7: administrator configuration. Mac check: run bash verify-step7.sh. | Step 8 |
| 8 | SLA monitoring and escalation | DONE | Backend: jobs/sla_job.py run_sla_check(db, now=None) -> {checked, flagged, escalated, notified, errors} (SUBMITTED/ASSIGNED/IN_PROGRESS/REOPENED, sla_deadline < now, is_overdue=false, linked-following excluded; per-complaint savepoint + row lock + eligibility re-check; partial unique index duplicate guard, IntegrityError skipped quietly; notify active department officers + all active admins, unrouted admins only, deduped; one bad row logs + errors++ and batch continues), APScheduler in FastAPI lifespan (ENABLE_SCHEDULER default true, SLA_CHECK_INTERVAL_MINUTES default 15, fixed job id, max_instances=1, coalesce, clean shutdown, single-worker documented; conftest disables in tests), CLI python -m app.jobs.sla_job prints summary, change_status RESOLVED/REJECTED resolves active escalation + clears is_overdue (reassign does not; reopen can escalate again; freed linked child escalation resolved on parent reject), GET /escalations (officer own department, admin all, citizen/worker 403, unauth 401; active filter, admin-only department_id with officer 403, paginated newest-first, reference/title/status/department/category/current worker/escalated_at/sla_deadline/overdue_by_hours/resolved info/reopen_count), detail active_escalation + escalation_history officer/admin only (citizen/worker null/[]). Frontend: shared red OverdueBadge on lists/details, escalation banner + history on details (officer/admin), officer Escalated complaints page, admin Escalation dashboard (department filter, active/resolved/all toggle), dashboard overdue counts real is_overdue data all roles with links, ?overdue=true list filter, 375px tables scroll. Evidence (27 Dec 2026, live PostgreSQL 16 + PostGIS 3.4): pytest -q = 361 passed (30 new Step 8 tests: flagged + escalation + officer/admin notifications, 4 eligible statuses, RESOLVED/VERIFIED/CLOSED/REJECTED not flagged, not-yet-due, run-twice idempotent, resolve/reject clear, reassign keeps, reopen escalates again, bad-row isolation, unrouted admins-only, linked child skipped, list scoping/filters/pagination/exact contract keys, detail visibility by role, overdue_by_hours, CLI main, scheduler registration/lifespan, settings defaults); ruff clean; frontend build (179 modules) + lint pass; live smoke 93/93 (Steps 0-7 smoke plus submit/assign, backdate deadline in DB, SLA CLI escalates, officer/admin lists contain, other-department excludes, citizen 403, officer detail active escalation, citizen overdue-only, second CLI run no duplicates, worker resolve clears flag, active list drops it, resolved list + history show it); verify-step8.sh bash -n clean (free-port + exec pattern, verification server ENABLE_SCHEDULER=false, CLI exercised). Decisions: officer passing department_id -> 403; escalation payload deadline/overdue_by_hours from complaint current deadline; notification is message-only (no type column) with complaint deep link; summary checked=candidates, flagged=escalated per success, notified=rows created; admin dashboard count from is_overdue complaints. Commit step-8: sla and escalation. Mac check: run bash verify-step8.sh. | Step 9 |
| 9 | Notifications UI, dashboards, and analytics | DONE | Backend: Section 10.5 audit found every event already notified in Steps 3-8 (submitted, duplicate linked, assigned/reassigned, rejected with reason, work started, resolution submitted, verified/closed, reopened, parent status change for linked owners, SLA escalation; plus routing fixes + feedback; work notes deliberately silent) — no gaps to fill; GET /notifications (own only, paginated newest-first, unread_only, complaint_id+reference deep links), GET /notifications/unread-count, POST /notifications/{id}/read (other user's 404, idempotent), POST /notifications/read-all (marked count), unauth 401; analytics services/analytics.py + GET /analytics/summary?days=30, /by-category, /trend?days=30 (all roles scoped: admin all, officer own department, citizen own, worker currently assigned), /by-department + /workers + /map (officer+admin only, citizen/worker 403; officer own department/workers/map, admin all + unrouted row, map limit capped 1000); definitions: avg/median resolution = created_at to first RESOLVED for complaints first resolved in period (rejected excluded, reopened counted once), trend submitted vs first-resolved per UTC day zero-filled, overdue=is_overdue, escalated=unresolved escalation, feedback count/avg rating in summary; GET /public/stats unauth aggregates only (totals, resolved/closed, open, per-category, avg resolution all-time, avg rating; no names/emails/titles/references/coordinates). Frontend: NotificationBell in sidebar (30s unread polling with cleanup, badge, dropdown latest 10 unread-highlighted, click marks read + deep-links to complaint, mark-all, view-all; 375px dropdown), NotificationsPage /notifications all roles (paginated, unread filter), nav Notifications every role (coming-soon empty), AnalyticsPanel on every dashboard (StatCards total/open/overdue+escalated/avg+median resolution/rating/resolved/closed/rejected, Recharts status/category/department bars + 30-day trend line, worker-performance table + status-coloured Leaflet complaint map with detail popups for officer/admin, loading skeletons/empty/error states), landing page public stats section + health retained. Evidence (27 Dec 2026, live PostgreSQL 16 + PostGIS 3.4): pytest -q = 375 passed (14 new Step 9 tests on a known 10-complaint fixture: admin summary exact incl. avg/median 36h + feedback 4.0, period parameter, citizen/officer/worker scoping, by-category zero rows, by-department admin+unrouted/officer-own, staff-only 403 + unauth 401, trend 30 zero-filled with 29-day boundary, worker performance scoping, map scoping/cap/fields, public stats aggregates + no-personal-data string checks, notifications list/pagination/unread filter, unread-count/read idempotent/other-user 404/read-all scoping, lifecycle assign+resolve+escalation notifications visible via API); ruff clean; frontend build (779 modules, chunk-size warning only) + lint pass; live smoke 110/110 run twice (Steps 0-8 smoke plus citizen unread>0, list deep links, other-user read 404, mark read, read-all -> 0, unauth 401, admin/citizen summary scoping, by-category/by-department sums, officer own-department, citizen staff 403s, trend 30 days, worker performance, map points, public stats aggregates only); verify-step9.sh bash -n clean (free-port + exec pattern). Decisions: worker analytics scope = currently assigned (former assignments excluded); summary resolved_count = RESOLVED+VERIFIED, closed separate; by-category includes inactive/zero categories; trend/avg use first RESOLVED; public avg resolution is all-time; days parameter 1-365 default 30. Commit step-9: notifications and dashboards. Mac check: run bash verify-step9.sh. | Step 10 |
| 10 | Testing, demo data, documentation, and delivery | DONE | Tests: tests/test_lifecycle.py (full submit->assign->start/note/resolve->reopen->reassign worker2->resolve->verify+feedback->CLOSED, exact 10-transition history + actors, exact per-party notifications; duplicate-link variant child SUBMITTED->RESOLVED then independent verify), tests/test_edge_cases.py (every Section 14.3 case named: coordinates, images/EXIF, several duplicates, near-simultaneous reports, unmapped category, inactive/busy worker, overdue twice after reopen, reopen non-resolved, other-citizen 404, worker-verify 403, upload-failure rollback, true two-session thread races assign-vs-reject + reassign-vs-resolve), tests/test_seed_demo.py; docs/test-plan.md FR-01..FR-13 + edge-case traceability. Demo data: backend/seed_demo.py (safe no-reset skip exit 0; --reset wipes complaint tables incl. audit_log + uploads, keeps users/departments/categories, refuses non-local DB exit 2 without --force-nonlocal; deterministic ~40 complaints all categories/statuses backdated 30 days, feedback/reopened/overdue-escalated/linked pair/unrouted, Pillow grey BEFORE/green AFTER via normal image path). Postman docs/postman/ (49 requests, all cross-checked against OpenAPI routes + environment). Diagrams finalised docs/diagrams/ (use case, class, activity, 3 sequence, state machine, ER 13 tables, DFD L0/L1, component, deployment + index/render guide; no DRAFT markers). Docs: README final (setup, seed_demo warning, structure, features, limitations/TBDs), docs/user-manual.md, docs/demo-script.md. Hardening Section 10.7: fixed validation 422 echoing submitted values incl. passwords, generic JSON 500 (traceback server-side only), CORS wildcard dropped; verified CORS origins, JWT example-secret warning, pagination caps, no static uploads mount, ORM-only, no tracked secrets/.env, 375px tab-bar wrap fix; bundle code-splitting skipped (916.94 kB chunk, warning only, documented). Evidence (27 Dec 2026, live PostgreSQL 16 + PostGIS 3.4): pytest -q = 434 passed (59 new Step 10), ruff clean, frontend lint+build pass, bash -n verify-step1..10 clean, seed_demo throwaway-DB run exactly 40 complaints (all 8 statuses, 8/category, 5 escalated by built-in SLA check, 67 images) + reset x2 + no-reset skip, fresh-clone setup from README (see Notes), CI YAML validated + commands mirrored locally (GitHub Actions itself not run from here). Commit step-10: delivery, tagged v1.0. Mac check: run bash verify-step10.sh (never wipes complaints; asserts seed_demo no-reset safety). | — (v1.0) |

## Notes

- Deadline: TBD. Team: TBD. (Confirm and record here; do not invent.)
- Scope tiers (Must / Should / Could), the locked tech stack, and all
  material decisions are recorded in the consolidated plan document,
  including its Decision Log (Appendix A).
- Diagrams live in `docs/diagrams/` and are updated alongside each step.
- Step 1 live-database verification was completed against a local
  PostgreSQL 16 + PostGIS 3.4 install (same versions as the pinned
  `postgis/postgis:16-3.4` Docker image), and the Docker Compose path
  was confirmed on the development Mac itself: `bash verify-step1.sh`
  passed all checks on 27 Dec 2026. The script also creates the local
  `.env` files from the examples if missing.
- First Mac run of `verify-step1.sh` (27 Dec 2026): Docker Compose and
  the frontend passed (install/build/lint). Two failures, both fixed:
  (1) `PostGIS_Version()` was checked before the extension existed on a
  fresh database — the script now creates the extension first and the
  initdb script enables it in both databases; (2) the Mac's default
  Python is 3.15, which the pinned `psycopg2-binary`/`pydantic-core`
  cannot build for — the script now selects Python 3.11–3.13
  (`python3.11` is installed on the Mac) and recreates an incompatible
  `backend/.venv`. After these fixes, Manish re-ran
  `bash verify-step1.sh` on the Mac and all checks passed
  (27 Dec 2026). Step 0 and Step 1 are fully verified on the Mac.
- First Mac run of `verify-step2.sh` (27 Dec 2026): 14 checks passed
  (including `pytest -q` = 38 passed and frontend build/lint on the
  Mac); only the live auth smoke failed, with health OK but every auth
  request failing — consistent with an older dev server already
  answering on port 8000 or localhost traffic being proxied. The
  script now uses dedicated port 8017, bypasses proxies for localhost,
  and prints the actual status/body on failure. Manish re-ran it and
  all checks passed (27 Dec 2026). Step 2 is fully verified on the Mac;
  next is Step 3.
- Step 3 decisions where the plan was silent: duplicate items include
  latitude/longitude for wizard map markers (no reporter info);
  parent owner is not notified at link time (only on parent status
  changes); reopening or parent rejection deletes the link row so the
  report is fully independent; admin routing also fixes already-routed
  complaints; department dropdown options are derived from categories
  (no departments endpoint until Step 7).
- First Mac run of `verify-step3.sh` (27 Dec 2026): 14 checks passed;
  live smoke health/auth OK but `GET /categories` returned 404 and the
  smoke crashed — a previous verify run's uvicorn (Step 2 code) was
  still answering on fixed port 8017 because cleanup killed the
  subshell, not the server. All verify scripts now pick a free port
  per run, `exec` uvicorn so cleanup kills the real server, and the
  Step 3 smoke fails gracefully instead of crashing. Manish re-ran it
  and all checks passed (27 Dec 2026). Step 3 is fully verified on the
  Mac; next is Step 4.
- Step 4 decisions where the plan was silent: rejection reason minimum 10 characters (plan says only "required"); workers list returns id + name only (no email/phone); assigning the already-current worker is 422; assign/reject on a linked report following an open parent is 409 (act on the parent); previous worker is notified on reassign and on rejection of an assigned complaint; reporter_name is shown to owner/admin/officer detail viewers only (null for workers).
- Manish ran `bash verify-step4.sh` on the Mac and all checks passed
  (27 Dec 2026). Step 4 is fully verified on the Mac; next is Step 5.
- Step 5 implemented and verified on the build machine (236 tests,
  live smoke 46/46); Manish ran `bash verify-step5.sh` on the Mac and
  all checks passed (27 Dec 2026). Step 5 is fully verified on the
  Mac; next is Step 6 (MVP checkpoint).
- Step 6 decisions where the plan was silent: feedback comments and reopen reason capped at 1000 characters; feedback added after closure notifies department officers and the worker; reopening clears the current assignment (officer reassigns from REOPENED, previous worker notified); feedback is hidden from worker viewers. MVP checkpoint reached: full lifecycle citizen -> officer -> worker -> citizen works end to end; tagged v0.1-mvp on the VM (tag not transferred to the Mac; Manish can tag there after committing the transferred files).
- Manish ran `bash verify-step6.sh` on the Mac and all checks passed
  (27 Dec 2026). The MVP is fully verified on the Mac; next is Step 7.
- Step 7 decisions where the plan was silent: `GET /departments` is
  admin-only (incl. inactive); inactive categories are listed via
  `GET /categories?include_inactive=true` (admin only, citizen list
  unchanged); sending a department for a citizen/admin is `422`
  (demoting staff clears it); email is not editable via admin PATCH;
  a busy worker cannot be deactivated, moved, or re-roled (`409`);
  admins cannot deactivate/demote themselves and the last active
  admin is protected; deactivating a department with staff,
  categories, or open complaints is allowed (existing work continues,
  nothing new routes/maps/staffs into it); audit details are
  `{"new": {...}}` on create and changed-fields-only
  `{"old": {...}, "new": {...}}` on update, and a no-op update writes
  no audit row. Step 7 implemented and verified on the build machine
  (331 tests, live smoke 77/77); Manish ran `bash verify-step7.sh` on
  the Mac and all checks passed (27 Dec 2026). Step 7 is fully
  verified on the Mac; next is Step 8.
- Step 8 decisions where the plan was silent: an officer passing
  `department_id` to `GET /escalations` gets `403` (admin-only
  filter); escalation payloads compute `sla_deadline`/
  `overdue_by_hours` from the complaint's current deadline
  (escalations store no deadline); escalation notifications are
  message-only (the notifications table has no type column) with a
  complaint deep link; `run_sla_check` summary counts candidates as
  `checked`, successful flags as both `flagged` and `escalated`, and
  notification rows as `notified` (already-escalated skips count in
  `checked` only); when a parent is rejected, a freed linked child's
  active escalation is resolved so it can escalate again later; the
  admin dashboard overdue count derives from `is_overdue` complaints,
  not the escalations endpoint. Step 8 implemented and verified on
  the build machine (361 tests, live smoke 93/93); Manish ran
  `bash verify-step8.sh` on the Mac and all checks passed
  (27 Dec 2026). Step 8 is fully verified on the Mac; next is Step 9.
- Step 9 decisions where the plan was silent: analytics endpoints are
  /analytics/summary, /by-category, /by-department, /trend, /workers,
  /map (plan says only GET /analytics/*); worker analytics scope is
  currently-assigned tasks; summary resolved_count counts RESOLVED +
  VERIFIED with CLOSED separate; by-category lists every category
  including inactive/zero rows; trend and resolution-time use the first
  RESOLVED transition (UTC days); public-stats average resolution is
  all-time while dashboard summary defaults to a 30-day period
  (days=1-365); the Section 10.5 audit found no notification gaps.
  Step 9 implemented and verified on the build machine (375 tests, live
  smoke 110/110 twice); Manish ran `bash verify-step9.sh` on the Mac
  and all checks passed (27 Dec 2026). Step 9 is fully verified on
  the Mac; next is Step 10 (final delivery).
- Step 10 decisions where the plan was silent: seed_demo without
  --reset skips safely (exit 0) when any complaints exist, so verify
  scripts and demos can never wipe data by accident; --reset refuses
  non-local databases without --force-nonlocal; unrouted demo rows set
  department_id=null directly on a mapped category (no extra category);
  one VERIFIED demo row is a mid-verification snapshot so every status
  appears in dashboards (live flow closes immediately); frontend
  code-splitting skipped (chunk warning documented in README);
  assign-vs-reject race cannot be literally exactly-one because
  ASSIGNED->REJECTED is legal (asserted legal final state, documented
  in the test).
- Fresh-clone check and Section 17 acceptance evidence: see the
  "Final acceptance (Section 17)" section below, completed at delivery.

## Final acceptance (Section 17)

- [x] Citizen registers/logs in; role-scoped features/records only —
  test_auth + scope tests in every step file; live smoke each verify run.
- [x] Submit with category/coordinates/landmark/evidence, unique
  reference — test_complaints + lifecycle; CT- references in smoke.
- [x] Duplicates within 50 m shown pre-submission; linking reduces work —
  PostGIS duplicate tests, officer-queue exclusion, lifecycle link variant.
- [x] Routed to configured department or admin review queue —
  routing/remap/unmapped tests; seeded unrouted demo complaints.
- [x] Officer assign/reassign/reject-with-reason; worker progress +
  after photos — test_officer + test_worker + lifecycle.
- [x] Before/after comparison, verify/reopen, feedback —
  test_verification + lifecycle second cycle.
- [x] All transitions in history — exact history-sequence assertions.
- [x] SLA checker flags overdue, no duplicate escalations —
  test_sla idempotency + seed_demo built-in SLA check (5 escalated).
- [x] In-app notifications for relevant users — per-party exact
  notification assertions in lifecycle test; bell UI Step 9.
- [x] Role dashboards accurate + scoped — known-fixture analytics tests.
- [x] Core workflows/permissions/edge cases automated; frontend build +
  CI pass — pytest 434 passed, ruff/lint/build pass, CI YAML validated
  and commands mirrored locally (Actions not executed from build VM).
- [x] Documentation, diagrams, demo data, README setup complete —
  docs/ (manual, demo script, test plan, diagrams, Postman), seed_demo,
  fresh-clone check recorded in Step 10 delivery notes.
- Fresh-clone check (27 Dec 2026, build VM): cloned the repo to a clean
  directory, followed README alone (.env from examples, Python 3.12 venv,
  pip install, alembic upgrade head on a fresh database — PostGIS
  extension pre-created as Docker initdb does on the Mac path — seed.py,
  seed_demo.py --reset = 40 complaints/5 escalated, uvicorn health +
  admin login + public stats total=40, seed_demo no-reset skip exit 0,
  extracted verify-step10 live smoke 110/110, frontend npm ci + build
  pass). No README gaps found.
