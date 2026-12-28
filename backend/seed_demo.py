"""Demo complaint data for CivicTrack (Step 10, plan Sections 13/16).

Run **after** ``seed.py`` (departments, categories, demo users)::

    python seed.py
    python seed_demo.py            # safe: skips if complaints already exist
    python seed_demo.py --reset    # wipe complaint data + uploads, then reseed

Safety contract:

- Without ``--reset``, if *any* complaints already exist this script prints
  a clear message and exits ``0`` without changing anything. It never adds
  demo data on top of existing (possibly real) complaints.
- ``--reset`` deletes complaint-related rows only (complaints, images,
  assignments, status history, work notes, notifications, feedback,
  escalations, complaint links, audit log) and the contents of the uploads
  folder (keeping ``.gitkeep``). Users, departments, and categories are
  kept. Complaint references are **not** reused: the identity sequence
  keeps increasing, so ``CT-`` numbers continue from where they left off.
- ``--reset`` refuses to run against a non-local ``DATABASE_URL`` (host
  other than ``localhost`` / ``127.0.0.1`` / ``::1`` / ``db``) unless
  ``--force-nonlocal`` is given. Exit code ``2`` means refused / error;
  ``0`` means seeded or safely skipped.

Data: exactly 40 complaints, 8 per seeded category, across every status
(including one ``VERIFIED`` snapshot -- in the live flow verification
closes immediately, so this is a mid-verification demo row), backdated
over 30 days with coherent created/history/assignment/notification/
feedback timestamps. Includes feedback, reopened complaints (one still
``REOPENED``, others through a second cycle), five overdue open
complaints (one unrouted, one reopened for a second escalation) that a
single ``run_sla_check`` then escalates, one linked-duplicate pair, and
two unrouted complaints for the admin review queue. Unrouted demo rows
keep their mapped category but have ``department_id`` set to null
directly, simulating a category that had no department mapped when the
complaint was submitted; no extra category is created.

Placeholder images (grey BEFORE, green AFTER, labelled with the
reference) are generated with Pillow and stored through the normal
``app.services.images`` validation/storage path, so files land under
``uploads/<complaint_id>/`` exactly like real uploads.

Map centre: ``MAP_CENTER_LAT``/``MAP_CENTER_LNG`` (or the frontend's
``VITE_MAP_CENTER_LAT``/``VITE_MAP_CENTER_LNG``), defaulting to
23.0225, 72.5714. Generation is deterministic (fixed RNG seed) for a
given ``now``.
"""

import argparse
import io
import os
import random
import shutil
import sys
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from sqlalchemy import delete, func, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.jobs.sla_job import run_sla_check
from app.models import (
    Assignment,
    AuditLog,
    Complaint,
    ComplaintCategory,
    ComplaintImage,
    ComplaintLink,
    ComplaintStatus,
    Escalation,
    Feedback,
    ImageType,
    Notification,
    StatusHistory,
    User,
    UserRole,
    WorkNote,
)
from app.services.geo import make_point
from app.services.images import (
    delete_files,
    process_image_bytes,
    save_processed_image,
    upload_root,
)
from seed import CATEGORIES, DEPARTMENTS

DEFAULT_CENTER = (23.0225, 72.5714)
RNG_SEED = 20261227
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "db"}

# Tables wiped by --reset, children before parents (FK-safe order).
_RESET_MODELS = (
    Notification,
    Feedback,
    Escalation,
    ComplaintLink,
    WorkNote,
    StatusHistory,
    Assignment,
    ComplaintImage,
    AuditLog,
    Complaint,
)

LANDMARKS = [
    "Near the city bus stop",
    "Opposite the primary school gate",
    "Beside the neighbourhood market",
    "Near the community hall",
    "At the main road junction",
    "Outside the public library",
    "Near the railway station approach",
    "Beside the municipal garden",
    "Opposite the petrol pump",
    "Near the old water tank",
    "At the college road crossing",
    "Beside the post office",
]

TITLES: dict[str, list[str]] = {
    "Road damage": [
        "Large pothole near the junction",
        "Broken road surface outside the school",
        "Deep crack across the main road",
        "Pothole filled with rainwater",
        "Damaged speed breaker on college road",
        "Road edge collapsed near the drain",
        "Uneven patchwork after road digging",
        "Multiple potholes on the market street",
    ],
    "Garbage overflow": [
        "Overflowing garbage bin at the market",
        "Garbage pile beside the bus stop",
        "Waste dumped on the empty plot",
        "Bin not cleared for three days",
        "Scattered garbage near the school gate",
        "Overflowing container blocking the footpath",
        "Garbage heap attracting stray dogs",
        "Uncollected waste outside the apartments",
    ],
    "Streetlight failure": [
        "Streetlight not working on main road",
        "Dark stretch near the railway station",
        "Flickering streetlight at the junction",
        "Three streetlights off in a row",
        "Broken streetlight pole leaning over footpath",
        "Streetlight stays on during the day",
        "No lighting near the public garden gate",
        "Streetlight damaged after the storm",
    ],
    "Water leakage": [
        "Water leaking from the main pipeline",
        "Burst pipe flooding the street",
        "Continuous leakage near the water tank",
        "Low water pressure and visible leakage",
        "Leaking valve wasting drinking water",
        "Water pooling around the pipeline joint",
        "Pipeline leak damaging the road surface",
        "Leakage outside the community hall",
    ],
    "Drainage problems": [
        "Blocked drain causing waterlogging",
        "Drain overflowing onto the road",
        "Open drain cover missing",
        "Foul smell from the blocked sewer line",
        "Rainwater not draining at the junction",
        "Drain choked with plastic waste",
        "Sewage backflow near the market",
        "Broken drain slab on the footpath",
    ],
}

