"""Tenant scoping and isolation.

The brief's hardest requirement: a case belongs to exactly one tenant and there
is no path by which it reaches another. These tests are that requirement,
written down.
"""
from __future__ import annotations

import pytest
from werkzeug.exceptions import Forbidden

from server.models import Case, db
from server.tenancy import current_tenant_id_or_403, load_tenant_scoped, scope_to_tenant


def _case(tenant, title) -> Case:
    row = Case(
        tenant_id=tenant.id, title=title, original_filename=f"{title}.pdf",
        source_format="pdf", byte_size=10, storage_key=f"cases/t{tenant.id}/{title}.bin",
        data_region="test",
    )
    db.session.add(row)
    db.session.commit()
    return row


def test_no_tenant_context_refuses(app, db):
    """Refusing beats returning None: a caller cannot accidentally build an
    unscoped query by forgetting to check."""
    with app.test_request_context("/"):
        from server.tenancy import load_tenant_context
        load_tenant_context()
        with pytest.raises(Forbidden):
            current_tenant_id_or_403()


def test_a_query_sees_only_its_own_tenants_cases(app, two_tenants):
    a, b = two_tenants
    _case(a, "coventry-case")
    _case(b, "warwick-case")

    with app.test_request_context("/"):
        from flask import g
        g.tenant_id = a.id
        titles = [c.title for c in scope_to_tenant(Case.query, Case).all()]
    assert titles == ["coventry-case"]


def test_another_tenants_case_is_indistinguishable_from_one_that_does_not_exist(app, two_tenants):
    """Returns None, which callers turn into a 404 -- never a 403.

    A 403 would confirm the case exists. "Not yours" and "does not exist" must
    look identical, or a guessed id leaks what another institution has licensed.
    """
    a, b = two_tenants
    theirs = _case(b, "warwick-case")

    with app.test_request_context("/"):
        from flask import g
        g.tenant_id = a.id
        assert load_tenant_scoped(Case, theirs.id) is None
        assert load_tenant_scoped(Case, 999_999) is None, "and so does a nonexistent id"


def test_a_tenant_can_load_its_own_case(app, two_tenants):
    a, _ = two_tenants
    mine = _case(a, "coventry-case")
    with app.test_request_context("/"):
        from flask import g
        g.tenant_id = a.id
        assert load_tenant_scoped(Case, mine.id).id == mine.id


def test_there_is_no_cross_tenant_escape_hatch():
    """acharya-ai has scope_to_tenant_or_platform for its shared question bank.

    Nothing here is shared, so that function deliberately does not exist. If it
    ever appears, it is a hole in the licensing promise.
    """
    import server.tenancy as t
    assert not hasattr(t, "scope_to_tenant_or_platform")
