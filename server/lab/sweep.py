"""Finalising sessions left open after their window closed.

The window decision was: **the server refuses new turns, but the student can
still commit a position and submit.** This is the other half of it. Without a
sweep, a student who simply closes the tab leaves a session in ``in_progress``
for ever, and the teacher's evaluation waits on a session that is never coming.

**A grace period, not an instant lock.** Submit is what locks a session, and a
sweep that fired the moment a window closed would take that away from a student
still typing their final position. The grace period is the gap between "the
copilot stopped answering" and "this is final".

**Nothing is discarded.** A swept session is submitted exactly as it stands,
with everything the student wrote. The audit row records that it was finalised
by the sweep rather than by them, because at an appeal "who ended this session"
is a question with two possible answers and the record should say which.
"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from server import config
from server.audit import audit
from server.jobs.registry import job_handler
from server.logger import get_logger
from server.models import Assignment, Session, db, utcnow

logger = get_logger("lab.sweep")

JOB_KIND = "session_sweep"

# How long after a window closes a session is left alone. Long enough that a
# student finishing up is never cut off, short enough that a teacher is not
# waiting on it the next morning.
GRACE_HOURS = 6

_BATCH = 100


def grace_hours() -> int:
    return config.session_sweep_grace_hours()


def due_sessions(limit: int = _BATCH) -> list[Session]:
    """Sessions whose window closed long enough ago to finalise.

    Deliberately not tenant-scoped: this runs as the system, across every
    institution, like the retention sweep.
    """
    cutoff = utcnow() - timedelta(hours=grace_hours())
    return list(
        db.session.execute(
            select(Session)
            .join(Assignment, Assignment.id == Session.assignment_id)
            .where(Session.status.in_(("not_started", "in_progress")),
                   Assignment.closes_at.isnot(None),
                   Assignment.closes_at <= cutoff)
            .order_by(Assignment.closes_at)
            .limit(limit)
        ).scalars().all()
    )


def finalise(session: Session) -> None:
    """Submit one session as it stands.

    A session that was never started is submitted too: an empty submission is
    a fact the cohort report needs — it is the difference between "did not
    engage" and "still working".
    """
    session.status = "submitted"
    session.submitted_at = utcnow()
    audit("lab.submitted.swept", target_type="session", target_id=session.id,
          tenant_id=session.tenant_id, actor_kind="system",
          meta={"turns": session.turn_count,
                "positions": session.positions.count(),
                "grace_hours": grace_hours(),
                # Said plainly, because at an appeal "who ended this session"
                # has two possible answers.
                "finalised_by": "sweep"})
    db.session.commit()


@job_handler(JOB_KIND)
def run_session_sweep(handle) -> dict:
    swept, failed = 0, []
    for session in due_sessions():
        try:
            finalise(session)
            swept += 1
            handle.checkpoint({"swept": swept})
        except Exception as exc:  # noqa: BLE001 - one bad session must not stop the sweep
            db.session.rollback()
            failed.append({"session_id": session.id, "error": f"{type(exc).__name__}: {exc}"})
            logger.error("session could not be finalised", session_id=session.id,
                         error=str(exc))

    result = {"swept": swept, "failed": failed,
              "more_remaining": bool(due_sessions(limit=1))}
    if swept or failed:
        logger.info("session sweep finished", swept=swept, failed=len(failed))
    return result