DESCRIPTIONS: dict[str, str] = {
    "Road damage": (
        "The road surface is badly damaged {landmark_lower} and two-wheelers "
        "are skidding while trying to avoid it. Please repair it before "
        "someone is hurt."
    ),
    "Garbage overflow": (
        "Garbage has been piling up {landmark_lower} for several days and "
        "the smell is spreading to nearby homes and shops. Please arrange "
        "clearance at the earliest."
    ),
    "Streetlight failure": (
        "The streetlight {landmark_lower} has not been working for the "
        "last few nights, leaving the stretch completely dark and unsafe "
        "for pedestrians."
    ),
    "Water leakage": (
        "Clean water has been leaking continuously {landmark_lower} since "
        "yesterday morning. A lot of water is being wasted and the road "
        "is becoming slippery."
    ),
    "Drainage problems": (
        "The drain {landmark_lower} is blocked and dirty water is "
        "collecting on the road. It smells bad and mosquitoes are "
        "increasing in the area."
    ),
}

RESOLUTION_NOTES = [
    "Work completed on site and the area has been cleaned up. Photograph attached.",
    "Repair finished and checked with the local residents. Photograph attached.",
    "The issue has been fixed and the site restored to normal. Photograph attached.",
    "Crew completed the work and removed all debris from the spot. Photograph attached.",
]

REOPEN_REASONS = [
    "The problem has come back within a few days; please look at it again.",
    "The work was only partly done and the issue is still visible.",
    "The same spot is affected again after the recent rain.",
]

REJECT_REASONS = [
    "This location is maintained by a private society, not the municipality.",
    "The reported issue is on private property and outside municipal scope.",
    "This work is already covered under an ongoing state highway project.",
]

FEEDBACK_COMMENTS = [
    "Work was completed quickly. Thank you.",
    "Good response from the team, issue fully resolved.",
    "Satisfied with the repair and the updates received.",
    "The problem is fixed, though it took a little longer than expected.",
    "Excellent work, the area looks clean now.",
]


@dataclass
class _Spec:
    """One planned demo complaint."""

    status: ComplaintStatus
    category_name: str
    special: str | None = None
    age_days: float | None = None  # for closed/rejected spread over 30 days
    feedback_rating: int | None = None
    rejected_from_assigned: bool = False
    title: str = ""
    times: dict[str, datetime] = field(default_factory=dict)
    owner_index: int = 0


def _specs() -> list[_Spec]:
    """The 40-complaint plan: 8 per category, every status represented.

    SUBMITTED 6, ASSIGNED 6, IN_PROGRESS 6, RESOLVED 5, VERIFIED 1,
    CLOSED 9, REJECTED 3, REOPENED 4. Five open complaints are designed
    overdue (``special`` contains ``overdue``) for the SLA check.
    """
    S = ComplaintStatus
    specs = [
        # Road damage (SLA 168h)
        _Spec(S.IN_PROGRESS, "Road damage", special="linked_parent"),
        _Spec(S.SUBMITTED, "Road damage", special="linked_child"),
        _Spec(S.CLOSED, "Road damage", age_days=28, feedback_rating=5),
        _Spec(S.CLOSED, "Road damage", special="reopened_cycle", feedback_rating=4),
        _Spec(S.RESOLVED, "Road damage"),
        _Spec(S.ASSIGNED, "Road damage"),
        _Spec(S.REOPENED, "Road damage"),
        _Spec(S.REJECTED, "Road damage", age_days=24),
        # Garbage overflow (SLA 24h)
        _Spec(S.SUBMITTED, "Garbage overflow", special="unrouted_overdue"),
        _Spec(S.SUBMITTED, "Garbage overflow"),
        _Spec(S.CLOSED, "Garbage overflow", age_days=26, feedback_rating=5),
        _Spec(S.CLOSED, "Garbage overflow", age_days=17),
        _Spec(S.ASSIGNED, "Garbage overflow"),
        _Spec(S.IN_PROGRESS, "Garbage overflow", special="overdue"),
        _Spec(S.RESOLVED, "Garbage overflow"),
        _Spec(S.REOPENED, "Garbage overflow"),
        # Streetlight failure (SLA 72h)
        _Spec(S.CLOSED, "Streetlight failure", age_days=23, feedback_rating=4),
        _Spec(S.CLOSED, "Streetlight failure", special="resolved_escalation",
              age_days=14, feedback_rating=3),
        _Spec(S.ASSIGNED, "Streetlight failure", special="overdue"),
        _Spec(S.IN_PROGRESS, "Streetlight failure"),
        _Spec(S.RESOLVED, "Streetlight failure"),
        _Spec(S.SUBMITTED, "Streetlight failure"),
        _Spec(S.REOPENED, "Streetlight failure"),
        _Spec(S.VERIFIED, "Streetlight failure"),
        # Water leakage (SLA 48h)
        _Spec(S.SUBMITTED, "Water leakage", special="unrouted"),
        _Spec(S.CLOSED, "Water leakage", age_days=20, feedback_rating=5),
        _Spec(S.CLOSED, "Water leakage", age_days=8, feedback_rating=4),
        _Spec(S.ASSIGNED, "Water leakage"),
        _Spec(S.IN_PROGRESS, "Water leakage"),
        _Spec(S.RESOLVED, "Water leakage", special="reopened_cycle"),
        _Spec(S.REJECTED, "Water leakage", age_days=15,
              rejected_from_assigned=True),
        _Spec(S.REOPENED, "Water leakage", special="overdue_reopened"),
        # Drainage problems (SLA 72h)
        _Spec(S.CLOSED, "Drainage problems", special="resolved_escalation",
              age_days=11, feedback_rating=4),
        _Spec(S.ASSIGNED, "Drainage problems"),
        _Spec(S.ASSIGNED, "Drainage problems"),
        _Spec(S.IN_PROGRESS, "Drainage problems", special="overdue"),
        _Spec(S.IN_PROGRESS, "Drainage problems"),
        _Spec(S.RESOLVED, "Drainage problems"),
        _Spec(S.SUBMITTED, "Drainage problems"),
        _Spec(S.REJECTED, "Drainage problems", age_days=6),
    ]
    counts: dict[str, int] = {}
    title_index: dict[str, int] = {}
    for spec in specs:
        counts[spec.category_name] = counts.get(spec.category_name, 0) + 1
        index = title_index.get(spec.category_name, 0)
        spec.title = TITLES[spec.category_name][index % len(TITLES[spec.category_name])]
        title_index[spec.category_name] = index + 1
    assert len(specs) == 40, f"demo plan must have 40 complaints, got {len(specs)}"
    assert all(count == 8 for count in counts.values()), counts
    return specs


