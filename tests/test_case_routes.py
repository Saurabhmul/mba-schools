"""Case upload, the review, and the gates around them.

The gates are the point. Two of them exist because a university will ask about
them in governance review, and one because a bad parse that reaches students is
the most likely cause of a bad session.
"""
from __future__ import annotations

import io

import pytest

from server.auth.passwords import hash_password
from server.models import ROLE_FACULTY, Case, CaseQuestion, Tenant, User, db


def _pdf() -> bytes:
    import fitz
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "A case about a decision with no right answer.")
    return doc.tobytes()


@pytest.fixture()
def faculty(db, tenant):
    user = User(tenant_id=tenant.id, email="f@x.ac.uk", name="Faculty", role=ROLE_FACULTY,
                password_hash=hash_password("faculty-password-1"))
    db.session.add(user)
    db.session.commit()
    return user


@pytest.fixture()
def signed_in(client, faculty):
    r = client.post("/api/auth/login",
                    json={"email": "f@x.ac.uk", "password": "faculty-password-1"})
    assert r.status_code == 200
    return client


def _upload(client, *, licence=True, data=None):
    form = {"file": (io.BytesIO(_pdf()), "case.pdf")}
    if licence:
        form["licence_confirmed"] = "true"
    form.update(data or {})
    return client.post("/api/cases", data=form, content_type="multipart/form-data")


def test_a_case_cannot_be_uploaded_without_confirming_the_licence(signed_in):
    """Teevrix holds no case material and must be built so that it never can.
    The confirmation is the record that the institution holds the right."""
    response = _upload(signed_in, licence=False)
    assert response.status_code == 400
    assert response.get_json()["error"] == "licence_required"
    assert Case.query.count() == 0, "nothing is stored before the licence is confirmed"


def test_the_licence_confirmation_records_who_and_when(signed_in, faculty):
    assert _upload(signed_in).status_code == 201
    case = Case.query.one()
    assert case.licence_confirmed_by_user_id == faculty.id
    assert case.licence_confirmed_at is not None


def test_an_upload_gets_a_retention_date_from_the_policy(signed_in):
    _upload(signed_in, data={"retention_months": "6"})
    assert Case.query.one().retention_until is not None


def test_a_retention_period_the_console_does_not_offer_is_refused(signed_in):
    response = _upload(signed_in, data={"retention_months": "99"})
    assert response.status_code == 400
    assert response.get_json()["error"] == "invalid_retention"


def test_an_upload_queues_the_parse_in_the_same_transaction(signed_in):
    """A case row and its parse job are written together or not at all."""
    from server.models import Job
    assert _upload(signed_in).status_code == 201
    case = Case.query.one()
    job = Job.query.filter_by(kind="case_extraction").one()
    assert job.payload["case_id"] == case.id


def test_a_file_that_is_not_a_case_document_is_refused_with_a_reason(signed_in):
    response = signed_in.post(
        "/api/cases",
        data={"file": (io.BytesIO(b"plain text"), "case.pdf"), "licence_confirmed": "true"},
        content_type="multipart/form-data",
    )
    assert response.status_code == 400
    assert response.get_json()["error"] == "unsupported_type"


# ------------------------------------------------------------- the review

def _extracted_case(tenant, **kw):
    case = Case(tenant_id=tenant.id, title="A case", original_filename="c.pdf",
                source_format="pdf", byte_size=10, storage_key=f"cases/{id(kw)}.bin",
                data_region="test", status="extracted", **kw)
    db.session.add(case)
    db.session.commit()
    return case


def test_a_case_with_no_questions_cannot_be_confirmed(signed_in, tenant):
    """And the message says why it is normal, because it usually is: Harvard
    and Stanford keep their questions in the teaching note."""
    case = _extracted_case(tenant)
    response = signed_in.post(f"/api/cases/{case.id}/confirm")
    assert response.status_code == 400
    body = response.get_json()
    assert body["error"] == "no_questions"
    assert "teaching note" in body["message"]


