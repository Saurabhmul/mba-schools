"""Establishing and reading the signed session.

The session carries four things and no more: who, which role, which tenant, and
the email for display. Everything else -- permissions, the tenant's name, the
status of their account -- is read from the database on each request, so
revoking access takes effect on the next click rather than when a cookie
expires.
"""
from __future__ import annotations

from flask import g, session

from server.auth.permissions import permissions_for
from server.models import User, db, utcnow


def establish_session(user: User) -> None:
    """Sign this user in. Clears first, so no value survives a role change."""
    session.clear()
    session.permanent = True
    session["user_id"] = user.id
    session["role"] = user.role
    session["tenant_id"] = user.tenant_id
    session["email"] = user.email

    g.user_id = user.id
    g.role = user.role
    g.tenant_id = user.tenant_id
    g.email = user.email


def clear_session() -> None:
    session.clear()
    for attr in ("user_id", "role", "tenant_id", "email"):
        if hasattr(g, attr):
            setattr(g, attr, None)


def current_user() -> User | None:
    """The signed-in user, read fresh.

    Returns None for an account that has been deactivated, so removing someone
    ends their access on their next request rather than when their cookie
    expires.
    """
    user_id = getattr(g, "user_id", None)
    if not user_id:
        return None
    # Session.get, not Query.get: the latter is legacy in SQLAlchemy 2.0.
    user = db.session.get(User, user_id)
    if user is None or user.status != "active":
        return None
    return user


def touch_last_login(user: User) -> None:
    user.last_login_at = utcnow()


def build_auth_payload(user: User) -> dict:
    """What ``/api/auth/me`` returns, and what the SPA's auth context holds.

    ``permissions`` is sorted so the payload is stable, which makes it
    diffable in a test and cacheable by nothing (the API sends no-store).
    """
    tenant = user.tenant
    return {
        "user": user.to_dict(),
        "tenant": tenant.to_dict() if tenant else None,
        "permissions": sorted(permissions_for(user.role)),
        "is_platform_actor": user.is_platform_actor,
        "force_password_change": user.force_password_change,
    }