@dataclass
class _Context:
    db: Session
    rng: random.Random
    now: datetime
    center: tuple[float, float]
    categories: dict[str, ComplaintCategory]
    officers: dict[int, User]  # department_id -> officer
    workers: dict[int, list[User]]  # department_id -> [worker1, worker2]
    admins: list[User]
    citizens: list[User]
    written_files: list[str] = field(default_factory=list)
    worker_counter: dict[int, int] = field(default_factory=dict)
    created_refs: list[str] = field(default_factory=list)
    parent: Complaint | None = None
    parent_times: dict[str, datetime] = field(default_factory=dict)
    parent_coords: tuple[float, float] | None = None
    child_ref: str | None = None
    image_count: int = 0


def map_center_from_env(env: Mapping[str, str] | None = None) -> tuple[float, float]:
    """Map centre from MAP_CENTER_* / VITE_MAP_CENTER_* env, else default."""
    source = os.environ if env is None else env
    lat_raw = source.get("MAP_CENTER_LAT") or source.get("VITE_MAP_CENTER_LAT")
    lng_raw = source.get("MAP_CENTER_LNG") or source.get("VITE_MAP_CENTER_LNG")
    if lat_raw is None and lng_raw is None:
        return DEFAULT_CENTER
    try:
        lat = float(lat_raw) if lat_raw is not None else DEFAULT_CENTER[0]
        lng = float(lng_raw) if lng_raw is not None else DEFAULT_CENTER[1]
    except ValueError:
        raise ValueError(
            "MAP_CENTER_LAT/MAP_CENTER_LNG (or VITE_ variants) must be numbers"
        ) from None
    if not -90 <= lat <= 90 or not -180 <= lng <= 180:
        raise ValueError("Map centre coordinates are out of range")
    return lat, lng


def is_local_database_url(url: str) -> bool:
    """True for localhost / 127.0.0.1 / ::1 / docker ``db`` / socket URLs."""
    host = make_url(url).host
    return host is None or host.lower() in LOCAL_HOSTS


@contextmanager
def _uploads_override(root: Path | None) -> Iterator[Path]:
    """Point ``settings.upload_dir`` at ``root`` for the block, then restore.

    ``app.services.images`` reads the setting fresh on every call, so this
    routes placeholder storage (and failure cleanup) through the normal
    storage path while keeping tests/CLI overrides isolated.
    """
    if root is None:
        yield upload_root()
        return
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    settings = get_settings()
    previous = settings.upload_dir
    settings.upload_dir = str(root)
    try:
        yield root
    finally:
        settings.upload_dir = previous


def _check_upload_root_safe(root: Path) -> Path:
    resolved = root.resolve()
    backend_dir = Path(__file__).resolve().parent
    dangerous = {Path("/"), Path.home().resolve(), backend_dir, backend_dir.parent}
    if resolved in dangerous or len(resolved.parts) < 3:
        raise ValueError(f"Refusing to wipe unsafe uploads folder: {resolved}")
    return resolved


def reset_demo_data(db: Session, uploads_root: Path | None = None) -> dict:
    """Wipe complaint-related tables and uploads; keep users/config.

    Returns per-table deleted-row counts plus ``files_removed``. Commits.
    The uploads folder itself and its ``.gitkeep`` are kept.
    """
    root = _check_upload_root_safe(
        Path(uploads_root) if uploads_root is not None else upload_root()
    )
    counts: dict[str, int] = {}
    for model in _RESET_MODELS:
        result = db.execute(delete(model))
        counts[model.__tablename__] = result.rowcount or 0
    db.commit()

    files_removed = 0
    if root.is_dir():
        for child in sorted(root.iterdir()):
            if child.name == ".gitkeep":
                continue
            if child.is_symlink() or child.is_file():
                child.unlink()
                files_removed += 1
            elif child.is_dir():
                files_removed += sum(1 for p in child.rglob("*") if p.is_file())
                shutil.rmtree(child)
    counts["files_removed"] = files_removed
    return counts