def test_confirming_records_the_teacher(signed_in, tenant, faculty):
    case = _extracted_case(tenant)
    db.session.add(CaseQuestion(tenant_id=tenant.id, case_id=case.id, number=1,
                                text="What would you fund?", origin="teacher_written"))
    db.session.commit()

    assert signed_in.post(f"/api/cases/{case.id}/confirm").status_code == 200
    db.session.refresh(case)
    assert case.status == "confirmed"
    assert case.reviewed_by_user_id == faculty.id
    assert case.reviewed_at is not None


def test_a_case_that_has_not_parsed_cannot_be_confirmed(signed_in, tenant):
    case = _extracted_case(tenant)
    case.status = "extracting"
    db.session.commit()
    response = signed_in.post(f"/api/cases/{case.id}/confirm")
    assert response.status_code == 409


# ------------------------------------------------------- the question editor

def test_a_teacher_can_write_a_question(signed_in, tenant):
    """The PRIMARY path, not a fallback."""
    case = _extracted_case(tenant)
    response = signed_in.post(f"/api/cases/{case.id}/questions",
                              json={"text": "What would you fund, and what would you give up?"})
    assert response.status_code == 201
    assert response.get_json()["question"]["origin"] == "teacher_written"


def test_an_empty_question_is_refused(signed_in, tenant):
    case = _extracted_case(tenant)
    assert signed_in.post(f"/api/cases/{case.id}/questions", json={"text": "   "}).status_code == 400


def test_editing_an_extracted_question_makes_it_the_teachers(signed_in, tenant):
    """Once a person has changed the words, the provenance tag should say so."""
    case = _extracted_case(tenant)
    question = CaseQuestion(tenant_id=tenant.id, case_id=case.id, number=1,
                            text="Original wording", origin="extracted")
    db.session.add(question)
    db.session.commit()

    response = signed_in.patch(f"/api/cases/{case.id}/questions/{question.id}",
                               json={"text": "Wording the module leader prefers"})
    assert response.get_json()["question"]["origin"] == "teacher_written"


def test_a_question_a_lab_already_asks_cannot_be_deleted(signed_in, tenant):
    """The transcript and the evaluation both refer to the question the student
    was actually given."""
    from server.models import Assignment, AssignmentQuestion, GuardrailConfig

    case = _extracted_case(tenant)
    question = CaseQuestion(tenant_id=tenant.id, case_id=case.id, number=1,
                            text="In use", origin="extracted")
    config = GuardrailConfig(tenant_id=tenant.id, version=1)
    db.session.add_all([question, config])
    db.session.flush()
    assignment = Assignment(tenant_id=tenant.id, case_id=case.id, guardrail_config_id=config.id,
                            title="A lab", status="draft")
    db.session.add(assignment)
    db.session.flush()
    db.session.add(AssignmentQuestion(assignment_id=assignment.id, case_question_id=question.id))
    db.session.commit()

    response = signed_in.delete(f"/api/cases/{case.id}/questions/{question.id}")
    assert response.status_code == 409
    assert "already set as a lab" in response.get_json()["message"]


# -------------------------------------------------------------- isolation

def test_another_schools_case_is_not_found(signed_in, tenant, db):
    """404, never 403: a 403 would confirm the case exists, and what a school
    has licensed is not something to leak to another school."""
    from server.crypto import new_wrapped_dek

    other = Tenant(name="Warwick", slug="warwick", retention_months=12,
                   data_region="test", dek_wrapped=new_wrapped_dek())
    db.session.add(other)
    db.session.flush()
    theirs = _extracted_case(other)

    for path in (f"/api/cases/{theirs.id}",
                 f"/api/cases/{theirs.id}/pages/1/image",
                 f"/api/cases/{theirs.id}/file"):
        assert signed_in.get(path).status_code == 404, path
    assert signed_in.post(f"/api/cases/{theirs.id}/confirm").status_code == 404
    assert signed_in.post(f"/api/cases/{theirs.id}/questions",
                          json={"text": "x"}).status_code == 404
