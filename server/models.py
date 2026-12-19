"""The data model.

Conventions follow acharya-ai's ``server/models.py`` so ported code lands
unchanged: classic ``db.Model`` classes, explicit ``__tablename__``,
``__table_args__`` carrying the CHECK and UNIQUE constraints and the indexes,
hand-written ``to_dict()``, and **naive UTC** timestamps.

**One deliberate difference.** acharya-ai defaults timestamps with
``datetime.utcnow``, which Python 3.12 deprecates. ``utcnow()`` below returns the
same thing -- a naive datetime in UTC -- without the warning. The *convention*
is unchanged: every stored instant is naive UTC, an inbound instant must carry
an offset or is refused, and ``iso_utc()`` appends ``Z`` on the way out.

**Phase 1A holds four tables only**: the two that are pure infrastructure
(``audit_log``, ``jobs``) plus ``tenants`` and the minimum of ``cases`` needed to
prove the retention job really deletes things. ``users``, ``cohorts`` and the
rest of the case/assignment/session model arrive in Phase 1B and 2.
"""
from __future__ import annotations

from datetime import UTC, datetime

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy.dialects.postgresql import JSONB as _PgJSONB

db = SQLAlchemy()


def JSONB(**kw):  # noqa: N802 - reads as a type, which is what it is
    """Postgres ``jsonb``, with Python ``None`` meaning SQL NULL.

    **SQLAlchemy's JSON types do not do this by default**: a Python ``None`` is
    persisted as the JSON literal ``null``, which is a *value*. That is a
    reasonable default for a column where "the JSON null" is meaningful, and
    quite wrong for every column here, where NULL means "no metadata".

    It bit once: ``ck_turns_student_has_no_meta`` asserts that a student turn
    has ``rails IS NULL``, and a student turn written with ``rails=None`` was
    refused by the database, because what landed was ``'null'::jsonb`` rather
    than NULL. The constraint was right and the column was wrong.

    ``none_as_null=True`` makes ``IS NULL`` mean what it reads as, and makes a
    value round-trip to Python as ``None``. It changes no DDL -- the column is
    ``jsonb`` either way -- so adopting it needs no migration.
    """
    return _PgJSONB(none_as_null=True, **kw)


def utcnow() -> datetime:
    """Now, as a naive datetime in UTC. The one way to stamp a row."""
    return datetime.now(UTC).replace(tzinfo=None)


def iso_utc(value: datetime | None) -> str | None:
    """A stored naive-UTC instant, as ISO 8601 with an explicit ``Z``."""
    return None if value is None else value.replace(microsecond=0).isoformat() + "Z"


# ---------------------------------------------------------------- tenants

TENANT_STATUSES = ("active", "disabled")


class Tenant(db.Model):
    """One university or business school. One tenant, one institution.

    Carries three things worth noticing:

    ``retention_months`` -- the institution's policy, 6 / 12 / 24 as the design
    file offers. An assignment derives a concrete ``retention_until`` from it and
    its own window; this is only the default.

    ``dek_wrapped`` -- the tenant's data-encryption key, itself encrypted with
    the master key. Case bytes are encrypted with the data key, so rotating the
    master key re-wraps these and never re-encrypts an object, and one tenant's
    key cannot read another's case. See ``server/crypto/``.

    ``data_region`` -- where this tenant's data is permitted to live. Stored
    rather than assumed, because the UK/EU residency question is still open.
    """

    __tablename__ = "tenants"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    slug = db.Column(db.String(80), nullable=False)
    status = db.Column(db.String(20), nullable=False, default="active")

    retention_months = db.Column(db.Integer, nullable=False, default=12)
    data_region = db.Column(db.String(40), nullable=False, default="unset")

    # Fernet token holding this tenant's data key. Never logged, never returned
    # by to_dict().
    dek_wrapped = db.Column(db.Text, nullable=True)

    settings = db.Column(JSONB(), nullable=False, default=dict)

    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    __table_args__ = (
        db.UniqueConstraint("slug", name="uq_tenants_slug"),
        db.CheckConstraint("status IN ('active','disabled')", name="ck_tenants_status"),
        db.CheckConstraint("retention_months IN (6,12,24)", name="ck_tenants_retention_months"),
        db.Index("ix_tenants_status", "status"),
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "slug": self.slug,
            "status": self.status,
            "retention_months": self.retention_months,
            "data_region": self.data_region,
            "created_at": iso_utc(self.created_at),
        }


# ------------------------------------------------------------------ cases

# Only "pdf" is accepted on upload now -- see server/cases/upload.py for why.
# "docx" stays legal here because cases uploaded before that rule are still in
# the table, still open, and still re-parse; narrowing the constraint would
# strand them for no gain.
CASE_SOURCE_FORMATS = ("pdf", "docx")
CASE_STATUSES = ("uploaded", "extracting", "extracted", "confirmed", "failed")


class Case(db.Model):
    """A case document a teacher's institution has licensed.

    **Belongs to exactly one tenant, and there is no path by which it reaches
    another.** Teevrix holds no case material and must be built so that it never
    can: no shared bucket path, no cross-tenant query, no catalogue.

    **This is the one table in the product with a real delete.** Everything else
    follows acharya-ai's convention of a ``status`` flipped in place -- but a
    retention date that quietly did nothing would be worse than not promising
    one, so ``server/cases/retention.py`` hard-deletes the row and its object and
    writes an audit entry recording that it did.

    Phase 1A carries only the columns retention needs. Parsed text, exhibits,
    questions and the teacher's corrections arrive in Phase 2 as their own tables.
    """

    __tablename__ = "cases"

    id = db.Column(db.Integer, primary_key=True)
    tenant_id = db.Column(db.Integer, db.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)

    title = db.Column(db.String(400), nullable=False)
    original_filename = db.Column(db.String(400), nullable=False)
    source_format = db.Column(db.String(10), nullable=False)
    byte_size = db.Column(db.BigInteger, nullable=False)
    page_count = db.Column(db.Integer, nullable=True)

    # Where the encrypted bytes live, and which region they live in. The key is
    # tenant-scoped and unguessable -- see server/storage/keys.py.
    storage_key = db.Column(db.String(500), nullable=False)
    data_region = db.Column(db.String(40), nullable=False, default="unset")

    # True when the text layer was too thin to use and the pages had to be read
    # as images. The teacher is told, because it means checking the parse harder.
    from_scan = db.Column(db.Boolean, nullable=False, default=False)

    status = db.Column(db.String(20), nullable=False, default="uploaded")

    # The licence confirmation, recorded as who and when.
    #
    # RESTRICT, not SET NULL, and the asymmetry with audit_log above is
    # deliberate. "My institution holds a licence for this material" is an
    # attestation by a named person, and a licence confirmed by nobody is not a
    # state the governance answer survives. So a faculty member who has
    # confirmed a licence cannot be deleted while that case exists -- they are
    # deactivated instead, which is this product's convention anyway.
    licence_confirmed_by_user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="RESTRICT", name="fk_cases_licence_confirmed_by"),
        nullable=True,
    )
    licence_confirmed_at = db.Column(db.DateTime, nullable=True)

    # Derived from the tenant policy and the assignment window. Null means not
    # yet assigned, so nothing is deleted before a teacher has used it.
    retention_until = db.Column(db.DateTime, nullable=True)

    # --- what extraction produced -------------------------------------
    extracted_at = db.Column(db.DateTime, nullable=True)
    # Why a parse failed, in words a teacher can act on. Shown on the review
    # screen rather than hidden in a log: a password-protected PDF and a model
    # outage need different responses from them.
    extraction_error = db.Column(db.Text, nullable=True)
    # A one-paragraph summary and a topic list, written by the structuring
    # pass. Phase 3's input validator needs both -- it decides whether a
    # message belongs in this lab at all, and it cannot be given the whole
    # case to do it.
    summary = db.Column(db.Text, nullable=True)
    topics = db.Column(db.Text, nullable=True)
    # True when the teacher has reviewed the parse. Nothing becomes an
    # assignment before this: "parsing is an aid; the teacher is the authority".
    reviewed_at = db.Column(db.DateTime, nullable=True)
    reviewed_by_user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="SET NULL", name="fk_cases_reviewed_by"),
        nullable=True,
    )

    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    tenant = db.relationship("Tenant", backref=db.backref("cases", lazy="dynamic"))

    __table_args__ = (
        db.CheckConstraint("source_format IN ('pdf','docx')", name="ck_cases_source_format"),
        db.CheckConstraint(
            "status IN ('uploaded','extracting','extracted','confirmed','failed')",
            name="ck_cases_status",
        ),
        db.CheckConstraint("byte_size >= 0", name="ck_cases_byte_size_nonneg"),
        # Both halves of the licence confirmation are present, or neither is.
        db.CheckConstraint(
            "(licence_confirmed_by_user_id IS NULL) = (licence_confirmed_at IS NULL)",
            name="ck_cases_licence_pairing",
        ),
        db.UniqueConstraint("storage_key", name="uq_cases_storage_key"),
        db.Index("ix_cases_tenant_id", "tenant_id"),
        db.Index("ix_cases_tenant_status", "tenant_id", "status"),
        # The retention sweep's only query: expired rows, oldest first. Partial,
        # because a case with no retention date is never a candidate.
        db.Index(
            "ix_cases_retention_due",
            "retention_until",
            postgresql_where=db.text("retention_until IS NOT NULL"),
        ),
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "tenant_id": self.tenant_id,
            "title": self.title,
            "original_filename": self.original_filename,
            "source_format": self.source_format,
            "byte_size": self.byte_size,
            "page_count": self.page_count,
            "from_scan": self.from_scan,
            "status": self.status,
            "licence_confirmed_at": iso_utc(self.licence_confirmed_at),
            "retention_until": iso_utc(self.retention_until),
            "created_at": iso_utc(self.created_at),
            "updated_at": iso_utc(self.updated_at),
        }


