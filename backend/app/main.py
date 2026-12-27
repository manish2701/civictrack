"""CivicTrack FastAPI application entry point.

Step 1 scope: application skeleton, CORS, and the health endpoint only.
Authentication and complaint endpoints arrive in later steps.
"""

import logging
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db

logger = logging.getLogger(__name__)
settings = get_settings()

if settings.jwt_secret == "change-me-local-dev-secret":
    logger.warning("JWT_SECRET is the example value; set a real secret in backend/.env.")

app = FastAPI(title="CivicTrack API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/v1/health")
def health(db: Annotated[Session, Depends(get_db)]) -> dict[str, str]:
    """Report API and database health without leaking internal details."""
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail="Database unavailable") from None
    return {"status": "ok", "database": "connected"}
