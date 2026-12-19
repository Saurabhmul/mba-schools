"""Sign in, sign out, who am I, change password.

The sign-in path follows acharya-ai's order exactly, and the order matters:

    normalise the email -> **check the throttle** -> look up the user ->
    verify the password -> establish the session

The throttle is checked **before** the hash is computed. scrypt is deliberately
expensive, so checking it after would make the endpoint its own denial-of-service
amplifier: an attacker sending rubbish would cost us a full key derivation per
request and cost themselves nothing.

Every refusal is generic. An unknown email, a wrong password and a deactivated
account all return the same 401 with the same message, so nobody can learn who
holds an account at a university by trying addresses. A lockout returns the same
429 whatever triggered it.
"""
from __future__ import annotations

from flask import Blueprint, jsonify, request

from server.audit import audit
from server.auth import credentials, throttle
from server.auth.guards import login_required
from server.auth.passwords import hash_password, validate_password_strength, verify_password
from server.auth.session import (
    build_auth_payload,
    clear_session,
    current_user,
    establish_session,
    touch_last_login,
)
from server.logger import get_logger
from server.models import ROLE_STUDENT, User, db

logger = get_logger("auth")

auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")

_GENERIC_REFUSAL = "That email and password do not match an account."


def _normalise_email(raw) -> str:
    return (raw or "").strip().lower()


def _submitted_password(raw) -> str:
    """The password as typed, with surrounding whitespace dropped.

    A student's password is **read off a module leader's screen and pasted**,
    and a selection dragged over the credential on "My students" picks up a
    trailing space about as often as it does not. The sign-in path cannot tell
    that apart from a wrong password, so the student sees "that email and
    password do not match an account" for a password that is in fact correct,
    and the module leader has nothing to look at.

    Stripping here takes nothing away, because no password this product accepts
    can have whitespace at either end: an issued one comes from
    ``_ALPHABET``, which has no space in it, and a chosen one is refused by
    ``validate_password_strength`` with "Remove the space at the start or end."
    Whitespace *inside* a password is left alone -- that is a password, not a
    paste artefact.
    """
    return (raw or "").strip()


@auth_bp.post("/login")
def login():
    body = request.get_json(silent=True) or {}
    email = _normalise_email(body.get("email"))
    password = _submitted_password(body.get("password"))
    ip = throttle.client_ip() or ""

    if not email or not password:
        return jsonify(error="invalid_request", message="Enter your email and password."), 400

    # Before the hash. See the module docstring.
    if throttle.is_throttled("email", email) or throttle.is_throttled("ip", ip):
        audit("auth.login.blocked", target_type="email", target_id=email, actor_kind="system",
              meta={"reason": "throttled"}, commit=True)
        return jsonify(error="throttled", message=throttle.GENERIC_MESSAGE), 429

    user = User.query.filter(db.func.lower(db.func.btrim(User.email)) == email).first()

    if user is None or user.status != "active" or not verify_password(user.password_hash, password):
        throttle.record_failure("email", email)
        throttle.record_failure("ip", ip)
        # Logged without saying which of the three it was, matching the response.
        logger.info("sign-in refused", email_given=bool(email))
        audit("auth.login.failed", target_type="email", target_id=email, actor_kind="system",
              tenant_id=user.tenant_id if user else None, commit=True)
        return jsonify(error="invalid_credentials", message=_GENERIC_REFUSAL), 401

    throttle.clear_failures("email", email)
    establish_session(user)
    touch_last_login(user)
    audit("auth.login", target_type="user", target_id=user.id,
          actor_kind="user", actor_user_id=user.id, tenant_id=user.tenant_id)
    db.session.commit()
    return jsonify(build_auth_payload(user))


@auth_bp.get("/me")
def me():
    """Who is signed in.

    Returns 401 rather than an empty payload when nobody is, so the SPA's
    bootstrap can tell a signed-out visitor from a failed request -- a
    distinction it depends on, because a dropped request must never sign anyone
    out.
    """
    user = current_user()
    if user is None:
        return jsonify(error="unauthenticated", message="Sign in to continue."), 401
    return jsonify(build_auth_payload(user))


@auth_bp.post("/logout")
def logout():
    user = current_user()
    if user is not None:
        audit("auth.logout", target_type="user", target_id=user.id,
              actor_kind="user", actor_user_id=user.id, tenant_id=user.tenant_id, commit=True)
    clear_session()
    return jsonify(ok=True)


@auth_bp.post("/change-password")
@login_required
def change_password():
    """Change your own password.

    When a student changes theirs, the institution's stored copy is dropped --
    it issued a credential, and once the student replaces it, it stops being the
    institution's to read.
    """
    user = current_user()
    body = request.get_json(silent=True) or {}
    current = _submitted_password(body.get("current_password"))
    new = body.get("new_password") or ""

    if throttle.is_throttled("pwchange", str(user.id)):
        return jsonify(error="throttled", message=throttle.GENERIC_MESSAGE), 429

    if not verify_password(user.password_hash, current):
        throttle.record_failure("pwchange", str(user.id))
        audit("auth.password_change.failed", target_type="user", target_id=user.id,
              actor_kind="user", actor_user_id=user.id, tenant_id=user.tenant_id, commit=True)
        return jsonify(error="invalid_credentials", message="Your current password is not correct."), 401

    problem = validate_password_strength(new)
    if problem:
        return jsonify(error="weak_password", message=problem), 400

    user.password_hash = hash_password(new)
    user.force_password_change = False
    if user.role == ROLE_STUDENT:
        credentials.forget_issued_password(user)

    throttle.clear_failures("pwchange", str(user.id))
    audit("auth.password_change", target_type="user", target_id=user.id,
          actor_kind="user", actor_user_id=user.id, tenant_id=user.tenant_id)
    db.session.commit()
    return jsonify(ok=True)
