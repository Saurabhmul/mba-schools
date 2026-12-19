"""The school's exam-conditions default.

**Why this exists at all.** Exam conditions were a per-case switch, off by
default, below the fold of the last step of the case wizard, and named on no
other screen in the product. Three cases were built and published in a week by
someone who believed they were proctored; none of them was, and nothing
anywhere would have told them. A default set once, where it can be looked at
again, is the fix.

The property tested hardest here is that it is a **default and not a policy**:
three snapshots -- school, case, session -- each taken from the last, so that
changing this cannot reach a case already published or a student already
working. That chain is what makes a grade appeal answerable.
"""
from __future__ import annotations

from datetime import timedelta

import pytest

from server.auth.passwords import hash_password
from server.lab import integrity
from server.models import (
    ROLE_FACULTY,
    ROLE_STUDENT,
    ROLE_UNIVERSITY_ADMIN,
    Assignment,
    Case,
    CaseQuestion,
    Cohort,
    CohortMember,
    GuardrailConfig,
    Session,
    User,
    utcnow,
)

PW = "faculty-password-1"
SETTINGS = "/api/institution/settings"
EXAM = "/api/institution/settings/exam-conditions"


@pytest.fixture()
def people(db, tenant):
    faculty = User(tenant_id=tenant.id, email="f@x.ac.uk", name="Dr Marsh",
                   role=ROLE_FACULTY, password_hash=hash_password(PW))
    admin = User(tenant_id=tenant.id, email="a@x.ac.uk", name="Registrar",
                 role=ROLE_UNIVERSITY_ADMIN, password_hash=hash_password(PW))
    student = User(tenant_id=tenant.id, email="s@x.ac.uk", name="Student",
                   role=ROLE_STUDENT, password_hash=hash_password(PW))
    db.session.add_all([faculty, admin, student])
    db.session.commit()
    return {"faculty": faculty, "admin": admin, "student": student}


