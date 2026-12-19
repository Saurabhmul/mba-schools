"""Exam conditions: the rules, the log, and the ladder.

Three things here are worth more than the rest put together, and each is a
thing the browser must not be able to decide.

**The server owns the count.** The client reports only that it left and that it
came back. Every other number — when, how long, whether it counted, how many
have counted, whether this one ends the session — is the server's, read back
from the database.

**One departure is one row.** Alt-tabbing fires several browser events at once,
and a teacher reading "left 12 times" about a student who left 6 would be being
lied to by the software.

**A blip is recorded and not counted.** The teacher's total has to be the
truth; the ladder has to be fair. Those are different jobs and `counted` is
what separates them.
"""
from __future__ import annotations

from datetime import timedelta

import pytest

from server.auth.passwords import hash_password
from server.lab import integrity, integrity_log, submission
from server.models import (
    ROLE_STUDENT,
    Assignment,
    AssignmentQuestion,
    AuditLog,
    Case,
    CaseQuestion,
    Cohort,
    CohortMember,
    GuardrailConfig,
    Session,
    SessionIntegrityEvent,
    User,
    db,
    utcnow,
)

DESKTOP = integrity.PLATFORM_DESKTOP
MOBILE = integrity.PLATFORM_MOBILE
FULLSCREEN = integrity.KIND_FULLSCREEN_EXIT
FOCUS = integrity.KIND_FOCUS_LOSS


# ------------------------------------------------------------- the rules

@pytest.mark.parametrize("kind", [FULLSCREEN, FOCUS])
def test_nothing_counts_until_it_has_lasted_two_seconds(kind):
    """Both kinds wait, which is where this differs from acharya-ai.

    There a fullscreen exit counts the instant it happens, because a key was
    pressed. Here Escape is a key a student presses for legitimate reasons, and
    fullscreen is dropped by notifications and screen locks over a session that
    runs for ninety minutes.
    """
    assert integrity.counts_as_strike(kind, None) is False
    assert integrity.counts_as_strike(kind, 1.9) is False
    assert integrity.counts_as_strike(kind, 2) is True
    assert integrity.counts_as_strike(kind, 30) is True


def test_an_unknown_kind_never_counts():
    assert integrity.counts_as_strike("teleported", 600) is False


@pytest.mark.parametrize("platform,expected", [
    (DESKTOP, True),
    (MOBILE, False),
    (None, False),
    ("", False),
])
def test_only_a_declared_desktop_is_enforced_against(platform, expected):
    """A NULL platform reads as "we do not know", and the honest reading of
    that is the one that takes nothing away."""
    controls = integrity.Controls(recording=True, auto_submit=True)
    assert integrity.enforces(controls, platform) is expected


def test_auto_submit_cannot_be_on_without_recording():
    """They are one switch. Strikes are counted from recorded departures, so
    enforcing without recording could only fire on a count of zero."""
    class Row:
        integrity_recording = False
        integrity_auto_submit = True

    assert integrity.controls_for(Row()).auto_submit is False


def test_a_session_from_before_this_shipped_records_nothing():
    assert integrity.controls_for(object()).recording is False


@pytest.mark.parametrize("strikes,expected", [
    (0, integrity.VERDICT_NONE),
    (1, integrity.VERDICT_WARN),
    (2, integrity.VERDICT_FINAL_WARN),
    (3, integrity.VERDICT_SUBMITTED),
    (4, integrity.VERDICT_SUBMITTED),
])
def test_the_ladder(strikes, expected):
    controls = integrity.Controls(recording=True, auto_submit=True)
    assert integrity.verdict_for(strikes, controls=controls, platform=DESKTOP) == expected


def test_without_auto_submit_the_student_is_never_told_anything():
    """Recording on, enforcement off: the teacher gets the record and the
    student gets no warnings, because there is nothing coming."""
    controls = integrity.Controls(recording=True, auto_submit=False)
    assert integrity.verdict_for(9, controls=controls, platform=DESKTOP) == integrity.VERDICT_NONE


@pytest.mark.parametrize("strikes,left", [(0, 2), (1, 1), (2, 0), (3, 0)])
def test_warnings_remaining_never_goes_negative(strikes, left):
    assert integrity.warnings_remaining(strikes) == left


