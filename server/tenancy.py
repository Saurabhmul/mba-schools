"""Tenant context and query scoping.

Ported from acharya-ai's ``server/tenant_context.py``, and so is its
code-review rule, which is the whole value of the module:

    **A query that reaches tenant data is scoped by tenant.** A raw
    ``Model.query.filter(...)`` on a tenant-scoped table that does not go
    through ``scope_to_tenant`` is suspicious and must be justified inline.

The case tables make this sharper than it is in acharya-ai. There, the shared
thing is a question bank that every institute may read. Here there is **nothing
shared**: a case is licensed third-party material belonging to exactly one
university, and the brief requires that no path exists by which it could reach
another. There is deliberately no ``scope_to_tenant_or_platform`` equivalent.
"""
from __future__ import annotations

from flask import abort, g, session


def load_tenant_context() -> None:
    """Populate ``g`` from the session. Registered as a ``before_request``.

    Phase 1A has no login, so this finds an empty session and leaves ``g`` with
    Nones -- which is correct: ``current_tenant_id_or_403`` then refuses, and no
    tenant data can be read. Phase 1B adds the routes that fill the session.
    """
    g.user_id = session.get("user_id")
    g.role = session.get("role")
    g.tenant_id = session.get("tenant_id")
    g.email = session.get("email")


def current_tenant_id_or_403() -> int:
    """The acting tenant, or refuse.

    Refusing here rather than returning None is the point: a caller cannot
    accidentally build an unscoped query by forgetting to check.
    """
    tenant_id = getattr(g, "tenant_id", None)
    if not tenant_id:
        abort(403, description="No active tenant context")
    return tenant_id


def scope_to_tenant(query, model):
    """Narrow a query to the acting tenant. The only way to read tenant data."""
    return query.filter(model.tenant_id == current_tenant_id_or_403())


def load_tenant_scoped(model, row_id):
    """One row of a tenant-scoped table, or ``None``.

    **Returns None rather than raising 403, and callers turn that into a 404.**
    Copied from acharya-ai's ``evaluations/access.py``, and the reason is
    sharper here: a 403 on another university's case id would confirm that the
    case exists. "Not yours" and "does not exist" must be indistinguishable, or
    a guessed id leaks what an institution has licensed.
    """
    if row_id is None:
        return None
    return scope_to_tenant(model.query, model).filter(model.id == row_id).first()
