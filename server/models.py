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
from sqlalchemy.dialects.postgresql import JSONB

db = SQLAlchemy()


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

    settings = db.Column(JSONB, nullable=False, default=dict)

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

    # The licence confirmation, recorded as who and when. No FK to users yet --
    # that table arrives in Phase 1B, which adds the constraint.
    licence_confirmed_by_user_id = db.Column(db.Integer, nullable=True)
    licence_confirmed_at = db.Column(db.DateTime, nullable=True)

    # Derived from the tenant policy and the assignment window. Null means not
    # yet assigned, so nothing is deleted before a teacher has used it.
    retention_until = db.Column(db.DateTime, nullable=True)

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
    # No FK yet: users arrives in Phase 1B, which adds the constraint.
    actor_user_id = db.Column(db.Integer, nullable=True)

    action = db.Column(db.String(120), nullable=False)
    target_type = db.Column(db.String(60), nullable=True)
    target_id = db.Column(db.String(60), nullable=True)
    meta = db.Column(JSONB, nullable=True)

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

    payload = db.Column(JSONB, nullable=False, default=dict)
    checkpoint = db.Column(JSONB, nullable=True)
    result = db.Column(JSONB, nullable=True)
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
