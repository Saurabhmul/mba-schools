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

from flask import Blueprint, jsonify

from server.audit import audit
from server.auth.guards import student_required
from server.auth.session import current_user
from server.models import (
    Assignment,
    CohortMember,
    Document,
    DocumentBlock,
    Position,
    Session,
    Turn,
    db,
    utcnow,
)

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
        question = a.questions[0].case_question if a.questions else None
        out.append({
            "assignment": {
                "id": a.id, "title": a.title,
                "opens_at": a.to_dict()["opens_at"], "closes_at": a.to_dict()["closes_at"],
                "time_limit_minutes": a.time_limit_minutes,
            },
            "case": {"title": a.case.title} if a.case else None,
            "question": question.to_dict() if question else None,
            "window_state": _window_state(a, now),
            "session": {"id": sess.id, "status": sess.status} if sess else None,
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
    question = assignment.questions[0].case_question if assignment.questions else None
    doc = Document.query.filter_by(session_id=sess.id).first()

    return jsonify(
        session=sess.to_dict(),
        assignment={"id": assignment.id, "title": assignment.title,
                    "closes_at": assignment.to_dict()["closes_at"],
                    "time_limit_minutes": assignment.time_limit_minutes},
        case={"id": assignment.case_id, "title": assignment.case.title,
              "original_filename": assignment.case.original_filename},
        question=question.to_dict() if question else None,
        # The rails this session is running under, which the student can see at
        # all times. The Build Brief: "They should know the rules they are
        # working under."
        rails=sess.guardrail_config.to_config_dict(),
        transcript=[t.to_dict() for t in sess.turns.order_by(Turn.ordinal)],
        positions=[p.to_dict() for p in sess.positions.order_by(Position.version)],
        document={"blocks": [b.to_dict() for b in doc.blocks.order_by(DocumentBlock.ordinal)]}
        if doc else {"blocks": []},
        # Stated plainly before the student starts, per the modules document:
        # "Students are told the session is recorded."
        recorded=True,
    )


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

    if sess.status == "not_started":
        sess.status = "in_progress"
        sess.started_at = now
        # The clock is the server's: stamped once, never moved, and re-read on
        # every save. min(started + limit, closes_at) -- so a time limit cannot
        # extend a session past the window it belongs to.
        if assignment.time_limit_minutes:
            from datetime import timedelta
            by_limit = now + timedelta(minutes=assignment.time_limit_minutes)
            sess.deadline_at = min(by_limit, assignment.closes_at) if assignment.closes_at else by_limit
        else:
            sess.deadline_at = assignment.closes_at
        audit("session.start", target_type="session", target_id=sess.id,
              actor_kind="user", actor_user_id=user.id, tenant_id=user.tenant_id)

    db.session.commit()
    return jsonify(session=sess.to_dict())
