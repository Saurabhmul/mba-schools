"""Who may still change a lab's rails, and when that stops.

**The gate is a transcript, not the published flag.** A configuration becomes
unchangeable because sessions were taken under it, and until the first session
exists there is nothing to protect. Refusing earlier than that only forced a
teacher to publish a second, near-identical lab to the same cohort -- which
happened, and students started the older one.

So: a draft is editable, a published lab is editable until somebody opens it,
and after that it is not. The per-session freeze
(``student_portal.start_session``) and the versioned, never-updated config rows
are what carry the guarantee afterwards, and neither changes here.
"""
from __future__ import annotations

from datetime import timedelta

import pytest

from server.auth.passwords import hash_password
from server.models import (
    ROLE_FACULTY,
    ROLE_STUDENT,
    Assignment,
    AssignmentQuestion,
    Case,
    CaseQuestion,
    Cohort,
    GuardrailConfig,
    Session,
    User,
    utcnow,
)

FACULTY_PW = "faculty-password-1"


@pytest.fixture()
def lab(db, tenant):
    """A faculty member, a case, a cohort, and one lab in draft."""
    faculty = User(tenant_id=tenant.id, email="f@x.ac.uk", name="Dr Marsh",
                   role=ROLE_FACULTY, password_hash=hash_password(FACULTY_PW))
    student = User(tenant_id=tenant.id, email="s@x.ac.uk", name="Student",
                   role=ROLE_STUDENT, password_hash=hash_password(FACULTY_PW))
    case = Case(tenant_id=tenant.id, title="A case", original_filename="c.pdf",
                source_format="pdf", byte_size=10, storage_key="k", data_region="t",
                status="confirmed")
    cohort = Cohort(tenant_id=tenant.id, name="B", programme="MSc")
    cfg = GuardrailConfig(tenant_id=tenant.id, version=1, allow_outside_info=False)
    db.session.add_all([faculty, student, case, cohort, cfg])
    db.session.flush()
    question = CaseQuestion(tenant_id=tenant.id, case_id=case.id, number=1,
                            text="What would you fund?", origin="teacher_written")
    db.session.add(question)
    db.session.flush()
    assignment = Assignment(tenant_id=tenant.id, case_id=case.id, cohort_id=cohort.id,
                            guardrail_config_id=cfg.id, title="Lab", status="draft")
    db.session.add(assignment)
    db.session.commit()
    return {"faculty": faculty, "student": student, "case": case, "cohort": cohort,
            "config": cfg, "assignment": assignment, "question": question}


def _sign_in(client, email=
             "f@x.ac.uk", password=FACULTY_PW):
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.get_json()


def _a_config_allowing_search(client):
    """What the console does on every save: write a new immutable version."""
    r = client.post("/api/labs/guardrail-configs", json={"allow_outside_info": True})
    assert r.status_code == 201, r.get_json()
    return r.get_json()["id"]


def _publish(db, lab):
    """Open it to the cohort. A published lab needs a window as well as a
    status -- ``ck_assignments_published_is_complete`` enforces it."""
    now = utcnow()
    lab["assignment"].status = "published"
    lab["assignment"].opens_at = now - timedelta(hours=1)
    lab["assignment"].closes_at = now + timedelta(days=5)
    db.session.commit()


def _start_a_session(db, lab):
    db.session.add(Session(tenant_id=lab["assignment"].tenant_id,
                           assignment_id=lab["assignment"].id,
                           student_user_id=lab["student"].id,
                           guardrail_config_id=lab["config"].id))
    db.session.commit()


def test_a_draft_still_takes_a_rail_change(lab, client, db):
    _sign_in(client)
    new_config = _a_config_allowing_search(client)

    r = client.patch(f"/api/labs/{lab['assignment'].id}",
                     json={"guardrail_config_id": new_config})
    assert r.status_code == 200, r.get_json()
    assert lab["assignment"].guardrail_config_id == new_config