# ------------------------------------------------------------ the summary

class _Event:
    def __init__(self, seconds, counted=False):
        self.started_at = utcnow()
        self.ended_at = None if seconds is None else self.started_at + timedelta(seconds=seconds)
        self.counted = counted


def test_an_open_departure_counts_but_contributes_no_time():
    """Inventing "still away, so until now" would make the teacher's screen say
    something different every time it was refreshed."""
    rolled = integrity.summarise([_Event(30, True), _Event(None)])
    assert rolled.away_count == 2
    assert rolled.away_seconds == 30
    assert rolled.open_count == 1
    assert rolled.strikes == 1


def test_a_clean_student_summarises_to_empty():
    assert integrity.summarise([]).empty is True


# -------------------------------------------------------------- the world

@pytest.fixture()
def lab(db, tenant):
    """One student, one lab, recording and auto-submit on."""
    student = User(tenant_id=tenant.id, email="s@x.ac.uk", name="Student", role=ROLE_STUDENT,
                   password_hash=hash_password("student-password-1"))
    other = User(tenant_id=tenant.id, email="o@x.ac.uk", name="Classmate", role=ROLE_STUDENT,
                 password_hash=hash_password("student-password-1"))
    case = Case(tenant_id=tenant.id, title="A case", original_filename="c.pdf",
                source_format="pdf", byte_size=10, storage_key="k", data_region="t",
                status="confirmed")
    cohort = Cohort(tenant_id=tenant.id, name="B")
    cfg = GuardrailConfig(tenant_id=tenant.id, version=1)
    db.session.add_all([student, other, case, cohort, cfg])
    db.session.flush()
    question = CaseQuestion(tenant_id=tenant.id, case_id=case.id, number=1,
                            text="What would you fund?", origin="teacher_written")
    db.session.add(question)
    db.session.add(CohortMember(cohort_id=cohort.id, user_id=student.id))
    db.session.flush()
    now = utcnow()
    assignment = Assignment(tenant_id=tenant.id, case_id=case.id, cohort_id=cohort.id,
                            guardrail_config_id=cfg.id, title="Lab", status="published",
                            opens_at=now - timedelta(hours=1), closes_at=now + timedelta(hours=1),
                            integrity_recording=True, integrity_auto_submit=True)
    db.session.add(assignment)
    db.session.flush()
    db.session.add(AssignmentQuestion(assignment_id=assignment.id,
                                      case_question_id=question.id))
    session = Session(tenant_id=tenant.id, assignment_id=assignment.id,
                      student_user_id=student.id, guardrail_config_id=cfg.id,
                      status="in_progress", started_at=now,
                      integrity_recording=True, integrity_auto_submit=True,
                      client_platform=DESKTOP)
    db.session.add(session)
    db.session.commit()
    return session


@pytest.fixture()
def signed_in(client, lab):
    r = client.post("/api/auth/login",
                    json={"email": "s@x.ac.uk", "password": "student-password-1"})
    assert r.status_code == 200
    return client


def _depart(client, session, seconds=5, kind=FOCUS, platform=DESKTOP):
    """One whole departure: away, then back `seconds` later on the clock."""
    client.post(f"/api/student/sessions/{session.id}/integrity",
                json={"state": "away", "kind": kind, "platform": platform})
    event = (SessionIntegrityEvent.query.filter_by(session_id=session.id)
             .filter(SessionIntegrityEvent.ended_at.is_(None)).first())
    if event is not None:
        # Reach back in time rather than sleeping: the threshold is the
        # server's measurement between the two edges, and a test that slept for
        # two seconds per strike would take a minute to walk the ladder.
        event.started_at = utcnow() - timedelta(seconds=seconds)
        db.session.commit()
    # No event is a legitimate outcome -- a lab that is not recording, or a
    # session already over -- and the 'back' edge below must still be sent, so
    # those paths are exercised rather than skipped.
    return client.post(f"/api/student/sessions/{session.id}/integrity",
                       json={"state": "back", "platform": platform})


# ---------------------------------------------------------------- the log