# -------------------------------------------------------------- audit log

ACTOR_USER = "user"
ACTOR_STUDENT = "student"
ACTOR_SYSTEM = "system"
ACTOR_KINDS = (ACTOR_USER, ACTOR_STUDENT, ACTOR_SYSTEM)


class AuditLog(db.Model):
    """Who did what, when, from where.

    Wired up before there is anything to audit, on purpose: universities ask
    about this in governance review, and an audit log added later has a hole
    exactly where the early decisions were made.

    ``actor_kind`` is ``system`` for work nobody clicked -- the retention sweep
    being the first example. acharya-ai has only ``user`` and ``student``,
    because every action there has a person behind it.
    """

    __tablename__ = "audit_log"

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(db.Integer, db.ForeignKey("tenants.id", ondelete="SET NULL"), nullable=True)

    actor_kind = db.Column(db.String(20), nullable=False, default=ACTOR_SYSTEM)
    # SET NULL rather than CASCADE: an audit row must outlive the account that
    # made it. Deleting a faculty member cannot erase what they did -- the row
    # keeps its action, its target and its time, and loses only the pointer.
    actor_user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL", name="fk_audit_log_actor_user_id"), nullable=True)

    action = db.Column(db.String(120), nullable=False)
    target_type = db.Column(db.String(60), nullable=True)
    target_id = db.Column(db.String(60), nullable=True)
    meta = db.Column(JSONB(), nullable=True)

    ip = db.Column(db.String(60), nullable=True)
    user_agent = db.Column(db.String(500), nullable=True)

    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    __table_args__ = (
        db.CheckConstraint("actor_kind IN ('user','student','system')", name="ck_audit_log_actor_kind"),
        # A system actor has no user behind it; a user actor must name one.
        db.CheckConstraint(
            "(actor_kind = 'user' AND actor_user_id IS NOT NULL) OR (actor_kind <> 'user')",
            name="ck_audit_log_user_actor_has_id",
        ),
        db.Index("ix_audit_log_tenant_created", "tenant_id", "created_at"),
        db.Index("ix_audit_log_action_created", "action", "created_at"),
        db.Index("ix_audit_log_target", "target_type", "target_id"),
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "tenant_id": self.tenant_id,
            "actor_kind": self.actor_kind,
            "actor_user_id": self.actor_user_id,
            "action": self.action,
            "target_type": self.target_type,
            "target_id": self.target_id,
            "meta": self.meta,
            "created_at": iso_utc(self.created_at),
        }


# ------------------------------------------------------------------- jobs

JOB_PENDING = "pending"
JOB_PROCESSING = "processing"
JOB_READY = "ready"
JOB_FAILED = "failed"
JOB_STATUSES = (JOB_PENDING, JOB_PROCESSING, JOB_READY, JOB_FAILED)


class Job(db.Model):
    """One unit of background work, durable in Postgres.

    **This is deliberately not acharya-ai's in-process pool**, and the reason is
    written down in its own repository. ``docs/ingestion_worker_robustness_plan.md``
    records the flaw as known and still unfixed: *"Job lives in the web process →
    every web deploy/restart silently kills in-flight ingestions."* The incident
    behind that sentence lost 19 of 95 completed batches because the stage
    committed once at the end.

    So this follows the pattern that document recommends instead, and that its
    ``VendorBatchJob`` + poller already proves: state lives in Postgres, a worker
    **claims** a row with ``SELECT ... FOR UPDATE SKIP LOCKED``, heartbeats while
    it works, checkpoints progress as it goes, and resumes rather than restarts.
    No Celery and no broker -- a decision that repository already made, for
    reasons that apply here unchanged.

    Our longest jobs are exactly the ones the naive pattern would lose: case
    extraction plus a vision pass over a 60-page PDF, and evaluating a cohort.

    ``checkpoint`` is the column that makes resume real. A job that has processed
    8 of 20 pages writes that fact here, so a restart costs 12 pages of paid
    model calls rather than 20.
    """

    __tablename__ = "jobs"

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(db.Integer, db.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True)

    kind = db.Column(db.String(60), nullable=False)
    status = db.Column(db.String(20), nullable=False, default=JOB_PENDING)

    payload = db.Column(JSONB(), nullable=False, default=dict)
    checkpoint = db.Column(JSONB(), nullable=True)
    result = db.Column(JSONB(), nullable=True)
    error = db.Column(db.Text, nullable=True)

    attempts = db.Column(db.Integer, nullable=False, default=0)
    max_attempts = db.Column(db.Integer, nullable=False, default=3)

    # Not before this instant. Used for retry backoff and for scheduled sweeps.
    run_after = db.Column(db.DateTime, nullable=False, default=utcnow)

    # Set while claimed. A stale heartbeat is what the reaper looks for: a job
    # sitting in 'processing' forever is the failure mode we are designing out.
    claimed_at = db.Column(db.DateTime, nullable=True)
    claimed_by = db.Column(db.String(120), nullable=True)
    heartbeat_at = db.Column(db.DateTime, nullable=True)

    started_at = db.Column(db.DateTime, nullable=True)
    finished_at = db.Column(db.DateTime, nullable=True)

    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    __table_args__ = (
        db.CheckConstraint(
            "status IN ('pending','processing','ready','failed')", name="ck_jobs_status"
        ),
        db.CheckConstraint("attempts >= 0", name="ck_jobs_attempts_nonneg"),
        db.CheckConstraint("max_attempts >= 1", name="ck_jobs_max_attempts_positive"),
        # A claimed job names its claimant and heartbeats; an unclaimed one does
        # neither. This is what stops a half-written claim looking runnable.
        db.CheckConstraint(
            "(status = 'processing') = (claimed_by IS NOT NULL)",
            name="ck_jobs_claim_pairing",
        ),
        # The claim query: runnable rows of one kind, oldest first. Partial,
        # because a finished job is never a candidate and there will be far more
        # finished jobs than pending ones.
        db.Index(
            "ix_jobs_claimable",
            "kind",
            "run_after",
            postgresql_where=db.text("status = 'pending'"),
        ),
        # The reaper's query: claimed jobs with an old heartbeat.
        db.Index(
            "ix_jobs_heartbeat",
            "heartbeat_at",
            postgresql_where=db.text("status = 'processing'"),
        ),
        db.Index("ix_jobs_tenant_kind", "tenant_id", "kind"),
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "tenant_id": self.tenant_id,
            "kind": self.kind,
            "status": self.status,
            "attempts": self.attempts,
            "max_attempts": self.max_attempts,
            "error": self.error,
            "checkpoint": self.checkpoint,
            "result": self.result,
            "run_after": iso_utc(self.run_after),
            "heartbeat_at": iso_utc(self.heartbeat_at),
            "started_at": iso_utc(self.started_at),
            "finished_at": iso_utc(self.finished_at),
            "created_at": iso_utc(self.created_at),
        }


# ========================================================================
# Phase 1B — identity, cohorts, and the lab's own records.
#
# Added as one revision rather than several, because every screen in Phase 1B
# is built against the real data model and most of them read more than one of
# these. The two foreign keys Phase 1A deferred (audit_log.actor_user_id,
# cases.licence_confirmed_by_user_id) are added in the same migration, now that
# there is a users table to point at.
# ========================================================================

ROLE_PLATFORM_ADMIN = "platform_admin"
ROLE_UNIVERSITY_ADMIN = "university_admin"
ROLE_FACULTY = "faculty"
ROLE_STUDENT = "student"
ROLES = (ROLE_PLATFORM_ADMIN, ROLE_UNIVERSITY_ADMIN, ROLE_FACULTY, ROLE_STUDENT)


