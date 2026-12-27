"""Authorised image serving.

There is no static mount for ``uploads/``: every image is streamed only
after the caller is authenticated and the image's complaint is inside
their scope. Missing and out-of-scope images both return ``404``.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi import status as http_status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import CurrentUser
from app.models import ComplaintImage
from app.services.images import media_type_for, resolve_image_path
from app.services.scope import get_scoped_complaint

router = APIRouter(prefix="/api/v1/images", tags=["images"])


@router.get("/{image_id}")
def get_image(
    image_id: int,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> FileResponse:
    """Stream an image file if its complaint is in the caller's scope."""
    image = db.get(ComplaintImage, image_id)
    if image is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND, detail="Image not found"
        )
    try:
        get_scoped_complaint(db, current_user, image.complaint_id)
    except HTTPException:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND, detail="Image not found"
        ) from None
    path = resolve_image_path(image.image_url)
    if path is None or not path.is_file():
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND, detail="Image not found"
        )
    return FileResponse(path, media_type=media_type_for(image.image_url))
