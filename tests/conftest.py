"""Test fixtures.

Three things ported from acharya-ai's ``tests/conftest.py``, each of which stops
a specific class of confusing failure.

**``XhrTestClient`` is installed as the default test client.** It always sends
``X-Requested-With``, mirroring the real frontend's ``apiFetch``. Without it
every POST, PUT, PATCH and DELETE would 403 at the CSRF gate before reaching the
handler, and every route test would fail for a reason that has nothing to do
with the route.

**``raw_client`` deliberately omits that header**, so the gate itself can be
asserted. A gate nothing tests is a gate that gets removed.

**``requires_db`` is applied automatically from each test's fixture closure.**
Nobody has to remember the marker, and ``-m "not requires_db"`` therefore
reliably selects the fast half -- which is what CI runs.
"""
from __future__ import annotations

import os

import pytest

# Set before importing the app: create_app() validates these at boot on purpose,
# so a test process without them cannot even construct the app.
os.environ.setdefault("SESSION_SECRET", "test-secret")
os.environ.setdefault(
    # A real, valid Fernet key. Fixed rather than generated, so a ciphertext in
    # a fixture stays readable across runs.
    "CASE_ENCRYPTION_KEY", "hilQfzk8-VMWPeuaJYe20UCjWsC4w-G8cQ1jJ6Sel7M=",
)
os.environ.setdefault("FRONTEND_URL", "http://localhost:5173")
# Workers are started only by main.py's __main__, but be explicit: a test must
# never race a background thread for a job row.
os.environ.setdefault("JOB_WORKER_ENABLED", "false")

# Point the app at the TEST database before it is created.
#
# This has to happen here, not in the fixture: Flask-SQLAlchemy 3.x builds its
# engines during init_app(), so setting SQLALCHEMY_DATABASE_URI after
# create_app() is silently ignored and the suite runs against the real database.
# It did, once, during Phase 1A -- and the symptom was a test that failed about
# one run in three because the backend container's retention worker was
# TRUNCATEd out from under it.
_TEST_DB = os.environ.get("TEST_DATABASE_URL")
if _TEST_DB:
    os.environ["DATABASE_URL"] = _TEST_DB

from flask.testing import FlaskClient  # noqa: E402

from server.app import create_app  # noqa: E402
from server.cors_config import HEADER_REQUESTED_WITH  # noqa: E402
from server.models import db as _db  # noqa: E402

# Fixtures that imply a live database. A test whose closure touches one of these
# is marked requires_db automatically.
_DB_FIXTURES = frozenset({"app", "db", "tenant", "two_tenants"})


def pytest_collection_modifyitems(config, items):
    for item in items:
        if _DB_FIXTURES & set(getattr(item, "fixturenames", ())):
            item.add_marker(pytest.mark.requires_db)


class XhrTestClient(FlaskClient):
    """A client that sends the CSRF header on every request, like the real app."""

    def open(self, *args, **kwargs):
        headers = kwargs.pop("headers", None) or {}
        headers = dict(headers)
        headers.setdefault(HEADER_REQUESTED_WITH, "XMLHttpRequest")
        kwargs["headers"] = headers
        return super().open(*args, **kwargs)


@pytest.fixture(scope="session")
def app():
    """The app, pointed at a database of its own.

    **Tests never share a database with a running backend.** That container's
    job workers poll every few seconds, and a worker claiming a row while a
    test's teardown TRUNCATEs the table fails in a way that looks random. So
    ``TEST_DATABASE_URL`` wins over ``DATABASE_URL`` when it is set.

    The schema is built by running the real migrations, not ``create_all()``.
    A suite that created tables itself would pass against a schema production
    never has -- without the CHECK constraints and partial indexes, which here
    are load-bearing.
    """
    url = os.environ.get("DATABASE_URL")
    if not url:
        pytest.skip("neither TEST_DATABASE_URL nor DATABASE_URL is set; this test needs a live Postgres")

    application = create_app()
    application.config.update(TESTING=True)
    application.test_client_class = XhrTestClient
    with application.app_context():
        from flask_migrate import upgrade
        upgrade()
        yield application


@pytest.fixture()
def db(app):
    """A clean slate between tests.

    Truncates rather than dropping and recreating: the schema is Alembic's, and
    a test that silently created tables without the CHECK constraints would pass
    while production failed. ``db.create_all()`` is forbidden here for the same
    reason it is forbidden in the app.
    """
    yield _db
    _db.session.rollback()
    _db.session.execute(
        _db.text("TRUNCATE jobs, cases, audit_log, tenants RESTART IDENTITY CASCADE")
    )
    _db.session.commit()
    # The session outlives the rows, and identities restart at 1. Without this,
    # the next test's tenant id 1 collides with the last one's in the identity
    # map and SQLAlchemy warns about replacing it.
    _db.session.expunge_all()


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def raw_client(app):
    """Without the CSRF header, so the gate can be asserted."""
    return FlaskClient(app)


@pytest.fixture()
def tenant(db):
    """One university, with a data key, as a real tenant would have."""
    from server.crypto import new_wrapped_dek
    from server.models import Tenant

    row = Tenant(
        name="Coventry University Business School",
        slug="coventry",
        retention_months=12,
        data_region="test",
        dek_wrapped=new_wrapped_dek(),
    )
    db.session.add(row)
    db.session.commit()
    return row


@pytest.fixture()
def two_tenants(db):
    """Two universities, for the isolation tests.

    The single most important fixture in the suite: a case belonging to one must
    be invisible and undecryptable to the other, and that is what this exists to
    keep proving.
    """
    from server.crypto import new_wrapped_dek
    from server.models import Tenant

    a = Tenant(name="Coventry University Business School", slug="coventry",
               retention_months=12, data_region="test", dek_wrapped=new_wrapped_dek())
    b = Tenant(name="Warwick Business School", slug="warwick",
               retention_months=24, data_region="test", dek_wrapped=new_wrapped_dek())
    db.session.add_all([a, b])
    db.session.commit()
    return a, b
