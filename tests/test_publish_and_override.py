"""The publish gate, the override, and what a student is allowed to see.

Every rule here is enforced on the server, because each is one the product
would be damaged by getting right in the UI and wrong in the API.
"""
from __future__ import annotations

from datetime import timedelta

import pytest

from server.auth.passwords import hash_password
from server.evaluation.cohort import effective_scores
from server.models import (
    EVAL_DIMENSIONS,
    ROLE_FACULTY,
    ROLE_STUDENT,
    Assignment,
    AssignmentQuestion,
    Case,
    CaseQuestion,
    Cohort,
    Evaluation,
    GuardrailConfig,
    Session,
    Turn,
    User,
    utcnow,
)
from server.models import (
    db as _db,
)

FACULTY_PW = "faculty-password-1"
STUDENT_PW = "student-password-1"


@pytest.fixture()
def world(db, tenant):
    """One assignment, one faculty member, two students with a session each."""
    faculty = User(tenant_id=tenant.id, email="f@x.ac.uk", name="Dr Marsh",
                   role=ROLE_FACULTY, password_hash=hash_password(FACULTY_PW))
    mine = User(tenant_id=tenant.id, email="s@x.ac.uk", name="Student",
                role=ROLE_STUDENT, password_hash=hash_password(STUDENT_PW))
    other = User(tenant_id=tenant.id, email="o@x.ac.uk", name="Classmate",
                 role=ROLE_STUDENT, password_hash=hash_password(STUDENT_PW))
    case = Case(tenant_id=tenant.id, title="A case", original_filename="c.pdf",
                source_format="pdf", byte_size=10, storage_key="k", data_region="t",
                status="confirmed")
    cohort = Cohort(tenant_id=tenant.id, name="B", programme="MSc")
    cfg = GuardrailConfig(tenant_id=tenant.id, version=1)
    db.session.add_all([faculty, mine, other, case, cohort, cfg])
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

    sessions = {}
    for key, student in (("mine", mine), ("other", other)):
        s = Session(tenant_id=tenant.id, assignment_id=assignment.id,
                    student_user_id=student.id, guardrail_config_id=cfg.id,
                    status="submitted", started_at=now - timedelta(hours=2),
                    submitted_at=now)
        db.session.add(s)
        db.session.flush()
        db.session.add(Turn(tenant_id=tenant.id, session_id=s.id, ordinal=1,
                            role="student", content="I would fund the network first."))
        sessions[key] = s
    db.session.commit()
    return {"assignment": assignment, "faculty": faculty, **sessions}


def _evaluate(session, **scores):
    values = {d: 3 for d in EVAL_DIMENSIONS}
    values.update(scores)
    ev = Evaluation(
        tenant_id=session.tenant_id, session_id=session.id,
        justifications={d: f'They said "fund the network first" for {d}.'
                        for d in EVAL_DIMENSIONS},
        overall_note="A reading.", position_movement="Did not change.",
        prompt_version="e4-1", model_id="stub-model", **values)
    _db.session.add(ev)
    session.status = "evaluated"
    session.evaluated_at = utcnow()
    _db.session.commit()
    return ev


def _sign_in(client, email, password):
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.get_json()


# -------------------------------------------------------------- the gate

def test_a_student_sees_nothing_before_their_tutor_publishes(world, client):
    _evaluate(world["mine"])
    _sign_in(client, "s@x.ac.uk", STUDENT_PW)

    r = client.get(f"/api/student/sessions/{world['mine'].id}/report")
    assert r.status_code == 200
    body = r.get_json()
    assert body["published"] is False
    assert "feedback" not in body
    # Told what they are waiting for, rather than refused.
    assert "not released" in body["message"]


def test_a_student_cannot_read_a_classmates_report(world, client):
    _evaluate(world["other"])
    world["other"].status = "published"
    world["other"].published_at = utcnow()
    _db.session.commit()

    _sign_in(client, "s@x.ac.uk", STUDENT_PW)
    r = client.get(f"/api/student/sessions/{world['other'].id}/report")
    # 404, not 403: the answer must not confirm the session is there.
    assert r.status_code == 404


def test_publishing_an_unread_session_is_refused(world, client):
    _sign_in(client, "f@x.ac.uk", FACULTY_PW)
    r = client.post(f"/api/sessions/{world['mine'].id}/publish")
    assert r.status_code == 409
    assert r.get_json()["error"] == "not_evaluated"


def test_publishing_twice_is_not_an_error(world, client):
    _evaluate(world["mine"])
    _sign_in(client, "f@x.ac.uk", FACULTY_PW)
    assert client.post(f"/api/sessions/{world['mine'].id}/publish").status_code == 200
    assert client.post(f"/api/sessions/{world['mine'].id}/publish").status_code == 200


