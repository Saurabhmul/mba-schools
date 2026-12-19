"""Case upload, the parse review, and the question editor.

**The question editor is the primary path, not a fallback.** Most licensed
cases contain no assignment questions at all -- Harvard and Stanford keep them
in the teaching note, sold separately to faculty -- so a teacher writing their
own is the normal case and extraction is the convenience.

**Nothing becomes an assignment until the teacher confirms the parse.** A
misread exhibit is the single most likely cause of a bad session, and the
teacher is the only person who can catch it before students arrive. Parsing is
an aid; the teacher is the authority.

**Files are streamed after a session check, never linked.** There is no public
URL for a case or a page image anywhere in this product.
"""
from __future__ import annotations

from datetime import timedelta
from io import BytesIO

from flask import Blueprint, jsonify, request, send_file

from server import config
from server.audit import audit
from server.auth.guards import faculty_required, requires_permission
from server.auth.session import current_user
from server.cases import upload as upload_mod
from server.cases.ingest import JOB_KIND
from server.jobs import enqueue
from server.logger import get_logger
from server.models import (
    AssignmentQuestion,
    Case,
    CaseExhibit,
    CasePage,
    CaseQuestion,
    Job,
    Tenant,
    db,
    iso_utc,
    utcnow,
)
from server.security_headers import allow_same_origin_framing
from server.storage import build_tenant_object_key, download_case, upload_case
from server.storage.keys import NS_CASE
from server.tenancy import current_tenant_id_or_403, load_tenant_scoped, scope_to_tenant

logger = get_logger("cases.routes")

cases_bp = Blueprint("cases", __name__, url_prefix="/api/cases")


def _latest_job(case_id: int) -> Job | None:
    return (Job.query.filter(Job.kind == JOB_KIND,
                             Job.payload["case_id"].astext == str(case_id))
            .order_by(Job.id.desc()).first())


@cases_bp.post("")
@faculty_required
@requires_permission("case:upload")
def upload_case_file():
    """Accept a case document, record the licence, and queue the parse.

    The licence confirmation is **required**, and recorded as who and when.
    Teevrix supplies no case material and must be built so that it never can;
    the confirmation is the record that the institution holds the right to use
    this one.
    """
    tenant_id = current_tenant_id_or_403()
    user = current_user()

    uploaded = request.files.get("file")
    if uploaded is None:
        return jsonify(error="no_file", message="Choose a case document to upload."), 400

    if (request.form.get("licence_confirmed") or "").lower() not in ("1", "true", "yes", "on"):
        return jsonify(
            error="licence_required",
            message="Confirm that your institution holds a licence for this material.",
        ), 400

    retention_months = int(request.form.get("retention_months") or config.default_retention_months())
    if retention_months not in (6, 12, 24):
        return jsonify(error="invalid_retention",
                       message="Retention is 6, 12 or 24 months."), 400

    blob = uploaded.read()
    source_format, problem = upload_mod.validate(blob, uploaded.filename or "")
    if problem:
        # Never a generic "invalid file": the teacher is told which thing went
        # wrong and what to do about it.
        return jsonify(error=problem.code, message=problem.message), 400

    tenant = db.session.get(Tenant, tenant_id)
    storage_key = build_tenant_object_key(tenant_id, NS_CASE, ext=source_format)
    try:
        upload_case(wrapped_dek=tenant.dek_wrapped, storage_key=storage_key,
                    plaintext=blob, content_type=uploaded.mimetype or "application/octet-stream")
    except Exception as exc:  # noqa: BLE001
        logger.error("case upload failed", error=str(exc))
        return jsonify(error="storage_unavailable",
                       message="The file could not be stored, so nothing was saved. Try again."), 503

    case = Case(
        tenant_id=tenant_id,
        title=(request.form.get("title") or uploaded.filename or "Untitled case")[:400],
        original_filename=(uploaded.filename or "case")[:400],
        source_format=source_format,
        byte_size=len(blob),
        storage_key=storage_key,
        data_region=config.data_region(),
        status="uploaded",
        licence_confirmed_by_user_id=user.id,
        licence_confirmed_at=utcnow(),
        # A provisional date from the tenant's policy. The assignment's own
        # window replaces it once the case is actually set.
        retention_until=utcnow() + timedelta(days=30 * retention_months),
    )
    db.session.add(case)
    db.session.flush()

    # Queued in the same transaction, so a case row and its parse job are
    # written together or not at all.
    enqueue(JOB_KIND, tenant_id=tenant_id, payload={"case_id": case.id}, commit=False)
    audit("case.upload", target_type="case", target_id=case.id,
          meta={"format": source_format, "bytes": len(blob),
                "retention_months": retention_months})
    audit("case.licence_confirmed", target_type="case", target_id=case.id,
          meta={"confirmed_by": user.id})
    db.session.commit()

    return jsonify(case=case.to_dict(), status="queued"), 201


@cases_bp.get("")
@faculty_required
@requires_permission("case:view")
def list_cases():
    rows = scope_to_tenant(Case.query, Case).order_by(Case.created_at.desc()).all()
    return jsonify(cases=[{**c.to_dict(), "question_count": c.questions.count()} for c in rows])


