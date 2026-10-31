"""Route guards.

**``faculty_required`` is doing a job that acharya-ai gets for free.** There, a
student is not a row in ``users`` and a student session never sets ``user_id``,
so every staff route refuses students by construction -- "a wall made of absence
beats a wall made of discipline". Here students *are* users, because they sign
in with a real university email, so the wall has to be built out of discipline.

That makes the accompanying test non-negotiable:
``tests/test_role_separation.py`` drives **every** faculty route with a student
session and asserts refusal. It is the thing standing in for the structural
guarantee we gave up.

Refusals are 401 when there is no session and 403 when there is one but it is
the wrong kind -- so the SPA can tell "sign in" from "you may not".
"""
from __future__ import annotations

from functools import wraps

from flask import jsonify

from server.auth.permissions import has_permission
from server.auth.session import current_user
from server.models import ROLE_FACULTY, ROLE_PLATFORM_ADMIN, ROLE_STUDENT, ROLE_UNIVERSITY_ADMIN

# Roles that may reach the faculty surface at all.
_FACULTY_ROLES = (ROLE_FACULTY, ROLE_UNIVERSITY_ADMIN, ROLE_PLATFORM_ADMIN)


def _unauthenticated():
    return jsonify(error="unauthenticated", message="Sign in to continue."), 401


def _forbidden(message="You do not have access to this."):
    return jsonify(error="forbidden", message=message), 403


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if current_user() is None:
            return _unauthenticated()
        return fn(*args, **kwargs)
    return wrapper


def faculty_required(fn):
    """Refuses a student session explicitly. See the module docstring."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = current_user()
        if user is None:
            return _unauthenticated()
        if user.role not in _FACULTY_ROLES:
            return _forbidden("This is a faculty area.")
        return fn(*args, **kwargs)
    return wrapper


def student_required(fn):
    """The mirror image, and it refuses faculty as firmly.

    A faculty member must not be able to drive a student's session: the
    transcript is the record of assessment, and a turn written by the module
    leader under the student's id would corrupt it silently. Faculty preview the
    lab through a separate path that creates no session.
    """
    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = current_user()
        if user is None:
            return _unauthenticated()
        if user.role != ROLE_STUDENT:
            return _forbidden("This is a student area. Use Preview to see the lab as a student.")
        return fn(*args, **kwargs)
    return wrapper


def platform_admin_only(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = current_user()
        if user is None:
            return _unauthenticated()
        if user.role != ROLE_PLATFORM_ADMIN:
            return _forbidden()
        return fn(*args, **kwargs)
    return wrapper


def requires_permission(permission: str):
    """Gate on a named permission. The string must exist in PERMISSIONS --
    ``has_permission`` raises on an unknown one rather than quietly denying."""
    def decorate(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            user = current_user()
            if user is None:
                return _unauthenticated()
            if not has_permission(user.role, permission):
                return _forbidden()
            return fn(*args, **kwargs)
        return wrapper
    return decorate
