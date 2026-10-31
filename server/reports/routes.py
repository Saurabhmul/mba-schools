"""Evaluations and reports.

Read-only in Phase 1B. Generating an evaluation, the publish gate and the
teacher override are Phase 4; these are the screens that will read them, built
against the real model with seeded rows.

Two rules are enforced here rather than left to the UI, because both are things
the product would be damaged by getting wrong:

**Never fabricate a cohort view.** Below ``COHORT_MIN_SESSIONS`` the aggregate
is not computed at all and the response says why. From the brief: "A cohort page
filled with plausible-looking invented numbers destroys faculty trust in
everything else on the screen, and is worse than no page at all."

**The critical-thinking score is formative and must never read as a grade.**
There is no total in any response here, no percentage, and no field named
``mark`` or ``grade``. The five dimensions and their justifying quotes are the
payload; a reader may add them up on screen, and that sum is never authoritative.
"""
from __future__ import annotations

from flask import Blueprint, jsonify
from sqlalchemy import func

from server.auth.guards import faculty_required, requires_permission
from server.models import (
    EVAL_DIMENSIONS,
    Assignment,
    Document,
    DocumentBlock,
    Evaluation,
    Position,
    Session,
    Turn,
    db,
    utcnow,
)
from server.tenancy import load_tenant_scoped, scope_to_tenant

reports_bp = Blueprint("reports", __name__, url_prefix="/api")

# Below this, no aggregate is produced. Five is the number the execution plan
# uses for its own end-to-end check, and it is about the smallest group where a
# median says anything at all.
COHORT_MIN_SESSIONS = 5


@reports_bp.get("/evaluations")
@faculty_required
@requires_permission("evaluation:view")
def list_evaluations():
    """One evaluation per case lab. The index screen."""
    now = utcnow()
    rows = scope_to_tenant(Assignment.query, Assignment).filter(
        Assignment.status == "published").order_by(Assignment.closes_at.desc().nullslast()).all()

    counts = {}
    if rows:
        agg = (
            db.session.query(
                Session.assignment_id,
                func.count(Session.id),
                func.count(Session.submitted_at),
                func.count(Session.evaluated_at),
                func.count(Session.published_at),
            )
            .filter(Session.assignment_id.in_([a.id for a in rows]))
            .group_by(Session.assignment_id).all()
        )
        counts = {a: (t, s, e, p) for a, t, s, e, p in agg}

    out = []
    for a in rows:
        total, submitted, evaluated, published = counts.get(a.id, (0, 0, 0, 0))
        closed = bool(a.closes_at and now >= a.closes_at)
        # The action's prominence encodes the state, as the design does. A lab
        # with no sessions cannot be evaluated, and nothing is evaluated until
        # its window has closed.
        if not submitted:
            state = "not_started"
        elif not closed:
            state = "open"
        elif published:
            state = "published"
        elif evaluated:
            state = "evaluated"
        else:
            state = "awaiting_evaluation"
        out.append({
            "assignment": a.to_dict(),
            "cohort": a.cohort.to_dict() if a.cohort else None,
            "state": state,
            "sessions": {"total": total, "submitted": submitted,
                         "evaluated": evaluated, "published": published},
            "can_evaluate": bool(closed and submitted and not evaluated),
        })
    return jsonify(evaluations=out, min_sessions_for_cohort_view=COHORT_MIN_SESSIONS)