def test_one_departure_is_one_row_however_many_times_the_browser_says_so(signed_in, lab):
    """Alt-tabbing fires fullscreenchange and visibilitychange together."""
    for kind in (FULLSCREEN, FOCUS, FOCUS):
        signed_in.post(f"/api/student/sessions/{lab.id}/integrity",
                       json={"state": "away", "kind": kind, "platform": DESKTOP})

    assert SessionIntegrityEvent.query.filter_by(session_id=lab.id).count() == 1
    # The first signal names the departure.
    assert SessionIntegrityEvent.query.filter_by(session_id=lab.id).one().kind == FULLSCREEN


def test_coming_back_without_having_left_is_not_an_error(signed_in, lab):
    r = signed_in.post(f"/api/student/sessions/{lab.id}/integrity", json={"state": "back"})
    assert r.status_code == 200
    assert SessionIntegrityEvent.query.filter_by(session_id=lab.id).count() == 0


def test_a_brief_departure_is_recorded_and_not_counted(signed_in, lab):
    """The teacher's total stays the truth; the ladder stays fair."""
    _depart(signed_in, lab, seconds=1)

    event = SessionIntegrityEvent.query.filter_by(session_id=lab.id).one()
    assert event.ended_at is not None
    assert event.counted is False
    assert integrity_log.strike_count(lab) == 0


def test_a_real_departure_counts(signed_in, lab):
    _depart(signed_in, lab, seconds=5)
    assert integrity_log.strike_count(lab) == 1


def test_a_clock_that_steps_backwards_cannot_write_a_negative_duration(lab):
    now = utcnow()
    integrity_log.open_departure(lab, FOCUS, now, DESKTOP)
    integrity_log.close_departure(lab, now - timedelta(minutes=5))
    db.session.commit()

    event = SessionIntegrityEvent.query.filter_by(session_id=lab.id).one()
    assert event.ended_at == event.started_at


def test_the_closed_laptop_gets_a_duration_at_submission(signed_in, lab):
    """Without this the departure stays open for ever and the teacher's total
    silently omits the longest absence of the session."""
    signed_in.post(f"/api/student/sessions/{lab.id}/integrity",
                   json={"state": "away", "kind": FOCUS, "platform": DESKTOP})
    event = SessionIntegrityEvent.query.filter_by(session_id=lab.id).one()
    event.started_at = utcnow() - timedelta(minutes=10)
    db.session.commit()

    signed_in.post(f"/api/student/sessions/{lab.id}/submit")

    db.session.refresh(event)
    assert event.ended_at is not None
    assert event.counted is True


# ----------------------------------------------------------- the endpoint

def test_the_report_never_refuses_a_session_that_is_already_over(signed_in, lab):
    """A stale tab reporting after submit is not a problem the student made."""
    signed_in.post(f"/api/student/sessions/{lab.id}/submit")
    r = signed_in.post(f"/api/student/sessions/{lab.id}/integrity",
                       json={"state": "away", "kind": FOCUS, "platform": DESKTOP})
    assert r.status_code == 200
    assert r.get_json()["submitted"] is True
    assert SessionIntegrityEvent.query.filter_by(session_id=lab.id).count() == 0


def test_a_student_cannot_report_against_a_classmates_session(signed_in, lab, db):
    mine = lab
    other = User.query.filter_by(email="o@x.ac.uk").one()
    theirs = Session(tenant_id=mine.tenant_id, assignment_id=mine.assignment_id,
                     student_user_id=other.id, guardrail_config_id=mine.guardrail_config_id,
                     status="in_progress", started_at=utcnow())
    db.session.add(theirs)
    db.session.commit()

    r = signed_in.post(f"/api/student/sessions/{theirs.id}/integrity",
                       json={"state": "away", "kind": FOCUS, "platform": DESKTOP})
    assert r.status_code == 404


def test_a_lab_that_is_not_recording_records_nothing(signed_in, lab, db):
    lab.integrity_recording = False
    lab.integrity_auto_submit = False
    db.session.commit()

    r = _depart(signed_in, lab, seconds=30)
    assert r.status_code == 200
    assert SessionIntegrityEvent.query.filter_by(session_id=lab.id).count() == 0


@pytest.mark.parametrize("state", ["sideways", None, ""])
def test_an_unreadable_state_is_refused(signed_in, lab, state):
    r = signed_in.post(f"/api/student/sessions/{lab.id}/integrity", json={"state": state})
    assert r.status_code == 422


# ------------------------------------------------------------ the ladder

