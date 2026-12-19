"""The faculty case-lab surface: the lab list, and the console's reads.

Phase 1B builds the screens and saves what they collect. **Nothing here calls a
model.** Case upload, parsing, the vision pass and the prompt compiler are
Phase 2; the guardrail screen writes a versioned config object and does nothing
else with it, exactly as the execution plan specifies.

Every query goes through ``scope_to_tenant``, and every single-row fetch through
``load_tenant_scoped``, which returns None so the caller can 404. A 403 on
another university's case id would confirm that the case exists.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from flask import Blueprint, jsonify, request
from sqlalchemy import func

from server.audit import audit
from server.auth.guards import faculty_required, requires_permission
from server.auth.session import current_user
from server.guardrails import RailConfig, experience_lines
from server.lab import integrity
from server.models import (
    Assignment,
    AssignmentQuestion,
    Case,
    CaseExhibit,
    CaseQuestion,
    Cohort,
    GuardrailConfig,
    Session,
    Tenant,
    db,
    utcnow,
)
from server.tenancy import current_tenant_id_or_403, load_tenant_scoped, scope_to_tenant

labs_bp = Blueprint("labs", __name__, url_prefix="/api/labs")


def _window_state(assignment, now=None):
    """Derived, never stored. ``now`` is always an argument.

    Copied from acharya-ai's online tests: "There is no scheduler.
    scheduled / live / completed are derived." Two consequences worth having --
    there is no cron to go wrong, and every window-boundary test is a pure
    function call rather than a clock mock.
    """
    now = now or utcnow()
    if assignment.status != "published":
        return "draft"
    if assignment.opens_at and now < assignment.opens_at:
        return "scheduled"
    if assignment.closes_at and now >= assignment.closes_at:
        return "closed"
    return "open"


def _lab_row(assignment, counts, now):
    cohort = assignment.cohort
    total, submitted = counts.get(assignment.id, (0, 0))
    config = assignment.guardrail_config
    return {
        **assignment.to_dict(),
        "window_state": _window_state(assignment, now),
        "case": {"id": assignment.case_id,
                 "title": assignment.case.title if assignment.case else None},
        "cohort": {"id": cohort.id, "name": cohort.name, "programme": cohort.programme}
        if cohort else None,
        "sessions": {"total": total, "submitted": submitted},
        # "6 of 6 set" in the design. The three locked rails are not counted:
        # they are not set by anyone.
        "rails_set": 7,
        "challenge_strength": config.challenge_strength if config else None,
        "drafting": config.drafting if config else None,
    }


EXAM_KEYS = ("integrity_recording", "integrity_auto_submit", "integrity_away_limit")


def _exam_conditions(body: dict, current: tuple[bool, bool, bool]) -> tuple[bool, bool, bool]:
    """The two switches, read as one.

    Auto-submit counts the departures recording produces, so it cannot be on
    without it. Enforced here, again by a CHECK on both tables, and asserted a
    third time in ``integrity.controls_for`` -- a teacher whose UI sends an
    impossible pair gets the safe reading rather than an error.

    ``current`` is what an absent key means, and it is the whole reason this
    takes an argument. Reading a missing key as False made two things wrong: a
    new lab could not inherit the school's default, and a PATCH carrying only
    one of the pair silently cleared the other.
    """
    recording = bool(body.get("integrity_recording", current[0]))
    auto = recording and bool(body.get("integrity_auto_submit", current[1]))
    away = auto and bool(body.get("integrity_away_limit", current[2]))
    return recording, auto, away


def _session_counts(assignment_ids):
    """Totals per assignment, in one query rather than one per row."""
    if not assignment_ids:
        return {}
    rows = (
        db.session.query(
            Session.assignment_id,
            func.count(Session.id),
            func.count(Session.submitted_at),
        )
        .filter(Session.assignment_id.in_(assignment_ids))
        .group_by(Session.assignment_id)
        .all()
    )
    return {aid: (total, submitted) for aid, total, submitted in rows}


@labs_bp.get("")
@faculty_required
@requires_permission("assignment:view")
def list_labs():
    """Every lab the school has set."""
    now = utcnow()
    q = scope_to_tenant(Assignment.query, Assignment)

    status = (request.args.get("status") or "").strip()
    if status in ("draft", "published"):
        q = q.filter(Assignment.status == status)
    cohort_id = request.args.get("cohort_id", type=int)
    if cohort_id:
        q = q.filter(Assignment.cohort_id == cohort_id)
    search = (request.args.get("q") or "").strip()
    if search:
        q = q.filter(Assignment.title.ilike(f"%{search}%"))

    # Most recently touched first: the lab list is a worklist, and the row a
    # teacher just edited is the one they come back for.
    rows = q.order_by(Assignment.updated_at.desc()).all()
    counts = _session_counts([a.id for a in rows])
    labs = [_lab_row(a, counts, now) for a in rows]

    # The three KPI tiles from the design. The third one is the retention policy
    # made visible, which is deliberate: it is the only place a teacher sees
    # that cases expire before one does.
    tenant_id = current_tenant_id_or_403()
    awaiting = (
        db.session.query(func.count(Session.id))
        .filter(Session.tenant_id == tenant_id, Session.status == "submitted")
        .scalar()
    )
    due_soon = (
        db.session.query(func.count(Case.id))
        .filter(Case.tenant_id == tenant_id,
                Case.retention_until.isnot(None),
                Case.retention_until <= now + timedelta(days=30))
        .scalar()
    )
    return jsonify(
        labs=labs,
        kpis={"labs_this_term": len(rows),
              "sessions_awaiting_evaluation": awaiting or 0,
              "cases_due_for_deletion_in_30_days": due_soon or 0},
    )


@labs_bp.get("/<int:assignment_id>")
@faculty_required
@requires_permission("assignment:view")
def get_lab(assignment_id: int):
    assignment = load_tenant_scoped(Assignment, assignment_id)
    if assignment is None:
        return jsonify(error="not_found"), 404

    case = assignment.case
    config = assignment.guardrail_config
    chosen = [aq.case_question.to_dict() for aq in assignment.questions]
    return jsonify(
        lab=_lab_row(assignment, _session_counts([assignment.id]), utcnow()),
        case={
            **case.to_dict(),
            "questions": [q.to_dict() for q in case.questions],
            "exhibits": [e.to_dict() for e in
                         CaseExhibit.query.filter_by(case_id=case.id)
                         .order_by(CaseExhibit.ordinal).all()],
        },
        chosen_questions=chosen,
        guardrail_config=config.to_config_dict() if config else None,
    )


@labs_bp.get("/cases")
@faculty_required
@requires_permission("case:view")
def list_cases():
    """The case picker. Tenant-scoped, and there is no browsable catalogue
    beyond it: Teevrix holds no case material and no case crosses a tenant."""
    rows = scope_to_tenant(Case.query, Case).order_by(Case.updated_at.desc()).all()
    return jsonify(cases=[{**c.to_dict(), "question_count": c.questions.count()} for c in rows])


@labs_bp.get("/cases/<int:case_id>")
@faculty_required
@requires_permission("case:view")
def get_case(case_id: int):
    """One case, with its questions and exhibits.

    What the console's question step reads. Separate from the lab detail
    endpoint because a case exists before any lab asks anything of it.
    """
    case = load_tenant_scoped(Case, case_id)
    if case is None:
        return jsonify(error="not_found"), 404
    exhibits = (CaseExhibit.query.filter_by(case_id=case.id)
                .order_by(CaseExhibit.ordinal).all())
    return jsonify(
        case=case.to_dict(),
        questions=[q.to_dict() for q in case.questions],
        exhibits=[e.to_dict() for e in exhibits],
    )


@labs_bp.post("/guardrail-preview")
@faculty_required
@requires_permission("guardrail:view")
def guardrail_preview():
    """"What your students will experience", compiled from the config.

    **Compiled here rather than written in the frontend**, and that is the
    whole point of the endpoint. The modules document's rule is that the
    instructions the copilot is given and everything the teacher is told come
    from the same object by the same function -- "if they ever drift apart, the
    system is lying about its own guardrails".

    Phase 1B generated this panel in JavaScript, which was a second
    implementation of the same logic in a second language. This replaces it.
    Nothing here touches the database.
    """
    body = request.get_json(silent=True) or {}
    try:
        cfg = RailConfig.from_dict(body)
    except (ValueError, TypeError) as exc:
        return jsonify(error="invalid_config", message=str(exc)), 400
    return jsonify(lines=experience_lines(cfg), config=cfg.to_dict())


@labs_bp.post("/<int:assignment_id>/publish")
@faculty_required
@requires_permission("assignment:publish")
def publish_lab(assignment_id: int):
    """Open a lab to its cohort.

    Everything a published lab needs is checked here rather than left to the
    database constraint, so the teacher is told which part is missing instead
    of meeting an integrity error.

    The case must be **confirmed**, not merely parsed: nothing becomes an
    assignment until a person has reviewed what the AI understood.
    """
    assignment = load_tenant_scoped(Assignment, assignment_id)
    if assignment is None:
        return jsonify(error="not_found"), 404

    body = request.get_json(silent=True) or {}
    opens_at = _parse_instant(body.get("opens_at"))
    closes_at = _parse_instant(body.get("closes_at"))
    limit = body.get("time_limit_minutes")
    cohort_id = body.get("cohort_id") or assignment.cohort_id

    missing = []
    if not cohort_id:
        missing.append("a cohort to assign it to")
    if not opens_at or not closes_at:
        missing.append("a window")
    if not assignment.questions:
        missing.append("a question")
    if missing:
        return jsonify(error="incomplete",
                       message="This lab still needs " + ", and ".join(missing) + "."), 400
    if closes_at <= opens_at:
        return jsonify(error="invalid_window",
                       message="The lab has to close after it opens."), 400

    case = assignment.case
    if case.status != "confirmed":
        return jsonify(
            error="case_not_confirmed",
            message="Review the parse first. Nothing becomes a lab until you have confirmed "
                    "what the AI understood of the case.",
        ), 409

    cohort = load_tenant_scoped(Cohort, cohort_id)
    if cohort is None:
        return jsonify(error="not_found", message="That cohort does not exist."), 404

    assignment.cohort_id = cohort.id
    assignment.opens_at = opens_at
    assignment.closes_at = closes_at
    # Null means no limit, which is the default until faculty say otherwise.
    assignment.time_limit_minutes = int(limit) if limit else None
    assignment.status = "published"
    assignment.published_at = utcnow()

    # The case's retention date is now derived from the window that actually
    # exists, replacing the provisional one set at upload. This is the pairing
    # the brief specifies: the tenant's policy and the assignment window.
    case.retention_until = closes_at + timedelta(days=30 * assignment.retention_months)

    audit("assignment.publish", target_type="assignment", target_id=assignment.id,
          meta={"cohort_id": cohort.id, "time_limit_minutes": assignment.time_limit_minutes,
                "retention_until": case.retention_until.isoformat() + "Z"})
    db.session.commit()
    return jsonify(lab=_lab_row(assignment, _session_counts([assignment.id]), utcnow()))


def _parse_instant(raw):
    """An inbound instant must carry enough to be unambiguous.

    Accepts ISO 8601 with or without a Z. Stored naive-UTC, which is the
    convention everywhere here.
    """
    if not raw:
        return None
    text = str(raw).strip().replace("Z", "+00:00")
    try:
        value = datetime.fromisoformat(text)
    except ValueError:
        return None
    if value.tzinfo is not None:
        value = value.astimezone(UTC).replace(tzinfo=None)
    return value


@labs_bp.post("/guardrail-configs")
@faculty_required
@requires_permission("guardrail:manage")
def create_guardrail_config():
    """Save a rail configuration as a NEW version.

    **Never an update.** A config is immutable once a session has started under
    it, so a change writes the next version and in-flight sessions keep the one
    they began with. Without this an evaluation cannot be explained and a grade
    appeal cannot be answered.

    The three locked rails are not accepted from the request at all. They are
    not configurable by any teacher or admin, and silently ignoring an attempt
    would be worse than refusing it -- so a request that tries is a 400.
    """
    tenant_id = current_tenant_id_or_403()
    body = request.get_json(silent=True) or {}

    for locked in ("H1", "H2", "H3", "locked"):
        if locked in body:
            return jsonify(
                error="locked_rail",
                message="H1, H2 and H3 are set by the platform and cannot be configured.",
            ), 400

    if body.get("interaction_mode") not in (None, "text"):
        return jsonify(error="unsupported",
                       message="Voice is not available in this version."), 400

    next_version = (
        db.session.query(func.coalesce(func.max(GuardrailConfig.version), 0))
        .filter(GuardrailConfig.tenant_id == tenant_id).scalar()
    ) + 1

    config = GuardrailConfig(
        tenant_id=tenant_id,
        version=next_version,
        explain_concepts=bool(body.get("explain_concepts", True)),
        case_background=bool(body.get("case_background", True)),
        challenge_strength=body.get("challenge_strength") or "moderate",
        allow_outside_info=bool(body.get("allow_outside_info", False)),
        require_position_first=bool(body.get("require_position_first", True)),
        comment_on_writing=bool(body.get("comment_on_writing", True)),
        drafting=body.get("drafting") or "off",
        interaction_mode="text",
        created_by_user_id=current_user().id,
    )
    db.session.add(config)
    audit("guardrail_config.create", target_type="guardrail_config",
          target_id=next_version, meta={"version": next_version})
    db.session.commit()
    return jsonify(guardrail_config=config.to_config_dict(), id=config.id), 201


def _resolve_questions(question_ids, case_id):
    """The questions a teacher ticked, in the order they sent them.

    Returns ``(questions, None)`` or ``(None, error_response)``. Duplicates are
    dropped rather than rejected -- two rows for one question would violate the
    unique constraint, and the teacher meant to ask it once either way.
    """
    seen, questions = set(), []
    for qid in question_ids:
        if qid in seen:
            continue
        seen.add(qid)
        question = load_tenant_scoped(CaseQuestion, qid)
        if question is None or question.case_id != case_id:
            return None, (jsonify(error="not_found",
                                  message="That question does not exist."), 404)
        questions.append(question)
    if not questions:
        return None, (jsonify(
            error="no_question",
            message="Pick at least one question for your students to answer.",
        ), 400)
    return questions, None


@labs_bp.post("")
@faculty_required
@requires_permission("assignment:manage")
def create_lab():
    """Create or update a draft lab.

    One or more questions per assignment. They are stored in the order the
    teacher ticked them, and that order is what the copilot is briefed on,
    what the student's screen lists and what the assessor reads -- all three
    resolve them through this link table, so they cannot disagree.
    """
    tenant_id = current_tenant_id_or_403()
    body = request.get_json(silent=True) or {}

    case = load_tenant_scoped(Case, body.get("case_id"))
    if case is None:
        return jsonify(error="not_found", message="That case does not exist."), 404
    config = load_tenant_scoped(GuardrailConfig, body.get("guardrail_config_id"))
    if config is None:
        return jsonify(error="not_found", message="That rail configuration does not exist."), 404

    question_ids = body.get("case_question_ids") or []
    questions, bad = _resolve_questions(question_ids, case.id)
    if bad is not None:
        return bad

    cohort = load_tenant_scoped(Cohort, body.get("cohort_id")) if body.get("cohort_id") else None

    assignment = Assignment(
        tenant_id=tenant_id, case_id=case.id,
        cohort_id=cohort.id if cohort else None,
        guardrail_config_id=config.id,
        title=(body.get("title") or case.title)[:300],
        status="draft",
        retention_months=int(body.get("retention_months") or 12),
        created_by_user_id=current_user().id,
    )
    # A new case starts from the school's own default, which the console sends
    # explicitly and an API caller may simply omit. Seeded here, then owned by
    # the lab: changing the school default afterwards never reaches this row.
    school = integrity.defaults_for(db.session.get(Tenant, tenant_id))
    (assignment.integrity_recording, assignment.integrity_auto_submit,
     assignment.integrity_away_limit) = _exam_conditions(
        body, (school.recording, school.auto_submit, school.away_limit))
    db.session.add(assignment)
    db.session.flush()
    for ordinal, question in enumerate(questions):
        db.session.add(AssignmentQuestion(assignment_id=assignment.id,
                                          case_question_id=question.id, ordinal=ordinal))
    audit("assignment.create", target_type="assignment", target_id=assignment.id)
    db.session.commit()
    return jsonify(lab=_lab_row(assignment, {}, utcnow())), 201


@labs_bp.patch("/<int:assignment_id>")
@faculty_required
@requires_permission("assignment:manage")
def update_lab(assignment_id: int):
    """Change a lab that nobody has taken yet.

    **A TRANSCRIPT is what makes a configuration unchangeable, not the
    published flag.** Once students are in, the question, the rails and the
    cohort are what their sessions were taken under, and rewriting them would
    make every transcript unexplainable -- the same reason a rail config is
    versioned rather than updated. But a lab that is open and that nobody has
    opened yet has no such record to protect, and refusing there only forces a
    teacher to publish a second, near-identical lab to the same cohort. That
    happened: two labs on one case, and students starting the older one.

    So the gate is the session count. A draft is editable, a published lab is
    editable until the first session exists, and after that it is not.
    A published lab's window is still moved through ``publish`` instead.

    This exists because the create flow is resumable: a teacher who uploads a
    case on Monday and assigns it on Thursday comes back to the same row rather
    than making a second one.
    """
    assignment = load_tenant_scoped(Assignment, assignment_id)
    if assignment is None:
        return jsonify(error="not_found"), 404
    # One row is enough to answer it. ``_session_counts`` is the batch version
    # the list rows use, and the wrong shape for a single lookup.
    taken = (db.session.query(Session.id)
             .filter(Session.assignment_id == assignment.id).first() is not None)

    body = request.get_json(silent=True) or {}

    # **Exam conditions are exempt from that gate, and only they are.**
    #
    # The gate protects the transcript: the question, the rails and the cohort
    # are what a session was taken under, and rewriting them would make the
    # record unexplainable. Exam conditions cannot do that, because a session
    # froze its own copy at the moment it started (``submission.begin``) and
    # reads nothing from here afterwards. Changing them reaches sessions that
    # start later and nothing else -- by construction, not by promise.
    #
    # Without this a teacher who forgot the switch had no way back: the console
    # hides the controls once a lab is published, and the first student to open
    # it closed this door too. The only remedy was to abandon the lab and build
    # another one on the same case, which is how a cohort ends up with two.
    if taken and any(key not in EXAM_KEYS for key in body):
        return jsonify(
            error="has_sessions",
            message="Students have already started this lab. Its question and rails are what "
                    "those sessions were taken under, and cannot be changed now. Exam "
                    "conditions can still be changed, and apply to sessions that start after.",
        ), 409

    if "guardrail_config_id" in body:
        config = load_tenant_scoped(GuardrailConfig, body.get("guardrail_config_id"))
        if config is None:
            return jsonify(error="not_found", message="That rail configuration does not exist."), 404
        assignment.guardrail_config_id = config.id

    if "case_question_ids" in body:
        questions, bad = _resolve_questions(body.get("case_question_ids") or [],
                                            assignment.case_id)
        if bad is not None:
            return bad
        # Replace rather than append: the list the teacher sent is the whole
        # assignment, and leaving the old rows behind would publish a lab
        # asking questions they had just unticked.
        AssignmentQuestion.query.filter_by(assignment_id=assignment.id).delete()
        for ordinal, question in enumerate(questions):
            db.session.add(AssignmentQuestion(assignment_id=assignment.id,
                                              case_question_id=question.id, ordinal=ordinal))

    if "cohort_id" in body:
        cohort_id = body.get("cohort_id")
        if cohort_id:
            cohort = load_tenant_scoped(Cohort, cohort_id)
            if cohort is None:
                return jsonify(error="not_found", message="That cohort does not exist."), 404
            assignment.cohort_id = cohort.id
        else:
            assignment.cohort_id = None

    if body.get("title"):
        assignment.title = str(body["title"])[:300]
    if body.get("retention_months"):
        assignment.retention_months = int(body["retention_months"])
    if any(key in body for key in EXAM_KEYS):
        (assignment.integrity_recording, assignment.integrity_auto_submit,
         assignment.integrity_away_limit) = _exam_conditions(
            body, (assignment.integrity_recording, assignment.integrity_auto_submit,
                   assignment.integrity_away_limit))

    audit("assignment.update", target_type="assignment", target_id=assignment.id)
    db.session.commit()
    return jsonify(lab=_lab_row(assignment, _session_counts([assignment.id]), utcnow()))
