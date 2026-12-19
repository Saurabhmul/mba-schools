"""The evaluation job: when it runs, when it refuses, and what it cannot do twice."""
from __future__ import annotations

import json
from datetime import timedelta

import pytest

from server.evaluation import evaluator, jobs
from server.evaluation.evaluator import EvaluationRefused
from server.jobs.queue import JobHandle, claim_next
from server.llm.router import LLMResult
from server.models import (
    EVAL_DIMENSIONS,
    ROLE_STUDENT,
    Assignment,
    AssignmentQuestion,
    Case,
    CaseQuestion,
    Cohort,
    Evaluation,
    GuardrailConfig,
    Job,
    Session,
    Turn,
    User,
    utcnow,
)

STUDENT_WORDS = "I would fund the charging network first, and accept the delay."


@pytest.fixture()
def submitted(db, tenant):
    student = User(tenant_id=tenant.id, email="s@x.ac.uk", name="S", role=ROLE_STUDENT)
    case = Case(tenant_id=tenant.id, title="A case", original_filename="c.pdf",
                source_format="pdf", byte_size=10, storage_key="k", data_region="t",
                status="confirmed")
    cohort = Cohort(tenant_id=tenant.id, name="B", programme="MSc")
    cfg = GuardrailConfig(tenant_id=tenant.id, version=1)
    db.session.add_all([student, case, cohort, cfg])
    db.session.flush()
    question = CaseQuestion(tenant_id=tenant.id, case_id=case.id, number=1,
                            text="What would you fund?", origin="teacher_written")
    db.session.add(question)
    db.session.flush()
    now = utcnow()
    assignment = Assignment(tenant_id=tenant.id, case_id=case.id, cohort_id=cohort.id,
                            guardrail_config_id=cfg.id, title="Lab", status="published",
                            opens_at=now - timedelta(hours=2), closes_at=now - timedelta(hours=1))
    db.session.add(assignment)
    db.session.flush()
    db.session.add(AssignmentQuestion(assignment_id=assignment.id,
                                      case_question_id=question.id))
    s = Session(tenant_id=tenant.id, assignment_id=assignment.id,
                student_user_id=student.id, guardrail_config_id=cfg.id,
                status="submitted", started_at=now - timedelta(hours=2), submitted_at=now)
    db.session.add(s)
    db.session.flush()
    db.session.add(Turn(tenant_id=tenant.id, session_id=s.id, ordinal=1,
                        role="student", content=STUDENT_WORDS))
    db.session.commit()
    return s


@pytest.fixture()
def model(monkeypatch):
    body = {
        "scores": {d: 4 for d in EVAL_DIMENSIONS},
        "justifications": {d: 'They said "fund the charging network first".'
                           for d in EVAL_DIMENSIONS},
        "overall_note": "A reading.", "position_movement": "Did not change.",
    }
    state = {"raise": None, "calls": 0}

    def fake_generate(task, **kwargs):
        state["calls"] += 1
        if state["raise"] is not None:
            raise state["raise"]
        return LLMResult(text=json.dumps(body), task=task, provider="gemini",
                         model="stub-model")

    monkeypatch.setattr(evaluator, "generate", fake_generate)
    return state


def _run(session):
    """Claim the queued job the way the worker does, and run it."""
    handle = claim_next(jobs.JOB_KIND, "test-worker")
    assert handle is not None, "no evaluation job was queued"
    assert handle.payload["session_id"] == session.id
    return jobs.run_evaluation(handle)


def test_submitting_queues_exactly_one_reading(submitted, client, db):
    """Checked on the queue rather than through the route, because the route
    needs a signed-in student; what matters is the enqueue, which submit and
    the sweep both do."""
    jobs.enqueue_evaluation(submitted)
    assert Job.query.filter_by(kind=jobs.JOB_KIND).count() == 1
    job = Job.query.filter_by(kind=jobs.JOB_KIND).one()
    assert job.payload["session_id"] == submitted.id
    assert job.tenant_id == submitted.tenant_id


def test_the_job_reads_the_session_and_marks_it_evaluated(submitted, model, db):
    jobs.enqueue_evaluation(submitted)
    result = _run(submitted)

    db.session.refresh(submitted)
    assert submitted.status == "evaluated"
    assert submitted.evaluated_at is not None
    assert result["evaluation_id"]
    # Evaluated is not published. The gate is the teacher's.
    assert submitted.published_at is None


def test_a_job_pointing_at_no_session_is_skipped_not_retried_forever(submitted, model, db):
    """A session deleted between submit and here.

    Failing the job would retry until it ran out of attempts, for work that can
    never succeed. The payload is repointed rather than the session deleted
    through the ORM: SQLAlchemy's unit of work tries to NULL the children of a
    deleted parent, which the real cascade on the foreign key would have
    handled, and the resulting error is about the test's delete rather than
    about the handler.
    """
    job = jobs.enqueue_evaluation(submitted)
    job.payload = {"session_id": 999999}
    db.session.commit()

    result = jobs.run_evaluation(JobHandle(job))
    assert result["skipped"] == "session_missing"
    assert model["calls"] == 0, "no model call for a session that is gone"


def test_a_published_session_is_not_re_read(submitted, model, db):
    """Re-reading it would change a report a student has already seen."""
    submitted.status = "published"
    submitted.evaluated_at = utcnow()
    submitted.published_at = utcnow()
    db.session.commit()

    jobs.enqueue_evaluation(submitted)
    result = _run(submitted)
    assert result["skipped"] == "status"
    assert model["calls"] == 0


def test_a_session_still_in_progress_is_not_read(submitted, model, db):
    submitted.status = "in_progress"
    submitted.submitted_at = None
    db.session.commit()

    jobs.enqueue_evaluation(submitted)
    result = _run(submitted)
    assert result["skipped"] == "status"
    assert model["calls"] == 0


def test_an_unreachable_model_leaves_the_session_submitted(submitted, model, db):
    """So the dashboard still counts it as waiting, and the job retries."""
    model["raise"] = EvaluationRefused("down")
    jobs.enqueue_evaluation(submitted)
    handle = claim_next(jobs.JOB_KIND, "test-worker")

    with pytest.raises(EvaluationRefused):
        jobs.run_evaluation(handle)

    db.session.refresh(submitted)
    assert submitted.status == "submitted"
    assert Evaluation.query.filter_by(session_id=submitted.id).count() == 0


def test_running_the_job_twice_leaves_one_reading(submitted, model, db):
    jobs.enqueue_evaluation(submitted)
    _run(submitted)

    # A reaper handing the same job back must not produce a second reading.
    job = Job.query.filter_by(kind=jobs.JOB_KIND).one()
    jobs.run_evaluation(JobHandle(job))

    assert Evaluation.query.filter_by(session_id=submitted.id).count() == 1