def test_warn_then_final_warn_then_submitted(signed_in, lab, db):
    first = _depart(signed_in, lab).get_json()
    assert first["verdict"] == integrity.VERDICT_WARN
    assert first["warnings_remaining"] == 1
    assert first["submitted"] is False

    second = _depart(signed_in, lab).get_json()
    assert second["verdict"] == integrity.VERDICT_FINAL_WARN
    assert second["warnings_remaining"] == 0
    assert second["submitted"] is False

    third = _depart(signed_in, lab).get_json()
    assert third["verdict"] == integrity.VERDICT_SUBMITTED
    assert third["submitted"] is True

    db.session.refresh(lab)
    assert lab.status == "submitted"
    assert lab.submitted_via == submission.ON_INTEGRITY
    assert lab.submitted_at is not None


def test_the_strike_lands_on_the_return_not_the_departure(signed_in, lab):
    """Neither kind can be judged until its length is known, so the warning
    arrives at the one moment the student is there to read it."""
    away = signed_in.post(f"/api/student/sessions/{lab.id}/integrity",
                          json={"state": "away", "kind": FULLSCREEN, "platform": DESKTOP})
    assert away.get_json()["strikes"] == 0
    assert away.get_json()["verdict"] == integrity.VERDICT_NONE


def test_brief_departures_never_reach_the_third_strike(signed_in, lab, db):
    for _ in range(5):
        _depart(signed_in, lab, seconds=1)

    db.session.refresh(lab)
    assert integrity_log.strike_count(lab) == 0
    assert lab.status == "in_progress"
    # All five are on the teacher's record even so.
    assert SessionIntegrityEvent.query.filter_by(session_id=lab.id).count() == 5


def test_a_phone_is_recorded_but_never_submitted(signed_in, lab, db):
    """"A call is not cheating." Warning a student here would punish them for
    owning the cheaper device."""
    for _ in range(4):
        _depart(signed_in, lab, seconds=30, platform=MOBILE)

    db.session.refresh(lab)
    assert lab.status == "in_progress"
    assert integrity_log.strike_count(lab) == 4, "recorded and counted, just not acted on"
    assert SessionIntegrityEvent.query.filter_by(session_id=lab.id).count() == 4


def test_enforcement_follows_the_device_the_departure_happened_on(signed_in, lab, db):
    """A session can legitimately begin on an iPad and finish on a laptop.
    Freezing the platform at session start would auto-submit a student on the
    phone they picked up, which is the harm the desktop-only rule prevents."""
    _depart(signed_in, lab, seconds=30, platform=DESKTOP)
    _depart(signed_in, lab, seconds=30, platform=DESKTOP)
    third = _depart(signed_in, lab, seconds=30, platform=MOBILE).get_json()

    assert third["verdict"] == integrity.VERDICT_NONE
    db.session.refresh(lab)
    assert lab.status == "in_progress"


def test_the_count_survives_a_reload(signed_in, lab):
    """The ladder is read back from the database, so a browser that forgets its
    own count — or invents one — changes nothing."""
    _depart(signed_in, lab)
    _depart(signed_in, lab)

    state = signed_in.get(f"/api/student/sessions/{lab.id}/state").get_json()["proctoring"]
    assert state["strikes"] == 2
    assert state["warnings_remaining"] == 0
    assert state["strike_limit"] == integrity.STRIKE_LIMIT


def test_auto_submit_queues_the_reading_like_any_other_submit(signed_in, lab):
    from server.evaluation.jobs import JOB_KIND
    from server.models import Job

    for _ in range(3):
        _depart(signed_in, lab)

    assert Job.query.filter_by(kind=JOB_KIND).count() == 1, \
        "a session taken by proctoring is still a submission"


def test_a_second_third_strike_does_not_submit_twice(signed_in, lab):
    from server.evaluation.jobs import JOB_KIND
    from server.models import Job

    for _ in range(3):
        _depart(signed_in, lab)
    submitted_at = db.session.get(Session, lab.id).submitted_at

    _depart(signed_in, lab)

    assert db.session.get(Session, lab.id).submitted_at == submitted_at
    assert Job.query.filter_by(kind=JOB_KIND).count() == 1


# --------------------------------------------------------- the freeze

