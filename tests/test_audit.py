"""The audit log."""
from __future__ import annotations

from server.audit import audit
from server.models import AuditLog


def test_audit_joins_the_callers_transaction(db, tenant):
    """Not committed by default, so an action and its record are written
    together or not at all.

    Asserted by rolling back rather than by counting: a pending row is
    autoflushed and therefore visible to its own session, which says nothing
    about whether it was committed. What matters is that the caller's rollback
    takes the audit entry with it.
    """
    audit("case.upload", target_type="case", target_id=1, tenant_id=tenant.id,
          actor_kind="system", meta={"pages": 9})
    db.session.rollback()
    assert AuditLog.query.count() == 0, "the caller's rollback discards the audit row too"

    audit("case.upload", target_type="case", target_id=1, tenant_id=tenant.id,
          actor_kind="system", meta={"pages": 9})
    db.session.commit()
    row = AuditLog.query.one()
    assert row.action == "case.upload"
    assert row.meta == {"pages": 9}


def test_a_failure_to_audit_never_breaks_the_caller(db, tenant, monkeypatch):
    """Audit must never break a request. A university asking 'who did this' is
    better served by a log with one gap than by a product that 500s."""
    def boom(*a, **k):
        raise RuntimeError("audit table is on fire")

    monkeypatch.setattr(db.session, "add", boom)
    audit("case.upload", tenant_id=tenant.id)  # must not raise


def test_the_database_refuses_a_user_actor_with_no_user(db, tenant):
    """ck_audit_log_user_actor_has_id: an action attributed to a person has to
    name them."""
    import pytest
    from sqlalchemy.exc import IntegrityError

    db.session.add(AuditLog(tenant_id=tenant.id, actor_kind="user",
                            actor_user_id=None, action="case.upload"))
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()
