"""Publishing a reading, overriding one, and what a student sees of their own.

Three rules live here rather than in the UI, because each is something the
product would be damaged by getting wrong in one place and right in another.

**The publish gate is a server rule.** A student cannot read their report
before a teacher publishes it, whatever any client asks for. The database
already refuses a published session with no evaluation
(``ck_sessions_published_implies_evaluated``); this refuses the reverse
direction -- reading one that has not been published.

**An override keeps the original.** Always both values. The design shows the
teacher "Overridden by you · AI reading was 3", which only works if the
original survives, and at an appeal "what did the model say before the teacher
changed it" has to have an answer.

**A student sees the reasoning, not the numbers.** Decided deliberately: the
narrative, the position movement, where the guardrails held, and the quotes
from their own words -- but not the five 1-5 scores. The reading is formative
by design, and a 2 out of 5 on a student's screen is read as a mark whatever
the label above it says. The teacher sees everything.
"""
from __future__ import annotations

from flask import jsonify, request

from server.audit import audit
from server.auth.guards import faculty_required, requires_permission, student_required
from server.auth.session import current_user
from server.evaluation.cohort import bands_for, effective_scores
from server.models import (
    EVAL_DIMENSIONS,
    SESSION_EVALUATED,
    SESSION_PUBLISHED,
    Evaluation,
    EvaluationOverride,
    Position,
    Session,
    Turn,
    db,
    utcnow,
)
from server.reports.routes import reports_bp
from server.student_portal.routes import student_bp
from server.tenancy import load_tenant_scoped


@reports_bp.post("/sessions/<int:session_id>/publish")
@faculty_required
@requires_permission("evaluation:publish")
def publish(session_id: int):
    """Release one reading to the student it is about."""
    session = load_tenant_scoped(Session, session_id)
    if session is None:
        return jsonify(error="not_found"), 404
    if session.status == SESSION_PUBLISHED:
        return jsonify(session=session.to_dict()), 200
    if session.status != SESSION_EVALUATED:
        return jsonify(
            error="not_evaluated",
            message="This session has not been read yet. Publishing it would show the student an empty report.",
        ), 409

    session.status = SESSION_PUBLISHED
    session.published_at = utcnow()
    audit("evaluation.published", target_type="session", target_id=session.id,
          tenant_id=session.tenant_id)
    db.session.commit()
    return jsonify(session=session.to_dict())


@reports_bp.post("/sessions/<int:session_id>/overrides")
@faculty_required
@requires_permission("evaluation:override")
def set_override(session_id: int):
    """Override one dimension, keeping what the model said beside it."""
    session = load_tenant_scoped(Session, session_id)
    if session is None:
        return jsonify(error="not_found"), 404

    evaluation = Evaluation.query.filter_by(session_id=session.id).first()
    if evaluation is None:
        return jsonify(error="not_evaluated"), 409

    body = request.get_json(silent=True) or {}
    dimension = str(body.get("dimension") or "")
    if dimension not in EVAL_DIMENSIONS:
        return jsonify(error="bad_dimension", message=f"Not a dimension: {dimension!r}."), 422

    value = body.get("value")
    if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 5:
        return jsonify(error="bad_value", message="A score is a whole number from 1 to 5."), 422

    existing = EvaluationOverride.query.filter_by(
        evaluation_id=evaluation.id, dimension=dimension).first()
    if existing is None:
        existing = EvaluationOverride(
            tenant_id=session.tenant_id, evaluation_id=evaluation.id, dimension=dimension,
            # The model's reading, captured once. A second override must not
            # overwrite this with the first override's value, or the original
            # is lost after two edits.
            original_value=getattr(evaluation, dimension),
        )
        db.session.add(existing)
    existing.override_value = value
    existing.reason = (body.get("reason") or "").strip() or None
    existing.overridden_by_user_id = current_user().id

    audit("evaluation.overridden", target_type="session", target_id=session.id,
          tenant_id=session.tenant_id,
          meta={"dimension": dimension, "original": existing.original_value,
                "override": value})
    db.session.commit()
    return jsonify(override=existing.to_dict())