def test_a_published_lab_nobody_has_opened_takes_a_rail_change(lab, client, db):
    """The case that forced a duplicate lab. Published, open to a cohort, and
    not one student has started it -- so there is no record to make
    unexplainable."""
    _publish(db, lab)
    _sign_in(client)
    new_config = _a_config_allowing_search(client)

    r = client.patch(f"/api/labs/{lab['assignment'].id}",
                     json={"guardrail_config_id": new_config})
    assert r.status_code == 200, r.get_json()
    assert lab["assignment"].guardrail_config_id == new_config


def test_one_session_closes_the_door(lab, client, db):
    _publish(db, lab)
    _sign_in(client)
    new_config = _a_config_allowing_search(client)
    was = lab["assignment"].guardrail_config_id
    _start_a_session(db, lab)

    r = client.patch(f"/api/labs/{lab['assignment'].id}",
                     json={"guardrail_config_id": new_config})
    assert r.status_code == 409
    assert r.get_json()["error"] == "has_sessions"
    # A refusal that half-applied would be worse than either outcome.
    assert lab["assignment"].guardrail_config_id == was


def test_starting_the_lab_is_the_line_not_talking_in_it(lab, client, db):
    """The session above has no turns. Opening the lab is already a record of
    what the student was shown, so the rails are fixed from that moment."""
    _sign_in(client)
    new_config = _a_config_allowing_search(client)
    _start_a_session(db, lab)
    assert lab["assignment"].status == "draft"

    r = client.patch(f"/api/labs/{lab['assignment'].id}",
                     json={"guardrail_config_id": new_config})
    assert r.status_code == 409
    assert r.get_json()["error"] == "has_sessions"


def test_a_session_also_freezes_the_question_and_the_cohort(lab, client, db):
    """The guard covers the whole handler, not only the rails: the question a
    student answered and the cohort they sat in are part of the same record."""
    _sign_in(client)
    _start_a_session(db, lab)

    r = client.patch(f"/api/labs/{lab['assignment'].id}",
                     json={"title": "Renamed", "case_question_ids": [lab["question"].id]})
    assert r.status_code == 409
    assert lab["assignment"].title == "Lab"


# ------------------------------------------------- exam conditions

def test_a_new_case_inherits_the_school_default(lab, client, db, tenant):
    """The bug this screen exists for.

    Exam conditions were a per-case switch defaulting to off, named on no other
    screen. Three cases were published in a week by someone who believed they
    were proctored, and none of them was. A new case now starts from what the
    school set, and the body need not mention it at all.
    """
    tenant.settings = {"exam_conditions": {"recording": True, "auto_submit": True}}
    db.session.commit()
    _sign_in(client)

    r = client.post("/api/labs", json={
        "case_id": lab["case"].id,
        "guardrail_config_id": lab["config"].id,
        "case_question_ids": [lab["question"].id],
        "title": "Inherited",
    })
    assert r.status_code == 201, r.get_json()
    created = db.session.get(Assignment, r.get_json()["lab"]["id"])
    assert created.integrity_recording is True
    assert created.integrity_auto_submit is True


def test_a_school_that_turned_it_off_gets_cases_with_it_off(lab, client, db, tenant):
    tenant.settings = {"exam_conditions": {"recording": False, "auto_submit": False}}
    db.session.commit()
    _sign_in(client)

    r = client.post("/api/labs", json={
        "case_id": lab["case"].id,
        "guardrail_config_id": lab["config"].id,
        "case_question_ids": [lab["question"].id],
    })
    assert r.status_code == 201, r.get_json()
    created = db.session.get(Assignment, r.get_json()["lab"]["id"])
    assert created.integrity_recording is False


def test_the_case_can_still_differ_from_the_school(lab, client, db, tenant):
    """It is a default, not a policy. One case may be a take-home."""
    tenant.settings = {"exam_conditions": {"recording": True, "auto_submit": True}}
    db.session.commit()
    _sign_in(client)

    r = client.post("/api/labs", json={
        "case_id": lab["case"].id,
        "guardrail_config_id": lab["config"].id,
        "case_question_ids": [lab["question"].id],
        "integrity_recording": False,
    })
    assert r.status_code == 201, r.get_json()
    assert db.session.get(Assignment, r.get_json()["lab"]["id"]).integrity_recording is False