def _load_context(
    db: Session, now: datetime, center: tuple[float, float]
) -> _Context:
    """Load seeded categories/users, or raise telling the user to seed first."""
    missing: list[str] = []
    categories: dict[str, ComplaintCategory] = {}
    for category_name, _dept, _sla in CATEGORIES:
        category = db.scalar(
            select(ComplaintCategory).where(
                ComplaintCategory.category_name == category_name
            )
        )
        if category is None:
            missing.append(f"category {category_name!r}")
        else:
            categories[category_name] = category

    def user_by_email(email: str) -> User | None:
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            missing.append(f"user {email}")
        return user

    admin = user_by_email("admin@civictrack.test")
    citizens = [user_by_email(f"citizen{n}@civictrack.test") for n in (1, 2)]
    officers: dict[int, User] = {}
    workers: dict[int, list[User]] = {}
    for _dept_name, key, _desc in DEPARTMENTS:
        officer = user_by_email(f"officer.{key}@civictrack.test")
        dept_workers = [
            user_by_email(f"worker.{key}{n}@civictrack.test") for n in (1, 2)
        ]
        if officer is not None and officer.department_id is not None:
            officers[officer.department_id] = officer
            workers[officer.department_id] = [
                w for w in dept_workers if w is not None
            ]
    if missing:
        raise RuntimeError(
            "Seed data is missing (" + ", ".join(missing) + "). "
            "Run `python seed.py` first, then `python seed_demo.py`."
        )
    assert admin is not None and all(c is not None for c in citizens)
    return _Context(
        db=db,
        rng=random.Random(RNG_SEED),
        now=now,
        center=center,
        categories=categories,
        officers=officers,
        workers=workers,
        admins=[admin],
        citizens=[c for c in citizens if c is not None],
    )


def _placeholder_bytes(label: str, reference: str, category_name: str) -> bytes:
    """Grey BEFORE / green AFTER placeholder JPEG with a text label."""
    colour = (128, 128, 128) if label == "BEFORE" else (34, 139, 34)
    image = Image.new("RGB", (640, 480), colour)
    draw = ImageDraw.Draw(image)
    draw.rectangle([0, 0, 640, 110], fill=(40, 40, 40))
    try:
        big = ImageFont.load_default(size=44)
        small = ImageFont.load_default(size=28)
    except Exception:  # pragma: no cover - very old Pillow fallback
        big = small = None
    draw.text((24, 18), label, fill=(255, 255, 255), font=big)
    draw.text((24, 140), reference, fill=(255, 255, 255), font=big)
    draw.text((24, 210), category_name[:42], fill=(255, 255, 255), font=small)
    draw.text((24, 260), "Demo placeholder image", fill=(255, 255, 255), font=small)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=88)
    return buffer.getvalue()



def _frac(start: datetime, end: datetime, fraction: float) -> datetime:
    return start + (end - start) * fraction


def _plan_times(ctx: _Context, spec: _Spec, sla_hours: int) -> dict[str, datetime]:
    """Coherent event times for one spec, relative to ``ctx.now``.

    Open complaints are created inside their SLA window unless designed
    overdue, so the single SLA check escalates exactly the designed few.
    Closed/rejected complaints spread over the last 30 days for the
    analytics trend; resolutions mostly land inside the SLA.
    """
    rng, now = ctx.rng, ctx.now
    sla = timedelta(hours=sla_hours)
    t: dict[str, datetime] = {}
    special, status = spec.special, spec.status

    def cycle(created: datetime, resolve: datetime) -> None:
        t["created"] = created
        t["assign"] = _frac(created, resolve, 0.15)
        t["start"] = _frac(created, resolve, 0.4)
        t["resolve"] = resolve

    if special == "linked_parent":
        t.update(created=now - timedelta(days=3), assign=now - timedelta(days=2.5),
                 start=now - timedelta(days=2))
    elif special == "linked_child":
        t["created"] = now - timedelta(days=2.8)
    elif special == "unrouted_overdue":
        t["created"] = now - timedelta(hours=50)  # garbage SLA is 24h
    elif special == "unrouted":
        t["created"] = now - timedelta(hours=10)  # water SLA is 48h
    elif special == "overdue":
        created = now - sla - timedelta(hours=rng.uniform(18, 50))
        t.update(created=created, assign=created + timedelta(hours=3))
        if status is ComplaintStatus.IN_PROGRESS:
            t["start"] = created + timedelta(hours=8)
    elif special == "overdue_reopened":
        # First cycle breached its SLA (resolved escalation), reopened
        # cycle breaches again -> second escalation from the SLA check.
        cycle(now - timedelta(days=12), now - timedelta(days=9))
        t["escalated"] = t["created"] + sla + timedelta(minutes=30)
        t["reopen"] = now - sla - timedelta(hours=20)
    elif special == "reopened_cycle" and status is ComplaintStatus.CLOSED:
        cycle(now - timedelta(days=18), now - timedelta(days=13))
        t["reopen"] = now - timedelta(days=10)
        t["assign2"] = t["reopen"] + timedelta(hours=6)
        t["start2"] = t["reopen"] + timedelta(days=1)
        t["resolve2"] = now - timedelta(days=4)
        t["verify"] = t["resolve2"] + timedelta(hours=20)
        t["close"] = t["verify"] + timedelta(minutes=10)
    elif special == "reopened_cycle":  # RESOLVED, awaiting verification
        cycle(now - timedelta(days=8), now - timedelta(days=6.5))
        t["reopen"] = now - timedelta(days=3)
        t["assign2"] = t["reopen"] + timedelta(hours=3)
        t["start2"] = t["reopen"] + timedelta(hours=6)
        t["resolve2"] = now - timedelta(days=1.2)
    elif special == "resolved_escalation":
        created = now - timedelta(days=spec.age_days or 14)
        cycle(created, created + sla * 1.4)
        t["escalated"] = created + sla + timedelta(minutes=30)
        t["verify"] = t["resolve"] + timedelta(hours=18)
        t["close"] = t["verify"] + timedelta(minutes=10)
    elif status is ComplaintStatus.VERIFIED:
        resolve = now - timedelta(hours=30)
        cycle(resolve - sla * 0.6, resolve)
        t["verify"] = now - timedelta(hours=6)
    elif status is ComplaintStatus.REOPENED:
        reopen = now - sla * 0.35
        resolve = reopen - timedelta(hours=rng.uniform(12, 36))
        cycle(resolve - sla * 0.5, resolve)
        t["reopen"] = reopen
    elif status is ComplaintStatus.CLOSED:
        age = spec.age_days or 15
        created = now - timedelta(days=age, hours=rng.uniform(0, 12))
        duration_h = min(sla_hours * rng.uniform(0.25, 0.9), age * 24 * 0.75)
        cycle(created, created + timedelta(hours=duration_h))
        verify = min(t["resolve"] + timedelta(hours=rng.uniform(3, 30)),
                     now - timedelta(hours=1))
        t["verify"] = verify if verify > t["resolve"] else t["resolve"] + timedelta(minutes=30)
        t["close"] = t["verify"] + timedelta(minutes=10)
    elif status is ComplaintStatus.REJECTED:
        created = now - timedelta(days=spec.age_days or 10)
        t["created"] = created
        if spec.rejected_from_assigned:
            t["assign"] = created + timedelta(hours=5)
        t["reject"] = created + sla * rng.uniform(0.2, 0.6)
    elif status is ComplaintStatus.RESOLVED:
        resolve = now - timedelta(hours=rng.uniform(4, 96))
        cycle(resolve - sla * rng.uniform(0.3, 0.9), resolve)
    elif status is ComplaintStatus.ASSIGNED:
        created = now - sla * rng.uniform(0.15, 0.75)
        t.update(created=created, assign=_frac(created, now, 0.45))
    elif status is ComplaintStatus.IN_PROGRESS:
        created = now - sla * rng.uniform(0.25, 0.85)
        t.update(created=created, assign=_frac(created, now, 0.3),
                 start=_frac(created, now, 0.65))
    else:  # SUBMITTED
        t["created"] = now - sla * rng.uniform(0.05, 0.6)

    if "reopen" in t:
        t["deadline"] = t["reopen"] + sla  # fresh SLA period on reopen
    else:
        t["deadline"] = t["created"] + sla
    return t


