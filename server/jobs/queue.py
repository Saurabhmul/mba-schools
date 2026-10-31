"""The durable job queue.

**Why this and not an in-process thread pool.** acharya-ai runs background work
in a ``ThreadPoolExecutor`` inside the web process, and its own
``docs/ingestion_worker_robustness_plan.md`` records the consequence as a known,
unfixed flaw:

    "Job lives in the web process -> every web deploy/restart silently kills
    in-flight ingestions."

The incident behind that sentence lost 19 of 95 completed batches, because the
stage committed once at the end instead of per batch. That document's conclusion
-- **no Celery, no broker; Postgres is already the job store** -- is inherited
here wholesale, along with the pattern its ``VendorBatchJob`` poller already
proves.

Four properties, each answering one way the naive version failed:

* **Claimed with ``SELECT ... FOR UPDATE SKIP LOCKED``**, so two workers cannot
  take the same row whatever the deploy topology. This matters more here than
  there: acharya-ai serves from a single waitress process, and whether this
  product's Render service runs one process or several is an open infra question
  (see docs/engineering/port-ledger.md section 1c). ``SKIP LOCKED`` makes us
  correct either way, which is the main reason to prefer it.
* **Heartbeats**, so a wedged job becomes visible instead of sitting in
  ``processing`` forever.
* **Checkpoints**, so a restart resumes. Our long jobs are case extraction plus
  a vision pass over a 60-page PDF, and evaluating a cohort -- both measured in
  paid model calls, so losing half of one is real money.
* **Bounded retries with backoff**, so a poison payload fails visibly rather
  than looping.
"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from server import config
from server.logger import get_logger
from server.models import (
    JOB_FAILED,
    JOB_PENDING,
    JOB_PROCESSING,
    JOB_READY,
    Job,
    db,
    utcnow,
)

logger = get_logger("jobs")

# Retry backoff, in seconds, by attempt number. Deliberately short: these are
# minutes-long jobs a teacher may be waiting on, not overnight batches.
_BACKOFF_SECONDS = (30, 120, 600)


def _backoff(attempts: int) -> timedelta:
    idx = min(max(attempts - 1, 0), len(_BACKOFF_SECONDS) - 1)
    return timedelta(seconds=_BACKOFF_SECONDS[idx])


def enqueue(kind: str, *, tenant_id: int | None = None, payload: dict | None = None,
            max_attempts: int = 3, run_after=None, commit: bool = True) -> Job:
    """Queue one job.

    Joins the caller's transaction unless ``commit`` is passed, so an action and
    the job it schedules are written together -- a case row and its extraction
    job cannot end up one without the other.
    """
    job = Job(
        kind=kind,
        tenant_id=tenant_id,
        payload=payload or {},
        max_attempts=max_attempts,
        run_after=run_after or utcnow(),
        status=JOB_PENDING,
    )
    db.session.add(job)
    if commit:
        db.session.commit()
    return job


class JobHandle:
    """What a handler is given: the row, plus the two things it must do.

    ``heartbeat()`` while working, so the reaper does not take the job back.
    ``checkpoint()`` as units complete, so a restart resumes instead of
    repeating. A handler that does neither still works -- it is just not
    resumable, and will be reclaimed if it runs longer than the stale window.
    """

    def __init__(self, job: Job):
        self.job = job

    @property
    def id(self) -> int:
        return self.job.id

    @property
    def tenant_id(self) -> int | None:
        return self.job.tenant_id

    @property
    def payload(self) -> dict:
        return self.job.payload or {}

    @property
    def checkpoint_data(self) -> dict:
        return self.job.checkpoint or {}

    def heartbeat(self) -> None:
        self.job.heartbeat_at = utcnow()
        db.session.commit()

    def checkpoint(self, data: dict) -> None:
        """Record progress, and heartbeat at the same time.

        Committed immediately and on its own, so work already done survives
        whatever happens to the rest of the job. This is the lesson from the
        incident: commit per unit, never once at the end.
        """
        self.job.checkpoint = data
        self.job.heartbeat_at = utcnow()
        db.session.commit()


def claim_next(kind: str, worker_id: str) -> JobHandle | None:
    """Take the next runnable job of this kind, or return None.

    ``SKIP LOCKED`` is what makes this safe to call from several workers at
    once: a row another transaction holds is passed over rather than waited for.
    """
    now = utcnow()
    job = db.session.execute(
        select(Job)
        .where(Job.status == JOB_PENDING, Job.kind == kind, Job.run_after <= now)
        .order_by(Job.run_after, Job.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    ).scalars().first()
    if job is None:
        db.session.rollback()
        return None

    # status and claimed_by move together: ck_jobs_claim_pairing enforces it, so
    # a half-written claim cannot look runnable.
    job.status = JOB_PROCESSING
    job.claimed_by = worker_id
    job.claimed_at = now
    job.heartbeat_at = now
    job.attempts = (job.attempts or 0) + 1
    if job.started_at is None:
        job.started_at = now
    db.session.commit()
    logger.info("job claimed", job_id=job.id, kind=kind, attempt=job.attempts, worker=worker_id)
    return JobHandle(job)


def complete(handle: JobHandle, result: dict | None = None) -> None:
    job = handle.job
    job.status = JOB_READY
    job.result = result
    job.error = None
    job.claimed_by = None
    job.claimed_at = None
    job.finished_at = utcnow()
    db.session.commit()
    logger.info("job done", job_id=job.id, kind=job.kind)


def fail(handle: JobHandle, error: str) -> None:
    """Record a failure, and decide whether it is retryable.

    A job that has attempts left goes back to ``pending`` with backoff. One that
    does not goes to ``failed`` and stays there, visible, rather than looping.
    The error text is kept on the row either way -- the reason a wedged job was
    invisible before is that nothing wrote down what happened.
    """
    job = handle.job
    job.error = error[:4000]
    job.claimed_by = None
    job.claimed_at = None
    if job.attempts < job.max_attempts:
        job.status = JOB_PENDING
        job.run_after = utcnow() + _backoff(job.attempts)
        logger.warning("job failed, will retry", job_id=job.id, kind=job.kind,
                       attempt=job.attempts, of=job.max_attempts, retry_at=str(job.run_after))
    else:
        job.status = JOB_FAILED
        job.finished_at = utcnow()
        logger.error("job failed permanently", job_id=job.id, kind=job.kind,
                     attempts=job.attempts, error=error[:300])
    db.session.commit()


def reap_stale(stale_seconds: int | None = None) -> int:
    """Return abandoned jobs to the queue. Returns how many were reaped.

    A job is abandoned if it is ``processing`` and has not heartbeat within the
    window -- which is what a deploy, a crash or a wedged provider call looks
    like from the outside. Without this, such a job sits in ``processing``
    forever and nobody finds out.

    A reaped job keeps its attempt count, so a payload that reliably wedges a
    worker eventually exhausts its retries instead of cycling indefinitely.
    """
    window = stale_seconds if stale_seconds is not None else config.job_heartbeat_stale_seconds()
    cutoff = utcnow() - timedelta(seconds=window)
    stale = db.session.execute(
        select(Job)
        .where(Job.status == JOB_PROCESSING, Job.heartbeat_at < cutoff)
        .with_for_update(skip_locked=True)
    ).scalars().all()

    for job in stale:
        logger.warning("reaping abandoned job", job_id=job.id, kind=job.kind,
                       claimed_by=job.claimed_by, last_heartbeat=str(job.heartbeat_at))
        job.claimed_by = None
        job.claimed_at = None
        if job.attempts < job.max_attempts:
            job.status = JOB_PENDING
            job.run_after = utcnow()
        else:
            job.status = JOB_FAILED
            job.error = (job.error or "") + "\nAbandoned: no heartbeat, and no attempts left."
            job.finished_at = utcnow()
    db.session.commit()
    return len(stale)