@reports_bp.delete("/sessions/<int:session_id>/overrides/<dimension>")
@faculty_required
@requires_permission("evaluation:override")
def clear_override(session_id: int, dimension: str):
    """Withdraw an override and fall back to the model's reading.

    The override row is removed rather than zeroed: an override that is not in
    force should not appear on the report as one.
    """
    session = load_tenant_scoped(Session, session_id)
    if session is None:
        return jsonify(error="not_found"), 404
    evaluation = Evaluation.query.filter_by(session_id=session.id).first()
    if evaluation is None:
        return jsonify(error="not_evaluated"), 409

    override = EvaluationOverride.query.filter_by(
        evaluation_id=evaluation.id, dimension=dimension).first()
    if override is None:
        return jsonify(error="not_found"), 404

    db.session.delete(override)
    audit("evaluation.override_cleared", target_type="session", target_id=session.id,
          tenant_id=session.tenant_id,
          meta={"dimension": dimension, "was": override.override_value})
    db.session.commit()
    return jsonify(cleared=dimension)


@student_bp.get("/sessions/<int:session_id>/report")
@student_required
@requires_permission("session:own")
def my_report(session_id: int):
    """What a student sees of their own reading, once it is published.

    On the student blueprint, under ``/api/student/``, not on the reports
    blueprint beside the teacher's view of the same session. That prefix is
    what ``tests/test_role_separation.py`` uses to tell the two surfaces apart
    when it drives every faculty route with a student session, and a student
    endpoint hiding among the faculty ones would either fail that test or, far
    worse, teach somebody to loosen it.

    Scoped to the student themselves, not merely to the tenant: a student
    asking for a classmate's session gets a 404, the same answer they get for
    one that does not exist, so the response never confirms it is there.
    """
    session = load_tenant_scoped(Session, session_id)
    if session is None or session.student_user_id != current_user().id:
        return jsonify(error="not_found"), 404

    if session.status != SESSION_PUBLISHED:
        # Not an error, and deliberately not a 403: there is nothing wrong with
        # asking, and the student should be told what they are waiting for.
        return jsonify(
            published=False,
            session=session.to_dict(),
            message="Your tutor has not released feedback for this session yet.",
        )

    evaluation = Evaluation.query.filter_by(session_id=session.id).first()
    positions = [p.to_dict() for p in session.positions.order_by(Position.version)]

    turns = list(session.turns.order_by(Turn.ordinal))
    by_ordinal = {t.ordinal: t for t in turns}
    holds = []
    for t in turns:
        if t.role != "copilot" or not t.rails or not (t.move or "").startswith("declined"):
            continue
        asked = by_ordinal.get(t.ordinal - 1)
        holds.append({
            "turn": t.ordinal,
            "student_asked": asked.content if asked and asked.role == "student" else None,
            "copilot_did": t.content,
        })

    return jsonify(
        published=True,
        session=session.to_dict(),
        assignment=session.assignment.to_dict(),
        positions=positions,
        guardrails_held=holds,
        # The reasoning, not the numbers. There is no "scores" key here on
        # purpose, so no client can render one.
        feedback={
            "overall_note": evaluation.overall_note if evaluation else None,
            "position_movement": evaluation.position_movement if evaluation else None,
            "justifications": (evaluation.justifications or {}) if evaluation else {},
            "student_authored_fraction": (
                evaluation.student_authored_fraction if evaluation else None),
        } if evaluation else None,
        formative=True,
    )


@reports_bp.get("/sessions/<int:session_id>/cohort-band")
@faculty_required
@requires_permission("report:view")
def cohort_band(session_id: int):
    """Where this student sits against their cohort, or why that cannot be said."""
    session = load_tenant_scoped(Session, session_id)
    if session is None:
        return jsonify(error="not_found"), 404
    evaluation = Evaluation.query.filter_by(session_id=session.id).first()
    if evaluation is None:
        return jsonify(error="not_evaluated"), 409
    return jsonify(**bands_for(evaluation), scores=effective_scores(evaluation))
