# START HERE — How to Run CivicTrack

Simple instructions to start, use, and stop the CivicTrack project on this Mac.
For full project details see `README.md`; for the demo/viva walkthrough see
`docs/demo-script.md`; for per-role usage see `docs/user-manual.md`.

Project folder:

```
civictrack
```

You need **two terminal windows**: one for the backend, one for the frontend.
The database runs in Docker in the background.

---

## Before you start

- Open **Docker Desktop** and wait until it says it is running.
- That is all for normal running. Python environment, frontend packages,
  and `.env` files are already set up on this Mac.
- **Google login needs one-time setup** (next section) and internet
  access when signing in.

---

## Start the project (every time)

### Terminal 1 — database + backend

```bash
cd civictrack
docker compose up -d
cd backend
source .venv/bin/activate
alembic upgrade head
python seed.py
uvicorn app.main:app --reload
```

Leave this terminal running. When you see
`Uvicorn running on http://127.0.0.1:8000`, the backend is up.

Quick check (optional): open http://localhost:8000/api/v1/health in the
browser — it should show `{"status":"ok","database":"connected"}`.

### Terminal 2 — frontend

Open a new terminal tab/window (Cmd+T), then:

```bash
cd civictrack/frontend
npm run dev
```

Then open the app in your browser:

**http://localhost:5173**

---

## Log in — Google only (one-time setup required)

There is **no password login anymore**. You sign in with Google, and
your Google email decides your role:

| Google email (you choose) | Role in CivicTrack |
|---|---|
| The email set as `GOOGLE_ADMIN_EMAIL` | Admin |
| The email set as `GOOGLE_OFFICER_EMAIL` | Officer (Roads and Public Works by default) |
| The email set as `GOOGLE_WORKER_EMAIL` | Worker (same department) |
| Any other Google email | Citizen (created automatically on first sign-in) |

The seeded `@civictrack.test` users still own the demo complaints and
assignments, but they **cannot log in** — they are data only now.

### Step A — Create a Google OAuth Client ID (once, ~5 minutes)

1. Go to https://console.cloud.google.com/ and sign in.
2. Top bar project picker → **New Project** → name it `CivicTrack` →
   **Create**, then select that project.
3. Left menu → **APIs & Services → OAuth consent screen**:
   - User type: **External** → **Create**.
   - App name: `CivicTrack`; user support email: your email;
     developer contact email: your email → **Save and continue**.
   - Scopes page: just **Save and continue** (defaults are enough).
   - Test users page: **Add users** → add the three role emails (and
     any citizen email you will demo with) → **Save and continue**.
     (While the app is in "Testing" mode, only listed test users can
     sign in. That is fine for the demo.)
4. Left menu → **APIs & Services → Credentials → Create credentials →
   OAuth client ID**:
   - Application type: **Web application**; name: `CivicTrack web`.
   - **Authorized JavaScript origins → Add URI:**
     `http://localhost:5173`
   - (No redirect URI is needed for this sign-in button.)
   - **Create**. Copy the **Client ID** (ends with
     `.apps.googleusercontent.com`). You do not need the client secret.

### Step B — Put the values in the two `.env` files

Add these lines to `backend/.env` (in the `backend` folder), filling in
your Client ID and your three chosen Google emails:

```dotenv
GOOGLE_CLIENT_ID=<paste Client ID here>
GOOGLE_ADMIN_EMAIL=<your admin Google email>
GOOGLE_OFFICER_EMAIL=<your officer Google email>
GOOGLE_WORKER_EMAIL=<your worker Google email>
GOOGLE_STAFF_DEPARTMENT_NAME=Roads and Public Works
```

Add this line to `frontend/.env`:

```dotenv
VITE_GOOGLE_CLIENT_ID=<same Client ID>
```

### Step C — Install the new dependency, migrate, restart, then sign in

> **Important if the backend was already running:** stop it first
> (Ctrl+C in Terminal 1). The Google-login code needs the new
> `google-auth` package and database migration `0002`; starting the
> backend before these two commands gives
> `ModuleNotFoundError: No module named 'google'`.

In Terminal 1 (backend folder, venv active, database running):

```bash
cd civictrack/backend
source .venv/bin/activate
pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --reload
```

`pip install -r requirements.txt` installs `google-auth`;
`alembic upgrade head` applies migration `0002_google_auth`. Both are
safe to re-run. Also restart the frontend (Terminal 2, Ctrl+C then
`npm run dev`) because `.env` files are read at startup. Then open
http://localhost:5173, click **Continue with Google**, and sign in:

- with the admin email → you land on the Admin dashboard,
- sign out, sign in with the officer email → Officer dashboard,
- sign out, sign in with the worker email → Worker dashboard,
- sign out, sign in with any other Google email → Citizen dashboard
  (a new citizen account is created automatically).

Notes:

- Changing a role email in `backend/.env` + restarting promotes that
  email on its next sign-in. Removing an email does **not** demote the
  user automatically — an admin must change the role in Admin → Users.
- Officer/worker department comes from `GOOGLE_STAFF_DEPARTMENT_NAME`
  (must match a department name exactly).

---

