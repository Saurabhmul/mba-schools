"""The student surface. Two screens and no more.

The Build Brief is explicit that there is **no student dashboard in v1**:
"Students get a plain list of their assignments. No weakest-topics view, no
progress cards." The design file agrees -- the student rail has exactly two
items, My Assignments and Settings.

Everything here is guarded by ``student_required``, which refuses a faculty
session as firmly as the faculty guards refuse a student one. A module leader
must not be able to drive a student's session: the transcript is the record of
assessment, and a turn written by faculty under the student's id would corrupt
it silently. Faculty see the lab through Preview, which creates no session.
"""
from __future__ import annotations

from io import BytesIO

from flask import Blueprint, jsonify, request, send_file

from server.auth.guards import student_required
from server.auth.session import current_user
from server.lab import integrity_log, submission
from server.models import (
    Assignment,
    CohortMember,
    Document,
    DocumentBlock,
    Position,
    Session,
    Turn,
    db,
    iso_utc,
    utcnow,
)
from server.security_headers import allow_same_origin_framing
from server.storage import download_case

student_bp = Blueprint("student_portal", __name__, url_prefix="/api/student")


def _window_state(assignment, now):
    """Derived, with ``now`` always an argument. There is no scheduler."""
    if assignment.status != "published":
        return "draft"
    if assignment.opens_at and now < assignment.opens_at:
        return "not_open"
    if assignment.closes_at and now >= assignment.closes_at:
        return "closed"
    return "open"


@student_bp.get("/assignments")
@student_required
def my_assignments():
    """A plain list. Nothing aggregated, nothing scored."""
    user = current_user()
    now = utcnow()

    cohort_ids = [m.cohort_id for m in CohortMember.query.filter_by(user_id=user.id)]
    assignments = []
    if cohort_ids:
        assignments = (
            Assignment.query
            .filter(Assignment.tenant_id == user.tenant_id,
                    Assignment.cohort_id.in_(cohort_ids),
                    Assignment.status == "published")
            .order_by(Assignment.closes_at.asc().nullslast()).all()
        )

    sessions = {s.assignment_id: s for s in
                Session.query.filter(Session.student_user_id == user.id)}

    out = []
    for a in assignments:
        sess = sessions.get(a.id)
        questions = [aq.case_question for aq in a.questions]
        adict = a.to_dict()
        out.append({
            "assignment": {
                "id": a.id, "title": a.title,
                "opens_at": adict["opens_at"], "closes_at": adict["closes_at"],
                "time_limit_minutes": a.time_limit_minutes,
            },
            "case": {"title": a.case.title} if a.case else None,
            "questions": [q.to_dict() for q in questions],
            "window_state": _window_state(a, now),
            # ``submitted_at`` separates "waiting on a result" from "never sat",
            # and ``published_at`` dates the result the student can now read.
            "session": {"id": sess.id, "status": sess.status,
                        "submitted_at": iso_utc(sess.submitted_at),
                        "published_at": iso_utc(sess.published_at)} if sess else None,
            # The one place a student is told their result is not visible yet.
            # Published is the only status that reveals anything.
            "result_available": bool(sess and sess.status == "published"),
        })
    return jsonify(assignments=out)