def test_a_patch_naming_one_switch_leaves_the_other_alone(lab, client, db):
    """It read an absent key as False, so a PATCH carrying only auto-submit
    silently cleared recording -- and with it the switch it depends on."""
    lab["assignment"].integrity_recording = True
    lab["assignment"].integrity_auto_submit = False
    db.session.commit()
    _sign_in(client)

    r = client.patch(f"/api/labs/{lab['assignment'].id}",
                     json={"integrity_auto_submit": True})
    assert r.status_code == 200, r.get_json()
    assert lab["assignment"].integrity_recording is True
    assert lab["assignment"].integrity_auto_submit is True


def test_exam_conditions_can_be_changed_after_students_have_started(lab, client, db):
    """The one field exempt from the session gate, and why.

    A session froze its own copy when it started, so this cannot reach anybody
    already working. Without the exemption a teacher who forgot the switch had
    to abandon the case and build another on the same document.
    """
    _publish(db, lab)
    _start_a_session(db, lab)
    _sign_in(client)

    r = client.patch(f"/api/labs/{lab['assignment'].id}",
                     json={"integrity_recording": True, "integrity_auto_submit": True})
    assert r.status_code == 200, r.get_json()
    assert lab["assignment"].integrity_recording is True


def test_re_arming_does_not_reach_a_session_already_running(lab, client, db):
    """The property that makes the exemption safe, asserted rather than assumed."""
    from server.lab import integrity

    _publish(db, lab)
    _start_a_session(db, lab)
    running = Session.query.filter_by(assignment_id=lab["assignment"].id).one()
    assert integrity.controls_for(running).recording is False

    _sign_in(client)
    client.patch(f"/api/labs/{lab['assignment'].id}",
                 json={"integrity_recording": True, "integrity_auto_submit": True})

    db.session.refresh(running)
    assert integrity.controls_for(running).recording is False, \
        "the session keeps what it froze"


def test_everything_else_is_still_refused_once_students_have_started(lab, client, db):
    _publish(db, lab)
    _start_a_session(db, lab)
    _sign_in(client)
    new_config = _a_config_allowing_search(client)

    r = client.patch(f"/api/labs/{lab['assignment'].id}",
                     json={"integrity_recording": True, "guardrail_config_id": new_config})
    assert r.status_code == 409, r.get_json()
    assert lab["assignment"].integrity_recording is False, "refused wholesale, not in part"


def test_publishing_leaves_exam_conditions_alone(lab, client, db):
    """Publish carries neither key, and must not therefore clear them."""
    lab["assignment"].integrity_recording = True
    lab["assignment"].integrity_auto_submit = True
    # A published lab needs a question -- ck_assignments_published_is_complete.
    db.session.add(AssignmentQuestion(assignment_id=lab["assignment"].id,
                                      case_question_id=lab["question"].id))
    db.session.commit()
    _sign_in(client)

    now = utcnow()
    r = client.post(f"/api/labs/{lab['assignment'].id}/publish", json={
        "cohort_id": lab["cohort"].id,
        "opens_at": (now - timedelta(hours=1)).isoformat() + "Z",
        "closes_at": (now + timedelta(days=5)).isoformat() + "Z",
    })
    assert r.status_code == 200, r.get_json()
    assert lab["assignment"].integrity_recording is True


def test_the_away_limit_shares_the_exemption(lab, client, db):
    """The third switch is frozen per session like the other two, so it is
    safe to change on a case students have already started -- and a teacher
    who wants to close the fifteen-minute hole on a live case must be able to."""
    _publish(db, lab)
    _start_a_session(db, lab)
    _sign_in(client)

    r = client.patch(f"/api/labs/{lab['assignment'].id}",
                     json={"integrity_recording": True, "integrity_auto_submit": True,
                           "integrity_away_limit": True})
    assert r.status_code == 200, r.get_json()
    assert lab["assignment"].integrity_away_limit is True


def test_the_away_limit_cannot_be_on_where_auto_submit_is_off(lab, client, db):
    _sign_in(client)
    r = client.patch(f"/api/labs/{lab['assignment'].id}",
                     json={"integrity_recording": True, "integrity_auto_submit": False,
                           "integrity_away_limit": True})
    assert r.status_code == 200, r.get_json()
    assert lab["assignment"].integrity_away_limit is False, "corrected, not refused"
