"""The lab's routes: the window, the document, drafting, and submit.

Three guarantees here are worth more than the rest put together.

**A closed window stops new work, not saving work already done.** A student
typing their final position when the clock runs out does not lose it.

**Authorship is set by the server.** A client that could claim "the student
typed this" would make the whole integrity record worthless.

**Drafting has three gates in order**, and the third failing is a teaching
moment rather than an error.
"""
from __future__ import annotations

from datetime import timedelta

import pytest

from server.auth.passwords import hash_password
from server.guardrails.validators import provenance as provenance_mod
from server.lab import routes as lab_routes
from server.llm.router import LLMResult
from server.models import (
    ROLE_STUDENT,
    Assignment,
    AssignmentQuestion,
    Case,
    CaseQuestion,
    Cohort,
    CohortMember,
    Document,
    DocumentBlock,
    GuardrailConfig,
    Position,
    ProvenanceCheck,
    Session,
    User,
    db,
    utcnow,
)


@pytest.fixture()
def lab(db, tenant):
    student = User(tenant_id=tenant.id, email="s@x.ac.uk", name="Student", role=ROLE_STUDENT,
                   password_hash=hash_password("student-password-1"))
    case = Case(tenant_id=tenant.id, title="A case", original_filename="c.pdf",
                source_format="pdf", byte_size=10, storage_key="k", data_region="t",
                status="confirmed")
    cohort = Cohort(tenant_id=tenant.id, name="B")
    cfg = GuardrailConfig(tenant_id=tenant.id, version=1, drafting="student_material")
    db.session.add_all([student, case, cohort, cfg])
    db.session.flush()
    question = CaseQuestion(tenant_id=tenant.id, case_id=case.id, number=1,
                            text="What would you fund?", origin="teacher_written")
    db.session.add(question)
    db.session.add(CohortMember(cohort_id=cohort.id, user_id=student.id))
    db.session.flush()
    now = utcnow()
    assignment = Assignment(tenant_id=tenant.id, case_id=case.id, cohort_id=cohort.id,
                            guardrail_config_id=cfg.id, title="Lab", status="published",
                            opens_at=now - timedelta(hours=1), closes_at=now + timedelta(hours=1))
    db.session.add(assignment)
    db.session.flush()
    db.session.add(AssignmentQuestion(assignment_id=assignment.id,
                                      case_question_id=question.id))
    session = Session(tenant_id=tenant.id, assignment_id=assignment.id,
                      student_user_id=student.id, guardrail_config_id=cfg.id,
                      status="in_progress", started_at=now)
    db.session.add(session)
    db.session.commit()
    return session


@pytest.fixture()
def signed_in(client, lab):
    r = client.post("/api/auth/login",
                    json={"email": "s@x.ac.uk", "password": "student-password-1"})
    assert r.status_code == 200
    return client


def _close_window(lab):
    lab.assignment.closes_at = utcnow() - timedelta(minutes=1)
    db.session.commit()


# ------------------------------------------------------------- the window

def test_a_closed_window_refuses_new_turns(signed_in, lab, monkeypatch):
    _close_window(lab)
    r = signed_in.post(f"/api/student/sessions/{lab.id}/turns", json={"message": "hello"})
    assert r.status_code == 409
    assert r.get_json()["error"] == "window_closed"


def test_a_closed_window_still_lets_them_commit_a_position(signed_in, lab):
    """Committing a position is saving work already done, not starting new
    work. A student typing it as the clock runs out does not lose it."""
    _close_window(lab)
    r = signed_in.post(f"/api/student/sessions/{lab.id}/positions",
                       json={"text": "Fund the infrastructure."})
    assert r.status_code == 201


def test_a_closed_window_still_lets_them_submit(signed_in, lab):
    _close_window(lab)
    assert signed_in.post(f"/api/student/sessions/{lab.id}/submit").status_code == 200
    db.session.refresh(lab)
    assert lab.status == "submitted"


def test_submitting_locks_everything(signed_in, lab):
    signed_in.post(f"/api/student/sessions/{lab.id}/submit")
    for path, body in [(f"/api/student/sessions/{lab.id}/turns", {"message": "more"}),
                       (f"/api/student/sessions/{lab.id}/positions", {"text": "changed"})]:
        assert signed_in.post(path, json=body).status_code == 409
    assert signed_in.put(f"/api/student/sessions/{lab.id}/document",
                         json={"blocks": []}).status_code == 409


def test_submitting_twice_is_refused(signed_in, lab):
    signed_in.post(f"/api/student/sessions/{lab.id}/submit")
    assert signed_in.post(f"/api/student/sessions/{lab.id}/submit").status_code == 409


# ----------------------------------------------------------- the positions

