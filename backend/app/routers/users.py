"""User profile endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import CurrentUser
from app.routers.auth import user_out
from app.schemas.auth import ProfileUpdateRequest, UserOut

router = APIRouter(prefix="/api/v1/users", tags=["users"])


@router.patch("/me", response_model=UserOut)
def update_my_profile(
    payload: ProfileUpdateRequest,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> UserOut:
    """Update the current user's name/phone.

    Role, email, department, and active status cannot be changed here;
    the schema rejects such fields with ``422``.
    """
    updates = payload.model_dump(exclude_unset=True)
    if "name" in updates and updates["name"] is not None:
        current_user.name = updates["name"]
    if "phone" in updates:
        current_user.phone = updates["phone"]
    db.commit()
    db.refresh(current_user)
    return user_out(db, current_user)
