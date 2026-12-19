"""The durable job queue.

Every test here corresponds to a way acharya-ai's in-process pool failed, as
recorded in its own ``docs/ingestion_worker_robustness_plan.md``. The point of
this queue is that a deploy, a crash or a wedged provider call cannot lose work.
"""
from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy.exc import IntegrityError

from server.jobs import claim_next, enqueue, reap_stale
from server.jobs import queue as q
from server.models import JOB_FAILED, JOB_PENDING, JOB_PROCESSING, JOB_READY, Job, utcnow


def test_enqueue_then_claim(db, tenant):
    enqueue("case_extraction", tenant_id=tenant.id, payload={"case_id": 1})
    h = claim_next("case_extraction", "worker-1")
    assert h is not None
    assert h.payload == {"case_id": 1}
    assert h.job.status == JOB_PROCESSING
    assert h.job.claimed_by == "worker-1"
    assert h.job.attempts == 1
    assert h.job.heartbeat_at is not None


def test_a_claimed_job_is_not_claimed_twice(db, tenant):
    """What SKIP LOCKED buys. Two workers, one job, one winner."""
    enqueue("case_extraction", tenant_id=tenant.id)
    assert claim_next("case_extraction", "worker-1") is not None
    assert claim_next("case_extraction", "worker-2") is None


def test_kinds_do_not_steal_each_others_work(db, tenant):
    """One pool per concern: a vision pass must not be able to consume the
    evaluation a teacher is waiting on."""
    enqueue("evaluation", tenant_id=tenant.id)
    assert claim_next("exhibit_vision", "worker-1") is None
    assert claim_next("evaluation", "worker-1") is not None


def test_run_after_is_respected(db, tenant):
    enqueue("case_extraction", tenant_id=tenant.id, run_after=utcnow() + timedelta(hours=1))
    assert claim_next("case_extraction", "worker-1") is None


def test_complete_clears_the_claim(db, tenant):
    enqueue("case_extraction", tenant_id=tenant.id)
    h = claim_next("case_extraction", "worker-1")
    q.complete(h, {"pages": 9})
    assert h.job.status == JOB_READY
    assert h.job.claimed_by is None
    assert h.job.result == {"pages": 9}
    assert h.job.finished_at is not None


def test_failure_retries_with_backoff_then_gives_up(db, tenant):
    """A poison payload must fail visibly rather than loop forever."""
    enqueue("case_extraction", tenant_id=tenant.id, max_attempts=2)

    h = claim_next("case_extraction", "worker-1")
    q.fail(h, "provider timed out")
    assert h.job.status == JOB_PENDING
    assert h.job.run_after > utcnow(), "a retry must be delayed, not immediate"
    assert "provider timed out" in h.job.error

    h.job.run_after = utcnow()
    db.session.commit()
    h2 = claim_next("case_extraction", "worker-1")
    assert h2.job.attempts == 2
    q.fail(h2, "provider timed out again")
    assert h2.job.status == JOB_FAILED
    assert h2.job.claimed_by is None


def test_checkpoint_survives_so_a_restart_resumes(db, tenant):
    """The lesson from the incident: commit per unit, never once at the end.

    A job that has read 8 of 20 pages must say so, so a restart costs 12 pages
    of paid model calls rather than 20.
    """
    enqueue("case_extraction", tenant_id=tenant.id)
    h = claim_next("case_extraction", "worker-1")
    h.checkpoint({"pages_done": 8, "of": 20})

    job_id = h.id
    db.session.expunge_all()
    again = db.session.get(Job, job_id)
    assert again.checkpoint == {"pages_done": 8, "of": 20}


def test_the_reaper_recovers_a_job_killed_by_a_deploy(db, tenant):
    """The exact failure the plan's original approach could not survive:
    'every web deploy/restart silently kills in-flight ingestions'."""
    enqueue("case_extraction", tenant_id=tenant.id)
    h = claim_next("case_extraction", "worker-1")
    h.job.heartbeat_at = utcnow() - timedelta(seconds=600)
    db.session.commit()

    assert reap_stale(stale_seconds=300) == 1
    assert h.job.status == JOB_PENDING
    assert h.job.claimed_by is None
    # Claimable again, by anyone.
    assert claim_next("case_extraction", "worker-2") is not None


def test_the_reaper_leaves_a_live_job_alone(db, tenant):
    enqueue("case_extraction", tenant_id=tenant.id)
    claim_next("case_extraction", "worker-1")
    assert reap_stale(stale_seconds=300) == 0


def test_an_abandoned_job_out_of_attempts_fails_rather_than_cycling(db, tenant):
    enqueue("case_extraction", tenant_id=tenant.id, max_attempts=1)
    h = claim_next("case_extraction", "worker-1")
    h.job.heartbeat_at = utcnow() - timedelta(seconds=600)
    db.session.commit()

    reap_stale(stale_seconds=300)
    assert h.job.status == JOB_FAILED
    assert "Abandoned" in h.job.error


def test_the_database_refuses_a_half_written_claim(db, tenant):
    """ck_jobs_claim_pairing. A row that is 'processing' with no claimant would
    look runnable to the next worker while another was already running it."""
    job = Job(kind="case_extraction", tenant_id=tenant.id, status=JOB_PROCESSING, claimed_by=None)
    db.session.add(job)
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_the_stale_window_outlasts_the_longest_model_call():
    """A worker inside one blocking model call writes no checkpoint, and
    ``checkpoint()`` is the heartbeat. So a stale window shorter than the
    longest route deadline reaps a job that is working perfectly well -- and
    ``run_case_ingestion`` then restarts from scratch, deleting and re-uploading
    every page and making a second paid call over the same document, while the
    first is still running and still writing to the same rows.

    Derived rather than written down, so adding a route with a longer budget
    cannot silently reintroduce it. Needs no database: it is arithmetic over
    two config modules.
    """
    from server import config
    from server.llm.models_config import ROUTES

    longest = max((route.deadline_seconds or 0) for route in ROUTES.values())
    assert config.job_heartbeat_stale_seconds() > longest


def test_an_explicit_stale_window_cannot_go_below_that_floor(monkeypatch):
    """The env var raises the window; it must not be able to lower it past the
    point where the reaper starts eating live work."""
    from server import config
    from server.llm.models_config import ROUTES

    monkeypatch.setenv("JOB_HEARTBEAT_STALE_SECONDS", "30")
    longest = max((route.deadline_seconds or 0) for route in ROUTES.values())
    assert config.job_heartbeat_stale_seconds() > longest
