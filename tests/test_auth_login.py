"""Signing in with a password that was pasted, not typed.

A student's password is handed over by eye: the module leader reveals it on
"My students" and the student puts it into the sign-in form. A selection
dragged over a twelve-character code carries a trailing space often enough
that it has to be the sign-in path's problem rather than the student's --
nothing on screen distinguishes it from the password being wrong, and the
refusal is deliberately generic, so neither of them can see what happened.

The negative half matters as much: whitespace *inside* a password is part of
the password, and must still be checked.
"""
from __future__ import annotations

import pytest

from server.auth.passwords import hash_password
from server.models import ROLE_STUDENT, User


@pytest.fixture()
def student(db, tenant):
    user = User(tenant_id=tenant.id, email="paste@x.ac.uk", name="Paste",
                role=ROLE_STUDENT, password_hash=hash_password("5angDzmqj5Qq"))
    db.session.add(user)
    db.session.commit()
    return user


@pytest.mark.parametrize("submitted", [
    "5angDzmqj5Qq",
    "5angDzmqj5Qq ",
    " 5angDzmqj5Qq",
    "  5angDzmqj5Qq\t",
    "5angDzmqj5Qq\n",
])
def test_surrounding_whitespace_does_not_refuse_a_correct_password(client, student, submitted):
    r = client.post("/api/auth/login",
                    json={"email": student.email, "password": submitted})
    assert r.status_code == 200, r.get_json()
    client.post("/api/auth/logout")


def test_a_space_inside_the_password_is_still_part_of_it(client, db, tenant):
    user = User(tenant_id=tenant.id, email="inner@x.ac.uk", name="Inner",
                role=ROLE_STUDENT, password_hash=hash_password("two words here"))
    db.session.add(user)
    db.session.commit()

    assert client.post("/api/auth/login",
                       json={"email": user.email, "password": "two words here"}).status_code == 200
    client.post("/api/auth/logout")
    assert client.post("/api/auth/login",
                       json={"email": user.email, "password": "twowordshere"}).status_code == 401


def test_a_wrong_password_is_still_wrong(client, student):
    r = client.post("/api/auth/login",
                    json={"email": student.email, "password": " 5angDzmqj5Qx "})
    assert r.status_code == 401