def _sign_in(client, email="f@x.ac.uk"):
    r = client.post("/api/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200, r.get_json()


# ------------------------------------------------------------- the rules

def test_a_school_that_has_never_visited_the_screen_is_armed():
    """The default default. The lab exists to be sat under exam conditions, and
    the professor who asked for them should not have to remember a switch for
    every case."""
    class Fresh:
        settings = None

    controls = integrity.defaults_for(Fresh())
    assert controls.recording is True
    assert controls.auto_submit is True


def test_auto_submit_cannot_be_stored_without_recording():
    """They are one setting. Auto-submit counts recorded departures, so the
    pair is corrected before it is written rather than by every reader."""
    assert integrity.settings_payload(False, True) == {
        "recording": False, "auto_submit": False, "away_limit": False}
    assert integrity.settings_payload(True, True) == {
        "recording": True, "auto_submit": True, "away_limit": False}


def test_the_away_limit_cannot_be_stored_without_auto_submit():
    """The next link in the same chain. The budget submits a session, so where
    submitting is off it could only ever be a switch that does nothing."""
    assert integrity.settings_payload(True, False, True)["away_limit"] is False
    assert integrity.settings_payload(False, False, True)["away_limit"] is False
    assert integrity.settings_payload(True, True, True)["away_limit"] is True


def test_a_school_gets_the_away_limit_by_default():
    """On, like the other two. Strikes alone are the hole the professor's
    question is about: one fifteen-minute trip cost one strike."""
    class Fresh:
        settings = None

    assert integrity.defaults_for(Fresh()).away_limit is True


def test_an_old_stored_setting_without_the_key_takes_the_default():
    """A school that saved before the third switch existed has a dict with two
    keys in it. Missing is not the same as off."""
    class Saved:
        settings = {"exam_conditions": {"recording": True, "auto_submit": True}}

    assert integrity.defaults_for(Saved()).away_limit is True


def test_a_stored_answer_beats_the_default():
    class School:
        settings = {"exam_conditions": {"recording": False, "auto_submit": False}}

    assert integrity.defaults_for(School()).recording is False


# ------------------------------------------------------------ the screen

def test_faculty_can_read_and_change_it(client, people, db, tenant):
    """The professor holds this, not only an administrator. The rest of a
    school's settings are governance; how a case is sat is teaching."""
    _sign_in(client)

    r = client.get(SETTINGS)
    assert r.status_code == 200, r.get_json()
    body = r.get_json()
    assert body["exam_conditions"]["integrity_recording"] is True
    assert body["can_manage"] is True
    assert body["institution"]["name"] == tenant.name

    r = client.put(EXAM, json={"integrity_recording": False, "integrity_auto_submit": False})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["exam_conditions"]["integrity_recording"] is False

    db.session.refresh(tenant)
    assert integrity.defaults_for(tenant).recording is False


def test_the_away_limit_round_trips_through_the_screen(client, people, db, tenant):
    _sign_in(client)
    r = client.put(EXAM, json={"integrity_recording": True, "integrity_auto_submit": True,
                               "integrity_away_limit": False})
    assert r.status_code == 200, r.get_json()
    body = r.get_json()
    assert body["exam_conditions"]["integrity_away_limit"] is False
    assert body["max_away_seconds"] == integrity.MAX_AWAY_SECONDS

    db.session.refresh(tenant)
    assert integrity.defaults_for(tenant).away_limit is False


def test_an_impossible_pair_is_corrected_not_refused(client, people, db, tenant):
    _sign_in(client)
    r = client.put(EXAM, json={"integrity_recording": False, "integrity_auto_submit": True})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["exam_conditions"]["integrity_auto_submit"] is False


def test_the_write_survives_a_reload(client, people, db, tenant):
    """A JSONB column mutated in place is not seen by SQLAlchemy and the write
    is silently dropped, so the dict is replaced wholesale."""
    _sign_in(client)
    client.put(EXAM, json={"integrity_recording": True, "integrity_auto_submit": False})

    db.session.expire_all()
    assert integrity.defaults_for(db.session.get(type(tenant), tenant.id)).auto_submit is False


def test_a_student_cannot_see_it_at_all(client, people):
    _sign_in(client, "s@x.ac.uk")
    assert client.get(SETTINGS).status_code in (401, 403)
    assert client.put(EXAM, json={"integrity_recording": True}).status_code in (401, 403)


def test_an_administrator_may_also_change_it(client, people):
    _sign_in(client, "a@x.ac.uk")
    assert client.get(SETTINGS).status_code == 200
    assert client.put(EXAM, json={"integrity_recording": True,
                                  "integrity_auto_submit": True}).status_code == 200


# ----------------------------------------------- default, not policy

def test_changing_the_school_does_not_reach_a_case_or_a_session(client, people, db, tenant):
    """The three snapshots, end to end.

    School → case at creation, case → session at start. Turning the school
    default off afterwards must reach neither, or no appeal about what a
    student was sitting under could be answered.
    """
    tenant.settings = {"exam_conditions": {"recording": True, "auto_submit": True}}
    case = Case(tenant_id=tenant.id, title="A case", original_filename="c.pdf",
                source_format="pdf", byte_size=10, storage_key="k", data_region="t",
                status="confirmed")
    cohort = Cohort(tenant_id=tenant.id, name="B")
    cfg = GuardrailConfig(tenant_id=tenant.id, version=1)
    db.session.add_all([case, cohort, cfg])
    db.session.flush()
    question = CaseQuestion(tenant_id=tenant.id, case_id=case.id, number=1,
                            text="What would you fund?", origin="teacher_written")
    db.session.add(question)
    db.session.add(CohortMember(cohort_id=cohort.id, user_id=people["student"].id))
    db.session.commit()

    _sign_in(client)
    r = client.post("/api/labs", json={
        "case_id": case.id, "guardrail_config_id": cfg.id,
        "case_question_ids": [question.id], "cohort_id": cohort.id,
    })
    assert r.status_code == 201, r.get_json()
    assignment = db.session.get(Assignment, r.get_json()["lab"]["id"])
    assert assignment.integrity_recording is True, "the case took the school's default"

    now = utcnow()
    assignment.status = "published"
    assignment.opens_at = now - timedelta(hours=1)
    assignment.closes_at = now + timedelta(days=5)
    db.session.commit()  # create_lab already wrote the AssignmentQuestion row

    client.post("/api/auth/logout")
    _sign_in(client, "s@x.ac.uk")
    r = client.post(f"/api/student/assignments/{assignment.id}/session",
                    json={"platform": "desktop"})
    assert r.status_code == 200, r.get_json()
    sess = Session.query.filter_by(assignment_id=assignment.id).one()
    assert sess.integrity_recording is True, "the session took the case's value"

    # Now the school changes its mind, with a student already working.
    client.post("/api/auth/logout")
    _sign_in(client)
    assert client.put(EXAM, json={"integrity_recording": False,
                                  "integrity_auto_submit": False}).status_code == 200

    db.session.refresh(assignment)
    db.session.refresh(sess)
    assert assignment.integrity_recording is True, "a published case is untouched"
    assert integrity.controls_for(sess).recording is True, "the student keeps what they began under"
