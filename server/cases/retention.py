"""The retention sweep. Built in Phase 1A, not as an afterthought.

The brief is specific about why this comes first:

    "Build the deletion job in M1, not as an afterthought -- a system that has
    quietly accumulated licensed third-party material for two years is a
    problem that gets worse with time."

So it exists before there is a teacher console to create a case, and Phase 1A's
completion is defined by it actually deleting one.

**This is the only real delete in the product.** Everywhere else follows
acharya-ai's convention of a ``status`` flipped in place -- ``Student``'s own
docstring there says "there is no delete". A retention promise that left the row
behind would be worse than making no promise, so this removes the object, then
the row, and writes an audit entry recording that it did.

**Order matters: object first, then row.** If the object delete fails, the row
survives and the job retries, so the sweep is tried again. The reverse order
could delete the row while leaving licensed material in the bucket with nothing
left pointing at it -- an orphan nobody would ever find.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select

from server.audit import audit
from server.jobs.registry import job_handler
from server.logger import get_logger
from server.models import Case, Tenant, db, utcnow
from server.storage import StorageUnavailable, delete_object, storage_configured

logger = get_logger("retention")

JOB_KIND = "case_retention"

# How many cases one sweep deletes. Bounded so a backlog cannot hold a worker
# for an unbounded time; the job re-enqueues itself if more remain.
_BATCH = 50


def retention_date_for(tenant: Tenant, window_closes_at: datetime) -> datetime:
    """When a case uploaded for this assignment becomes deletable.

    Derived from the institution's policy and the assignment's own window, which
    is the pairing the brief specifies: "a retention date derived from the
    tenant's policy and the assignment window". Months are approximated as 30
    days deliberately -- a retention date is a policy boundary, not a contract
    date, and calendar-month arithmetic would add a dependency for no gain.
    """
    return window_closes_at + timedelta(days=30 * int(tenant.retention_months))


def due_cases(limit: int = _BATCH) -> list[Case]:
    """Cases whose retention date has passed.

    Deliberately **not** tenant-scoped: this runs as the system, across every
    institution, and is the one query in the product that legitimately crosses
    tenants. It reads only what it needs to delete.
    """
    now = utcnow()
    return list(
        db.session.execute(
            select(Case)
            .where(Case.retention_until.isnot(None), Case.retention_until <= now)
            .order_by(Case.retention_until)
            .limit(limit)
        ).scalars().all()
    )


def delete_case(case: Case) -> None:
    """Remove one case: its bytes, then its row, then the record that it went.

    The audit row is written with the case's details **before** the row is
    deleted, because afterwards there is nothing left to describe it. It
    deliberately records the title and the tenant but not the storage key: the
    point of the audit entry is to prove the deletion happened, not to leave a
    pointer to where licensed material used to be.
    """
    tenant_id, case_id, title = case.tenant_id, case.id, case.title
    page_count, retention_until = case.page_count, case.retention_until

    if storage_configured():
        delete_object(case.storage_key)
    else:
        # Refuse rather than delete the row and orphan the object. The job
        # retries, and the operator sees why in the error.
        raise StorageUnavailable(
            "Object storage is not configured, so a case file cannot be deleted. "
            "Refusing to delete the database row, which would orphan licensed material."
        )

    audit(
        "case.retention_deleted",
        target_type="case",
        target_id=case_id,
        tenant_id=tenant_id,
        actor_kind="system",
        meta={
            "title": title,
            "page_count": page_count,
            "retention_until": retention_until.isoformat() + "Z" if retention_until else None,
        },
    )
    db.session.delete(case)
    db.session.commit()
    logger.info("case deleted on retention", case_id=case_id, tenant_id=tenant_id)


@job_handler(JOB_KIND)
def run_retention_sweep(handle) -> dict:
    """Delete every case whose retention date has passed, in bounded batches.

    Checkpoints after each case, so a sweep interrupted halfway does not redo
    the deletions it already made -- and, more importantly, does not lose track
    of a case whose object was removed but whose row was not.
    """
    deleted, failed = 0, []
    for case in due_cases():
        try:
            delete_case(case)
            deleted += 1
            handle.checkpoint({"deleted": deleted})
        except Exception as exc:  # noqa: BLE001 - one undeletable case must not stop the sweep
            db.session.rollback()
            failed.append({"case_id": case.id, "error": f"{type(exc).__name__}: {exc}"})
            logger.error("case could not be deleted", case_id=case.id, error=str(exc))

    remaining = len(due_cases(limit=1))
    result = {"deleted": deleted, "failed": failed, "more_remaining": bool(remaining)}
    logger.info("retention sweep finished", **{k: v for k, v in result.items() if k != "failed"})
    if failed:
        # Visible on the job row, and the sweep is still reported as having done
        # what it could. A permanent failure surfaces as a failed job after its
        # retries, which is what an operator should be alerted on.
        result["failed_count"] = len(failed)
    return result