def _notify(ctx: _Context, user_ids, message: str, complaint: Complaint,
            at: datetime) -> None:
    """Backdated notification; recent ones stay unread for the bell demo."""
    for user_id in dict.fromkeys(user_ids):
        ctx.db.add(Notification(
            user_id=user_id,
            complaint_id=complaint.complaint_id,
            message=message,
            is_read=at < ctx.now - timedelta(days=2),
            created_at=at,
        ))


def _history(ctx: _Context, complaint: Complaint, old, new, actor_id,
             remarks: str, at: datetime) -> None:
    ctx.db.add(StatusHistory(
        complaint_id=complaint.complaint_id,
        old_status=old,
        new_status=new,
        updated_by=actor_id,
        remarks=remarks,
        updated_at=at,
    ))


def _add_image(ctx: _Context, complaint: Complaint, image_type: ImageType,
               uploaded_by: int, at: datetime) -> None:
    label = image_type.value
    processed = process_image_bytes(
        "placeholder.jpg",
        _placeholder_bytes(label, complaint.reference or "", complaint.title),
    )
    relative = save_processed_image(complaint.complaint_id, processed)
    ctx.written_files.append(relative)
    ctx.image_count += 1
    ctx.db.add(ComplaintImage(
        complaint_id=complaint.complaint_id,
        image_url=relative,
        image_type=image_type,
        uploaded_by=uploaded_by,
        uploaded_at=at,
    ))


def _pick_workers(ctx: _Context, department_id: int) -> tuple[User, User]:
    workers = ctx.workers[department_id]
    index = ctx.worker_counter.get(department_id, 0)
    ctx.worker_counter[department_id] = index + 1
    return workers[index % len(workers)], workers[(index + 1) % len(workers)]