## Optional: load demo data (40 complaints)

So dashboards, charts, maps, and escalations look alive during a demo.
Run this in Terminal 1 **instead of / before** the `uvicorn` line
(backend folder, venv active):

```bash
python seed_demo.py --reset
```

> **WARNING:** `--reset` deletes ALL existing complaints and uploaded
> images, then loads 40 demo complaints. Users, departments, and
> categories are kept. Skip this if you want to keep complaints you
> created manually. Running `python seed_demo.py` without `--reset` is
> safe — it does nothing if complaints already exist.

---

## Stop the project

1. In the frontend terminal: **Ctrl+C**
2. In the backend terminal: **Ctrl+C**
3. Stop the database (data is kept for next time):

```bash
cd civictrack
docker compose down
```

---

## Troubleshooting

### `ERROR: [Errno 48] Address already in use` when starting uvicorn

### Google sign-in fails / "Not Found" / old login form still shows

Usually an older backend or frontend is still running (another terminal
window), so the browser talks to old code. Stop the old servers and
start again:

```bash
lsof -nP -iTCP:8000 -sTCP:LISTEN   # see what is using port 8000
pkill -f uvicorn                   # stop the old backend
uvicorn app.main:app --reload      # start again (backend folder, venv active)
```

Do **not** re-run the seed commands just because of this error. Also
hard-refresh the browser tab (Cmd+Shift+R).

### `ModuleNotFoundError: No module named 'google'`

The backend code was updated but the new package is not installed in
the venv yet. Stop the backend (Ctrl+C), then in the backend folder
with the venv active run `pip install -r requirements.txt` followed by
`alembic upgrade head`, and start uvicorn again (Step C above).

### Google sign-in troubleshooting

- **Login page says Google login is not configured** —
  `VITE_GOOGLE_CLIENT_ID` is missing/empty in `frontend/.env`, or the
  frontend was not restarted after editing it.
- **`origin_mismatch` / "Error 400" from Google** — the Authorized
  JavaScript origin in Google Cloud Console must be exactly
  `http://localhost:5173` (no trailing slash, not `127.0.0.1`). Wait a
  few minutes after saving, then retry.
- **"Access blocked / app not verified / not a test user"** — add that
  Google email under OAuth consent screen → Test users (Step A.3).
- **Sign-in popup does nothing / is blocked** — allow popups for
  `localhost` in the browser, and check internet access (the Google
  button loads from `accounts.google.com`).
- **Backend error 503 after picking an account** — `GOOGLE_CLIENT_ID`
  missing in `backend/.env`, the same email is set for two roles, or
  `GOOGLE_STAFF_DEPARTMENT_NAME` does not match an active department.
  The error message on the login page says which; fix + restart backend.
- **Wrong role after sign-in** — check the three `GOOGLE_*_EMAIL` values
  in `backend/.env` (exact Google email, restart backend after edits).
  Remember: removing an email does not auto-demote an existing user.

### Frontend says backend/database not connected

- Is the backend terminal still running without errors?
- Open http://localhost:8000/api/v1/health — if it does not load, restart
  the backend (Terminal 1 steps). If it loads but says database
  disconnected, check Docker Desktop is running and run
  `docker compose up -d` again.

### `docker: command not found` / cannot connect to Docker

Open Docker Desktop first and wait for it to finish starting, then retry.

### Python errors while installing packages

The backend needs Python 3.11–3.13. This Mac's default `python3` is
3.15, which does **not** work with the pinned dependencies. Always use
the existing environment (`source .venv/bin/activate`). If you ever need
to recreate it:

```bash
cd civictrack/backend
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
```

### Port 5173 already in use

An older frontend is still running. Stop it with Ctrl+C in its terminal,
or run `pkill -f vite`, then `npm run dev` again.

---

## First-time setup on a new machine (not needed on this Mac)

```bash
cd civictrack
cp .env.example .env
docker compose up -d

cd backend
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
cp .env.example .env   # then fill in the GOOGLE_* values (see Log in section)
alembic upgrade head
python seed.py
python seed_demo.py --reset   # optional demo data
uvicorn app.main:app --reload
```

New terminal:

```bash
cd civictrack/frontend
npm install
cp .env.example .env   # then fill in VITE_GOOGLE_CLIENT_ID
npm run dev
```

Prerequisites: Docker Desktop, Python 3.11–3.13, Node.js 20+.

---

## Verify everything / run tests

Full verification (starts DB, migrates, seeds, runs all tests, lint,
frontend build, and a live end-to-end smoke test; never wipes complaints).
Use `verify-step10.sh` — the older `verify-step0.sh` … `verify-step9.sh`
are historical and their password-login checks no longer apply:

```bash
cd civictrack
bash verify-step10.sh
```

Backend tests only:

```bash
cd civictrack/backend
source .venv/bin/activate
pytest
ruff check .
```

Frontend checks only:

```bash
cd civictrack/frontend
npm run lint
npm run build
```

## Run the SLA escalation check once (manual)

The backend scheduler already checks every 15 minutes while running.
To trigger one check immediately (backend folder, venv active):

```bash
python -m app.jobs.sla_job
```
