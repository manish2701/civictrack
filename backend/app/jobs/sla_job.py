"""SLA monitoring and escalation job (plan Section 10.4, Step 8).

``run_sla_check(db)`` is the plain, testable core: it selects complaints in
an eligible open status (``SUBMITTED`` / ``ASSIGNED`` / ``IN_PROGRESS`` /
``REOPENED``) whose ``sla_deadline`` has passed and which are not already
flagged overdue, excluding linked reports following an open parent (the
parent carries the deadline). For each candidate, in its own
transaction/savepoint, it sets ``is_overdue``, inserts one escalation row
(the partial unique index on unresolved escalations is the duplicate
guard; an integrity error means "already escalated" and is skipped
quietly), and notifies the department's active officers plus all active
admins (admins only when the complaint is unrouted). One failing
complaint is logged and counted, and never stops the batch.

The job is idempotent: already-flagged complaints are not re-selected, so
repeated runs never create duplicate escalations or notifications. When a
complaint is resolved or rejected, ``services.workflow.change_status``
resolves its active escalation and clears ``is_overdue``; a reopened
complaint starts a fresh SLA period and can escalate again.

Run one check manually (useful in demos)::

    python -m app.jobs.sla_job

In the running app, APScheduler invokes the check every
``SLA_CHECK_INTERVAL_MINUTES`` from the FastAPI lifespan (see
``app.main``) when ``ENABLE_SCHEDULER`` is true. Run a single Uvicorn
worker so the job does not run twice; set ``ENABLE_SCHEDULER=false`` on
any additional workers (and in tests).
"""

import logging
import sys
from datetime import UTC, datetime

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.models import Complaint, Escalation, User, UserRole
from app.services.notify import notify_many
from app.services.scope import following_linked_ids
from app.services.workflow import ELIGIBLE_OPEN_STATUSES

logger = logging.getLogger(__name__)

JOB_ID = "sla_check"


def _active_recipient_ids(db: Session, department_id: int | None) -> list[int]:
    """Active department officers + active admins (admins only if unrouted).

    De-duplicated, officers first.
    """
    recipient_ids: list[int] = []
    if department_id is not None:
        recipient_ids.extend(
            db.scalars(
                select(User.user_id).where(
                    User.role == UserRole.OFFICER,
                    User.department_id == department_id,
                    User.is_active.is_(True),
                )
            )
        )
    recipient_ids.extend(
        db.scalars(
            select(User.user_id).where(
                User.role == UserRole.ADMIN, User.is_active.is_(True)
            )
        )
    )
    return list(dict.fromkeys(recipient_ids))


