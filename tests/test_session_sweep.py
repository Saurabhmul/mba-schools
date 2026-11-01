"""Finalising sessions left open after their window closed.

The other half of the window decision. Without this, a student who closes the
tab leaves a session in ``in_progress`` for ever and the teacher's evaluation
waits on one that is never coming.
"""
from __future__ import annotations

from datetime import timedelta

import pytest

from server.lab import sweep
from server.models import (
    ROLE_STUDENT,
    Assignment,
    AuditLog,
    Case,
    Cohort,
    GuardrailConfig,
    Session,
    User,
    db,
    utcnow,
)


class _Handle:
    def checkpoint(self, data):
        pass


@pytest.fixture()
def lab(db, tenant):
    case = Case(tenant_id=tenant.id, title="A case", original_filename="c.pdf",
                source_format="pdf", byte_size=10, storage_key="k", data_region="t",
                status="confirmed")
    cohort = Cohort(tenant_id=tenant.id, name="B")
    cfg = GuardrailConfig(tenant_id=tenant.id, version=1)
    db.session.add_all([case, cohort, cfg])
    db.session.flush()
    return case, cohort, cfg


def _session(tenant, lab, *, closed_hours_ago, status="in_progress", email="s@x.ac.uk"):
    case, cohort, cfg = lab
    student = User(tenant_id=tenant.id, email=email, name="S", role=ROLE_STUDENT)
    db.session.add(student)
    db.session.flush()
    now = utcnow()
    closes_at = now - timedelta(hours=closed_hours_ago)
    assignment = Assignment(
        tenant_id=tenant.id, case_id=case.id, cohort_id=cohort.id,
        guardrail_config_id=cfg.id, title=f"Lab {email}", status="published",
        # Always before it closes: ck_assignments_window_order enforces that,
        # and a fixed "two days ago" collides with closed_hours_ago=48.
        opens_at=closes_at - timedelta(days=7),
        closes_at=closes_at,
    )
    db.session.add(assignment)
    db.session.flush()
    session = Session(tenant_id=tenant.id, assignment_id=assignment.id,
                      student_user_id=student.id, guardrail_config_id=cfg.id,
                      status=status,
                      submitted_at=now if status == "submitted" else None,
                      started_at=now - timedelta(days=1))
    db.session.add(session)
    db.session.commit()
    return session


def test_a_session_inside_the_grace_period_is_left_alone(db, tenant, lab):
    """Submit is what locks a session. A sweep firing the moment a window
    closed would take that away from a student still typing."""
    _session(tenant, lab, closed_hours_ago=1)
    assert sweep.due_sessions() == []


def test_a_session_past_the_grace_period_is_finalised(db, tenant, lab):
    session = _session(tenant, lab, closed_hours_ago=24)
    assert [s.id for s in sweep.due_sessions()] == [session.id]

    sweep.run_session_sweep(_Handle())
    db.session.refresh(session)
    assert session.status == "submitted" and session.submitted_at is not None


def test_an_already_submitted_session_is_not_touched(db, tenant, lab):
    session = _session(tenant, lab, closed_hours_ago=48, status="submitted")
    before = session.submitted_at
    sweep.run_session_sweep(_Handle())
    db.session.refresh(session)
    assert session.submitted_at == before


def test_a_never_started_session_is_submitted_too(db, tenant, lab):
    """An empty submission is a fact the cohort report needs: it is the
    difference between 'did not engage' and 'still working'."""
    session = _session(tenant, lab, closed_hours_ago=24, status="not_started")
    sweep.run_session_sweep(_Handle())
    db.session.refresh(session)
    assert session.status == "submitted"


def test_a_published_lab_cannot_have_no_closing_time(db, tenant, lab):
    """The sweep finds sessions by their lab's closing time, so a published
    lab without one would be invisible to it for ever.

    It cannot happen: ``ck_assignments_published_is_complete`` refuses it in
    the database, so the sweep has no such case to handle.
    """
    from sqlalchemy.exc import IntegrityError

    session = _session(tenant, lab, closed_hours_ago=48)
    session.assignment.closes_at = None
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def test_the_record_says_the_sweep_ended_it_not_the_student(db, tenant, lab):
    """At an appeal, "who ended this session" has two possible answers and the
    record should say which."""
    session = _session(tenant, lab, closed_hours_ago=24)
    sweep.run_session_sweep(_Handle())

    row = AuditLog.query.filter_by(action="lab.submitted.swept").one()
    assert row.target_id == str(session.id)
    assert row.actor_kind == "system"
    assert row.meta["finalised_by"] == "sweep"


def test_one_bad_session_does_not_stop_the_sweep(db, tenant, lab, monkeypatch):
    good = _session(tenant, lab, closed_hours_ago=24, email="good@x.ac.uk")
    bad = _session(tenant, lab, closed_hours_ago=25, email="bad@x.ac.uk")

    real = sweep.finalise

    def selective(session):
        if session.id == bad.id:
            raise RuntimeError("poison")
        real(session)

    monkeypatch.setattr(sweep, "finalise", selective)
    result = sweep.run_session_sweep(_Handle())

    assert result["swept"] == 1 and len(result["failed"]) == 1
    db.session.refresh(good)
    assert good.status == "submitted"


def test_the_sweep_is_registered_as_a_job_handler():
    from server.jobs import handler_for
    assert handler_for(sweep.JOB_KIND) is sweep.run_session_sweep
