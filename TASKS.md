# CivicTrack — Task Tracker

One row per build step from `CivicTrack_Complete_Project_Plan.md`.
A step is DONE only when its acceptance checklist passes and the evidence
below records the actual commands run and their results.

| Step | Title | Status | Acceptance evidence | Next step |
|---|---|---|---|---|
| 0 | Decisions, scope freeze, and design start | DONE | Single consolidated plan adopted as source of truth (old drafts removed). Scope tiers, locked stack, and decision log are in the plan. Deadline/team: TBD (not invented). Diagrams drafted in `docs/diagrams/` (use case, ER with 13 tables, state machine, DFD Level 0/1). Git repo initialised; CI workflow added (`.github/workflows/ci.yml`). Commit `step-0: decisions and design start`. | Step 1 |
| 1 | Project setup and database | DONE WITH BLOCKER (see notes) | Verified in the build environment (Python 3.12, Node 24, no Docker/PostgreSQL available there): backend deps installed from pinned requirements; `ruff check .` clean; `pytest -q` = 5 passed, 2 skipped (DB-backed tests skip with a clear reason when no test DB is reachable); seed idempotency + bcrypt hashing verified by `tests/test_seed.py` (seed run twice: 5 departments, 5 categories, 18 users, no duplicates); `alembic heads` = `0001_initial_schema`; `alembic upgrade head --sql` (offline) emits CREATE EXTENSION postgis, 3 enum types, 13 tables, GIST index, partial unique indexes, CHECK constraints; downgrade SQL also generated cleanly; uvicorn served `/api/v1/health` returning a clean `503 {"detail": "Database unavailable"}` with no database running, and the 200 success path is covered by a stubbed-session test; frontend `npm run build` (tsc + Vite) and `npm run lint` pass; Vite preview served the home page. NOT verified live (blocker): `docker compose up -d`, `PostGIS_Version()`, `alembic upgrade head` against a live DB, `seed.py` twice against PostgreSQL, health endpoint returning `connected`. These run in CI (PostGIS service) and must be run on the development Mac, where Docker is installed — open Docker Desktop and verify `docker --version` / `docker compose version` first. Commit `step-1: project setup and database`. Project delivered directly as files in the Mini Project folder (no zip), with `verify-step1.sh` for Manish to run the live checks on his Mac: `bash verify-step1.sh` from the civictrack folder. | Step 2 |
| 2 | Authentication and role shells | NOT STARTED | — | Step 3 |
| 3 | Complaint submission, duplicate detection, and workflow engine | NOT STARTED | — | Step 4 |
| 4 | Officer workflow | NOT STARTED | — | Step 5 |
| 5 | Field worker workflow | NOT STARTED | — | Step 6 |
| 6 | Citizen verification, reopening, and feedback (MVP checkpoint) | NOT STARTED | — | Step 7 |
| 7 | Administrator configuration | NOT STARTED | — | Step 8 |
| 8 | SLA monitoring and escalation | NOT STARTED | — | Step 9 |
| 9 | Notifications UI, dashboards, and analytics | NOT STARTED | — | Step 10 |
| 10 | Testing, demo data, documentation, and delivery | NOT STARTED | — | — |

## Notes

- Deadline: TBD. Team: TBD. (Confirm and record here; do not invent.)
- Scope tiers (Must / Should / Could), the locked tech stack, and all
  material decisions are recorded in the consolidated plan document,
  including its Decision Log (Appendix A).
- Diagrams live in `docs/diagrams/` and are updated alongside each step.
- Step 1 blocker detail: the environment used to build Steps 0–1 had no
  Docker and no PostgreSQL/PostGIS, and installing them there was not
  approved, so live-database checks could not be run there. Nothing in
  Step 1 depends on that environment: run the README setup on the
  development Mac (Docker installed; open Docker Desktop and verify
  `docker --version` and `docker compose version` in Terminal), then run
  `alembic upgrade head`, `python seed.py` twice, `pytest`, and check
  http://localhost:8000/api/v1/health returns `connected`. CI performs
  the same live checks with a PostGIS service container.