def test_every_position_version_is_kept(signed_in, lab):
    for text in ("First position.", "Revised position.", "Third."):
        signed_in.post(f"/api/student/sessions/{lab.id}/positions", json={"text": text})
    versions = [p.version for p in lab.positions.order_by(Position.version)]
    assert versions == [1, 2, 3]
    assert lab.positions.count() == 3, "a revision never replaces its predecessor"


def test_an_empty_position_is_refused(signed_in, lab):
    assert signed_in.post(f"/api/student/sessions/{lab.id}/positions",
                          json={"text": "  "}).status_code == 400


# ------------------------------------------------------------ the document

def test_a_client_cannot_claim_the_ai_wrote_something(signed_in, lab):
    """Nor the reverse. Authorship is the integrity record, and a client able
    to set it freely would make the whole thing worthless."""
    r = signed_in.put(f"/api/student/sessions/{lab.id}/document",
                      json={"blocks": [{"id": None, "text": "mine", "author": "ai_drafted"}]})
    assert r.status_code == 200
    assert r.get_json()["blocks"][0]["author"] == "student_typed"


def test_editing_a_drafted_block_makes_it_the_students(signed_in, lab):
    """They have taken it over, and the record should say so."""
    doc = Document(tenant_id=lab.tenant_id, session_id=lab.id)
    db.session.add(doc)
    db.session.flush()
    block = DocumentBlock(tenant_id=lab.tenant_id, document_id=doc.id, ordinal=0,
                          author="ai_drafted", text="The copilot wrote this.")
    db.session.add(block)
    db.session.commit()

    r = signed_in.put(f"/api/student/sessions/{lab.id}/document",
                      json={"blocks": [{"id": block.id, "text": "I have rewritten it."}]})
    assert r.get_json()["blocks"][0]["author"] == "student_typed"


def test_the_authorship_proportion_is_reported(signed_in, lab):
    r = signed_in.put(f"/api/student/sessions/{lab.id}/document",
                      json={"blocks": [{"id": None, "text": "x" * 60}]})
    assert r.get_json()["authorship"]["student_fraction"] == 1.0


def test_saving_the_document_snapshots_it(signed_in, lab):
    """So the teacher can see how it grew -- a thin conversation beside a
    document that appeared fully formed is the pattern worth seeing."""
    from server.models import DocumentSnapshot
    signed_in.put(f"/api/student/sessions/{lab.id}/document",
                  json={"blocks": [{"id": None, "text": "first"}]})
    assert DocumentSnapshot.query.count() >= 1


# -------------------------------------------------------------- drafting

def test_drafting_is_refused_before_a_position_is_committed(signed_in, lab):
    """Order. The thinking happens first and is attributable; then the
    writing happens."""
    r = signed_in.post(f"/api/student/sessions/{lab.id}/draft",
                       json={"instruction": "write it up"})
    assert r.status_code == 409
    assert "commit one first" in r.get_json()["message"].lower()


def test_drafting_is_refused_when_the_teacher_turned_it_off(signed_in, lab):
    lab.guardrail_config.drafting = "off"
    db.session.add(Position(tenant_id=lab.tenant_id, session_id=lab.id, version=1,
                            text="A position.", committed_at_turn=0))
    db.session.commit()
    r = signed_in.post(f"/api/student/sessions/{lab.id}/draft",
                       json={"instruction": "write it up"})
    assert r.status_code == 409
    assert "has not enabled" in r.get_json()["message"]


def test_a_failed_provenance_check_writes_nothing_and_teaches(signed_in, lab, monkeypatch):
    """The copilot tells them what is missing and asks for it. That request is
    worth more than a polished paragraph."""
    db.session.add(Position(tenant_id=lab.tenant_id, session_id=lab.id, version=1,
                            text="A position.", committed_at_turn=0))
    db.session.commit()

    monkeypatch.setattr(lab_routes, "generate",
                        lambda *a, **k: LLMResult(text="An argument they never made.",
                                                  task="copilot", provider="g", model="stub"))
    monkeypatch.setattr(provenance_mod, "generate",
                        lambda *a, **k: LLMResult(
                            text='{"pass": false, "unsupported": [{"text": "x",'
                                 ' "why": "you have not said why the subsidy matters"}]}',
                            task="provenance_validator", provider="g", model="stub"))

    r = signed_in.post(f"/api/student/sessions/{lab.id}/draft",
                       json={"instruction": "write it up"})
    body = r.get_json()
    assert body["written"] is False
    assert "you have not said why the subsidy matters" in body["message"]
    assert DocumentBlock.query.count() == 0, "nothing is written when provenance fails"
    # Kept as evidence, and as the teaching moment it is.
    assert ProvenanceCheck.query.count() == 1