def test_the_controls_are_frozen_when_the_student_starts(client, lab, db):
    """Publishing a lab can be re-run on a live assignment to move its window,
    so reading the assignment at enforcement time would change the rules under
    a student already working."""
    lab.assignment.integrity_recording = False
    lab.assignment.integrity_auto_submit = False
    db.session.commit()

    assert integrity.controls_for(lab).recording is True, \
        "the session keeps what it started under"


def _open_lab_once(client, db, lab, platform=DESKTOP):
    """The classmate opens the lab for the first time, through the real endpoint.

    **Exactly one POST**, which is the whole point: the fixtures elsewhere in
    this file build their session in Python with a status already set, so they
    cannot see what the endpoint does on a row that does not exist yet.
    """
    student = User.query.filter_by(email="o@x.ac.uk").one()
    db.session.add(CohortMember(cohort_id=lab.assignment.cohort_id, user_id=student.id))
    db.session.commit()

    r = client.post("/api/auth/login",
                    json={"email": "o@x.ac.uk", "password": "student-password-1"})
    assert r.status_code == 200
    r = client.post(f"/api/student/assignments/{lab.assignment_id}/session",
                    json={"platform": platform})
    assert r.status_code == 200
    return Session.query.filter_by(student_user_id=student.id).one()


def test_one_post_actually_starts_the_session(client, lab, db):
    """The regression that cost a professor's demo.

    ``Session.status`` has a Python-side column default, applied when the INSERT
    is emitted and not when the object is built. The endpoint added the row and
    then read ``sess.status`` with nothing flushed in between, so it read None,
    every ``== "not_started"`` test was False, and the session was created
    already stranded: no clock, no audit row, and no exam conditions. The lab
    then opened unarmed on a lab with recording switched on, and the student
    never saw the gate at all.
    """
    fresh = _open_lab_once(client, db, lab)

    assert fresh.status == "in_progress", "a single POST must start the session"
    assert fresh.started_at is not None
    assert fresh.integrity_recording is True, "the lab has recording on"
    assert fresh.integrity_auto_submit is True
    assert fresh.client_platform == DESKTOP

    row = AuditLog.query.filter_by(action="session.start",
                                   target_type="session",
                                   target_id=str(fresh.id)).one()
    assert row.actor_user_id == fresh.student_user_id, \
        "the audit row needs the real id, which is the other thing the flush buys"


def test_the_clock_is_stamped_on_the_first_open(client, lab, db):
    """The same bug ate the time limit, and had done since Phase 1B.

    ``min(started + limit, closes_at)`` -- a time limit must not extend a
    session past the window it belongs to.
    """
    lab.assignment.time_limit_minutes = 30
    db.session.commit()

    fresh = _open_lab_once(client, db, lab)

    assert fresh.deadline_at is not None
    assert fresh.deadline_at <= lab.assignment.closes_at
    assert fresh.deadline_at - fresh.started_at == timedelta(minutes=30)


def test_a_lab_with_no_time_limit_runs_to_the_window(client, lab, db):
    assert lab.assignment.time_limit_minutes is None
    fresh = _open_lab_once(client, db, lab)
    assert fresh.deadline_at == lab.assignment.closes_at


def test_the_kill_switch_stops_new_sessions_recording(client, lab, db, monkeypatch):
    monkeypatch.setattr(submission.config, "proctoring_enabled", lambda: False)

    fresh = _open_lab_once(client, db, lab)

    assert fresh.integrity_recording is False
    assert fresh.integrity_auto_submit is False
    # Asserted because without it this test passed for years of the wrong
    # reason: a session that never started has recording off too, so the
    # switch could have been doing nothing at all and this would not have said
    # so.
    assert fresh.status == "in_progress", "the switch stops recording, not the session"


def test_starting_twice_does_not_move_the_clock(client, lab, db):
    """Re-opening a lab is ordinary -- the student closed the tab and came back.

    It must not re-read the assignment's switches either, or a mid-window change
    would reach a session already under way, which is the whole reason the
    freeze exists.
    """
    fresh = _open_lab_once(client, db, lab)
    started, deadline = fresh.started_at, fresh.deadline_at

    lab.assignment.integrity_recording = False
    lab.assignment.integrity_auto_submit = False
    db.session.commit()

    r = client.post(f"/api/student/assignments/{lab.assignment_id}/session",
                    json={"platform": MOBILE})
    assert r.status_code == 200

    db.session.refresh(fresh)
    assert fresh.started_at == started
    assert fresh.deadline_at == deadline
    assert fresh.integrity_recording is True, "frozen at the start, not re-read"
    # The device is the one thing that is re-read, because resuming on another
    # one is legitimate and the teacher's line should name the last seen.
    assert fresh.client_platform == MOBILE