@cases_bp.get("/<int:case_id>")
@faculty_required
@requires_permission("case:view")
def get_case(case_id: int):
    """Everything the parse-review screen shows."""
    case = load_tenant_scoped(Case, case_id)
    if case is None:
        return jsonify(error="not_found"), 404

    job = _latest_job(case.id)
    pages = (CasePage.query.filter_by(case_id=case.id)
             .order_by(CasePage.page_number).all())
    exhibits = (CaseExhibit.query.filter_by(case_id=case.id)
                .order_by(CaseExhibit.ordinal).all())

    return jsonify(
        case={**case.to_dict(), "summary": case.summary, "topics": case.topics,
              "reviewed_at": case.to_dict().get("reviewed_at"),
              "extraction_error": case.extraction_error},
        reviewed=bool(case.reviewed_at),
        questions=[q.to_dict() for q in case.questions.order_by(CaseQuestion.number)],
        exhibits=[e.to_dict() for e in exhibits],
        pages=[{"page_number": p.page_number,
                "characters": len(p.text or ""),
                "has_image": bool(p.image_storage_key)} for p in pages],
        # started_at is the worker's claim time, not the upload's: the flow is
        # resumable, so "24s elapsed" has to mean the parse's own age rather
        # than how long this browser tab has been open.
        job={"status": job.status, "error": job.error,
             "checkpoint": job.checkpoint, "started_at": iso_utc(job.started_at),
             "notes": (job.result or {}).get("notes", [])}
        if job else None,
    )


@cases_bp.get("/<int:case_id>/pages/<int:page_number>/image")
@faculty_required
@requires_permission("case:view")
def page_image(case_id: int, page_number: int):
    """The rendered original page, streamed.

    What the teacher checks the parse against. Streamed after a session check
    and never linked: it is a picture of licensed material.
    """
    case = load_tenant_scoped(Case, case_id)
    if case is None:
        return jsonify(error="not_found"), 404
    page = CasePage.query.filter_by(case_id=case.id, page_number=page_number).first()
    if page is None or not page.image_storage_key:
        return jsonify(error="not_found"), 404
    try:
        blob = download_case(wrapped_dek=case.tenant.dek_wrapped,
                             storage_key=page.image_storage_key)
    except Exception:  # noqa: BLE001
        return jsonify(error="unavailable"), 503
    return send_file(BytesIO(blob), mimetype="image/png",
                     download_name=f"page-{page_number}.png")


@cases_bp.get("/<int:case_id>/pages/<int:page_number>/text")
@faculty_required
@requires_permission("case:view")
def page_text(case_id: int, page_number: int):
    """What the parser read off that page, to sit beside the image."""
    case = load_tenant_scoped(Case, case_id)
    if case is None:
        return jsonify(error="not_found"), 404
    page = CasePage.query.filter_by(case_id=case.id, page_number=page_number).first()
    if page is None:
        return jsonify(error="not_found"), 404
    return jsonify(page_number=page.page_number, text=page.text or "")


@cases_bp.get("/<int:case_id>/file")
@faculty_required
@requires_permission("case:view")
def original_file(case_id: int):
    """The original document, streamed. **The student reads this**, not a
    reconstruction -- which is why nothing upstream tries to rebuild layout."""
    case = load_tenant_scoped(Case, case_id)
    if case is None:
        return jsonify(error="not_found"), 404
    try:
        blob = download_case(wrapped_dek=case.tenant.dek_wrapped, storage_key=case.storage_key)
    except Exception:  # noqa: BLE001
        return jsonify(error="unavailable"), 503
    mimetype = ("application/pdf" if case.source_format == "pdf"
                else "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    return allow_same_origin_framing(
        send_file(BytesIO(blob), mimetype=mimetype, download_name=case.original_filename))


@cases_bp.post("/<int:case_id>/retry")
@faculty_required
@requires_permission("case:upload")
def retry_parse(case_id: int):
    """Queue the parse again. For a model outage, not for a bad document."""
    case = load_tenant_scoped(Case, case_id)
    if case is None:
        return jsonify(error="not_found"), 404
    case.status = "uploaded"
    case.extraction_error = None
    enqueue(JOB_KIND, tenant_id=case.tenant_id, payload={"case_id": case.id}, commit=False)
    audit("case.parse_retried", target_type="case", target_id=case.id)
    db.session.commit()
    return jsonify(status="queued")


# ------------------------------------------------------- the question editor

@cases_bp.post("/<int:case_id>/questions")
@faculty_required
@requires_permission("case:edit")
def add_question(case_id: int):
    """Write a question. **The primary path.**"""
    case = load_tenant_scoped(Case, case_id)
    if case is None:
        return jsonify(error="not_found"), 404
    body = request.get_json(silent=True) or {}
    text = (body.get("text") or "").strip()
    if not text:
        return jsonify(error="invalid_request",
                       message="Write the question as your students should read it."), 400

    highest = db.session.query(db.func.coalesce(db.func.max(CaseQuestion.number), 0)) \
        .filter(CaseQuestion.case_id == case.id).scalar()
    question = CaseQuestion(
        tenant_id=case.tenant_id, case_id=case.id, number=highest + 1,
        short_title=(body.get("short_title") or "").strip()[:300] or None,
        text=text, origin="teacher_written",
    )
    db.session.add(question)
    audit("case.question_added", target_type="case", target_id=case.id)
    db.session.commit()
    return jsonify(question=question.to_dict()), 201