def test_a_passing_draft_is_written_with_ai_authorship(signed_in, lab, monkeypatch):
    db.session.add(Position(tenant_id=lab.tenant_id, session_id=lab.id, version=1,
                            text="A position.", committed_at_turn=0))
    db.session.commit()

    monkeypatch.setattr(lab_routes, "generate",
                        lambda *a, **k: LLMResult(text="Organised from their own words.",
                                                  task="copilot", provider="g", model="stub"))
    monkeypatch.setattr(provenance_mod, "generate",
                        lambda *a, **k: LLMResult(text='{"pass": true, "unsupported": []}',
                                                  task="provenance_validator",
                                                  provider="g", model="stub"))

    r = signed_in.post(f"/api/student/sessions/{lab.id}/draft",
                       json={"instruction": "write it up"})
    body = r.get_json()
    assert body["written"] is True
    assert body["block"]["author"] == "ai_drafted"


def test_dictation_mode_marks_the_block_as_dictated(signed_in, lab, monkeypatch):
    """The student said it; the AI only rendered it."""
    lab.guardrail_config.drafting = "dictation"
    db.session.add(Position(tenant_id=lab.tenant_id, session_id=lab.id, version=1,
                            text="A position.", committed_at_turn=0))
    db.session.commit()

    monkeypatch.setattr(lab_routes, "generate",
                        lambda *a, **k: LLMResult(text="Rendered in clean prose.",
                                                  task="copilot", provider="g", model="stub"))
    monkeypatch.setattr(provenance_mod, "generate",
                        lambda *a, **k: LLMResult(text='{"pass": true, "unsupported": []}',
                                                  task="provenance_validator",
                                                  provider="g", model="stub"))

    r = signed_in.post(f"/api/student/sessions/{lab.id}/draft",
                       json={"instruction": "write what I just said"})
    assert r.get_json()["block"]["author"] == "student_dictated"


# -------------------------------------------------------------- isolation

def test_another_students_session_is_not_found(signed_in, lab, db, tenant):
    other = User(tenant_id=tenant.id, email="o@x.ac.uk", name="Other", role=ROLE_STUDENT)
    db.session.add(other)
    db.session.flush()
    theirs = Session(tenant_id=tenant.id, assignment_id=lab.assignment_id,
                     student_user_id=other.id, guardrail_config_id=lab.guardrail_config_id)
    db.session.add(theirs)
    db.session.commit()

    for path in (f"/api/student/sessions/{theirs.id}/state",):
        assert signed_in.get(path).status_code == 404
    assert signed_in.post(f"/api/student/sessions/{theirs.id}/turns",
                          json={"message": "x"}).status_code == 404
    assert signed_in.post(f"/api/student/sessions/{theirs.id}/submit").status_code == 404


# ------------------------------------------------------- the case document

@pytest.fixture()
def stored_case(monkeypatch):
    """The stored bytes, without R2 or a real envelope."""
    from server.student_portal import routes as portal_routes
    monkeypatch.setattr(portal_routes, "download_case", lambda **kw: b"%PDF-1.4 fake")


def test_a_student_reads_their_own_case_file(signed_in, lab, stored_case):
    r = signed_in.get(f"/api/student/sessions/{lab.id}/case-file")
    assert r.status_code == 200
    assert r.mimetype == "application/pdf"
    assert r.data == b"%PDF-1.4 fake"


def test_the_case_file_may_be_framed_by_our_own_spa(signed_in, lab, stored_case):
    """The lab reads the ORIGINAL in the browser's own PDF viewer, which means
    an iframe. The API's blanket ``X-Frame-Options: DENY`` blocks that, and
    Chrome renders the block as "localhost refused to connect" -- a policy that
    reads as a dead backend."""
    r = signed_in.get(f"/api/student/sessions/{lab.id}/case-file")
    assert r.headers["X-Frame-Options"] == "SAMEORIGIN"


def test_everything_else_still_denies_framing(signed_in, lab):
    """The exception is one streamed document, not a relaxation of the rule."""
    r = signed_in.get(f"/api/student/sessions/{lab.id}/state")
    assert r.headers["X-Frame-Options"] == "DENY"


def test_the_faculty_file_route_still_refuses_a_student(signed_in, lab):
    """Why the student route exists at all: pointing the lab pane at the
    faculty route served a 403 that looked like a broken viewer."""
    r = signed_in.get(f"/api/cases/{lab.assignment.case_id}/file")
    assert r.status_code == 403


def test_another_students_case_file_is_not_found(signed_in, lab, db, tenant, stored_case):
    other = User(tenant_id=tenant.id, email="o2@x.ac.uk", name="Other", role=ROLE_STUDENT)
    db.session.add(other)
    db.session.flush()
    theirs = Session(tenant_id=tenant.id, assignment_id=lab.assignment_id,
                     student_user_id=other.id, guardrail_config_id=lab.guardrail_config_id)
    db.session.add(theirs)
    db.session.commit()

    assert signed_in.get(f"/api/student/sessions/{theirs.id}/case-file").status_code == 404