def test_a_session_taken_straight_into_the_runtime_is_still_armed(lab, db):
    """The second start path, which the turn runtime uses.

    Before the extraction it flipped the status and nothing else, so a session
    that reached the runtime without being opened properly ran with recording
    off -- on a lab whose teacher had switched it on. It is the same function
    now, so it freezes the same way.
    """
    lab.status = "not_started"
    lab.started_at = None
    lab.integrity_recording = False
    lab.integrity_auto_submit = False
    lab.client_platform = None
    db.session.commit()

    assert submission.begin(lab) is True

    assert lab.status == "in_progress"
    assert lab.integrity_recording is True
    assert lab.integrity_auto_submit is True
    # The runtime cannot know the device, and the honest reading of that takes
    # nothing away: a NULL platform is never enforced against, and the next
    # departure stamps the device onto the event instead.
    assert lab.client_platform is None
    assert integrity.enforces(integrity.controls_for(lab), lab.client_platform) is False


def test_begin_leaves_a_submitted_session_alone(lab, db):
    submission.finalise(lab, via=submission.BY_STUDENT)
    started = lab.started_at

    assert submission.begin(lab) is False
    assert lab.status == "submitted"
    assert lab.started_at == started


# ---------------------------------------------------- the away-time budget
#
# Strikes count how often a student left and never how long. One fifteen-minute
# trip to ChatGPT cost one strike and left two in hand. The budget adds counted
# time away across the session and submits it when 5 minutes are spent.

LIMIT = integrity.MAX_AWAY_SECONDS


def _with_away_limit(db, lab):
    """Switch the budget on for this session, and its case, as if frozen at start."""
    lab.integrity_away_limit = True
    lab.assignment.integrity_away_limit = True
    db.session.commit()
    return lab


def test_the_budget_is_five_minutes():
    assert LIMIT == 300


def test_the_budget_means_nothing_where_submitting_is_off():
    """It submits a session, so it is gated on auto-submit the way auto-submit
    is gated on recording -- asserted again here, over the CHECK."""
    class Row:
        integrity_recording = True
        integrity_auto_submit = False
        integrity_away_limit = True

    assert integrity.controls_for(Row()).away_limit is False


@pytest.mark.parametrize("platform", [MOBILE, None])
def test_the_budget_never_fires_off_a_declared_desktop(platform):
    controls = integrity.Controls(recording=True, auto_submit=True, away_limit=True)
    assert integrity.away_limit_reached(LIMIT * 10, controls=controls, platform=platform) is False


def test_the_budget_needs_its_own_switch():
    controls = integrity.Controls(recording=True, auto_submit=True, away_limit=False)
    assert integrity.away_limit_reached(LIMIT * 10, controls=controls, platform=DESKTOP) is False


def test_verdict_for_is_unchanged_for_callers_that_do_not_pass_seconds():
    """The keyword has a default so the strikes-only ladder cannot move under
    anybody who has not asked for the budget."""
    controls = integrity.Controls(recording=True, auto_submit=True, away_limit=True)
    assert integrity.verdict_for(1, controls=controls, platform=DESKTOP) == integrity.VERDICT_WARN


def test_under_the_budget_nothing_happens(signed_in, lab, db):
    _with_away_limit(db, lab)
    r = _depart(signed_in, lab, seconds=LIMIT - 10)

    body = r.get_json()
    assert body["verdict"] == integrity.VERDICT_WARN, "one strike, and that is all"
    assert body["submitted"] is False
    assert body["away_seconds_used"] >= LIMIT - 10
    db.session.refresh(lab)
    assert lab.status == "in_progress"


