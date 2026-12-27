"""Image upload validation, EXIF stripping, storage, and cleanup.

Uploads are validated by extension **and** magic bytes **and** the format
Pillow actually decodes, size-capped, and dimension-capped
(decompression-bomb guard). Images are re-encoded from decoded pixels, so
EXIF metadata (including GPS) never reaches disk. Files are saved as
``<upload_root>/<complaint_id>/<uuid4>.<ext>``; the original filename is
never used. ``upload_root`` comes from ``settings.upload_dir`` (read fresh
on every call so tests can monkeypatch it), resolved relative to the
backend directory when it is a relative path.
"""

import io
import uuid
import warnings
from dataclasses import dataclass
from pathlib import Path

from fastapi import HTTPException, UploadFile, status
from PIL import Image, ImageOps, UnidentifiedImageError

from app.core.config import get_settings

MAX_DIMENSION_PX = 8000
MAX_PIXELS = 40_000_000

# extension -> (Pillow format, stored extension, content type)
_ALLOWED: dict[str, tuple[str, str, str]] = {
    ".jpg": ("JPEG", "jpg", "image/jpeg"),
    ".jpeg": ("JPEG", "jpg", "image/jpeg"),
    ".png": ("PNG", "png", "image/png"),
    ".webp": ("WEBP", "webp", "image/webp"),
}

_MEDIA_TYPES = {
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
}

_BACKEND_DIR = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class ProcessedImage:
    """Validated, EXIF-stripped image bytes ready to save."""

    data: bytes
    extension: str  # stored extension without dot: jpg / png / webp
    content_type: str


def _unprocessable(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=detail)


def _magic_format(data: bytes) -> str | None:
    """Detect the image format from magic bytes, or None if unrecognised."""
    if data.startswith(b"\xff\xd8\xff"):
        return "JPEG"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "WEBP"
    return None


def _clean_for_format(image: Image.Image, pillow_format: str) -> Image.Image:
    """Return a metadata-free copy of ``image`` suitable for re-encoding."""
    if image.mode == "P":
        image = image.convert("RGBA" if "transparency" in image.info else "RGB")
    elif image.mode in ("CMYK", "YCbCr", "LAB", "HSV"):
        image = image.convert("RGB")
    # Rebuild from raw pixels so no info dict (EXIF, text chunks, ...) survives.
    clean = Image.frombytes(image.mode, image.size, image.tobytes())
    if pillow_format == "JPEG" and clean.mode != "RGB":
        if clean.mode in ("RGBA", "LA"):
            background = Image.new("RGB", clean.size, (255, 255, 255))
            background.paste(clean, mask=clean.split()[-1])
            clean = background
        else:
            clean = clean.convert("RGB")
    return clean


def process_image_bytes(filename: str | None, data: bytes) -> ProcessedImage:
    """Validate raw upload bytes and return the re-encoded image.

    Raises ``422`` with a clear, path-free message on any problem.
    """
    extension = Path(filename or "").suffix.lower()
    if extension not in _ALLOWED:
        raise _unprocessable("Images must be JPEG, PNG, or WebP files")
    pillow_format, stored_extension, content_type = _ALLOWED[extension]

    max_bytes = get_settings().max_image_mb * 1024 * 1024
    if not data:
        raise _unprocessable("An uploaded image is empty")
    if len(data) > max_bytes:
        raise _unprocessable(
            f"Each image must be at most {get_settings().max_image_mb} MB"
        )
    if _magic_format(data) != pillow_format:
        raise _unprocessable("Image content does not match its file extension")

    try:
        with warnings.catch_warnings():
            # Our own dimension guard below is stricter than Pillow's.
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as image:
                if image.format != pillow_format:
                    raise _unprocessable(
                        "Image content does not match its file extension"
                    )
                width, height = image.size
                if (
                    width > MAX_DIMENSION_PX
                    or height > MAX_DIMENSION_PX
                    or width * height > MAX_PIXELS
                ):
                    raise _unprocessable("Image dimensions are too large")
                image.load()
                # Apply EXIF orientation to the pixels before stripping EXIF.
                oriented = ImageOps.exif_transpose(image)
                clean = _clean_for_format(oriented, pillow_format)
    except HTTPException:
        raise
    except (UnidentifiedImageError, OSError, ValueError):
        raise _unprocessable("An uploaded file is not a valid image") from None

    buffer = io.BytesIO()
    if pillow_format == "JPEG":
        clean.save(buffer, format="JPEG", quality=90)
    elif pillow_format == "WEBP":
        clean.save(buffer, format="WEBP", quality=90)
    else:
        clean.save(buffer, format="PNG")
    return ProcessedImage(
        data=buffer.getvalue(), extension=stored_extension, content_type=content_type
    )


async def process_upload(upload: UploadFile) -> ProcessedImage:
    """Read an uploaded file fully and validate/process it in memory."""
    data = await upload.read()
    return process_image_bytes(upload.filename, data)


def upload_root() -> Path:
    """Absolute upload directory from settings (fresh read every call)."""
    configured = Path(get_settings().upload_dir)
    if configured.is_absolute():
        return configured
    return _BACKEND_DIR / configured


def save_processed_image(complaint_id: int, processed: ProcessedImage) -> str:
    """Save processed bytes under a generated name; return the relative path."""
    relative = Path(str(complaint_id)) / f"{uuid.uuid4().hex}.{processed.extension}"
    destination = upload_root() / relative
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(processed.data)
    return relative.as_posix()


def resolve_image_path(relative_path: str) -> Path | None:
    """Resolve a stored relative path inside the upload root, or None.

    Guards against path traversal: anything escaping the upload root is
    treated as missing.
    """
    root = upload_root().resolve()
    candidate = (root / relative_path).resolve()
    if not candidate.is_relative_to(root):
        return None
    return candidate


def delete_files(relative_paths: list[str]) -> None:
    """Best-effort cleanup of written files (and now-empty complaint dirs)."""
    for relative_path in relative_paths:
        path = resolve_image_path(relative_path)
        if path is None:
            continue
        try:
            path.unlink(missing_ok=True)
        except OSError:
            continue
        try:
            path.parent.rmdir()  # only succeeds when empty
        except OSError:
            pass


def media_type_for(relative_path: str) -> str:
    """Content type for a stored image path, by extension."""
    return _MEDIA_TYPES.get(Path(relative_path).suffix.lower().lstrip("."), "image/jpeg")
