"""CivicTrack FastAPI application entry point.

Steps 1-8 scope: application skeleton, CORS, health endpoint,
authentication/profile endpoints, complaint submission with duplicate
detection, scoped complaint lists/details, authorised image serving,
categories, the admin routing fix, officer assignment/rejection,
worker start/notes/resolve, citizen verify/reopen/feedback (MVP),
administrator configuration (users, departments, categories/SLA,
audit log), SLA monitoring/escalation (scheduled job in the lifespan
plus the escalations dashboard endpoint), and notifications/analytics
(bell endpoints, role-scoped dashboards data, public stats).

Scheduler: when ``ENABLE_SCHEDULER`` is true (the default), the lifespan
starts the APScheduler SLA check every ``SLA_CHECK_INTERVAL_MINUTES``
and shuts it down cleanly on exit. Run a **single Uvicorn worker** so
the job does not run twice; set ``ENABLE_SCHEDULER=false`` on any
additional workers and in tests.
"""

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.jobs.sla_job import start_scheduler, stop_scheduler
from app.routers import admin as admin_router
from app.routers import analytics as analytics_router
from app.routers import auth as auth_router
from app.routers import categories as categories_router
from app.routers import complaints as complaints_router
from app.routers import departments as departments_router
from app.routers import escalations as escalations_router
from app.routers import images as images_router
from app.routers import notifications as notifications_router
from app.routers import users as users_router

logger = logging.getLogger(__name__)
settings = get_settings()

if settings.jwt_secret == "change-me-local-dev-secret":
    logger.warning("JWT_SECRET is the example value; set a real secret in backend/.env.")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Start the SLA scheduler on startup; stop it cleanly on shutdown.

    Disabled when ``ENABLE_SCHEDULER=false`` (tests, extra workers).
    Single-worker deployment is assumed so the job runs exactly once
    per interval (plan Section 10.4).
    """
    scheduler = None
    if get_settings().enable_scheduler:
        scheduler = start_scheduler()
    app.state.scheduler = scheduler
    try:
        yield
    finally:
        if scheduler is not None:
            stop_scheduler(scheduler)
        app.state.scheduler = None


app = FastAPI(title="CivicTrack API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """422s without echoing submitted values back (plan Section 10.7).

    FastAPI's default handler includes the offending ``input`` in every
    error, which would reflect passwords from failed register/login
    payloads. Keep only type/loc/msg, which the frontend renders.
    """
    errors = [
        {key: error[key] for key in ("type", "loc", "msg") if key in error}
        for error in exc.errors()
    ]
    return JSONResponse(
        status_code=422, content={"detail": jsonable_encoder(errors)}
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(
    request: Request, exc: Exception
) -> JSONResponse:
    """Generic 500: log the traceback server-side, leak nothing to clients."""
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


app.include_router(admin_router.router)
app.include_router(auth_router.router)
app.include_router(users_router.router)
app.include_router(categories_router.router)
app.include_router(complaints_router.router)
app.include_router(departments_router.router)
app.include_router(escalations_router.router)
app.include_router(images_router.router)
app.include_router(notifications_router.router)
app.include_router(analytics_router.router)
app.include_router(analytics_router.public_router)


@app.get("/api/v1/health")
def health(db: Annotated[Session, Depends(get_db)]) -> dict[str, str]:
    """Report API and database health without leaking internal details."""
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail="Database unavailable") from None
    return {"status": "ok", "database": "connected"}