def _create_complaint(ctx: _Context, spec: _Spec, owner: User) -> Complaint:
    db, rng, now, t = ctx.db, ctx.rng, ctx.now, spec.times
    category = ctx.categories[spec.category_name]
    unrouted = spec.special in ("unrouted", "unrouted_overdue")
    department_id = None if unrouted else category.department_id
    officer = ctx.officers[category.department_id]
    worker1, worker2 = _pick_workers(ctx, category.department_id)
    landmark = rng.choice(LANDMARKS)
    description = DESCRIPTIONS[spec.category_name].format(
        landmark_lower=landmark[0].lower() + landmark[1:]
    )

    if spec.special == "linked_child" and ctx.parent_coords is not None:
        latitude = ctx.parent_coords[0] + 0.00012  # ~13 m north of parent
        longitude = ctx.parent_coords[1]
    else:
        latitude = ctx.center[0] + rng.uniform(-0.025, 0.025)
        longitude = ctx.center[1] + rng.uniform(-0.03, 0.03)

    reopened = spec.status is ComplaintStatus.REOPENED or "reopen" in t
    last_event = max(v for k, v in t.items() if k != "deadline")
    complaint = Complaint(
        user_id=owner.user_id,
        category_id=category.category_id,
        department_id=department_id,
        title=spec.title,
        description=description,
        address_landmark=landmark,
        latitude=latitude,
        longitude=longitude,
        location=make_point(latitude, longitude),
        status=spec.status,
        sla_deadline=t["deadline"],
        is_overdue=False,  # the SLA check flags the designed overdue few
        reopen_count=1 if reopened else 0,
        created_at=t["created"],
        updated_at=last_event,
    )
    db.add(complaint)
    db.flush()  # assigns complaint_id / reference
    ref = complaint.reference
    ctx.created_refs.append(ref)
    _add_image(ctx, complaint, ImageType.BEFORE, owner.user_id, t["created"])

    # --- submission -----------------------------------------------------
    if spec.special == "linked_child":
        parent = ctx.parent
        assert parent is not None
        db.add(ComplaintLink(
            parent_complaint_id=parent.complaint_id,
            linked_complaint_id=complaint.complaint_id,
            created_by=owner.user_id,
            created_at=t["created"],
        ))
        ctx.child_ref = ref
        _history(ctx, complaint, None, ComplaintStatus.SUBMITTED, owner.user_id,
                 f"Complaint submitted and linked to parent complaint "
                 f"{parent.reference}.", t["created"])
        _notify(ctx, [owner.user_id],
                f"Your complaint {ref} has been submitted and linked to "
                f"{parent.reference}. We will notify you as it progresses.",
                complaint, t["created"])
        _notify(ctx, [officer.user_id],
                f"Duplicate report {ref} ({category.category_name}) was "
                f"linked to {parent.reference}.", complaint, t["created"])
        # Parent assign/start happened after the link: workflow-hook
        # notifications to the linked owner, backdated to those events.
        for key, old, new in (("assign", "SUBMITTED", "ASSIGNED"),
                              ("start", "ASSIGNED", "IN_PROGRESS")):
            if key in ctx.parent_times:
                _notify(ctx, [owner.user_id],
                        f"Complaint {parent.reference} changed from {old} to "
                        f"{new}; your linked report {ref} is following it.",
                        complaint, ctx.parent_times[key])
        return complaint

    if spec.special == "linked_parent":
        ctx.parent = complaint
        ctx.parent_times = dict(t)
        ctx.parent_coords = (latitude, longitude)

    _history(ctx, complaint, None, ComplaintStatus.SUBMITTED, owner.user_id,
             "Complaint submitted.", t["created"])
    _notify(ctx, [owner.user_id],
            f"Your complaint {ref} has been submitted.", complaint, t["created"])
    staff_message = (
        f"New complaint {ref} ({category.category_name}) has been submitted."
    )
    if unrouted:
        staff_message += " It is unrouted and needs a department."
        _notify(ctx, [a.user_id for a in ctx.admins], staff_message,
                complaint, t["created"])
    else:
        _notify(ctx, [officer.user_id], staff_message, complaint, t["created"])

    current_worker = worker1

    def assign_event(at: datetime, worker: User, old_status, is_current: bool,
                     remarks: str) -> None:
        db.add(Assignment(
            complaint_id=complaint.complaint_id,
            officer_id=officer.user_id,
            worker_id=worker.user_id,
            assigned_at=at,
            is_current=is_current,
        ))
        _history(ctx, complaint, old_status, ComplaintStatus.ASSIGNED,
                 officer.user_id, remarks, at)
        _notify(ctx, [worker.user_id],
                f"You have been assigned complaint {ref}: {spec.title}.",
                complaint, at)
        _notify(ctx, [owner.user_id],
                f"Your complaint {ref} has been assigned to {worker.name}.",
                complaint, at)

    def start_event(at: datetime, worker: User, resolve_at: datetime | None) -> None:
        _history(ctx, complaint, ComplaintStatus.ASSIGNED,
                 ComplaintStatus.IN_PROGRESS, worker.user_id,
                 "Work started.", at)
        _notify(ctx, [owner.user_id],
                f"Work has started on your complaint {ref}.", complaint, at)
        _notify(ctx, [officer.user_id],
                f"Work has started on complaint {ref} ({worker.name}).",
                complaint, at)
        if rng.random() < 0.75:
            note_at = _frac(at, resolve_at or now, 0.5)
            db.add(WorkNote(
                complaint_id=complaint.complaint_id,
                user_id=worker.user_id,
                note=rng.choice([
                    "Crew is on site and work is in progress.",
                    "Material arranged; work will be completed shortly.",
                    "Site inspected and the required work has begun.",
                ]),
                created_at=note_at,
            ))

    def resolve_event(at: datetime, worker: User) -> None:
        _add_image(ctx, complaint, ImageType.AFTER, worker.user_id, at)
        _history(ctx, complaint, ComplaintStatus.IN_PROGRESS,
                 ComplaintStatus.RESOLVED, worker.user_id,
                 rng.choice(RESOLUTION_NOTES), at)
        _notify(ctx, [owner.user_id],
                f"Your complaint {ref} has been resolved, please verify "
                "the work.", complaint, at)
        _notify(ctx, [officer.user_id],
                f"Complaint {ref} has been resolved by {worker.name} and "
                "is awaiting citizen verification.", complaint, at)

    # --- first cycle ------------------------------------------------------
    first_current = spec.status in (
        ComplaintStatus.ASSIGNED, ComplaintStatus.IN_PROGRESS,
        ComplaintStatus.RESOLVED, ComplaintStatus.VERIFIED,
        ComplaintStatus.CLOSED,
    ) and "reopen" not in t
    if "assign" in t:
        assign_event(t["assign"], worker1, ComplaintStatus.SUBMITTED,
                     first_current, f"Assigned to {worker1.name}")
    if "start" in t:
        start_event(t["start"], worker1, t.get("resolve"))
    if "escalated" in t:
        db.add(Escalation(
            complaint_id=complaint.complaint_id,
            escalated_at=t["escalated"],
            reason=(
                "SLA deadline "
                f"{(t['created'] + timedelta(hours=category.sla_hours)).isoformat()} "
                f"breached; complaint {ref} is overdue."
            ),
            resolved_at=t["resolve"],
            resolved_by=worker1.user_id,
        ))
        _notify(ctx, [officer.user_id] + [a.user_id for a in ctx.admins],
                f"Complaint {ref} has breached its SLA deadline and has "
                "been escalated.", complaint, t["escalated"])
    if "resolve" in t:
        resolve_event(t["resolve"], worker1)
    if "reject" in t:
        reason = rng.choice(REJECT_REASONS)
        old = (ComplaintStatus.ASSIGNED if spec.rejected_from_assigned
               else ComplaintStatus.SUBMITTED)
        _history(ctx, complaint, old, ComplaintStatus.REJECTED,
                 officer.user_id, reason, t["reject"])
        _notify(ctx, [owner.user_id],
                f"Your complaint {ref} has been rejected. Reason: {reason}",
                complaint, t["reject"])
        if spec.rejected_from_assigned:
            _notify(ctx, [worker1.user_id],
                    f"Complaint {ref} has been rejected by the officer and "
                    "is no longer assigned to you.", complaint, t["reject"])

    # --- reopen + second cycle -------------------------------------------
    if "reopen" in t:
        reason = rng.choice(REOPEN_REASONS)
        _add_image(ctx, complaint, ImageType.BEFORE, owner.user_id, t["reopen"])
        _history(ctx, complaint, ComplaintStatus.RESOLVED,
                 ComplaintStatus.REOPENED, owner.user_id, reason, t["reopen"])
        message = f"Complaint {ref} was reopened by the citizen: {reason}"
        _notify(ctx, [officer.user_id, worker1.user_id], message,
                complaint, t["reopen"])
    if "assign2" in t:
        current_worker = worker2
        assign_event(t["assign2"], worker2, ComplaintStatus.REOPENED, True,
                     f"Assigned to {worker2.name}")
    if "start2" in t:
        start_event(t["start2"], worker2, t.get("resolve2"))
    if "resolve2" in t:
        resolve_event(t["resolve2"], worker2)

    # --- verification / closure -------------------------------------------
    if "verify" in t:
        _history(ctx, complaint, ComplaintStatus.RESOLVED,
                 ComplaintStatus.VERIFIED, owner.user_id,
                 "Citizen verified the resolution.", t["verify"])
        if spec.feedback_rating is not None:
            db.add(Feedback(
                complaint_id=complaint.complaint_id,
                user_id=owner.user_id,
                rating=spec.feedback_rating,
                comments=rng.choice(FEEDBACK_COMMENTS),
                created_at=t["verify"],
            ))
    if "close" in t:
        _history(ctx, complaint, ComplaintStatus.VERIFIED,
                 ComplaintStatus.CLOSED, None,
                 "Complaint closed after citizen verification.", t["close"])
        message = (
            f"Complaint {ref} was verified by the citizen and is now closed."
        )
        _notify(ctx, [officer.user_id], message, complaint, t["verify"])
        _notify(ctx, [current_worker.user_id],
                message + " Thank you for the work.", complaint, t["verify"])
    return complaint


