"""The retention sweep.

This is the job whose absence the brief singles out: "a system that has quietly
accumulated licensed third-party material for two years is a problem that gets
worse with time." Phase 1A is not finished until it demonstrably deletes a case.
"""
from __future__ import annotations

from datetime import timedelta

import pytest

from server.cases import retention
from server.models import AuditLog, Case, Tenant, db, utcnow
from server.storage import StorageUnavailable


def _case(tenant: Tenant, *, retention_until=None, title="Uber's Electric Bet") -> Case:
    row = Case(
        tenant_id=tenant.id,
        title=title,
        original_filename="uber.docx",
        source_format="docx",
        byte_size=52307,
        page_count=9,
        storage_key=f"cases/t{tenant.id}/{title.replace(' ', '')}{id(title)}.bin",
        data_region="test",
        status="confirmed",
        retention_until=retention_until,
    )
    db.session.add(row)
    db.session.commit()
    return row


@pytest.fixture()
def storage_ok(monkeypatch):
    """Storage configured, deletes recorded rather than performed."""
    deleted: list[str] = []
    monkeypatch.setattr(retention, "storage_configured", lambda: True)
    monkeypatch.setattr(retention, "delete_object", lambda key: deleted.append(key))
    return deleted


def test_only_expired_cases_are_due(db, tenant, storage_ok):
    past = _case(tenant, retention_until=utcnow() - timedelta(days=1), title="Expired")
    _case(tenant, retention_until=utcnow() + timedelta(days=30), title="Future")
    _case(tenant, retention_until=None, title="Never assigned")

    due = retention.due_cases()
    assert [c.id for c in due] == [past.id]


def test_a_case_with_no_retention_date_is_never_deleted(db, tenant, storage_ok):
    """Null means the case has not been assigned yet. Deleting a teacher's
    freshly uploaded case because it had no date would be the worst bug here."""
    _case(tenant, retention_until=None)
    assert retention.due_cases() == []


def test_delete_removes_the_object_the_row_and_leaves_an_audit_trail(db, tenant, storage_ok):
    case = _case(tenant, retention_until=utcnow() - timedelta(days=1))
    key, case_id = case.storage_key, case.id

    retention.delete_case(case)

    assert storage_ok == [key], "the encrypted object must be removed"
    assert db.session.get(Case, case_id) is None, "this is a real delete, not a status flip"

    row = AuditLog.query.filter_by(action="case.retention_deleted").one()
    assert row.target_id == str(case_id)
    assert row.tenant_id == tenant.id
    assert row.actor_kind == "system", "nobody clicked this"
    assert row.meta["title"] == "Uber's Electric Bet"


def test_the_audit_entry_does_not_record_where_the_file_was(db, tenant, storage_ok):
    """The entry proves the deletion happened. It must not leave a pointer to
    where licensed material used to live."""
    case = _case(tenant, retention_until=utcnow() - timedelta(days=1))
    key = case.storage_key
    retention.delete_case(case)

    row = AuditLog.query.filter_by(action="case.retention_deleted").one()
    assert key not in str(row.meta)


def test_without_storage_the_row_is_kept_rather_than_orphaning_the_file(db, tenant, monkeypatch):
    """Order matters: object first, then row. If the object cannot go, the row
    must stay, or licensed material is left in a bucket with nothing pointing at
    it -- an orphan nobody would ever find."""
    monkeypatch.setattr(retention, "storage_configured", lambda: False)
    case = _case(tenant, retention_until=utcnow() - timedelta(days=1))

    with pytest.raises(StorageUnavailable):
        retention.delete_case(case)
    db.session.rollback()
    assert db.session.get(Case, case.id) is not None


def test_the_sweep_deletes_everything_due_across_tenants(db, two_tenants, storage_ok):
    """The one query in the product that legitimately crosses tenants: it runs
    as the system, not as a university."""
    a, b = two_tenants
    _case(a, retention_until=utcnow() - timedelta(days=1), title="A expired")
    _case(b, retention_until=utcnow() - timedelta(days=2), title="B expired")
    _case(b, retention_until=utcnow() + timedelta(days=5), title="B future")

    class _Handle:
        def checkpoint(self, data): pass

    result = retention.run_retention_sweep(_Handle())
    assert result["deleted"] == 2
    assert result["failed"] == []
    assert Case.query.count() == 1


def test_one_undeletable_case_does_not_stop_the_sweep(db, tenant, monkeypatch):
    """A single poison row must not hold up every other institution's deletions."""
    monkeypatch.setattr(retention, "storage_configured", lambda: True)
    bad = _case(tenant, retention_until=utcnow() - timedelta(days=1), title="Poison")
    good = _case(tenant, retention_until=utcnow() - timedelta(days=1), title="Fine")

    def selective(key):
        if key == bad.storage_key:
            raise StorageUnavailable("provider refused")

    monkeypatch.setattr(retention, "delete_object", selective)

    class _Handle:
        def checkpoint(self, data): pass

    result = retention.run_retention_sweep(_Handle())
    assert result["deleted"] == 1
    assert len(result["failed"]) == 1
    assert db.session.get(Case, good.id) is None
    assert db.session.get(Case, bad.id) is not None


def test_retention_date_comes_from_the_policy_and_the_window(db, tenant):
    closes = utcnow()
    tenant.retention_months = 6
    assert retention.retention_date_for(tenant, closes) == closes + timedelta(days=180)
    tenant.retention_months = 24
    assert retention.retention_date_for(tenant, closes) == closes + timedelta(days=720)


def test_the_sweep_is_registered_as_a_job_handler():
    from server.jobs import handler_for
    assert handler_for(retention.JOB_KIND) is retention.run_retention_sweep
