"""Starting and ending a session, once, however it starts or ends.

There are three ways a session stops: the student presses submit, the timeout
sweep finalises what was left open, or proctoring takes it on the third
departure. All three must do exactly the same four things -- lock the session,
say who ended it, close any departure still in flight, and queue the reading --
and before this module existed two of them were separate copies of that list
which had already drifted apart.

``begin`` is here for the same reason, and it arrived the same way: opening a
lab and posting the first message were two copies of the start, and the copy in
the turn runtime had never learnt about the clock or exam conditions at all.

**The drift is the point.** A third caller copying the block again is a caller
that will one day forget ``enqueue_evaluation`` and leave a student with no
report, or forget ``close_open`` and leave the longest absence of the session
missing from the teacher's total. Neither failure is visible until somebody
goes looking weeks later.

``submitted_via`` is written here and nowhere else, so the column and the audit
row can never disagree about who ended a session -- a question that has two
possible answers and gets asked at appeals.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from server import config
from server.audit import audit
from server.evaluation.jobs import enqueue_evaluation
from server.lab import integrity, integrity_log
from server.logger import get_logger
from server.models import (
    SESSION_IN_PROGRESS,
    SESSION_NOT_STARTED,
    SESSION_SUBMITTED,
    Session,
    db,
    utcnow,
)

logger = get_logger("lab.submission")

# The three ways a session ends, re-exported so callers do not reach past this
# module into the rules to name one.
BY_STUDENT = integrity.SUBMITTED_BY_STUDENT
BY_SWEEP = integrity.SUBMITTED_BY_SWEEP
ON_INTEGRITY = integrity.SUBMITTED_ON_INTEGRITY

# Statuses that mean the session is already over.
CLOSED_STATUSES = ("submitted", "evaluated", "published")

_AUDIT_ACTION = {
    BY_STUDENT: "lab.submitted",
    BY_SWEEP: "lab.submitted.swept",
    ON_INTEGRITY: "lab.submitted.proctoring",
}


def is_closed(session: Session) -> bool:
    return session.status in CLOSED_STATUSES


def begin(session: Session, *, platform: str | None = None,
          now: datetime | None = None, commit: bool = True) -> bool:
    """Start one session. Returns False if it had already started.

    **The flush is not a formality.** ``Session.status`` carries a Python-side
    column default, which SQLAlchemy applies when the INSERT is emitted and not
    when the object is constructed. A caller that adds a brand-new session and
    reads ``session.status`` before anything is flushed reads ``None``, so every
    ``== SESSION_NOT_STARTED`` test is False and the session is silently never
    started: no clock, no audit row, and -- since exam conditions are frozen
    here -- no proctoring, which is exactly how a lab with recording switched on
    came to open unarmed. The same flush is what gives ``session.id`` a value
    for the audit row below.

    Idempotent, because both callers may legitimately run against a session that
    is already under way: the list re-opens a lab and the runtime takes a message
    in a session somebody else started.
    """
    db.session.flush()
    if session.status != SESSION_NOT_STARTED:
        # Still worth recording the device, because resuming on another one is
        # legitimate and the teacher's line should name the last one seen.
        _stamp_platform(session, platform)
        if commit:
            db.session.commit()
        return False

    now = now or utcnow()
    assignment = session.assignment

    # **Exam conditions are frozen here**, beside the rails and for the same
    # reason. Publishing a lab can be re-run on a live assignment to move its
    # window, so reading the assignment at enforcement time would change the
    # rules under students already working.
    #
    # The kill switch is read here rather than at enforcement: switching
    # proctoring off platform-wide should stop new sessions being recorded, not
    # silently change the rules of sessions already under way.
    allowed = config.proctoring_enabled()
    session.integrity_recording = allowed and bool(assignment.integrity_recording)
    session.integrity_auto_submit = (
        session.integrity_recording and bool(assignment.integrity_auto_submit))
    session.integrity_away_limit = (
        session.integrity_auto_submit and bool(assignment.integrity_away_limit))

    session.status = SESSION_IN_PROGRESS
    session.started_at = now
    # The clock is the server's: stamped once, never moved, and re-read on every
    # save. min(started + limit, closes_at) -- so a time limit cannot extend a
    # session past the window it belongs to.
    if assignment.time_limit_minutes:
        by_limit = now + timedelta(minutes=assignment.time_limit_minutes)
        session.deadline_at = (min(by_limit, assignment.closes_at)
                               if assignment.closes_at else by_limit)
    else:
        session.deadline_at = assignment.closes_at

    _stamp_platform(session, platform)

    audit("session.start", target_type="session", target_id=session.id,
          actor_kind="user", actor_user_id=session.student_user_id,
          tenant_id=session.tenant_id,
          meta={"recording": session.integrity_recording,
                "auto_submit": session.integrity_auto_submit,
                "away_limit": session.integrity_away_limit,
                "deadline_at": session.deadline_at.isoformat() if session.deadline_at else None})

    if commit:
        db.session.commit()
    logger.info("session started", session_id=session.id,
                recording=session.integrity_recording,
                auto_submit=session.integrity_auto_submit)
    return True


def _stamp_platform(session: Session, platform: str | None) -> None:
    """The device the student says they are on.

    Self-declared and knowingly spoofable -- which costs nothing, because
    declaring a phone only exempts them from warnings, and every departure is
    recorded either way.
    """
    if platform in integrity.PLATFORMS:
        session.client_platform = platform


def finalise(session: Session, *, via: str, now: datetime | None = None,
             commit: bool = True, meta: dict | None = None) -> bool:
    """Lock one session. Returns False if it was already locked.

    **Idempotent on purpose.** The student pressing submit while the sweep is
    running, or a retried proctoring report arriving after the third strike has
    already landed, must not submit twice, queue two readings, or overwrite who
    ended it.
    """
    if is_closed(session):
        return False

    now = now or utcnow()
    session.status = SESSION_SUBMITTED
    session.submitted_at = now
    session.submitted_via = via

    # The closed laptop: a departure that never ended is ended here, which is
    # the only thing that gives it a duration at all. Without this the event
    # stays open for ever and the teacher's total silently omits the longest
    # absence on the screen.
    integrity_log.close_open(session, now)

    audit(_AUDIT_ACTION.get(via, "lab.submitted"),
          target_type="session", target_id=session.id,
          tenant_id=session.tenant_id,
          actor_kind="system" if via != BY_STUDENT else None,
          meta={"turns": session.turn_count,
                "positions": session.positions.count(),
                "extraction_attempts": session.extraction_attempt_count,
                # Said plainly, because at an appeal "who ended this session"
                # has three possible answers.
                "finalised_by": via,
                **(meta or {})})

    # Queued in the same transaction, so a submitted session can never exist
    # without a reading queued for it.
    enqueue_evaluation(session, commit=False)

    if commit:
        db.session.commit()
    logger.info("session finalised", session_id=session.id, via=via,
                turns=session.turn_count)
    return True