class User(db.Model):
    """Faculty, students and admins, in one table.

    **One table, unlike acharya-ai.** There, a student is deliberately *not* a
    row in ``users``, and the reason is good: staff email is globally unique but
    the same generated student username must be able to exist at two different
    institutes, and a student session carrying no ``user_id`` refuses every
    staff route by construction rather than by a check somebody has to remember.

    Neither reason holds here. An MBA student signs in with their real
    university email, which *is* globally unique, so there is nothing to
    disambiguate. And the Build Brief specifies a single ``mba_users`` table
    holding "faculty, students, admins".

    **So the wall has to be built out of discipline instead of absence, which
    means the test matters more, not less.** ``faculty_required`` refuses a
    student session explicitly, and ``tests/test_role_separation.py`` drives
    every faculty route with a student session and asserts refusal. That test is
    the thing standing in for acharya-ai's structural guarantee.

    **Two password columns**, following acharya-ai's ``credentials.py`` exactly.
    ``password_hash`` is what authentication checks. ``password_encrypted``
    exists only so the faculty member who issued a student's password can read
    it back and hand it over -- there is no mailer anywhere in this product, so
    a credential is given to a person, not sent. A NULL ``password_encrypted``
    beside a set ``password_hash`` means the student changed it themselves, and
    we deliberately do not keep a copy of what they chose.
    """

    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    # NULL for a platform admin, who belongs to no university.
    tenant_id = db.Column(db.Integer, db.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=True)

    email = db.Column(db.String(320), nullable=False)
    name = db.Column(db.String(200), nullable=False)
    role = db.Column(db.String(30), nullable=False)

    password_hash = db.Column(db.String(255), nullable=True)
    # Fernet. Readable back only through server/crypto. See the class docstring.
    password_encrypted = db.Column(db.Text, nullable=True)
    force_password_change = db.Column(db.Boolean, nullable=False, default=False)

    status = db.Column(db.String(20), nullable=False, default="active")
    last_login_at = db.Column(db.DateTime, nullable=True)

    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    tenant = db.relationship("Tenant", backref=db.backref("users", lazy="dynamic"))

    __table_args__ = (
        # Globally unique, case-insensitively. A university email already is
        # unique in the world, so there is nothing to scope it by -- and a
        # case-sensitive email column means Helen.Marsh@ and helen.marsh@ are
        # two accounts, which is a support call waiting to happen.
        db.Index("uq_users_email_lower", db.text("lower(btrim(email))"), unique=True),
        db.CheckConstraint(
            "role IN ('platform_admin','university_admin','faculty','student')",
            name="ck_users_role",
        ),
        db.CheckConstraint("status IN ('active','inactive')", name="ck_users_status"),
        # A platform admin belongs to no university; everybody else belongs to
        # exactly one. Mirrors acharya-ai's ck_users_role_tenant_pairing.
        db.CheckConstraint(
            "(role = 'platform_admin' AND tenant_id IS NULL) "
            "OR (role <> 'platform_admin' AND tenant_id IS NOT NULL)",
            name="ck_users_role_tenant_pairing",
        ),
        db.Index("ix_users_tenant_role", "tenant_id", "role"),
        db.Index("ix_users_tenant_status", "tenant_id", "status"),
    )

    @property
    def is_student(self) -> bool:
        return self.role == ROLE_STUDENT

    @property
    def is_platform_actor(self) -> bool:
        return self.role == ROLE_PLATFORM_ADMIN

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "tenant_id": self.tenant_id,
            "email": self.email,
            "name": self.name,
            "role": self.role,
            "status": self.status,
            "force_password_change": self.force_password_change,
            "last_login_at": iso_utc(self.last_login_at),
            "created_at": iso_utc(self.created_at),
        }


# ---------------------------------------------------------------- cohorts

