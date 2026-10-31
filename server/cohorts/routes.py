"""Cohorts and the student roster.

The roster is where the no-mailer decision shows up. Faculty add a student with
their real university email, and the system **issues** a password that the
faculty member reads once and hands over. There is no invite email anywhere in
this product, and adding one would mean a new third-party processor touching the
open data-residency question.
"""
from __future__ import annotations

from flask import Blueprint, jsonify, request
from sqlalchemy import func

from server.audit import audit
from server.auth import credentials
from server.auth.guards import faculty_required, requires_permission
from server.auth.session import current_user
from server.models import ROLE_STUDENT, Cohort, CohortMember, User, db
from server.tenancy import current_tenant_id_or_403, load_tenant_scoped, scope_to_tenant

cohorts_bp = Blueprint("cohorts", __name__, url_prefix="/api")


def _member_counts(cohort_ids):
    if not cohort_ids:
        return {}
    rows = (
        db.session.query(CohortMember.cohort_id, func.count(CohortMember.id))
        .join(User, User.id == CohortMember.user_id)
        .filter(CohortMember.cohort_id.in_(cohort_ids), User.status == "active")
        .group_by(CohortMember.cohort_id).all()
    )
    return dict(rows)


@cohorts_bp.get("/cohorts")
@faculty_required
@requires_permission("cohort:view")
def list_cohorts():
    rows = scope_to_tenant(Cohort.query, Cohort).order_by(Cohort.name).all()
    counts = _member_counts([c.id for c in rows])
    return jsonify(cohorts=[
        {**c.to_dict(), "student_count": counts.get(c.id, 0),
         "assignment_count": c.assignments.count()}
        for c in rows
    ])


@cohorts_bp.post("/cohorts")
@faculty_required
@requires_permission("cohort:manage")
def create_cohort():
    tenant_id = current_tenant_id_or_403()
    body = request.get_json(silent=True) or {}
    name = (body.get("name") or "").strip()
    if not name:
        return jsonify(error="invalid_request", message="Give the cohort a name."), 400

    existing = scope_to_tenant(Cohort.query, Cohort).filter(
        func.lower(Cohort.name) == name.lower()).first()
    if existing:
        return jsonify(error="duplicate", message=f"“{name}” already exists."), 409

    cohort = Cohort(tenant_id=tenant_id, name=name[:120],
                    programme=(body.get("programme") or "").strip()[:200] or None,
                    created_by_user_id=current_user().id)
    db.session.add(cohort)
    audit("cohort.create", target_type="cohort", target_id=name)
    db.session.commit()
    return jsonify(cohort=cohort.to_dict()), 201


@cohorts_bp.get("/students")
@faculty_required
@requires_permission("student:view")
def list_students():
    """The roster. Paginated prev/next, as acharya-ai's students screen is."""
    per_page = 25
    page = max(request.args.get("page", type=int) or 1, 1)

    q = scope_to_tenant(User.query, User).filter(User.role == ROLE_STUDENT)
    cohort_id = request.args.get("cohort_id", type=int)
    if cohort_id:
        q = q.join(CohortMember, CohortMember.user_id == User.id).filter(
            CohortMember.cohort_id == cohort_id)
    status = (request.args.get("status") or "").strip()
    if status in ("active", "inactive"):
        q = q.filter(User.status == status)
    search = (request.args.get("q") or "").strip()
    if search:
        like = f"%{search}%"
        q = q.filter(db.or_(User.name.ilike(like), User.email.ilike(like)))

    total = q.count()
    rows = q.order_by(User.name).limit(per_page).offset((page - 1) * per_page).all()

    cohorts_by_student = {}
    if rows:
        pairs = (
            db.session.query(CohortMember.user_id, Cohort.id, Cohort.name)
            .join(Cohort, Cohort.id == CohortMember.cohort_id)
            .filter(CohortMember.user_id.in_([r.id for r in rows])).all()
        )
        for user_id, cid, cname in pairs:
            cohorts_by_student.setdefault(user_id, []).append({"id": cid, "name": cname})

    return jsonify(
        students=[{**r.to_dict(), "cohorts": cohorts_by_student.get(r.id, [])} for r in rows],
        total=total, page=page, pages=max((total + per_page - 1) // per_page, 1),
    )


@cohorts_bp.post("/students")
@faculty_required
@requires_permission("student:manage")
def create_student():
    """Add one student, and issue their credential.

    The password is returned **once**, in this response, for the faculty member
    to hand over. It is also stored encrypted so they can read it back later --
    see ``server/auth/credentials.py`` for why that is not a weaker promise
    than it looks.
    """
    tenant_id = current_tenant_id_or_403()
    body = request.get_json(silent=True) or {}
    email = (body.get("email") or "").strip().lower()
    name = (body.get("name") or "").strip()
    if not email or "@" not in email:
        return jsonify(error="invalid_request", message="Enter a university email address."), 400
    if not name:
        return jsonify(error="invalid_request", message="Enter the student's name."), 400

    existing = User.query.filter(func.lower(func.btrim(User.email)) == email).first()
    if existing:
        # Not rendered as an error by the UI: it offers to add them to this
        # cohort instead, following acharya-ai's ExistingStudentNotice.
        return jsonify(
            error="student_exists",
            message="That email already has an account.",
            student=existing.to_dict() if existing.tenant_id == tenant_id else None,
        ), 409

    student = User(tenant_id=tenant_id, email=email[:320], name=name[:200], role=ROLE_STUDENT)
    db.session.add(student)
    db.session.flush()

    password = None
    if credentials.credentials_available():
        password = credentials.issue_password(student)

    cohort = load_tenant_scoped(Cohort, body.get("cohort_id")) if body.get("cohort_id") else None
    if cohort:
        db.session.add(CohortMember(cohort_id=cohort.id, user_id=student.id))

    audit("student.create", target_type="user", target_id=student.id,
          meta={"cohort_id": cohort.id if cohort else None})
    db.session.commit()
    return jsonify(
        student=student.to_dict(),
        # None when CREDENTIAL_ENCRYPTION_KEY is unset: the account exists and
        # the faculty member is told the credential could not be issued, rather
        # than a password being stored in plaintext.
        password=password,
        credentials_available=credentials.credentials_available(),
    ), 201


@cohorts_bp.get("/students/<int:user_id>/credential")
@faculty_required
@requires_permission("student:credentials")
def read_credential(user_id: int):
    """Read back an issued password, so it can be handed over again.

    Three outcomes, and the UI says something different for each: never issued,
    changed by the student, or issued and readable.
    """
    student = load_tenant_scoped(User, user_id)
    if student is None or student.role != ROLE_STUDENT:
        return jsonify(error="not_found"), 404
    audit("student.credential_viewed", target_type="user", target_id=student.id, commit=True)
    return jsonify(credential=credentials.credential_state(student),
                   credentials_available=credentials.credentials_available())
