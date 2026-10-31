"""Every faculty route refuses a student session. Every one.

**This test is doing a job acharya-ai gets for free from its schema.** There, a
student is not a row in ``users`` and a student session never sets ``user_id``,
so every staff route refuses students by construction -- "a wall made of
absence beats a wall made of discipline". Here students *are* users, because
they sign in with a real university email, so the wall is discipline and this
test is what holds it up.

It walks the **live URL map** rather than a hand-written list, so a faculty
route added later is covered the day it is added rather than the day somebody
remembers to add it here. A new faculty blueprint that forgets its guard fails
this test immediately.
"""
from __future__ import annotations

import pytest

from server.auth.passwords import hash_password
from server.models import ROLE_FACULTY, ROLE_STUDENT, User

# Reachable without a session, by design.
_PUBLIC = {"/health", "/api/auth/login", "/api/auth/me", "/api/auth/logout"}


def _concrete(app):
    """Faculty GET paths with their converters filled in."""
    paths = []
    for rule in app.url_map.iter_rules():
        path = str(rule)
        if "GET" not in rule.methods or path in _PUBLIC:
            continue
        if not path.startswith("/api/") or path.startswith("/api/student/"):
            continue
        import re
        paths.append(re.sub(r"<[^>]+>", "1", path))
    return sorted(set(paths))


@pytest.fixture()
def people(db, tenant):
    faculty = User(tenant_id=tenant.id, email="f@x.ac.uk", name="Faculty",
                   role=ROLE_FACULTY, password_hash=hash_password("faculty-password-1"))
    student = User(tenant_id=tenant.id, email="s@x.ac.uk", name="Student",
                   role=ROLE_STUDENT, password_hash=hash_password("student-password-1"))
    db.session.add_all([faculty, student])
    db.session.commit()
    return faculty, student


def _sign_in(client, email, password):
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.get_json()


def test_there_is_at_least_one_faculty_route_to_check(app):
    """Guards the guard: if the discovery above silently found nothing, this
    whole file would pass while testing air."""
    assert len(_concrete(app)) >= 8


def test_every_faculty_route_refuses_a_student(app, people, client):
    _, student = people
    _sign_in(client, "s@x.ac.uk", "student-password-1")

    leaked = []
    for path in _concrete(app):
        status = client.get(path).status_code
        if status != 403:
            leaked.append((path, status))
    assert not leaked, f"faculty routes that did not refuse a student: {leaked}"


def test_every_faculty_route_refuses_a_signed_out_visitor(app, client):
    unauthenticated = []
    for path in _concrete(app):
        status = client.get(path).status_code
        if status != 401:
            unauthenticated.append((path, status))
    assert not unauthenticated, f"routes that did not ask for a sign-in: {unauthenticated}"


def test_student_routes_refuse_faculty(app, people, client):
    """The mirror image, and it matters as much.

    A module leader must not be able to drive a student's session: the
    transcript is the record of assessment, and a turn written by faculty under
    the student's id would corrupt it silently.
    """
    _sign_in(client, "f@x.ac.uk", "faculty-password-1")
    for path in ("/api/student/assignments", "/api/student/sessions/1"):
        assert client.get(path).status_code == 403, path


def test_a_student_reaches_their_own_surface(app, people, client):
    _sign_in(client, "s@x.ac.uk", "student-password-1")
    assert client.get("/api/student/assignments").status_code == 200


def test_a_faculty_member_reaches_the_faculty_surface(app, people, client):
    _sign_in(client, "f@x.ac.uk", "faculty-password-1")
    assert client.get("/api/labs").status_code == 200
    assert client.get("/api/dashboard/overview").status_code == 200