def seed_demo(
    db: Session,
    *,
    reset: bool = False,
    uploads_root: Path | None = None,
    now: datetime | None = None,
    center_lat: float | None = None,
    center_lng: float | None = None,
) -> dict:
    """Create the 40 demo complaints, then run one SLA check.

    Safe by default: with existing complaints and ``reset=False`` nothing
    is changed and the returned summary has ``skipped=True``. With
    ``reset=True`` complaint data/uploads are wiped first (see
    :func:`reset_demo_data`). ``uploads_root`` overrides the configured
    upload folder (tests pass a temp dir); ``now``/centre are injectable
    for deterministic tests. Commits. Raises ``RuntimeError`` if
    ``seed.py`` data is missing, ``ValueError`` for a bad centre/root.
    """
    existing = db.scalar(select(func.count()).select_from(Complaint)) or 0
    if existing and not reset:
        return {"skipped": True, "existing_complaints": existing, "created": 0}

    moment = now if now is not None else datetime.now(UTC)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    if center_lat is None and center_lng is None:
        center = map_center_from_env()
    else:
        default_lat, default_lng = map_center_from_env()
        center = (
            default_lat if center_lat is None else center_lat,
            default_lng if center_lng is None else center_lng,
        )
        if not -90 <= center[0] <= 90 or not -180 <= center[1] <= 180:
            raise ValueError("Map centre coordinates are out of range")

    ctx = _load_context(db, moment, center)
    reset_counts = None
    with _uploads_override(uploads_root):
        if reset:
            reset_counts = reset_demo_data(db, uploads_root=uploads_root)
        specs = _specs()
        for index, spec in enumerate(specs):
            category = ctx.categories[spec.category_name]
            spec.times = _plan_times(ctx, spec, category.sla_hours)
            spec.owner_index = index % len(ctx.citizens)
        # Create chronologically so references increase with created_at.
        specs.sort(key=lambda s: s.times["created"])
        try:
            for spec in specs:
                if spec.special == "linked_parent":
                    owner = ctx.citizens[0]
                elif spec.special == "linked_child":
                    owner = ctx.citizens[1]
                else:
                    owner = ctx.citizens[spec.owner_index]
                _create_complaint(ctx, spec, owner)
            db.commit()
        except Exception:
            db.rollback()
            delete_files(ctx.written_files)
            raise
        sla_summary = run_sla_check(db, now=moment)

    by_status = {status.value: 0 for status in ComplaintStatus}
    for status, count in db.execute(
        select(Complaint.status, func.count()).group_by(Complaint.status)
    ).all():
        by_status[status.value] = count
    by_category = {
        name: count
        for name, count in db.execute(
            select(ComplaintCategory.category_name, func.count())
            .join(Complaint, Complaint.category_id == ComplaintCategory.category_id)
            .group_by(ComplaintCategory.category_name)
        ).all()
    }
    return {
        "skipped": False,
        "created": len(ctx.created_refs),
        "by_status": by_status,
        "by_category": by_category,
        "escalations_active": db.scalar(
            select(func.count()).select_from(Escalation)
            .where(Escalation.resolved_at.is_(None))
        ) or 0,
        "escalations_total": db.scalar(
            select(func.count()).select_from(Escalation)
        ) or 0,
        "sla_check": sla_summary,
        "feedback_count": db.scalar(select(func.count()).select_from(Feedback)) or 0,
        "linked_pair": [
            ctx.parent.reference if ctx.parent is not None else None,
            ctx.child_ref,
        ],
        "unrouted_count": db.scalar(
            select(func.count()).select_from(Complaint)
            .where(Complaint.department_id.is_(None))
        ) or 0,
        "overdue_count": db.scalar(
            select(func.count()).select_from(Complaint)
            .where(Complaint.is_overdue.is_(True))
        ) or 0,
        "images_count": ctx.image_count,
        "first_reference": ctx.created_refs[0] if ctx.created_refs else None,
        "last_reference": ctx.created_refs[-1] if ctx.created_refs else None,
        "reset": reset_counts,
    }