def _escalate_one(db: Session, complaint_id: int, now: datetime) -> int | None:
    """Flag + escalate + notify one complaint inside a savepoint.

    Returns the number of notifications created, or ``None`` when the
    complaint is no longer eligible (moved on since selection). Raises on
    failure; the caller rolls back this complaint only.
    """
    with db.begin_nested():
        complaint = db.scalar(
            select(Complaint)
            .where(Complaint.complaint_id == complaint_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if (
            complaint is None
            or complaint.status not in ELIGIBLE_OPEN_STATUSES
            or complaint.is_overdue
            or complaint.sla_deadline >= now
        ):
            return None
        # Linked reports following an open parent are not escalated
        # separately (same definition as officer queues: scope.py).
        if db.scalar(
            select(Complaint.complaint_id).where(
                Complaint.complaint_id == complaint_id,
                Complaint.complaint_id.in_(following_linked_ids()),
            )
        ):
            return None

        complaint.is_overdue = True
        complaint.updated_at = now
        db.add(
            Escalation(
                complaint_id=complaint.complaint_id,
                escalated_at=now,
                reason=(
                    f"SLA deadline {complaint.sla_deadline.isoformat()} breached; "
                    f"complaint {complaint.reference} is overdue."
                ),
            )
        )
        # Flush now so a duplicate active escalation raises IntegrityError
        # here (inside the savepoint) rather than at commit time.
        db.flush()

        message = (
            f"Complaint {complaint.reference} has breached its SLA deadline "
            "and has been escalated."
        )
        if complaint.department_id is None:
            message += " It is unrouted and needs a department."
        notifications = notify_many(
            db,
            _active_recipient_ids(db, complaint.department_id),
            message,
            complaint.complaint_id,
        )
        db.flush()
        return len(notifications)


def run_sla_check(db: Session, now: datetime | None = None) -> dict[str, int]:
    """Run one SLA check; return a summary of integer counters.

    ``checked`` candidates were examined, ``flagged`` were newly marked
    overdue, ``escalated`` escalation rows were inserted, ``notified``
    notifications were created, and ``errors`` complaints failed (logged,
    batch continued). Each successfully escalated complaint is committed
    in its own transaction. A naive ``now`` is treated as UTC.
    """
    moment = now if now is not None else datetime.now(UTC)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)

    candidate_ids = list(
        db.scalars(
            select(Complaint.complaint_id)
            .where(
                Complaint.status.in_(ELIGIBLE_OPEN_STATUSES),
                Complaint.sla_deadline < moment,
                Complaint.is_overdue.is_(False),
                Complaint.complaint_id.not_in(following_linked_ids()),
            )
            .order_by(Complaint.sla_deadline.asc(), Complaint.complaint_id.asc())
        )
    )

    summary = {
        "checked": len(candidate_ids),
        "flagged": 0,
        "escalated": 0,
        "notified": 0,
        "errors": 0,
    }
    for complaint_id in candidate_ids:
        try:
            notified = _escalate_one(db, complaint_id, moment)
        except IntegrityError:
            # The partial unique index fired: an unresolved escalation
            # already exists for this complaint. The savepoint rollback in
            # _escalate_one undid this complaint's flag; skip quietly and
            # do not count it as an error (plan Section 10.4).
            logger.info(
                "Complaint %s already has an active escalation; skipping",
                complaint_id,
            )
            continue
        except Exception:
            # The savepoint rollback undid this complaint only; the rest
            # of the batch still runs.
            logger.exception(
                "SLA check failed for complaint %s; continuing batch",
                complaint_id,
            )
            summary["errors"] += 1
            continue
        if notified is None:
            continue
        db.commit()
        summary["flagged"] += 1
        summary["escalated"] += 1
        summary["notified"] += notified

    logger.info("SLA check complete: %s", summary)
    return summary


def _scheduled_check() -> None:
    """Scheduler entry point: one check on a fresh session."""
    db = SessionLocal()
    try:
        run_sla_check(db)
    except Exception:
        logger.exception("Scheduled SLA check failed")
    finally:
        db.close()


def start_scheduler(interval_minutes: float | None = None) -> BackgroundScheduler:
    """Create and start the SLA scheduler (one coalesced job, max 1 run).

    The interval defaults to ``SLA_CHECK_INTERVAL_MINUTES`` from settings.
    The first check runs one interval after startup.
    """
    minutes = (
        interval_minutes
        if interval_minutes is not None
        else get_settings().sla_check_interval_minutes
    )
    if minutes <= 0:
        raise ValueError("SLA check interval must be positive")
    scheduler = BackgroundScheduler(timezone="UTC")
    scheduler.add_job(
        _scheduled_check,
        trigger=IntervalTrigger(minutes=minutes),
        id=JOB_ID,
        name="SLA overdue check",
        max_instances=1,
        coalesce=True,
        replace_existing=True,
    )
    scheduler.start()
    logger.info("SLA scheduler started (every %s minutes)", minutes)
    return scheduler


def stop_scheduler(scheduler: BackgroundScheduler, wait: bool = True) -> None:
    """Shut the scheduler down cleanly (no-op if it is not running)."""
    if scheduler.running:
        scheduler.shutdown(wait=wait)
        logger.info("SLA scheduler stopped")


def main(db: Session | None = None) -> int:
    """CLI entry point: run one SLA check and print the summary.

    With no ``db`` a session is opened against the configured database
    (``DATABASE_URL``) and closed afterwards; tests pass their own
    session, which is left open. Returns 0 on success (per-complaint
    errors are counted in the summary, not fatal) and 1 only on a fatal
    failure such as an unreachable database.
    """
    own_session = db is None
    session = SessionLocal() if own_session else db
    try:
        summary = run_sla_check(session)
    except Exception:
        logger.exception("SLA check failed")
        print("SLA check failed; see logs for details.", file=sys.stderr)
        return 1
    finally:
        if own_session:
            session.close()
    print("SLA check complete")
    for key in ("checked", "flagged", "escalated", "notified", "errors"):
        print(f"{key}: {summary[key]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
