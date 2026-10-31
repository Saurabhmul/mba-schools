"""The audit log. One entry point.

Ported from acharya-ai's ``server/audit.py``, including the rule that matters
most: **a failure to write an audit row is logged and swallowed.** Audit must
never break a request. A university asking "who did this" is better served by a
log with one gap than by a product that 500s when the log is unavailable.

Action names are dotted ``area.verb[.qualifier]``: ``case.upload``,
``case.licence_confirmed``, ``case.retention_deleted``, ``job.failed``.
"""
from __future__ import annotations

from flask import g, has_request_context, request

from server.logger import get_logger
from server.models import ACTOR_SYSTEM, ACTOR_USER, AuditLog, db

logger = get_logger("audit")

_UA_MAX = 500


def client_ip() -> str | None:
    """The one definition of "the client".

    ``X-Forwarded-For`` is trusted only because the WSGI server is configured to
    translate it and nothing else is (see ``main.py:PROXY_TRUST_SETTINGS``), so by
    the time a request reaches here ``remote_addr`` is already the real client.
    """
    if not has_request_context():
        return None
    return request.remote_addr


def audit(
    action: str,
    *,
    target_type: str | None = None,
    target_id: str | int | None = None,
    meta: dict | None = None,
    tenant_id: int | None = None,
    actor_kind: str | None = None,
    actor_user_id: int | None = None,
    commit: bool = False,
) -> None:
    """Record one action.

    Identity defaults to whatever the request context carries, so a caller
    normally passes only the action and its target. Background work passes
    ``actor_kind='system'`` and its own tenant, because there is no request.

    ``commit`` is False by default: the audit row joins the caller's
    transaction, so an action and its record are written together or not at all.
    Background work that owns its own transaction passes True.
    """
    try:
        if tenant_id is None and has_request_context():
            tenant_id = getattr(g, "tenant_id", None)
        if actor_user_id is None and has_request_context():
            actor_user_id = getattr(g, "user_id", None)
        if actor_kind is None:
            actor_kind = ACTOR_USER if actor_user_id else ACTOR_SYSTEM

        ua = None
        if has_request_context():
            ua = (request.headers.get("User-Agent") or "")[:_UA_MAX] or None

        db.session.add(
            AuditLog(
                tenant_id=tenant_id,
                actor_kind=actor_kind,
                actor_user_id=actor_user_id,
                action=action,
                target_type=target_type,
                target_id=None if target_id is None else str(target_id),
                meta=meta,
                ip=client_ip(),
                user_agent=ua,
            )
        )
        if commit:
            db.session.commit()
    except Exception as exc:  # noqa: BLE001 - audit must never break a request
        logger.error("audit row could not be written", action=action, error=str(exc))
