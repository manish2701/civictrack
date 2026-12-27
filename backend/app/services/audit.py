"""Audit-log helper (Step 7).

Every administrator configuration change (user/department/category
create and update) and every complaint routing fix writes one audit row
in the *same transaction* as the change itself, so the log can never
claim a change that was rolled back, or miss one that committed.

Details format: creates carry ``{"new": {...}}``; updates carry
``{"old": {...}, "new": {...}}`` containing only the fields that
actually changed. A no-op update writes no audit row. Passwords and
password hashes are never recorded.
"""

from typing import Any

from sqlalchemy.orm import Session

from app.models import AuditLog


def write_audit(
    db: Session,
    *,
    actor_id: int,
    action: str,
    entity_type: str,
    entity_id: int | None,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    """Add an audit row to the current transaction (no commit here)."""
    row = AuditLog(
        user_id=actor_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        details=details,
    )
    db.add(row)
    return row


def create_details(new: dict[str, Any]) -> dict[str, Any]:
    return {"new": new}


def update_details(
    old: dict[str, Any], new: dict[str, Any]
) -> dict[str, Any] | None:
    """Old/new values for changed fields only; ``None`` when nothing changed."""
    changed_old = {key: old[key] for key in new if old.get(key) != new[key]}
    if not changed_old:
        return None
    changed_new = {key: new[key] for key in changed_old}
    return {"old": changed_old, "new": changed_new}
