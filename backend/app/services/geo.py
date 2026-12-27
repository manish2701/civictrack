"""Geospatial helpers: point construction and duplicate detection.

Duplicate detection (plan Section 10.3) uses PostGIS on the
``geography(Point, 4326)`` column: ``ST_DWithin`` for the radius filter and
``ST_Distance`` for the distance in metres, nearest first. ``haversine_m``
is kept for tests to cross-check PostGIS distances (and as the documented
fallback implementation). Note ``ST_MakePoint(longitude, latitude)`` —
longitude comes first.
"""

import math

from geoalchemy2 import Geography
from geoalchemy2.elements import WKTElement
from sqlalchemy import cast, func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import Complaint
from app.services.scope import following_linked_ids
from app.services.workflow import ELIGIBLE_OPEN_STATUSES

_EARTH_RADIUS_M = 6_371_008.8


def haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance in metres between two coordinates."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lng2 - lng1)
    a = (
        math.sin(delta_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2) ** 2
    )
    return 2 * _EARTH_RADIUS_M * math.asin(math.sqrt(a))


def make_point(latitude: float, longitude: float) -> WKTElement:
    """Build a PostGIS point element (SRID 4326) for the geography column."""
    return WKTElement(f"POINT({longitude} {latitude})", srid=4326)


def find_duplicates(
    db: Session,
    category_id: int,
    latitude: float,
    longitude: float,
    radius_meters: float | None = None,
    limit: int = 10,
) -> list[tuple[Complaint, float]]:
    """Open same-category complaints within the radius, nearest first.

    Linked reports following an open parent are not candidates themselves;
    their parent is. Returns ``(complaint, distance_m)`` pairs.
    """
    if radius_meters is None:
        radius_meters = get_settings().duplicate_radius_meters
    point = cast(
        func.ST_SetSRID(func.ST_MakePoint(longitude, latitude), 4326),
        Geography(geometry_type="POINT", srid=4326),
    )
    distance = func.ST_Distance(Complaint.location, point)
    rows = db.execute(
        select(Complaint, distance.label("distance_m"))
        .where(
            Complaint.category_id == category_id,
            Complaint.status.in_(ELIGIBLE_OPEN_STATUSES),
            func.ST_DWithin(Complaint.location, point, radius_meters),
            Complaint.complaint_id.not_in(following_linked_ids()),
        )
        .order_by(distance.asc(), Complaint.complaint_id.asc())
        .limit(limit)
    ).all()
    return [(complaint, float(distance_m)) for complaint, distance_m in rows]
