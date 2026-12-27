#!/usr/bin/env bash
# CivicTrack Step 0/1 verification for macOS.
# Run from the civictrack folder:  bash verify-step1.sh
#
# Checks: tool versions, Docker/PostGIS startup, PostGIS version,
# backend install + Alembic migration + seed (twice) + pytest + ruff,
# frontend install + build + lint, and the live health endpoint.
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

printf 'CivicTrack Step 0/1 verification\n'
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

# --- Live health endpoint ------------------------------------------------
printf '\n=== Live health endpoint ===\n'
# Pick a free port for this run and exec uvicorn so $! is the server
# itself. A fixed port + subshell PID let a previous run's server survive
# cleanup and answer later runs with older code (health/auth OK, new
# routes 404).
VERIFY_PORT="$("$PYTHON_BIN" -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()')"
export CIVICTRACK_VERIFY_PORT="$VERIFY_PORT"
printf '  verification server port: %s
' "$VERIFY_PORT"
(cd backend && exec .venv/bin/uvicorn app.main:app --port "$VERIFY_PORT" >/tmp/civictrack-uvicorn.log 2>&1) &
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
cleanup
UVICORN_PID=""
if [ "$HEALTH_OK" -eq 1 ]; then
  pass "GET /api/v1/health returns database connected"
else
  fail "GET /api/v1/health returns database connected (see /tmp/civictrack-uvicorn.log)"
fi

# --- Summary -------------------------------------------------------------
printf '\n========================================\n'
printf 'Summary: %s passed, %s failed\n' "$PASS_COUNT" "$FAIL_COUNT"
if [ "$FAIL_COUNT" -gt 0 ]; then
  printf 'Failed checks:%s\n' "$FAILED_CHECKS"
  exit 1
fi
printf 'All Step 0/1 checks passed. Ready for Step 2.\n'
exit 0