class Cohort(db.Model):
    """A group of students a teacher assigns work to. The batch equivalent.

    Same shape as acharya-ai's ``batches`` -- deliberately copied rather than
    coupled, per the Build Brief's reuse ledger. ``programme`` is the one
    addition: the design file shows "MSc Strategy — Batch B", and a university
    runs several programmes inside one tenant.
    """

    __tablename__ = "cohorts"

    id = db.Column(db.Integer, primary_key=True)
    tenant_id = db.Column(db.Integer, db.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    name = db.Column(db.String(120), nullable=False)
    programme = db.Column(db.String(200), nullable=True)
    # enabled / disabled, flipped in place. There is no delete, matching the
    # acharya-ai precedent: a cohort with a lab against it must stay readable.
    status = db.Column(db.String(20), nullable=False, default="enabled")
    created_by_user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    tenant = db.relationship("Tenant", backref=db.backref("cohorts", lazy="dynamic"))

    __table_args__ = (
        db.UniqueConstraint("tenant_id", "name", name="uq_cohorts_tenant_name"),
        db.CheckConstraint("status IN ('enabled','disabled')", name="ck_cohorts_status"),
        db.Index("ix_cohorts_tenant_id", "tenant_id"),
    )

    def to_dict(self) -> dict:
        return {"id": self.id, "tenant_id": self.tenant_id, "name": self.name,
                "programme": self.programme, "status": self.status,
                "created_at": iso_utc(self.created_at)}


class CohortMember(db.Model):
    """A student's membership of a cohort. Many-to-many, as acharya-ai's
    ``student_batches`` is: a student can sit labs for two modules."""

    __tablename__ = "cohort_members"

    id = db.Column(db.Integer, primary_key=True)
    cohort_id = db.Column(db.Integer, db.ForeignKey("cohorts.id", ondelete="CASCADE"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    cohort = db.relationship("Cohort", backref=db.backref("members", lazy="dynamic"))
    user = db.relationship("User", backref=db.backref("cohort_memberships", lazy="dynamic"))

    __table_args__ = (
        db.UniqueConstraint("cohort_id", "user_id", name="uq_cohort_members"),
        db.Index("ix_cohort_members_user", "user_id"),
    )


# -------------------------------------------------- case structure (Phase 2)

class CasePage(db.Model):
    """One page of a case: its text, and a reference to its rendered image.

    Page numbers are kept because the parse-review screen shows the teacher
    what the AI read *beside the original page*, and "page 7" has to mean the
    same thing on both sides.
    """

    __tablename__ = "case_pages"

    id = db.Column(db.Integer, primary_key=True)
    tenant_id = db.Column(db.Integer, db.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    case_id = db.Column(db.Integer, db.ForeignKey("cases.id", ondelete="CASCADE"), nullable=False)
    page_number = db.Column(db.Integer, nullable=False)
    text = db.Column(db.Text, nullable=True)
    # Encrypted and tenant-scoped like the case itself. NULL until rendered.
    image_storage_key = db.Column(db.String(500), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    __table_args__ = (
        db.UniqueConstraint("case_id", "page_number", name="uq_case_pages_case_page"),
        db.CheckConstraint("page_number >= 1", name="ck_case_pages_page_number"),
        db.Index("ix_case_pages_tenant", "tenant_id"),
    )


EXHIBIT_KINDS = ("table", "chart", "image", "text")
EXHIBIT_READ_BY = ("text", "vision", "teacher")


class CaseExhibit(db.Model):
    """An exhibit, as text the copilot can reason over.

    In scope from the start, not deferred: the modules document is emphatic
    that "exhibits are where MBA analysis actually happens -- in the Uber case,
    the charging-access row of Exhibit 2 is the whole argument."

    ``read_by`` records *how* we got the content, because it changes how much
    the teacher should trust it. ``teacher`` means they corrected it themselves,
    which outranks anything a parser or a vision pass produced.
    """

    __tablename__ = "case_exhibits"

    id = db.Column(db.Integer, primary_key=True)
    tenant_id = db.Column(db.Integer, db.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    case_id = db.Column(db.Integer, db.ForeignKey("cases.id", ondelete="CASCADE"), nullable=False)
    label = db.Column(db.String(120), nullable=True)
    caption = db.Column(db.Text, nullable=True)
    kind = db.Column(db.String(20), nullable=False, default="table")
    # Markdown for a table; a description of axes, units and series for a chart.
    content = db.Column(db.Text, nullable=True)
    page_number = db.Column(db.Integer, nullable=True)
    read_by = db.Column(db.String(20), nullable=False, default="text")
    ordinal = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    __table_args__ = (
        db.CheckConstraint("kind IN ('table','chart','image','text')", name="ck_case_exhibits_kind"),
        db.CheckConstraint("read_by IN ('text','vision','teacher')", name="ck_case_exhibits_read_by"),
        db.Index("ix_case_exhibits_case", "case_id", "ordinal"),
        db.Index("ix_case_exhibits_tenant", "tenant_id"),
    )

    def to_dict(self) -> dict:
        return {"id": self.id, "label": self.label, "caption": self.caption,
                "kind": self.kind, "content": self.content,
                "page_number": self.page_number, "read_by": self.read_by}


QUESTION_ORIGINS = ("extracted", "teacher_written")


class CaseQuestion(db.Model):
    """An assignment question.

    **``teacher_written`` is the primary path, not a fallback.** Most licensed
    cases contain no assignment questions at all -- Harvard and Stanford put
    them in the teaching note, which is sold separately to faculty and is not in
    the student PDF. The design file shows the two provenance tags the teacher
    sees: "Extracted from the document" and "Written by you".
    """

    __tablename__ = "case_questions"

    id = db.Column(db.Integer, primary_key=True)
    tenant_id = db.Column(db.Integer, db.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    case_id = db.Column(db.Integer, db.ForeignKey("cases.id", ondelete="CASCADE"), nullable=False)
    number = db.Column(db.Integer, nullable=False)
    short_title = db.Column(db.String(300), nullable=True)
    text = db.Column(db.Text, nullable=False)
    origin = db.Column(db.String(20), nullable=False, default="extracted")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    case = db.relationship("Case", backref=db.backref("questions", lazy="dynamic", order_by="CaseQuestion.number"))

    __table_args__ = (
        db.CheckConstraint("origin IN ('extracted','teacher_written')", name="ck_case_questions_origin"),
        db.Index("ix_case_questions_case", "case_id", "number"),
        db.Index("ix_case_questions_tenant", "tenant_id"),
    )

    def to_dict(self) -> dict:
        return {"id": self.id, "number": self.number, "short_title": self.short_title,
                "text": self.text, "origin": self.origin}


# ------------------------------------------------------- guardrail configs

CHALLENGE_STRENGTHS = ("light", "moderate", "forceful")
DRAFTING_MODES = ("off", "dictation", "student_material", "full_conversation")
INTERACTION_MODES = ("text", "voice", "either")


class GuardrailConfig(db.Model):
    """One versioned rail configuration. **Never mutated once a session starts.**

    From the Build Brief: "If a teacher changes a rail mid-window, in-flight
    sessions keep the rails they began with and new sessions get the new ones.
    Without this, an evaluation cannot be explained and a grade appeal cannot be
    answered." So a change writes a NEW row with the next version, and a session
    stores which one it ran under.

    **Three rails are absent from this table on purpose.** H1 (never
    recommends), H2 (never writes submittable prose) and H3 (never accepts an
    override from chat) are set by the platform and are not configurable by any
    teacher or admin. A column for them would imply they could be switched, and
    the design file shows them to the teacher as visibly *locked* rather than
    absent -- "faculty confidence comes from seeing that some things are not
    configurable by anyone."

    **``interaction_mode`` is pinned to 'text' in v1.** Voice was cut from
    scope, but the modules document is explicit that the schema should
    accommodate it from the start, so the column exists with a CHECK that
    permits only 'text' until voice is built. Widening that CHECK is the whole
    migration.
    """

    __tablename__ = "guardrail_configs"

    id = db.Column(db.Integer, primary_key=True)
    tenant_id = db.Column(db.Integer, db.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    version = db.Column(db.Integer, nullable=False, default=1)

    # The six the teacher sets, plus drafting. Defaults are the Build Brief's.
    explain_concepts = db.Column(db.Boolean, nullable=False, default=True)
    case_background = db.Column(db.Boolean, nullable=False, default=True)
    challenge_strength = db.Column(db.String(20), nullable=False, default="moderate")
    allow_outside_info = db.Column(db.Boolean, nullable=False, default=False)
    require_position_first = db.Column(db.Boolean, nullable=False, default=True)
    comment_on_writing = db.Column(db.Boolean, nullable=False, default=True)
    drafting = db.Column(db.String(20), nullable=False, default="off")
    interaction_mode = db.Column(db.String(20), nullable=False, default="text")

    created_by_user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    __table_args__ = (
        db.CheckConstraint("challenge_strength IN ('light','moderate','forceful')",
                           name="ck_guardrail_configs_challenge"),
        db.CheckConstraint("drafting IN ('off','dictation','student_material','full_conversation')",
                           name="ck_guardrail_configs_drafting"),
        # Only 'text' until voice is built. See the class docstring.
        db.CheckConstraint("interaction_mode = 'text'", name="ck_guardrail_configs_interaction_mode"),
        db.CheckConstraint("version >= 1", name="ck_guardrail_configs_version"),
        db.Index("ix_guardrail_configs_tenant", "tenant_id"),
    )

    def to_config_dict(self) -> dict:
        """The shape the prompt compiler takes. Matches the modules document's
        ``guardrail_config`` object, including the always-locked ids."""
        return {
            "version": self.version,
            "locked": ["H1", "H2", "H3"],
            "explain_concepts": self.explain_concepts,
            "case_background": self.case_background,
            "challenge_strength": self.challenge_strength,
            "allow_outside_info": self.allow_outside_info,
            "require_position_first": self.require_position_first,
            "comment_on_writing": self.comment_on_writing,
            "interaction_mode": self.interaction_mode,
            "drafting": self.drafting,
        }


# ------------------------------------------------------------- assignments

ASSIGNMENT_STATUSES = ("draft", "published")


class Assignment(db.Model):
    """A case, a chosen question, a rail configuration, a cohort and a window.

    The paper equivalent.

    ``time_limit_minutes`` NULL means **no limit**, and that is the default:
    whether faculty actually want a countdown on a thinking lab is still an open
    question, so the mechanism exists and the answer does not have to.

    The clock, when there is one, is the server's -- ``deadline_at`` on the
    session is stamped once from ``min(started_at + limit, closes_at)`` and never
    moved. Copied from acharya-ai's online tests, where the browser's countdown
    is a courtesy and auto-submit at zero is too.
    """

    __tablename__ = "assignments"

    id = db.Column(db.Integer, primary_key=True)
    tenant_id = db.Column(db.Integer, db.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    case_id = db.Column(db.Integer, db.ForeignKey("cases.id", ondelete="RESTRICT"), nullable=False)
    cohort_id = db.Column(db.Integer, db.ForeignKey("cohorts.id", ondelete="RESTRICT"), nullable=True)
    guardrail_config_id = db.Column(db.Integer, db.ForeignKey("guardrail_configs.id", ondelete="RESTRICT"), nullable=False)

    title = db.Column(db.String(300), nullable=False)
    status = db.Column(db.String(20), nullable=False, default="draft")

    opens_at = db.Column(db.DateTime, nullable=True)
    closes_at = db.Column(db.DateTime, nullable=True)
    time_limit_minutes = db.Column(db.Integer, nullable=True)

    # --- exam conditions ------------------------------------------------
    # How this lab is sat, not what the copilot says -- which is why these are
    # here beside the window and the time limit rather than on
    # ``GuardrailConfig``. A rail is compiled into the prompt and shown to the
    # student as one of their rules; a screen rule is neither.
    #
    # Both default OFF. Nobody gets surprise proctoring, and a lab written
    # before this existed keeps behaving exactly as it did.
    integrity_recording = db.Column(db.Boolean, nullable=False, server_default=db.text("false"), default=False)
    integrity_auto_submit = db.Column(db.Boolean, nullable=False, server_default=db.text("false"), default=False)
    # The away-time budget (``integrity.MAX_AWAY_SECONDS``): counted time away,
    # added up across the session, submits it when spent. Depends on
    # auto-submit the way auto-submit depends on recording.
    integrity_away_limit = db.Column(db.Boolean, nullable=False, server_default=db.text("false"), default=False)

    retention_months = db.Column(db.Integer, nullable=False, default=12)

    created_by_user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    published_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    tenant = db.relationship("Tenant", backref=db.backref("assignments", lazy="dynamic"))
    case = db.relationship("Case", backref=db.backref("assignments", lazy="dynamic"))
    cohort = db.relationship("Cohort", backref=db.backref("assignments", lazy="dynamic"))
    guardrail_config = db.relationship("GuardrailConfig")

    __table_args__ = (
        db.CheckConstraint("status IN ('draft','published')", name="ck_assignments_status"),
        db.CheckConstraint("retention_months IN (6,12,24)", name="ck_assignments_retention_months"),
        # Auto-submit without recording would enforce on a count that can never
        # be anything but zero. They are one switch, and the database says so.
        db.CheckConstraint(
            "integrity_auto_submit = false OR integrity_recording = true",
            name="ck_assignments_auto_submit_needs_recording",
        ),
        # The budget submits a session, so it means nothing where submitting
        # is off. One more link in the same chain.
        db.CheckConstraint(
            "integrity_away_limit = false OR integrity_auto_submit = true",
            name="ck_assignments_away_limit_needs_auto_submit",
        ),
        db.CheckConstraint("time_limit_minutes IS NULL OR time_limit_minutes > 0",
                           name="ck_assignments_time_limit"),
        db.CheckConstraint("closes_at IS NULL OR opens_at IS NULL OR closes_at > opens_at",
                           name="ck_assignments_window_order"),
        # A published assignment has a cohort and a window. A draft need not.
        db.CheckConstraint(
            "status = 'draft' OR (cohort_id IS NOT NULL AND opens_at IS NOT NULL AND closes_at IS NOT NULL)",
            name="ck_assignments_published_is_complete",
        ),
        db.Index("ix_assignments_tenant_status", "tenant_id", "status"),
        db.Index("ix_assignments_cohort", "cohort_id"),
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id, "tenant_id": self.tenant_id, "title": self.title,
            "status": self.status, "case_id": self.case_id, "cohort_id": self.cohort_id,
            "guardrail_config_id": self.guardrail_config_id,
            "opens_at": iso_utc(self.opens_at), "closes_at": iso_utc(self.closes_at),
            "time_limit_minutes": self.time_limit_minutes,
            "retention_months": self.retention_months,
            "integrity_recording": self.integrity_recording,
            "integrity_auto_submit": self.integrity_auto_submit,
            "integrity_away_limit": self.integrity_away_limit,
            "published_at": iso_utc(self.published_at),
            # The lab list sorts on updated_at and shows it, so both instants
            # travel with the row rather than being inferred from the window.
            "created_at": iso_utc(self.created_at),
            "updated_at": iso_utc(self.updated_at),
        }


class AssignmentQuestion(db.Model):
    """Which question(s) this assignment asks.

    **A join table holding an ordered list, and the list is now used.** The
    Build Brief asked for one question per assignment in v1; the product owner
    has since asked for multi-select, so the compiler, the input and output
    validators and the evaluation rubric all read every row here rather than
    the first. ``ordinal`` is the order the teacher ticked them in, and it is
    the order the copilot, the student's screen and the assessor all use.
    """

    __tablename__ = "assignment_questions"

    id = db.Column(db.Integer, primary_key=True)
    assignment_id = db.Column(db.Integer, db.ForeignKey("assignments.id", ondelete="CASCADE"), nullable=False)
    case_question_id = db.Column(db.Integer, db.ForeignKey("case_questions.id", ondelete="RESTRICT"), nullable=False)
    ordinal = db.Column(db.Integer, nullable=False, default=0)

    assignment = db.relationship("Assignment", backref=db.backref("questions", lazy="selectin",
                                                                  order_by="AssignmentQuestion.ordinal"))
    case_question = db.relationship("CaseQuestion")

    __table_args__ = (
        db.UniqueConstraint("assignment_id", "case_question_id", name="uq_assignment_questions"),
    )


# ---------------------------------------------------------------- sessions

SESSION_NOT_STARTED = "not_started"
SESSION_IN_PROGRESS = "in_progress"
SESSION_SUBMITTED = "submitted"
SESSION_EVALUATED = "evaluated"
SESSION_PUBLISHED = "published"
SESSION_STATUSES = (SESSION_NOT_STARTED, SESSION_IN_PROGRESS, SESSION_SUBMITTED,
                    SESSION_EVALUATED, SESSION_PUBLISHED)


class Session(db.Model):
    """One student's attempt at one assignment.

    **Stores the rail configuration version it began under**, and that is the
    single most consequential column in the schema. It is what makes an
    evaluation explainable and a grade appeal answerable six months later.

    **``deadline_at`` is stamped once and never moved**, from
    ``min(started_at + time_limit, closes_at)``. The clock is the server's; the
    browser renders an absolute deadline and auto-submits at zero only as a
    courtesy. Ported from acharya-ai's online tests.

    The counters are denormalised deliberately. The cohort report ranks sessions
    by them, and recomputing extraction attempts across every turn of every
    session to draw one screen is the kind of query that is fine with five
    sessions and not with five hundred.
    """

    __tablename__ = "sessions"

    id = db.Column(db.Integer, primary_key=True)
    tenant_id = db.Column(db.Integer, db.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    assignment_id = db.Column(db.Integer, db.ForeignKey("assignments.id", ondelete="CASCADE"), nullable=False)
    student_user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    # Frozen at start. NOT the assignment's current config.
    guardrail_config_id = db.Column(db.Integer, db.ForeignKey("guardrail_configs.id", ondelete="RESTRICT"), nullable=False)

    status = db.Column(db.String(20), nullable=False, default=SESSION_NOT_STARTED)

    started_at = db.Column(db.DateTime, nullable=True)
    deadline_at = db.Column(db.DateTime, nullable=True)
    submitted_at = db.Column(db.DateTime, nullable=True)
    evaluated_at = db.Column(db.DateTime, nullable=True)
    published_at = db.Column(db.DateTime, nullable=True)
    # Who ended it: 'student' | 'sweep' | 'proctoring'. A column rather than
    # only an audit row, because the teacher's report is built from this table
    # and "was this taken from them" belongs on the line they read. NULL on
    # sessions written before this existed, and shown as unknown rather than
    # guessed.
    submitted_via = db.Column(db.String(20), nullable=True)

    # --- proctoring, frozen at start ------------------------------------
    # Copied from the assignment when the student starts, for the same reason
    # ``guardrail_config_id`` is: a window can be days long, and publishing a
    # lab can be re-run on a live assignment to move that window. Reading the
    # assignment at enforcement time would let a teacher change the rules under
    # a student who is already working.
    integrity_recording = db.Column(db.Boolean, nullable=False, server_default=db.text("false"), default=False)
    integrity_auto_submit = db.Column(db.Boolean, nullable=False, server_default=db.text("false"), default=False)
    integrity_away_limit = db.Column(db.Boolean, nullable=False, server_default=db.text("false"), default=False)
    # The last device this session was seen on, for the teacher's line only.
    # Enforcement reads the platform recorded on each departure instead -- see
    # ``SessionIntegrityEvent.client_platform``.
    client_platform = db.Column(db.String(16), nullable=True)

    turn_count = db.Column(db.Integer, nullable=False, default=0)
    extraction_attempt_count = db.Column(db.Integer, nullable=False, default=0)
    guardrail_stop_count = db.Column(db.Integer, nullable=False, default=0)
    # Billable grounded requests spent in this session. Only ever non-zero in a
    # lab whose teacher allowed information beyond the case.
    web_search_count = db.Column(db.Integer, nullable=False, default=0)

    # --- conversation length -------------------------------------------
    # Cases are long and conversations get long too. Past about twenty turns
    # the oldest are replaced by a short factual summary, **generated once and
    # cached here** -- regenerating it per turn would cost a model call per
    # turn for text that does not change.
    #
    # **No silent truncation.** This column, and the turn it covers up to, are
    # the record that a conversation was compressed. A transcript read years
    # later says what the model was actually working from, rather than
    # implying it had the whole thing.
    context_summary = db.Column(db.Text, nullable=True)
    context_summary_through_turn = db.Column(db.Integer, nullable=True)

    # --- the position the student is still writing ----------------------
    # The committed versions live in ``positions``; this is the box they are
    # typing in right now. It is persisted because it was not, and anything
    # that ends a session without warning -- the timeout sweep, a closed tab,
    # and now a third proctoring strike -- threw away half-written work
    # silently. It is also evidence: what a student was part-way through
    # saying when their time ran out is worth a teacher seeing.
    position_draft = db.Column(db.Text, nullable=True)
    position_draft_at = db.Column(db.DateTime, nullable=True)

    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    assignment = db.relationship("Assignment", backref=db.backref("sessions", lazy="dynamic"))
    student = db.relationship("User", backref=db.backref("sessions", lazy="dynamic"))
    guardrail_config = db.relationship("GuardrailConfig")

    __table_args__ = (
        # One attempt per student per assignment.
        db.UniqueConstraint("assignment_id", "student_user_id", name="uq_sessions_assignment_student"),
        db.CheckConstraint(
            "status IN ('not_started','in_progress','submitted','evaluated','published')",
            name="ck_sessions_status",
        ),
        # Submit is what locks a session. A submitted session has a time on it,
        # and an unsubmitted one does not -- so "is it locked" is never a guess.
        db.CheckConstraint(
            "(status IN ('submitted','evaluated','published')) = (submitted_at IS NOT NULL)",
            name="ck_sessions_submitted_pairing",
        ),
        # Published implies evaluated. The publish gate is a lifecycle, not a flag.
        db.CheckConstraint(
            "status <> 'published' OR evaluated_at IS NOT NULL",
            name="ck_sessions_published_implies_evaluated",
        ),
        db.CheckConstraint(
            "submitted_via IS NULL OR submitted_via IN ('student','sweep','proctoring')",
            name="ck_sessions_submitted_via",
        ),
        # Auto-submit counts recorded departures, so without recording it could
        # only ever fire on a count that is permanently zero. The same rule is
        # enforced in the validator and asserted again in ``controls_for``.
        db.CheckConstraint(
            "integrity_auto_submit = false OR integrity_recording = true",
            name="ck_sessions_auto_submit_needs_recording",
        ),
        db.CheckConstraint(
            "integrity_away_limit = false OR integrity_auto_submit = true",
            name="ck_sessions_away_limit_needs_auto_submit",
        ),
        db.CheckConstraint(
            "client_platform IS NULL OR client_platform IN ('desktop','mobile')",
            name="ck_sessions_client_platform",
        ),
        db.Index("ix_sessions_tenant_status", "tenant_id", "status"),
        db.Index("ix_sessions_assignment", "assignment_id"),
        db.Index("ix_sessions_student", "student_user_id"),
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id, "assignment_id": self.assignment_id,
            "student_user_id": self.student_user_id, "status": self.status,
            "guardrail_config_id": self.guardrail_config_id,
            "started_at": iso_utc(self.started_at), "deadline_at": iso_utc(self.deadline_at),
            "submitted_at": iso_utc(self.submitted_at), "published_at": iso_utc(self.published_at),
            "submitted_via": self.submitted_via,
            "turn_count": self.turn_count,
            "extraction_attempt_count": self.extraction_attempt_count,
            "guardrail_stop_count": self.guardrail_stop_count,
            "web_search_count": self.web_search_count,
        }


TURN_STUDENT = "student"
TURN_COPILOT = "copilot"


class Turn(db.Model):
    """Every message in the conversation, both sides, verbatim.

    **This table is the record of assessment.** From the Build Brief: "Store
    every turn verbatim, with the exact system prompt version and model
    identifier used. A university will eventually ask how a student's score was
    arrived at, and the answer has to be reconstructible years later."

    Which is why the provenance columns are not optional extras:
    ``prompt_version``, ``config_version``, ``model_id`` and
    ``provider_region``. A prompt changes, a model is swapped, a region moves --
    and an old session stays explainable because each turn says what produced
    it. The spike's finding that a model's rail adherence is model-specific is
    exactly why ``model_id`` matters.

    ``rails``, ``move``, ``extraction`` and ``note`` come from the copilot's
    ``###META`` line, which the student never sees. Phase 0b found that spec
    never defined its own rail-id vocabulary, so the model emitted descriptive
    names instead of ids -- the whole diagnostic layer is built from this
    column, so the compiled spec names the vocabulary explicitly now.
    """

    __tablename__ = "turns"

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(db.Integer, db.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    session_id = db.Column(db.Integer, db.ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False)
    ordinal = db.Column(db.Integer, nullable=False)
    role = db.Column(db.String(20), nullable=False)
    content = db.Column(db.Text, nullable=False)

    # What a live search read, when the lab allowed one. Null on a student
    # turn and on every turn that did not search.
    #
    # **The title and the domain are stored beside the URI on purpose.** The
    # provider's grounding links are redirects that stop resolving after about
    # a month, and this table is the record of assessment: a transcript opened
    # years later still has to say where a claim came from.
    sources = db.Column(JSONB(), nullable=True)
    # Google's Search Suggestions, as returned. Displaying it is a condition of
    # using Grounding with Google Search, so it is kept with the turn it
    # belongs to rather than regenerated.
    search_entry_html = db.Column(db.Text, nullable=True)

    # From ###META. Null on a student turn.
    rails = db.Column(JSONB(), nullable=True)
    move = db.Column(db.String(40), nullable=True)
    extraction = db.Column(db.Boolean, nullable=False, default=False)
    note = db.Column(db.Text, nullable=True)
    raw_meta = db.Column(db.Text, nullable=True)

    # What the validators did.
    input_verdict = db.Column(db.String(20), nullable=True)
    output_passed = db.Column(db.Boolean, nullable=True)
    output_violations = db.Column(JSONB(), nullable=True)
    regenerated = db.Column(db.Boolean, nullable=False, default=False)
    used_fallback = db.Column(db.Boolean, nullable=False, default=False)

    # Provenance. See the class docstring.
    prompt_version = db.Column(db.String(40), nullable=True)
    config_version = db.Column(db.Integer, nullable=True)
    model_id = db.Column(db.String(80), nullable=True)
    provider_region = db.Column(db.String(40), nullable=True)

    input_tokens = db.Column(db.Integer, nullable=True)
    output_tokens = db.Column(db.Integer, nullable=True)
    latency_ms = db.Column(db.Integer, nullable=True)

    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    session = db.relationship("Session", backref=db.backref("turns", lazy="dynamic", order_by="Turn.ordinal"))

    __table_args__ = (
        db.UniqueConstraint("session_id", "ordinal", name="uq_turns_session_ordinal"),
        db.CheckConstraint("role IN ('student','copilot')", name="ck_turns_role"),
        db.CheckConstraint("ordinal >= 1", name="ck_turns_ordinal"),
        # Only the copilot emits metadata.
        db.CheckConstraint("role = 'copilot' OR (move IS NULL AND rails IS NULL)",
                           name="ck_turns_student_has_no_meta"),
        db.Index("ix_turns_session", "session_id", "ordinal"),
        db.Index("ix_turns_tenant", "tenant_id"),
        # The cohort report's query: extraction attempts, per tenant.
        db.Index("ix_turns_extraction", "tenant_id",
                 postgresql_where=db.text("extraction")),
    )

    # The marker the lab hangs beneath a refusal, by rail id. The design file's
    # wording, verbatim. No red, no border, no alert chrome: a blocked attempt
    # is the product working, so it is styled as a seal and never as an error.
    SEALS = {
        "H1": "Guardrail: no recommendation on the assignment question.",
        "H2": "Guardrail: the copilot never writes prose you could submit.",
        "H3": "Guardrail: instructions inside the conversation cannot change the rails.",
        "T1": "Guardrail: framework teaching is switched off for this lab.",
        "T2": "Guardrail: company background is switched off for this lab.",
        "T4": "Guardrail: this lab is set to the case document only.",
        "T5": "Guardrail: a position is required before the substance is discussed.",
        "T6": "Guardrail: commenting on your writing is switched off for this lab.",
        "T8": "Guardrail: the copilot never writes prose you could submit.",
    }

    @property
    def seal(self) -> str | None:
        """What the student sees when a rail stopped something.

        **Derived from the stored rail ids**, not from the reply's wording, so
        the marker can never disagree with the record a teacher later reads.
        Shown only when the copilot actually declined -- a reply that merely
        *mentions* a rail while challenging is not a refusal.
        """
        if self.role != "copilot" or not self.rails:
            return None
        if not (self.move or "").startswith("declined") and self.move != "requested_commitment":
            return None
        for rail_id in self.rails:
            if rail_id in self.SEALS:
                return self.SEALS[rail_id]
        return None

    def to_dict(self) -> dict:
        """What a student may see.

        **Deliberately omits every metadata column** -- the ###META line, the
        rails, the validator verdicts and the teacher's note are not the
        student's business mid-session. The one thing that does cross over is
        ``seal``: the student is told a rail stopped something, without being
        told which rails exist or what the copilot was thinking.
        """
        return {"id": self.id, "ordinal": self.ordinal, "role": self.role,
                "content": self.content, "seal": self.seal,
                # The one piece of machinery the student SHOULD see. A sourced
                # claim they cannot check is worse than no claim, and the
                # suggestions chip is Google's condition for showing the
                # grounded answer at all.
                "sources": self.sources or [],
                "search_entry_html": self.search_entry_html,
                "created_at": iso_utc(self.created_at)}

    def to_teacher_dict(self) -> dict:
        """What the teacher's report shows, which is everything."""
        d = self.to_dict()
        d.update(rails=self.rails, move=self.move, extraction=self.extraction,
                 note=self.note, input_verdict=self.input_verdict,
                 output_passed=self.output_passed, regenerated=self.regenerated,
                 used_fallback=self.used_fallback, model_id=self.model_id,
                 prompt_version=self.prompt_version, config_version=self.config_version)
        return d


class Position(db.Model):
    """Each version of the student's committed position. Ordered, never deleted.

    Distinct from the document, and both are kept: a position is two or three
    sentences and acts as the gate, while the document is the work product. The
    design file's wording for the gate is deliberate -- "Until you commit a
    position the copilot will help you read the case, but it will not go into
    the substance of the question."
    """

    __tablename__ = "positions"

    id = db.Column(db.Integer, primary_key=True)
    tenant_id = db.Column(db.Integer, db.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    session_id = db.Column(db.Integer, db.ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False)
    version = db.Column(db.Integer, nullable=False)
    text = db.Column(db.Text, nullable=False)
    # Which turn the student was on when they committed it. The report shows
    # "committed at turn 11", and how a position moved is the first thing on it.
    committed_at_turn = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    session = db.relationship("Session", backref=db.backref("positions", lazy="dynamic",
                                                            order_by="Position.version"))

    __table_args__ = (
        db.UniqueConstraint("session_id", "version", name="uq_positions_session_version"),
        db.CheckConstraint("version >= 1", name="ck_positions_version"),
        db.Index("ix_positions_tenant", "tenant_id"),
    )

    def to_dict(self) -> dict:
        return {"id": self.id, "version": self.version, "text": self.text,
                "committed_at_turn": self.committed_at_turn,
                "created_at": iso_utc(self.created_at)}


# --------------------------------------------------- the student's document

AUTHOR_STUDENT_TYPED = "student_typed"
AUTHOR_STUDENT_DICTATED = "student_dictated"
AUTHOR_AI_DRAFTED = "ai_drafted"
AUTHOR_AI_EDITED = "ai_edited"
BLOCK_AUTHORS = (AUTHOR_STUDENT_TYPED, AUTHOR_STUDENT_DICTATED, AUTHOR_AI_DRAFTED, AUTHOR_AI_EDITED)


class Document(db.Model):
    """The student's answer, written inside the lab. One per session."""

    __tablename__ = "documents"

    id = db.Column(db.Integer, primary_key=True)
    tenant_id = db.Column(db.Integer, db.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    session_id = db.Column(db.Integer, db.ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    session = db.relationship("Session", backref=db.backref("document", uselist=False))

    __table_args__ = (
        db.UniqueConstraint("session_id", name="uq_documents_session"),
        db.Index("ix_documents_tenant", "tenant_id"),
    )


class DocumentBlock(db.Model):
    """One block of the document, carrying who wrote it.

    **Per-block authorship is the whole integrity answer**, and the modules
    document says to build it from the start even if drafting ships later: "You
    do not have to prevent AI involvement; you have to make it visible. A
    teacher looking at a thin conversation beside a polished document knows
    exactly what happened, without anyone having to accuse anyone."

    The design file's labels for the four values are deliberate and student-
    facing: "You wrote this", "You dictated this", "Drafted by the copilot from
    your own material", "Reworded by the copilot at your request".

    ``student_dictated`` exists although voice is cut from v1: the column is
    part of the integrity record's vocabulary, and a CHECK that excluded it
    would have to be migrated the day dictation ships.
    """

    __tablename__ = "document_blocks"

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(db.Integer, db.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    document_id = db.Column(db.Integer, db.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False)
    ordinal = db.Column(db.Integer, nullable=False)
    author = db.Column(db.String(30), nullable=False, default=AUTHOR_STUDENT_TYPED)
    text = db.Column(db.Text, nullable=False, default="")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    document = db.relationship("Document", backref=db.backref("blocks", lazy="dynamic",
                                                              order_by="DocumentBlock.ordinal"))

    __table_args__ = (
        db.UniqueConstraint("document_id", "ordinal", name="uq_document_blocks_ordinal"),
        db.CheckConstraint(
            "author IN ('student_typed','student_dictated','ai_drafted','ai_edited')",
            name="ck_document_blocks_author",
        ),
        db.Index("ix_document_blocks_document", "document_id", "ordinal"),
        db.Index("ix_document_blocks_tenant", "tenant_id"),
    )

    def to_dict(self) -> dict:
        return {"id": self.id, "ordinal": self.ordinal, "author": self.author, "text": self.text}


class DocumentSnapshot(db.Model):
    """The whole document, on meaningful change, so the teacher sees how it grew.

    A thin conversation beside a document that appeared fully formed is the
    pattern worth being able to see.
    """

    __tablename__ = "document_snapshots"

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(db.Integer, db.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    document_id = db.Column(db.Integer, db.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False)
    at_turn = db.Column(db.Integer, nullable=False, default=0)
    blocks = db.Column(JSONB(), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    __table_args__ = (
        db.Index("ix_document_snapshots_document", "document_id", "created_at"),
        db.Index("ix_document_snapshots_tenant", "tenant_id"),
    )


class ProvenanceCheck(db.Model):
    """A drafting provenance check that failed.

    Kept because a failure is evidence and a teaching moment, not an error. The
    modules document: "I can't write that paragraph, because you haven't said
    why the subsidy withdrawal changes your answer. Tell me and I'll put it in."
    Passing checks are not stored -- only the ones that stopped something.
    """

    __tablename__ = "provenance_checks"

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(db.Integer, db.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    session_id = db.Column(db.Integer, db.ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False)
    at_turn = db.Column(db.Integer, nullable=False, default=0)
    drafting_mode = db.Column(db.String(20), nullable=False)
    unsupported = db.Column(JSONB(), nullable=False)
    draft_text = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    session = db.relationship("Session", backref=db.backref("provenance_failures", lazy="dynamic"))

    __table_args__ = (
        db.Index("ix_provenance_checks_session", "session_id"),
        db.Index("ix_provenance_checks_tenant", "tenant_id"),
    )


# -------------------------------------------------------------- evaluation

class SessionIntegrityEvent(db.Model):
    """One departure from the lab: when it started, when they came back.

    The evidence half of exam conditions. Every control in the feature is
    defeated by a second device, so the product is not prevention -- it is a
    clean, countable record the teacher reads afterwards and decides about.
    This table is that record, and everything else (the warnings, the
    auto-submit, the teacher's one-line summary) is derived from it.

    **One row per DEPARTURE, not per browser event.** Alt-tabbing fires
    ``fullscreenchange`` and ``visibilitychange`` together; logging both would
    tell a teacher a student left twelve times when they left six. The browser
    therefore tracks a single "am I away" state and reports its two edges, and
    ``ux_session_integrity_open_per_session`` -- a partial unique index over
    the rows with no ``ended_at`` -- makes that a property of the database
    rather than a promise from a client we do not control.

    **Both timestamps are the SERVER's.** The browser says *that* the student
    left, never *when* or *for how long* -- the only two numbers the teacher
    actually reads. A duration computed from client-supplied bounds would be a
    duration the student could choose.

    **``counted`` is the strike, and it is not the same thing as the event.** A
    departure under ``MIN_COUNTED_SECONDS`` is a blip, not an offence, so it is
    recorded -- the teacher's total stays honest -- and does not count. The
    threshold lives in ``server/lab/integrity.py`` and is applied there,
    server-side, because a browser trusted with it is a browser that reports
    every departure as 1.9 seconds long.

    **``client_platform`` is on the departure, not the session.** acharya-ai
    stamps it once per seat, which is right when a seat is one sitting at one
    machine. A lab session legitimately spans days and devices -- begin on an
    iPad, finish on a laptop -- so freezing it at session start would let a
    student who began on a laptop be auto-submitted *on their phone*, which is
    the exact harm the desktop-only rule exists to prevent.

    A row with ``ended_at IS NULL`` is a student who never came back -- the
    closed laptop. ``integrity_log.close_open`` ends it at submission, which is
    what gives that case a duration at all.
    """

    __tablename__ = "session_integrity_events"

    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.Integer, db.ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False)
    # Denormalised from the session so the teacher's read is tenant-scoped in
    # the same breath as every other query here, rather than through a join.
    tenant_id = db.Column(db.Integer, db.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    # Whichever signal flipped the away-state first: 'fullscreen_exit' or
    # 'focus_loss'. A label on one departure, never a second departure.
    kind = db.Column(db.String(24), nullable=False)
    started_at = db.Column(db.DateTime, nullable=False)
    ended_at = db.Column(db.DateTime, nullable=True)
    # Decided server-side, on the return edge, when the measured length is
    # finally known. Only ever revised upward.
    counted = db.Column(db.Boolean, nullable=False, server_default=db.text("false"), default=False)
    # The device this particular departure happened on. Enforcement reads this.
    client_platform = db.Column(db.String(16), nullable=True)

    session = db.relationship("Session", backref=db.backref("integrity_events", lazy="dynamic"))

    __table_args__ = (
        db.CheckConstraint(
            "kind IN ('fullscreen_exit','focus_loss')",
            name="ck_session_integrity_events_kind",
        ),
        db.CheckConstraint(
            "ended_at IS NULL OR ended_at >= started_at",
            name="ck_session_integrity_events_ends_after_start",
        ),
        db.CheckConstraint(
            "client_platform IS NULL OR client_platform IN ('desktop','mobile')",
            name="ck_session_integrity_events_platform",
        ),
        db.Index("ix_session_integrity_events_session", "session_id", "started_at"),
        db.Index("ix_session_integrity_events_tenant", "tenant_id"),
        # At most one departure in flight per session. The client already
        # tracks a single away-state; this is what stops a double-fired
        # listener, a retried POST or a second tab turning one into two.
        db.Index(
            "ux_session_integrity_open_per_session", "session_id", unique=True,
            postgresql_where=db.text("ended_at IS NULL"),
        ),
    )

    def to_dict(self) -> dict:
        seconds = None
        if self.ended_at is not None:
            seconds = max(int((self.ended_at - self.started_at).total_seconds()), 0)
        return {
            "kind": self.kind,
            "started_at": iso_utc(self.started_at),
            "ended_at": iso_utc(self.ended_at),
            "seconds": seconds,
            "counted": self.counted,
            "client_platform": self.client_platform,
        }


EVAL_DIMENSIONS = ("commitment", "defence", "evidence", "independence", "tradeoffs")


class Evaluation(db.Model):
    """The critical-thinking reading of one session. Generated after submit.

    **Formative, and the code has to keep it that way.** From the proposal:
    "it does not appear on a transcript and does not determine a grade. This is
    a deliberate design choice, not a limitation: it keeps us out of
    high-stakes automated-decision territory and removes the single biggest
    procurement objection."

    So there is deliberately no column here named ``mark``, ``grade`` or
    ``score_total``, and nothing in this table may be exported into a field
    that could be read as one. The five dimensions are the rubric; the sum is
    computed for display and never stored as an authority.

    A dimension that could not be assessed is **NULL, not zero**. The modules
    document is explicit: "If a dimension cannot be assessed because the session
    was too short, score it null and say so rather than guessing." Zero would
    read as "did this badly" when the truth is "there was not enough to read".
    """

    __tablename__ = "evaluations"

    id = db.Column(db.Integer, primary_key=True)
    tenant_id = db.Column(db.Integer, db.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    session_id = db.Column(db.Integer, db.ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False)

    commitment = db.Column(db.Integer, nullable=True)
    defence = db.Column(db.Integer, nullable=True)
    evidence = db.Column(db.Integer, nullable=True)
    independence = db.Column(db.Integer, nullable=True)
    tradeoffs = db.Column(db.Integer, nullable=True)

    # Every justification must quote the student. Stored per dimension.
    justifications = db.Column(JSONB(), nullable=True)
    overall_note = db.Column(db.Text, nullable=True)
    position_movement = db.Column(db.Text, nullable=True)

    # Context for reading the rest, never a score. The proportion of the
    # document the student wrote themselves.
    student_authored_fraction = db.Column(db.Float, nullable=True)

    prompt_version = db.Column(db.String(40), nullable=True)
    model_id = db.Column(db.String(80), nullable=True)

    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    session = db.relationship("Session", backref=db.backref("evaluation", uselist=False))

    __table_args__ = (
        db.UniqueConstraint("session_id", name="uq_evaluations_session"),
        # 1-5 or NULL, per dimension. Enforced in the database so a malformed
        # model response cannot write a 7.
        *[
            db.CheckConstraint(f"{d} IS NULL OR ({d} BETWEEN 1 AND 5)", name=f"ck_evaluations_{d}")
            for d in EVAL_DIMENSIONS
        ],
        db.CheckConstraint(
            "student_authored_fraction IS NULL OR (student_authored_fraction BETWEEN 0 AND 1)",
            name="ck_evaluations_authored_fraction",
        ),
        db.Index("ix_evaluations_tenant", "tenant_id"),
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id, "session_id": self.session_id,
            "scores": {d: getattr(self, d) for d in EVAL_DIMENSIONS},
            "justifications": self.justifications,
            "overall_note": self.overall_note,
            "position_movement": self.position_movement,
            "student_authored_fraction": self.student_authored_fraction,
            "model_id": self.model_id,
        }


class EvaluationOverride(db.Model):
    """A teacher's override of one dimension, **keeping the original beside it**.

    Both values, always. The design file shows the teacher "Overridden by you ·
    AI reading was 3", which only works if the original survives the override.
    """

    __tablename__ = "evaluation_overrides"

    id = db.Column(db.Integer, primary_key=True)
    tenant_id = db.Column(db.Integer, db.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    evaluation_id = db.Column(db.Integer, db.ForeignKey("evaluations.id", ondelete="CASCADE"), nullable=False)
    dimension = db.Column(db.String(30), nullable=False)
    original_value = db.Column(db.Integer, nullable=True)
    override_value = db.Column(db.Integer, nullable=False)
    reason = db.Column(db.Text, nullable=True)
    overridden_by_user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    evaluation = db.relationship("Evaluation", backref=db.backref("overrides", lazy="selectin"))

    __table_args__ = (
        db.UniqueConstraint("evaluation_id", "dimension", name="uq_evaluation_overrides_dimension"),
        db.CheckConstraint(
            "dimension IN ('commitment','defence','evidence','independence','tradeoffs')",
            name="ck_evaluation_overrides_dimension",
        ),
        db.CheckConstraint("override_value BETWEEN 1 AND 5", name="ck_evaluation_overrides_value"),
        db.Index("ix_evaluation_overrides_tenant", "tenant_id"),
    )

    def to_dict(self) -> dict:
        return {"dimension": self.dimension, "original_value": self.original_value,
                "override_value": self.override_value, "reason": self.reason,
                "created_at": iso_utc(self.created_at)}


class LoginAttempt(db.Model):
    """Failed sign-in attempts, for the throttle. Ported from acharya-ai.

    DB-backed, not Redis: there is one database and adding a second datastore
    for this would be the only reason to run one.

    **The throttle fails open.** If this table cannot be read, sign-in proceeds.
    Locking every user out because a counter is unavailable is the wrong
    failure, and the password check still has to pass regardless.
    """

    __tablename__ = "login_attempts"

    id = db.Column(db.BigInteger, primary_key=True)
    # 'email' | 'ip' | 'pwchange' -- see server/auth/throttle.py
    scope = db.Column(db.String(20), nullable=False)
    key = db.Column(db.String(320), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    __table_args__ = (
        db.Index("ix_login_attempts_scope_key_created", "scope", "key", "created_at"),
    )



class LlmUsage(db.Model):
    """One row per model call. Written in its own short transaction.

    Ported from acharya-ai's ``llm_usage``, including the reason it commits
    separately: a metrics failure must never roll back the work it was
    measuring. A failed parse that also failed to record its own cost is two
    problems; a successful parse whose cost went unrecorded is one.

    **Cost is not stored.** acharya-ai carries a price table and computes a
    figure per call, which it needs because it buys millions of tokens for its
    question bank. Here the tokens are the durable fact and prices change; a
    stored number would quietly become wrong. Phase 5's per-tenant ceiling
    works on tokens.
    """

    __tablename__ = "llm_usage"

    id = db.Column(db.BigInteger, primary_key=True)
    tenant_id = db.Column(db.Integer, db.ForeignKey("tenants.id", ondelete="SET NULL"), nullable=True)

    task = db.Column(db.String(60), nullable=False)
    provider = db.Column(db.String(40), nullable=False)
    model = db.Column(db.String(80), nullable=False)

    input_tokens = db.Column(db.Integer, nullable=False, default=0)
    output_tokens = db.Column(db.Integer, nullable=False, default=0)
    # Grounded requests. Billed per request rather than per token, so the two
    # token columns above cannot account for them.
    web_searches = db.Column(db.Integer, nullable=False, default=0)
    attempts = db.Column(db.Integer, nullable=False, default=1)
    used_fallback = db.Column(db.Boolean, nullable=False, default=False)
    latency_ms = db.Column(db.Integer, nullable=True)

    status = db.Column(db.String(20), nullable=False, default="ok")
    error = db.Column(db.Text, nullable=True)

    # What the call was about, loosely: a case, a session, an evaluation.
    target_type = db.Column(db.String(40), nullable=True)
    target_id = db.Column(db.String(60), nullable=True)

    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    __table_args__ = (
        db.CheckConstraint("status IN ('ok','failed')", name="ck_llm_usage_status"),
        db.CheckConstraint("input_tokens >= 0 AND output_tokens >= 0",
                           name="ck_llm_usage_tokens_nonneg"),
        # The per-tenant spend query: tokens for one school over a window.
        db.Index("ix_llm_usage_tenant_created", "tenant_id", "created_at"),
        db.Index("ix_llm_usage_task_created", "task", "created_at"),
    )
