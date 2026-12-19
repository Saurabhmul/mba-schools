"""The evaluation job.

**One job per session, enqueued when the student submits.** The teacher's only
remaining action is to review and publish, which is what makes the thirty-minute
unaided bar reachable at the other end: a teacher who forgets to press
"evaluate" would simply get no reports.

Each job reads exactly one session, so there is nothing to checkpoint within a
unit -- the durable queue's value here is the claim, the heartbeat and the
retry. A reading is one long model call over a whole transcript, which is why
the route's budget is 600 seconds and the job heartbeats around it.

**Idempotent, because a retried job must not produce a second reading.** The
unique constraint on ``evaluations.session_id`` is the guarantee;
``evaluate_session`` updates in place.
"""
from __future__ import annotations

from server.audit import audit
from server.evaluation.evaluator import EvaluationRefused, evaluate_session
from server.jobs.queue import enqueue
from server.jobs.registry import job_handler
from server.logger import get_logger
from server.models import SESSION_EVALUATED, SESSION_SUBMITTED, Session, db, utcnow

logger = get_logger("evaluation.job")

JOB_KIND = "evaluate_session"


def enqueue_evaluation(session, *, commit: bool = True):
    """Queue the reading of one submitted session.

    Joins the caller's transaction by default, so a session cannot be marked
    submitted without its evaluation being queued, or the reverse.
    """
    return enqueue(JOB_KIND, tenant_id=session.tenant_id,
                   payload={"session_id": session.id}, commit=commit)


@job_handler(JOB_KIND)
def run_evaluation(handle) -> dict:
    session_id = handle.payload.get("session_id")
    session = db.session.get(Session, session_id)
    if session is None:
        # The session was deleted between submit and here. Nothing to do, and
        # failing the job would retry forever.
        logger.warning("evaluation skipped: no such session", session_id=session_id)
        return {"skipped": "session_missing", "session_id": session_id}

    if session.status not in (SESSION_SUBMITTED, SESSION_EVALUATED):
        # Not submitted, or already published. Re-reading a published session
        # would change a report a student has already seen.
        logger.info("evaluation skipped", session_id=session.id, status=session.status)
        return {"skipped": "status", "session_id": session.id, "status": session.status}

    handle.heartbeat()
    try:
        evaluation = evaluate_session(session, heartbeat=handle.heartbeat)
    except EvaluationRefused as exc:
        # The session stays submitted and unevaluated, which is an honest state
        # the dashboard already counts. The job retries.
        db.session.rollback()
        logger.error("evaluation refused", session_id=session.id, error=str(exc))
        raise

    # Evaluated, not published. The publish gate is the teacher's.
    session.status = SESSION_EVALUATED
    session.evaluated_at = utcnow()
    db.session.commit()

    audit("evaluation.generated", target_type="session", target_id=session.id,
          tenant_id=session.tenant_id, actor_kind="system",
          meta={"evaluation_id": evaluation.id, "prompt_version": evaluation.prompt_version})

    return {"session_id": session.id, "evaluation_id": evaluation.id}