def _print_summary(db: Session, summary: dict) -> None:
    print(f"Demo data seeded: {summary['created']} complaints "
          f"({summary['first_reference']} .. {summary['last_reference']}).")
    print("By status:   " + ", ".join(
        f"{name}={count}" for name, count in summary["by_status"].items()))
    print("By category: " + ", ".join(
        f"{name}={count}" for name, count in sorted(summary["by_category"].items())))
    print(f"Overdue now: {summary['overdue_count']} "
          f"(active escalations: {summary['escalations_active']}, "
          f"total escalations: {summary['escalations_total']}, "
          f"SLA check: {summary['sla_check']})")
    print(f"Feedback rows: {summary['feedback_count']}; "
          f"unrouted (review queue): {summary['unrouted_count']}; "
          f"linked duplicate pair: {summary['linked_pair'][0]} <- "
          f"{summary['linked_pair'][1]}; images: {summary['images_count']}")
    print("\nSeeded data actors (Google-only login: these cannot log in; "
          "use the Google role emails from backend/.env):")
    users = db.scalars(select(User).order_by(User.role, User.email)).all()
    for role in (UserRole.ADMIN, UserRole.OFFICER, UserRole.WORKER,
                 UserRole.CITIZEN):
        emails = [u.email for u in users if u.role is role]
        if emails:
            print(f"  {role.value:<8} " + ", ".join(emails))


def main(argv: list[str] | None = None) -> int:
    """CLI entry point. Exit 0 = seeded/safely skipped, 2 = refused/error."""
    parser = argparse.ArgumentParser(
        description=(
            "Seed ~40 demo complaints (run after seed.py). Without --reset "
            "this is safe: if any complaints already exist it prints a "
            "message, changes nothing, and exits 0."
        )
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help=(
            "Wipe complaint-related tables (complaints, images, "
            "assignments, status history, work notes, notifications, "
            "feedback, escalations, complaint links, audit log) and the "
            "uploads folder contents (keeping .gitkeep) before seeding. "
            "Users, departments, and categories are kept; CT- references "
            "keep increasing and are never reused."
        ),
    )
    parser.add_argument(
        "--force-nonlocal",
        action="store_true",
        help=(
            "Allow --reset against a non-local DATABASE_URL host (anything "
            "other than localhost/127.0.0.1/::1/db). Dangerous: it deletes "
            "complaint data on that database."
        ),
    )
    args = parser.parse_args(argv)

    if args.reset and not args.force_nonlocal:
        url = get_settings().database_url
        if not is_local_database_url(url):
            host = make_url(url).host
            print(
                f"Refusing --reset: DATABASE_URL host {host!r} is not local "
                "(localhost/127.0.0.1/::1/db). Re-run with "
                "--force-nonlocal only if you really mean to wipe "
                "complaint data there.",
                file=sys.stderr,
            )
            return 2
    if args.reset:
        print(
            "WARNING: --reset will delete all complaint-related rows "
            "(complaints, images, assignments, status history, work "
            "notes, notifications, feedback, escalations, complaint "
            "links, audit log) and the uploads folder contents "
            "(keeping .gitkeep). Users, departments, and categories "
            "are kept."
        )

    db = SessionLocal()
    try:
        summary = seed_demo(db, reset=args.reset)
        if summary["skipped"]:
            print(
                f"{summary['existing_complaints']} complaint(s) already "
                "exist; skipping demo seeding so existing data is not "
                "touched. Use --reset to wipe complaint data and reseed "
                "the demo set."
            )
            return 0
        _print_summary(db, summary)
        return 0
    except (RuntimeError, ValueError) as exc:
        print(f"Demo seeding failed: {exc}", file=sys.stderr)
        return 2
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