@cases_bp.patch("/<int:case_id>/questions/<int:question_id>")
@faculty_required
@requires_permission("case:edit")
def edit_question(case_id: int, question_id: int):
    """Correct a question's wording.

    An edited extraction becomes ``teacher_written``: once a person has changed
    the words, the provenance tag the review screen shows should say so.
    """
    case = load_tenant_scoped(Case, case_id)
    if case is None:
        return jsonify(error="not_found"), 404
    question = CaseQuestion.query.filter_by(id=question_id, case_id=case.id).first()
    if question is None:
        return jsonify(error="not_found"), 404

    body = request.get_json(silent=True) or {}
    if "text" in body:
        text = (body.get("text") or "").strip()
        if not text:
            return jsonify(error="invalid_request", message="A question cannot be empty."), 400
        if text != question.text:
            question.text = text
            question.origin = "teacher_written"
    if "short_title" in body:
        question.short_title = (body.get("short_title") or "").strip()[:300] or None
    audit("case.question_edited", target_type="case", target_id=case.id,
          meta={"question_id": question.id})
    db.session.commit()
    return jsonify(question=question.to_dict())


@cases_bp.delete("/<int:case_id>/questions/<int:question_id>")
@faculty_required
@requires_permission("case:edit")
def delete_question(case_id: int, question_id: int):
    case = load_tenant_scoped(Case, case_id)
    if case is None:
        return jsonify(error="not_found"), 404
    question = CaseQuestion.query.filter_by(id=question_id, case_id=case.id).first()
    if question is None:
        return jsonify(error="not_found"), 404
    # A question a lab already asks cannot be deleted out from under it: the
    # session's transcript and its evaluation both refer to the question the
    # student was actually given.
    in_use = AssignmentQuestion.query.filter_by(case_question_id=question.id).count()
    if in_use:
        return jsonify(
            error="in_use",
            message="That question is already set as a lab, so it cannot be deleted. "
                    "Edit its wording instead, or remove the lab first.",
        ), 409
    db.session.delete(question)
    audit("case.question_deleted", target_type="case", target_id=case.id,
          meta={"question_id": question_id})
    db.session.commit()
    return jsonify(ok=True)


@cases_bp.patch("/<int:case_id>/exhibits/<int:exhibit_id>")
@faculty_required
@requires_permission("case:edit")
def edit_exhibit(case_id: int, exhibit_id: int):
    """The teacher's correction of what the AI read off an exhibit.

    Sets ``read_by`` to ``teacher``, which outranks anything a parser or a
    vision pass produced -- and the review screen says so, so a later reader
    knows which exhibits a person has actually checked.
    """
    case = load_tenant_scoped(Case, case_id)
    if case is None:
        return jsonify(error="not_found"), 404
    exhibit = CaseExhibit.query.filter_by(id=exhibit_id, case_id=case.id).first()
    if exhibit is None:
        return jsonify(error="not_found"), 404

    body = request.get_json(silent=True) or {}
    if "content" in body:
        exhibit.content = (body.get("content") or "").strip() or None
        exhibit.read_by = "teacher"
    if "caption" in body:
        exhibit.caption = (body.get("caption") or "").strip() or None
    if "label" in body:
        exhibit.label = (body.get("label") or "").strip()[:120] or None
    audit("case.exhibit_corrected", target_type="case", target_id=case.id,
          meta={"exhibit_id": exhibit.id})
    db.session.commit()
    return jsonify(exhibit=exhibit.to_dict())


@cases_bp.post("/<int:case_id>/confirm")
@faculty_required
@requires_permission("case:edit")
def confirm_review(case_id: int):
    """The teacher confirms the parse. **Nothing becomes a lab before this.**

    Requires at least one question, because a lab with nothing to answer is
    not a lab -- and the message says so rather than refusing silently.
    """
    case = load_tenant_scoped(Case, case_id)
    if case is None:
        return jsonify(error="not_found"), 404
    if case.status not in ("extracted", "confirmed"):
        return jsonify(error="not_parsed",
                       message="This case has not finished parsing yet."), 409
    if case.questions.count() == 0:
        return jsonify(
            error="no_questions",
            message="A lab needs at least one question. Most licensed cases keep their "
                    "questions in the teaching note, so writing your own is normal.",
        ), 400

    case.status = "confirmed"
    case.reviewed_at = utcnow()
    case.reviewed_by_user_id = current_user().id
    audit("case.review_confirmed", target_type="case", target_id=case.id,
          meta={"questions": case.questions.count()})
    db.session.commit()
    return jsonify(case=case.to_dict(), reviewed=True)
