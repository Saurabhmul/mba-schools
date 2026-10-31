"""Cross-tenant isolation, through the real routes.

``tests/test_tenancy.py`` proves the scoping helpers work. This proves the
routes actually use them -- which is the part that rots, because a new endpoint
can be written with a raw query and nothing else will notice.

**The expected status is 404, never 403.** A 403 on another university's case id
would confirm the case exists, and what a school has licensed is not something
to leak to another school. "Not yours" and "does not exist" must be
indistinguishable.
"""
from __future__ import annotations

import pytest

from server.auth.passwords import hash_password
from server.models import (
    ROLE_FACULTY,
    ROLE_STUDENT,
    Assignment,
    Case,
    Cohort,
    GuardrailConfig,
    Session,
    User,
)


@pytest.fixture()
def two_schools(db, two_tenants):
    """Two universities, each with a faculty member, a case, a lab and a session."""
    a, b = two_tenants
    made = {}
    for key, tenant in (("a", a), ("b", b)):
        faculty = User(tenant_id=tenant.id, email=f"f-{key}@x.ac.uk", name=f"Faculty {key}",
                       role=ROLE_FACULTY, password_hash=hash_password("faculty-password-1"))
        student = User(tenant_id=tenant.id, email=f"s-{key}@x.ac.uk", name=f"Student {key}",
                       role=ROLE_STUDENT, password_hash=hash_password("student-password-1"))
        case = Case(tenant_id=tenant.id, title=f"Case {key}", original_filename=f"{key}.pdf",
                    source_format="pdf", byte_size=10, storage_key=f"cases/{key}/x.bin",
                    data_region="test")
        cohort = Cohort(tenant_id=tenant.id, name=f"Cohort {key}")
        config = GuardrailConfig(tenant_id=tenant.id, version=1)
        db.session.add_all([faculty, student, case, cohort, config])
        db.session.flush()
        lab = Assignment(tenant_id=tenant.id, case_id=case.id, cohort_id=cohort.id,
                         guardrail_config_id=config.id, title=f"Lab {key}", status="draft")
        db.session.add(lab)
        db.session.flush()
        sess = Session(tenant_id=tenant.id, assignment_id=lab.id, student_user_id=student.id,
                       guardrail_config_id=config.id)
        db.session.add(sess)
        db.session.flush()
        made[key] = dict(tenant=tenant, faculty=faculty, student=student,
                         case=case, cohort=cohort, lab=lab, session=sess)
    db.session.commit()
    return made


def _sign_in(client, email):
    r = client.post("/api/auth/login", json={"email": email, "password": "faculty-password-1"})
    assert r.status_code == 200, r.get_json()


def test_another_schools_case_is_not_found(two_schools, client):
    _sign_in(client, "f-a@x.ac.uk")
    theirs = two_schools["b"]["case"].id
    assert client.get(f"/api/labs/cases/{theirs}").status_code == 404
    # And so does an id that simply does not exist -- indistinguishable.
    assert client.get("/api/labs/cases/999999").status_code == 404


def test_another_schools_lab_is_not_found(two_schools, client):
    _sign_in(client, "f-a@x.ac.uk")
    assert client.get(f"/api/labs/{two_schools['b']['lab'].id}").status_code == 404


def test_another_schools_report_is_not_found(two_schools, client):
    _sign_in(client, "f-a@x.ac.uk")
    assert client.get(f"/api/sessions/{two_schools['b']['session'].id}/report").status_code == 404


def test_another_schools_cohort_report_is_not_found(two_schools, client):
    _sign_in(client, "f-a@x.ac.uk")
    path = f"/api/assignments/{two_schools['b']['lab'].id}/cohort-report"
    assert client.get(path).status_code == 404


def test_another_schools_student_credential_is_not_found(two_schools, client):
    _sign_in(client, "f-a@x.ac.uk")
    theirs = two_schools["b"]["student"].id
    assert client.get(f"/api/students/{theirs}/credential").status_code == 404


def test_a_list_shows_only_its_own_school(two_schools, client):
    _sign_in(client, "f-a@x.ac.uk")
    labs = client.get("/api/labs").get_json()["labs"]
    assert [lab["title"] for lab in labs] == ["Lab a"]

    cases = client.get("/api/labs/cases").get_json()["cases"]
    assert [c["title"] for c in cases] == ["Case a"]

    cohorts = client.get("/api/cohorts").get_json()["cohorts"]
    assert [c["name"] for c in cohorts] == ["Cohort a"]

    students = client.get("/api/students").get_json()["students"]
    assert [s["email"] for s in students] == ["s-a@x.ac.uk"]


def test_a_student_cannot_read_another_students_session(two_schools, client):
    """Within one school, too. A session id is not a capability."""
    r = client.post("/api/auth/login",
                    json={"email": "s-a@x.ac.uk", "password": "student-password-1"})
    assert r.status_code == 200
    theirs = two_schools["b"]["session"].id
    assert client.get(f"/api/student/sessions/{theirs}").status_code == 404
