"""Login throttling. Ported from acharya-ai's ``server/login_throttle.py``.

Two properties carried over deliberately.

**It fails open.** Every function swallows its own errors. Locking every user
out of the product because a counter table is unavailable is the wrong failure;
the password check still has to pass regardless, so the cost of failing open is
bounded.

**The response is generic.** A locked account and an unknown email produce the
same message, so the throttle cannot be used to enumerate who has an account at
a university.
"""
from __future__ import annotations

from datetime import timedelta

from flask import has_request_context, request

from server.logger import get_logger
from server.models import LoginAttempt, db, utcnow

logger = get_logger("throttle")

GENERIC_MESSAGE = "Too many attempts. Wait a few minutes and try again."

# scope -> (max failures, window, lockout)
_POLICY = {
    # Per account. Tight, because it protects one person's password.
    "email": (5, timedelta(minutes=15), timedelta(minutes=15)),
    # Per source address. Loose, because a university NATs a whole campus
    # behind one address and a shared IP must not lock out a lecture theatre.
    "ip": (50, timedelta(minutes=15), timedelta(minutes=15)),
    # Changing a password while signed in.
    "pwchange": (5, timedelta(minutes=15), timedelta(minutes=15)),
}


def client_ip() -> str | None:
    """The one definition of "the client".

    ``remote_addr`` is already the real client by the time a request arrives:
    waitress translates the forwarded headers and nothing else does
    (``main.py:PROXY_TRUST_SETTINGS``).
    """
    return request.remote_addr if has_request_context() else None


def is_throttled(scope: str, key: str) -> bool:
    """Whether this scope and key are currently locked out."""
    policy = _POLICY.get(scope)
    if not policy or not key:
        return False
    limit, window, lockout = policy
    try:
        since = utcnow() - max(window, lockout)
        count = (
            db.session.query(LoginAttempt)
            .filter(LoginAttempt.scope == scope,
                    LoginAttempt.key == key.lower(),
                    LoginAttempt.created_at >= since)
            .count()
        )
        return count >= limit
    except Exception as exc:  # noqa: BLE001 - fails open, deliberately
        logger.error("throttle check failed; allowing the attempt", scope=scope, error=str(exc))
        db.session.rollback()
        return False


def record_failure(scope: str, key: str) -> None:
    if scope not in _POLICY or not key:
        return
    try:
        db.session.add(LoginAttempt(scope=scope, key=key.lower()))
        db.session.commit()
    except Exception as exc:  # noqa: BLE001
        logger.error("throttle failure not recorded", scope=scope, error=str(exc))
        db.session.rollback()


def clear_failures(scope: str, key: str) -> None:
    """Called on a successful sign-in, so a user who eventually remembers their
    password is not still locked out by their earlier attempts."""
    if scope not in _POLICY or not key:
        return
    try:
        db.session.query(LoginAttempt).filter(
            LoginAttempt.scope == scope, LoginAttempt.key == key.lower()
        ).delete(synchronize_session=False)
        db.session.commit()
    except Exception as exc:  # noqa: BLE001
        logger.error("throttle failures not cleared", scope=scope, error=str(exc))
        db.session.rollback()
