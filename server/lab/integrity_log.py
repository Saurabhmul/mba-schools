"""The integrity log: reading and writing the departures the rules judge.

The database half of ``integrity.py``. Every policy decision is delegated
there; what lives here is the one thing the rules must not own -- when a
departure starts and stops, which is the server's clock and nothing else.

**One departure, one row.** The browser tracks a single "am I away" state and
reports its two edges, so a fullscreen exit and the focus loss it drags along
arrive as one event. ``open_departure`` re-reads before it writes and the
partial unique index catches the rest, because a double-fired listener or a
retried POST must not be able to tell a teacher a student left twice.

**Nothing here refuses.** A student who has already submitted, a session past
its deadline, an event arriving out of order -- every one is absorbed rather
than rejected. A 409 on this path would be an error raised at a student
mid-session over a record-keeping detail they cannot act on, and the record is
not worth that.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy.exc import IntegrityError

from server.lab import integrity
from server.models import Session, SessionIntegrityEvent, db


def open_departure(session, kind: str, now: datetime,
                   platform: str | None = None) -> SessionIntegrityEvent:
    """Record the student leaving the lab, once.

    Returns the departure in flight -- the existing one if they are already
    away, so a retry or a second listener is a no-op rather than a second
    departure.
    """
    existing = _open_event(session)
    if existing is not None:
        return existing

    event = SessionIntegrityEvent(
        session_id=session.id,
        tenant_id=session.tenant_id,
        kind=kind,
        started_at=now,
        client_platform=platform,
        # Nothing counts at this edge: both kinds wait for a measured length.
        # See the note in ``integrity.py`` about why this differs from
        # acharya-ai, where a fullscreen exit counts immediately.
        counted=integrity.counts_as_strike(kind, None),
    )
    db.session.add(event)
    try:
        db.session.flush()
    except IntegrityError:
        # Two requests raced the partial unique index. The other one won and
        # its row is the truth; read it back rather than reporting a failure
        # the student could neither see nor act on.
        db.session.rollback()
        found = _open_event(session)
        if found is None:
            raise
        return found
    return event


def close_departure(session, now: datetime,
                    platform: str | None = None) -> SessionIntegrityEvent | None:
    """Record the student coming back.

    Returns the departure, or None if they were never away -- a stray 'back'
    is not an error.
    """
    event = _open_event(session)
    if event is None:
        return None
    if platform and not event.client_platform:
        # A session begun before this shipped, or a first edge that arrived
        # without one. Better late than never, and it is what enforcement
        # reads.
        event.client_platform = platform
    return _close(event, now)


def close_open(session, now: datetime) -> None:
    """End a departure that never ended -- the closed laptop.

    Called at submission, which is what gives that case a duration at all.
    Without it the event stays open for ever and the teacher's total silently
    omits the longest absence on the screen.
    """
    event = _open_event(session)
    if event is not None:
        _close(event, now)


def _close(event: SessionIntegrityEvent, now: datetime) -> SessionIntegrityEvent:
    # Never before it started: a clock that has stepped backwards between two
    # requests must not write a negative duration the CHECK would refuse.
    event.ended_at = max(now, event.started_at)
    seconds = (event.ended_at - event.started_at).total_seconds()
    # Re-judged now the length is known. Only ever upgrades.
    event.counted = event.counted or integrity.counts_as_strike(event.kind, seconds)
    db.session.flush()
    return event


def strike_count(session) -> int:
    """How many counted departures this session has, from the database.

    The ladder is read back rather than carried by the client, which is the
    whole of "enforced server-side": a browser that forgets its own count, or
    invents one, changes nothing.
    """
    return (
        db.session.query(db.func.count(SessionIntegrityEvent.id))
        .filter(SessionIntegrityEvent.session_id == session.id,
                SessionIntegrityEvent.counted.is_(True))
        .scalar()
    ) or 0


def counted_away_seconds(session) -> int:
    """The session's spent away-time budget, from the database.

    Counted departures only, and closed ones only:

      * **counted**, so blips under two seconds never add up to a submitted
        session, however many of them a noisy laptop produces;
      * **closed**, because an open departure's length is not yet a fact. It
        contributes nothing until the student comes back, which is also the
        only moment the server hears from them.

    Deliberately NOT ``summarise().away_seconds``, which totals every closed
    departure for the teacher -- blips included, because the teacher's total
    has to be the whole truth. The two numbers answer different questions and
    must not be collapsed into one.
    """
    started = SessionIntegrityEvent.started_at
    ended = SessionIntegrityEvent.ended_at
    total = (
        db.session.query(db.func.sum(db.func.extract("epoch", ended - started)))
        .filter(SessionIntegrityEvent.session_id == session.id,
                SessionIntegrityEvent.counted.is_(True),
                ended.isnot(None))
        .scalar()
    )
    return max(int(total or 0), 0)


def events_for_session(session) -> list[SessionIntegrityEvent]:
    """One session's departures, oldest first -- the student's own timeline."""
    return (
        SessionIntegrityEvent.query
        .filter_by(session_id=session.id)
        .order_by(SessionIntegrityEvent.started_at.asc(), SessionIntegrityEvent.id.asc())
        .all()
    )


def events_by_session(assignment) -> dict[int, list[SessionIntegrityEvent]]:
    """Every departure of every session of one lab, grouped by session.

    One query for the teacher's whole screen. A cohort is tens of students and
    a student a handful of departures, so the timeline is carried in the same
    payload as the summary rather than costing a request per student.
    """
    rows = (
        db.session.query(SessionIntegrityEvent)
        .join(Session, Session.id == SessionIntegrityEvent.session_id)
        .filter(Session.assignment_id == assignment.id)
        .order_by(SessionIntegrityEvent.started_at.asc(), SessionIntegrityEvent.id.asc())
        .all()
    )
    grouped: dict[int, list[SessionIntegrityEvent]] = {}
    for row in rows:
        grouped.setdefault(row.session_id, []).append(row)
    return grouped


def _open_event(session) -> SessionIntegrityEvent | None:
    return (
        SessionIntegrityEvent.query
        .filter_by(session_id=session.id)
        .filter(SessionIntegrityEvent.ended_at.is_(None))
        .order_by(SessionIntegrityEvent.id.desc())
        .first()
    )


def summary_for(session) -> dict | None:
    """One student's record, or None when there is nothing to show.

    None rather than a row of zeroes: see ``report_payload``.
    """
    events = events_for_session(session)
    if not events:
        return None
    rolled = integrity.summarise(events)
    return {
        "away_count": rolled.away_count,
        "away_seconds": rolled.away_seconds,
        "strikes": rolled.strikes,
        "open_count": rolled.open_count,
        # Whether the session was taken rather than handed in. Read off the
        # session, not inferred from the strike count: a teacher can switch
        # auto-submit off mid-window, and what happened to THIS student is a
        # fact about their session.
        "auto_submitted": session.submitted_via == integrity.SUBMITTED_ON_INTEGRITY,
        "client_platform": session.client_platform,
        "events": [event.to_dict() for event in events],
    }


def report_payload(assignment) -> dict:
    """Every student's record for one lab, for the teacher.

    Built from the sessions that **have** departures, so a cohort where nobody
    left the page comes back empty and the screen shows nothing at all rather
    than a table of zeroes. A column of "0 times" reads as a suspicion list
    with everyone on it.

    The timeline travels with the summary rather than behind a second request:
    a cohort is tens of students and a student a handful of departures, so the
    whole screen is one query.
    """
    sessions = (
        Session.query
        .filter_by(assignment_id=assignment.id)
        .order_by(Session.id.asc())
        .all()
    )
    grouped = events_by_session(assignment)

    students = []
    for session in sessions:
        events = grouped.get(session.id, [])
        if not events:
            continue
        rolled = integrity.summarise(events)
        student = session.student
        students.append({
            "session_id": session.id,
            "student_id": session.student_user_id,
            "name": getattr(student, "name", None),
            "away_count": rolled.away_count,
            "away_seconds": rolled.away_seconds,
            "strikes": rolled.strikes,
            "open_count": rolled.open_count,
            "auto_submitted": session.submitted_via == integrity.SUBMITTED_ON_INTEGRITY,
            "client_platform": session.client_platform,
            "events": [event.to_dict() for event in events],
        })

    # Worst first: this screen is read to find the two or three students worth
    # asking about, and an alphabetical order buries them.
    students.sort(key=lambda row: (-row["away_seconds"], -row["away_count"], row["student_id"]))
    return {
        "recording": bool(getattr(assignment, "integrity_recording", False)),
        "auto_submit": bool(getattr(assignment, "integrity_auto_submit", False)),
        "strike_limit": integrity.STRIKE_LIMIT,
        "students": students,
    }


def state_for(session) -> dict:
    """What the lab needs to arm itself, and the rung to resume at.

    Sent on every read of a session so a reload picks the ladder back up from
    the server's count rather than starting again at zero -- which is most of
    what "the server owns the count" means in practice.
    """
    controls = integrity.controls_for(session)
    strikes = strike_count(session) if controls.recording else 0
    away = counted_away_seconds(session) if controls.away_limit else 0
    return {
        "recording": controls.recording,
        "auto_submit": controls.auto_submit,
        "strikes": strikes,
        "strike_limit": integrity.STRIKE_LIMIT,
        "warnings_remaining": integrity.warnings_remaining(strikes),
        # The budget, resumed the same way the ladder is: a reload picks up the
        # server's total, never a number the browser kept.
        "away_limit": controls.away_limit,
        "away_seconds_used": away,
        "max_away_seconds": integrity.MAX_AWAY_SECONDS,
    }