@student_bp.get("/sessions/<int:session_id>")
@student_required
def get_session(session_id: int):
    """Everything the three-pane lab renders.

    **Deliberately excludes every metadata column.** ``Turn.to_dict`` omits the
    ###META line, the rails that shaped a reply, the validator verdicts and the
    teacher-facing note. A student sees a refusal as an ordinary reply with a
    quiet marker beneath it -- which is the design's "seal" treatment, and the
    reason a blocked attempt reads as the product working rather than an error.
    """
    user = current_user()
    sess = Session.query.filter_by(id=session_id, student_user_id=user.id).first()
    if sess is None:
        # Not 403: another student's session id must be indistinguishable from
        # one that does not exist.
        return jsonify(error="not_found"), 404

    assignment = sess.assignment
    questions = [aq.case_question for aq in assignment.questions]
    doc = Document.query.filter_by(session_id=sess.id).first()

    return jsonify(
        session=sess.to_dict(),
        assignment={"id": assignment.id, "title": assignment.title,
                    "closes_at": assignment.to_dict()["closes_at"],
                    "time_limit_minutes": assignment.time_limit_minutes},
        case={"id": assignment.case_id, "title": assignment.case.title,
              "original_filename": assignment.case.original_filename},
        questions=[q.to_dict() for q in questions],
        # The rails this session is running under, which the student can see at
        # all times. The Build Brief: "They should know the rules they are
        # working under."
        rails=sess.guardrail_config.to_config_dict(),
        transcript=[t.to_dict() for t in sess.turns.order_by(Turn.ordinal)],
        positions=[p.to_dict() for p in sess.positions.order_by(Position.version)],
        # The position they were part-way through writing, so a reload or a
        # resumed session does not lose it.
        position_draft=sess.position_draft or "",
        document={"blocks": [b.to_dict() for b in doc.blocks.order_by(DocumentBlock.ordinal)]}
        if doc else {"blocks": []},
        # Stated plainly before the student starts, per the modules document:
        # "Students are told the session is recorded."
        recorded=True,
        # What the lab needs to arm itself, and the rung to resume at.
        proctoring=integrity_log.state_for(sess),
    )


@student_bp.get("/sessions/<int:session_id>/case-file")
@student_required
def session_case_file(session_id: int):
    """The case document for a session the student owns, streamed.

    The lab frames this in the browser's own PDF viewer, because **the student
    reads the original** -- the same reason extraction never tries to rebuild
    layout. It cannot be the faculty route (``/api/cases/<id>/file``): that one
    is ``faculty_required`` by design, and pointing a student pane at it was a
    403 dressed up as a broken viewer.

    Authorisation is the session, not the case. A student may read exactly the
    case their own session is on, which also carries tenancy: the session is
    theirs, the assignment is the session's, the case is the assignment's.
    """
    user = current_user()
    sess = Session.query.filter_by(id=session_id, student_user_id=user.id).first()
    if sess is None:
        # As in get_session: another student's session id must be
        # indistinguishable from one that does not exist.
        return jsonify(error="not_found"), 404

    case = sess.assignment.case
    try:
        blob = download_case(wrapped_dek=case.tenant.dek_wrapped, storage_key=case.storage_key)
    except Exception:  # noqa: BLE001
        return jsonify(error="unavailable",
                       message="The case could not be loaded. Try again."), 503

    mimetype = ("application/pdf" if case.source_format == "pdf"
                else "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    return allow_same_origin_framing(
        send_file(BytesIO(blob), mimetype=mimetype, download_name=case.original_filename))


@student_bp.post("/assignments/<int:assignment_id>/session")
@student_required
def start_session(assignment_id: int):
    """Open a session, or return the one already open.

    **This is where the rail configuration is frozen.** The session records the
    config it began under, and nothing afterwards changes it: if the module
    leader edits a rail mid-window, this student keeps what they started with.

    Lifecycle only -- no model is called. The conversation runtime is Phase 3.
    """
    user = current_user()
    now = utcnow()

    assignment = Assignment.query.filter_by(
        id=assignment_id, tenant_id=user.tenant_id, status="published").first()
    if assignment is None:
        return jsonify(error="not_found"), 404

    in_cohort = CohortMember.query.filter_by(
        cohort_id=assignment.cohort_id, user_id=user.id).first()
    if not in_cohort:
        return jsonify(error="not_found"), 404

    state = _window_state(assignment, now)
    if state != "open":
        return jsonify(error="window_" + state,
                       message="This lab is not open." if state == "not_open"
                       else "This lab has closed."), 409

    sess = Session.query.filter_by(assignment_id=assignment.id, student_user_id=user.id).first()
    if sess is None:
        sess = Session(tenant_id=user.tenant_id, assignment_id=assignment.id,
                       student_user_id=user.id,
                       guardrail_config_id=assignment.guardrail_config_id)
        db.session.add(sess)

    # The clock, the audit row and the exam-conditions freeze all live in
    # ``submission.begin``, which the turn runtime calls too -- a session that
    # is somehow taken straight into the runtime must not end up unarmed. It
    # flushes first, because a session added a moment ago has no status yet.
    platform = (request.get_json(silent=True) or {}).get("platform")
    submission.begin(sess, platform=platform, now=now)
    return jsonify(session=sess.to_dict())