def test_one_long_absence_spends_the_budget(signed_in, lab, db):
    """The case this exists for: one trip, one strike, and under the old rule
    two strikes still in hand."""
    _with_away_limit(db, lab)
    r = _depart(signed_in, lab, seconds=LIMIT)

    body = r.get_json()
    assert body["verdict"] == integrity.VERDICT_SUBMITTED
    assert body["reason"] == integrity.REASON_AWAY_TIME
    assert body["submitted"] is True
    assert body["strikes"] == 1, "submitted on time, not on strikes"

    db.session.refresh(lab)
    assert lab.status == "submitted"
    assert lab.submitted_via == integrity.SUBMITTED_ON_INTEGRITY


def test_short_trips_add_up(signed_in, lab, db):
    """A total, not a per-departure cap: leaving for half the budget twice is
    the dodge a per-trip limit would have allowed."""
    _with_away_limit(db, lab)
    first = _depart(signed_in, lab, seconds=LIMIT // 2).get_json()
    assert first["submitted"] is False

    second = _depart(signed_in, lab, seconds=LIMIT // 2 + 5).get_json()
    assert second["submitted"] is True
    assert second["reason"] == integrity.REASON_AWAY_TIME
    assert second["strikes"] == 2, "the strike ladder alone would not have submitted yet"


def test_blips_never_add_up_however_many(signed_in, lab, db):
    """Only COUNTED departures spend the budget. Uncounted rows long enough to
    exhaust it several times over are planted directly, because the property
    is the filter, not the two-second rule that normally produces them."""
    _with_away_limit(db, lab)
    now = utcnow()
    for i in range(4):
        db.session.add(SessionIntegrityEvent(
            session_id=lab.id, tenant_id=lab.tenant_id, kind=FOCUS,
            started_at=now - timedelta(seconds=1000 + i * 200),
            ended_at=now - timedelta(seconds=900 + i * 200),
            counted=False, client_platform=DESKTOP))
    db.session.commit()
    assert integrity_log.counted_away_seconds(lab) == 0

    r = _depart(signed_in, lab, seconds=5)
    assert r.get_json()["submitted"] is False


@pytest.mark.parametrize("platform", [MOBILE, None])
def test_a_phone_or_an_unknown_device_is_never_submitted_on_time(signed_in, lab, db, platform):
    _with_away_limit(db, lab)
    r = _depart(signed_in, lab, seconds=LIMIT * 3, platform=platform)

    assert r.get_json()["submitted"] is False
    db.session.refresh(lab)
    assert lab.status == "in_progress"


def test_recording_without_auto_submit_never_submits(signed_in, lab, db):
    lab.integrity_auto_submit = False
    lab.integrity_away_limit = False  # the CHECK would refuse anything else
    db.session.commit()

    r = _depart(signed_in, lab, seconds=LIMIT * 3)
    assert r.get_json()["submitted"] is False
    db.session.refresh(lab)
    assert lab.status == "in_progress"


def test_without_the_switch_the_ladder_is_exactly_as_before(signed_in, lab, db):
    """Auto-submit on, budget off: a fifteen-minute absence is one strike."""
    assert lab.integrity_away_limit is False
    r = _depart(signed_in, lab, seconds=LIMIT * 3)

    body = r.get_json()
    assert body["verdict"] == integrity.VERDICT_WARN
    assert body["submitted"] is False


def test_an_open_departure_adds_nothing_until_it_closes(signed_in, lab, db):
    """Its length is not a fact until the student is back -- and the server
    could not act on it before then anyway, because it hears nothing."""
    _with_away_limit(db, lab)
    signed_in.post(f"/api/student/sessions/{lab.id}/integrity",
                   json={"state": "away", "kind": FOCUS, "platform": DESKTOP})
    event = SessionIntegrityEvent.query.filter_by(session_id=lab.id).one()
    event.started_at = utcnow() - timedelta(seconds=LIMIT * 3)
    db.session.commit()

    assert integrity_log.counted_away_seconds(lab) == 0
    # A second away edge for the same departure is absorbed, and still decides nothing.
    r = signed_in.post(f"/api/student/sessions/{lab.id}/integrity",
                       json={"state": "away", "kind": FOCUS, "platform": DESKTOP})
    assert r.get_json()["submitted"] is False
    db.session.refresh(lab)
    assert lab.status == "in_progress"


def test_strikes_win_a_tie_on_the_reason(signed_in, lab, db):
    """The third departure also spends the budget. The student is told the
    rule they were warned about twice, not a new one at the last moment."""
    _with_away_limit(db, lab)
    _depart(signed_in, lab, seconds=5)
    _depart(signed_in, lab, seconds=5)
    r = _depart(signed_in, lab, seconds=LIMIT)

    body = r.get_json()
    assert body["submitted"] is True
    assert body["reason"] == integrity.REASON_STRIKES


def test_the_record_says_which_rule_took_the_session(signed_in, lab, db):
    """"Submitted by proctoring" has two possible answers now, and an appeal
    will ask which."""
    from server.models import AuditLog

    _with_away_limit(db, lab)
    _depart(signed_in, lab, seconds=LIMIT)

    row = AuditLog.query.filter_by(action="lab.submitted.proctoring",
                                   target_id=str(lab.id)).one()
    assert row.meta["reason"] == integrity.REASON_AWAY_TIME
    assert row.meta["away_seconds"] >= LIMIT


def test_switching_the_case_on_does_not_reach_a_running_session(signed_in, lab, db):
    """The freeze, for the third switch as for the other two."""
    assert lab.integrity_away_limit is False
    lab.assignment.integrity_away_limit = True
    db.session.commit()

    r = _depart(signed_in, lab, seconds=LIMIT * 3)
    assert r.get_json()["submitted"] is False


def test_a_fresh_start_freezes_the_budget_from_the_case(client, lab, db):
    lab.assignment.integrity_away_limit = True
    db.session.commit()

    fresh = _open_lab_once(client, db, lab)
    assert fresh.integrity_away_limit is True


def test_a_reload_resumes_the_budget_from_the_server(signed_in, lab, db):
    _with_away_limit(db, lab)
    _depart(signed_in, lab, seconds=120)

    state = integrity_log.state_for(lab)
    assert state["away_limit"] is True
    assert state["away_seconds_used"] >= 120
    assert state["max_away_seconds"] == LIMIT


# ------------------------------------------------------- the position draft

def test_the_position_draft_survives_a_lost_session(signed_in, lab, db):
    """It was component state, so the sweep, a closed tab and a third strike
    each threw away a half-written position in silence."""
    signed_in.put(f"/api/student/sessions/{lab.id}/position-draft",
                  json={"text": "I would fund the network, but I am still weighing"})

    for _ in range(3):
        _depart(signed_in, lab)

    db.session.refresh(lab)
    assert lab.status == "submitted"
    assert "still weighing" in lab.position_draft


def test_committing_a_position_clears_the_draft(signed_in, lab, db):
    signed_in.put(f"/api/student/sessions/{lab.id}/position-draft", json={"text": "half a thought"})
    signed_in.post(f"/api/student/sessions/{lab.id}/positions",
                   json={"text": "Fund the charging network first."})

    db.session.refresh(lab)
    assert lab.position_draft is None


def test_saving_a_draft_on_a_locked_session_is_not_an_error(signed_in, lab):
    """A flush racing a submit must not make the lab say "Not saved" about work
    that is already safely part of a submitted session."""
    signed_in.post(f"/api/student/sessions/{lab.id}/submit")
    r = signed_in.put(f"/api/student/sessions/{lab.id}/position-draft", json={"text": "late"})
    assert r.status_code == 200
    assert r.get_json() == {"saved": False, "locked": True}


# ------------------------------------------------------- the teacher's read

def test_a_clean_cohort_produces_no_rows_at_all(lab):
    """A column of "0 times" reads as a suspicion list with everyone on it."""
    payload = integrity_log.report_payload(lab.assignment)
    assert payload["students"] == []
    assert payload["recording"] is True


def test_the_report_is_worst_first(signed_in, lab, db):
    _depart(signed_in, lab, seconds=120)
    row = integrity_log.report_payload(lab.assignment)["students"][0]

    assert row["session_id"] == lab.id
    assert row["away_count"] == 1
    assert row["away_seconds"] >= 120
    assert row["auto_submitted"] is False
    assert row["events"][0]["kind"] == FOCUS


def test_a_taken_session_says_so_on_the_teachers_row(signed_in, lab):
    for _ in range(3):
        _depart(signed_in, lab)

    row = integrity_log.report_payload(lab.assignment)["students"][0]
    assert row["auto_submitted"] is True
    assert row["strikes"] == 3