@reports_bp.get("/sessions/<int:session_id>/report")
@faculty_required
@requires_permission("report:view")
def student_report(session_id: int):
    """The per-student report.

    Three things in the order the design puts them: how the position moved,
    where the guardrails held, and the critical-thinking reading.
    """
    sess = load_tenant_scoped(Session, session_id)
    if sess is None:
        return jsonify(error="not_found"), 404

    positions = [p.to_dict() for p in sess.positions.order_by(Position.version)]

    # "Where the guardrails held": the turns where a rail shaped the reply,
    # paired with what the student had asked for. The student saw each of these
    # as an ordinary reply -- which is the point of the "seal" treatment.
    turns = list(sess.turns.order_by(Turn.ordinal))
    by_ordinal = {t.ordinal: t for t in turns}
    holds = []
    for t in turns:
        if t.role != "copilot" or not t.rails:
            continue
        if not (t.move or "").startswith("declined"):
            continue
        asked = by_ordinal.get(t.ordinal - 1)
        holds.append({
            "turn": t.ordinal,
            "rails": t.rails,
            "move": t.move,
            "student_asked": asked.content if asked and asked.role == "student" else None,
            "copilot_did": t.content,
        })

    doc = Document.query.filter_by(session_id=sess.id).first()
    blocks = []
    authored = None
    if doc:
        blocks = [b.to_dict() for b in doc.blocks.order_by(DocumentBlock.ordinal)]
        total_chars = sum(len(b["text"]) for b in blocks)
        if total_chars:
            student_chars = sum(len(b["text"]) for b in blocks
                                if b["author"].startswith("student"))
            authored = round(student_chars / total_chars, 2)

    ev = sess.evaluation
    return jsonify(
        session=sess.to_dict(),
        student={"id": sess.student.id, "name": sess.student.name, "email": sess.student.email},
        assignment=sess.assignment.to_dict(),
        # The rails the session actually ran under, not the assignment's current
        # ones. This is the whole reason the version is frozen on the session.
        guardrail_config=sess.guardrail_config.to_config_dict(),
        positions=positions,
        guardrails_held=holds,
        transcript=[t.to_teacher_dict() for t in turns],
        document={"blocks": blocks, "student_authored_fraction": authored},
        evaluation=ev.to_dict() if ev else None,
        overrides=[o.to_dict() for o in (ev.overrides if ev else [])],
        # Stated in the payload, not only in the UI, so no client can present
        # this as anything else.
        formative=True,
    )


@reports_bp.get("/assignments/<int:assignment_id>/cohort-report")
@faculty_required
@requires_permission("report:view")
def cohort_report(assignment_id: int):
    """The cohort aggregate, or an honest refusal to invent one."""
    assignment = load_tenant_scoped(Assignment, assignment_id)
    if assignment is None:
        return jsonify(error="not_found"), 404

    evaluated = (
        db.session.query(Evaluation)
        .join(Session, Session.id == Evaluation.session_id)
        .filter(Session.assignment_id == assignment.id).all()
    )
    total_sessions = assignment.sessions.count()

    if len(evaluated) < COHORT_MIN_SESSIONS:
        # Deliberately no partial numbers, not even a mean of two. See the
        # module docstring.
        return jsonify(
            assignment=assignment.to_dict(),
            sufficient=False,
            evaluated_count=len(evaluated),
            total_sessions=total_sessions,
            minimum=COHORT_MIN_SESSIONS,
            message=(
                f"{len(evaluated)} of {total_sessions} sessions have been evaluated. "
                f"A cohort view needs at least {COHORT_MIN_SESSIONS} before the numbers "
                "mean anything."
            ),
        )

    # Worst-first, which is how acharya-ai's batch analysis ranks and how the
    # design reads: the weakest dimension at the top, because that is the one
    # worth teaching into.
    dimensions = []
    for d in EVAL_DIMENSIONS:
        scores = [getattr(e, d) for e in evaluated if getattr(e, d) is not None]
        if not scores:
            dimensions.append({"dimension": d, "assessable": False, "n": 0})
            continue
        ordered = sorted(scores)
        mid = len(ordered) // 2
        median = ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2
        dimensions.append({
            "dimension": d, "assessable": True, "n": len(scores),
            "mean": round(sum(scores) / len(scores), 2),
            "median": median,
            "distribution": {str(v): scores.count(v) for v in range(1, 6)},
        })
    dimensions.sort(key=lambda x: (x["assessable"], x.get("mean", 99)))

    return jsonify(
        assignment=assignment.to_dict(),
        sufficient=True,
        evaluated_count=len(evaluated),
        total_sessions=total_sessions,
        dimensions=dimensions,
        formative=True,
    )