def test_a_student_cannot_publish_their_own_report(world, client):
    _evaluate(world["mine"])
    _sign_in(client, "s@x.ac.uk", STUDENT_PW)
    assert client.post(f"/api/sessions/{world['mine'].id}/publish").status_code == 403


# ------------------------------------------- what the student actually sees

def test_a_published_report_carries_the_reasoning_and_no_scores(world, client):
    """Decided deliberately: a 2 out of 5 on a student's screen is read as a
    mark whatever the label above it says."""
    _evaluate(world["mine"])
    _sign_in(client, "f@x.ac.uk", FACULTY_PW)
    client.post(f"/api/sessions/{world['mine'].id}/publish")

    _sign_in(client, "s@x.ac.uk", STUDENT_PW)
    body = client.get(f"/api/student/sessions/{world['mine'].id}/report").get_json()

    assert body["published"] is True
    assert body["formative"] is True
    assert body["feedback"]["overall_note"] == "A reading."
    assert body["feedback"]["position_movement"] == "Did not change."
    assert body["feedback"]["justifications"]["commitment"]
    # No numbers anywhere, so no client can render one.
    assert "scores" not in body["feedback"]
    assert "scores" not in body
    assert "evaluation" not in body


def test_the_teacher_still_sees_the_numbers(world, client):
    _evaluate(world["mine"], commitment=5)
    _sign_in(client, "f@x.ac.uk", FACULTY_PW)
    body = client.get(f"/api/sessions/{world['mine'].id}/report").get_json()
    assert body["evaluation"]["scores"]["commitment"] == 5
    assert body["formative"] is True


# ----------------------------------------------------------- the override

def test_an_override_keeps_the_original_beside_it(world, client):
    _evaluate(world["mine"], defence=2)
    _sign_in(client, "f@x.ac.uk", FACULTY_PW)

    r = client.post(f"/api/sessions/{world['mine'].id}/overrides",
                    json={"dimension": "defence", "value": 4, "reason": "Harsh on a short session."})
    assert r.status_code == 200
    override = r.get_json()["override"]
    assert override["original_value"] == 2 and override["override_value"] == 4
    assert override["reason"] == "Harsh on a short session."


def test_a_second_override_does_not_overwrite_the_original(world, client):
    """Otherwise the model's reading is lost after two edits, and at an appeal
    "what did the model say" has no answer."""
    _evaluate(world["mine"], defence=2)
    _sign_in(client, "f@x.ac.uk", FACULTY_PW)
    client.post(f"/api/sessions/{world['mine'].id}/overrides",
                json={"dimension": "defence", "value": 4})
    r = client.post(f"/api/sessions/{world['mine'].id}/overrides",
                    json={"dimension": "defence", "value": 5})
    assert r.get_json()["override"]["original_value"] == 2


def test_an_override_is_what_counts_everywhere_a_score_is_read(world, client):
    ev = _evaluate(world["mine"], defence=2)
    _sign_in(client, "f@x.ac.uk", FACULTY_PW)
    client.post(f"/api/sessions/{world['mine'].id}/overrides",
                json={"dimension": "defence", "value": 5})
    _db.session.refresh(ev)
    assert effective_scores(ev)["defence"] == 5
    assert ev.defence == 2, "the model's reading is kept, not rewritten"


def test_withdrawing_an_override_falls_back_to_the_model(world, client):
    ev = _evaluate(world["mine"], defence=2)
    _sign_in(client, "f@x.ac.uk", FACULTY_PW)
    client.post(f"/api/sessions/{world['mine'].id}/overrides",
                json={"dimension": "defence", "value": 5})
    assert client.delete(
        f"/api/sessions/{world['mine'].id}/overrides/defence").status_code == 200
    _db.session.refresh(ev)
    assert effective_scores(ev)["defence"] == 2


@pytest.mark.parametrize("body", [
    {"dimension": "charisma", "value": 4},
    {"dimension": "defence", "value": 0},
    {"dimension": "defence", "value": 6},
    {"dimension": "defence", "value": 3.5},
    {"dimension": "defence", "value": "4"},
    {"dimension": "defence", "value": True},
    {"dimension": "defence"},
])
def test_a_malformed_override_is_refused(world, client, body):
    _evaluate(world["mine"])
    _sign_in(client, "f@x.ac.uk", FACULTY_PW)
    r = client.post(f"/api/sessions/{world['mine'].id}/overrides", json=body)
    assert r.status_code == 422


def test_a_student_cannot_override_their_own_score(world, client):
    _evaluate(world["mine"])
    _sign_in(client, "s@x.ac.uk", STUDENT_PW)
    r = client.post(f"/api/sessions/{world['mine'].id}/overrides",
                    json={"dimension": "defence", "value": 5})
    assert r.status_code == 403
