"""The application factory.

Phase 1A has no product routes. What it has is the frame every later phase hangs
off: configuration validated at boot, the session cookie policy, the CSRF gate,
the CORS allowlist, security headers, tenant context, the audit log and the job
queue.

**Boot fails loudly on a missing secret.** ``SESSION_SECRET`` and
``CASE_ENCRYPTION_KEY`` are checked here, before anything serves traffic. A
deployment that forgot one should refuse to start rather than discover it when a
teacher uploads a licensed case.

**``db.create_all()`` is forbidden.** The schema is owned by Alembic. Calling it
would race the migration on first boot and create tables *without* the CHECK
constraints and partial indexes, which are load-bearing here -- the job claim
pairing and the licence-confirmation pairing are both enforced in the database on
purpose.
"""
from __future__ import annotations

from flask import Flask, jsonify, request
from flask_cors import CORS
from flask_migrate import Migrate

from server import config
from server.cors_config import ALLOWED_REQUEST_HEADERS, HEADER_REQUESTED_WITH, resolve_allowed_origins
from server.crypto import CryptoUnavailable, validate_master_key
from server.logger import get_logger
from server.models import db
from server.security_headers import security_response_headers
from server.tenancy import load_tenant_context

logger = get_logger("app")

migrate = Migrate()

# Safe methods need no CSRF header; everything else does.
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

# Reachable without a session. Kept deliberately short.
_PUBLIC_PATHS = {"/health"}


def _validate_boot_config() -> str:
    """Fail now, with a message, rather than at the first request."""
    try:
        config.session_secret()
    except KeyError as exc:
        raise RuntimeError(
            "SESSION_SECRET is not set. The application cannot sign session cookies."
        ) from exc
    try:
        # Constructs the cipher, which is the only real check that the key works.
        # Hashing the string would accept a malformed key.
        return validate_master_key()
    except CryptoUnavailable as exc:
        raise RuntimeError(str(exc)) from exc


def create_app() -> Flask:
    app = Flask(__name__)

    key_fingerprint = _validate_boot_config()

    app.secret_key = config.session_secret()

    app.config.update(
        # Its own cookie name. Nothing else shares this browser's session scope.
        SESSION_COOKIE_NAME="mba_lab_session",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SECURE=True,
        # Lax, not None: the SPA and the API must therefore stay on the same
        # registrable domain. acharya-ai learned this the hard way -- on another
        # site, login appears to succeed and every later request 401s.
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=60 * 60 * 24 * 7,
        SQLALCHEMY_DATABASE_URI=config.database_url(),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SQLALCHEMY_ENGINE_OPTIONS={
            "pool_pre_ping": True,
            "pool_recycle": 300,
            "pool_size": 10,
            "max_overflow": 20,
        },
        # Above the case cap on purpose, so our own check refuses an oversized
        # upload with a message naming the limit instead of a bare 413.
        MAX_CONTENT_LENGTH=config.max_content_length(),
    )

    db.init_app(app)
    migrate.init_app(app, db)

    origins = resolve_allowed_origins(config.frontend_origins_raw())
    if not origins:
        logger.warning(
            "FRONTEND_URL names no origins, so no browser can call this API. "
            "This is the safe reading of an empty value, not a wildcard."
        )
    CORS(
        app,
        resources={r"/api/*": {"origins": origins}},
        supports_credentials=True,
        allow_headers=ALLOWED_REQUEST_HEADERS,
    )

    # --- the request chain. Order is load-bearing. --------------------------

    @app.before_request
    def _load_tenant_context():
        load_tenant_context()

    @app.before_request
    def _enforce_csrf_header():
        """A custom header a cross-site form cannot set.

        Cheap, and it composes with the CORS allowlist: a browser will only send
        this header to an allowed origin, and a plain HTML form cannot set it at
        all. Tested directly -- ``tests/conftest.py`` provides a client that
        omits it precisely so this gate can be asserted.
        """
        if request.method in _SAFE_METHODS or request.path in _PUBLIC_PATHS:
            return None
        if not request.headers.get(HEADER_REQUESTED_WITH):
            return jsonify(error="missing_requested_with",
                           message=f"{HEADER_REQUESTED_WITH} is required on this request."), 403
        return None

    @app.after_request
    def _add_security_headers(response):
        for name, value in security_response_headers(request.is_secure).items():
            response.headers.setdefault(name, value)
        return response

    @app.after_request
    def _add_cache_headers(response):
        """Nothing this API returns is cacheable.

        Everything is tenant-scoped and most of it names a person. A shared
        cache holding one university's case list is the failure this prevents.
        """
        if request.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    # --- blueprints ---------------------------------------------------------
    #
    # Registered inline, each with a comment saying what gates it, following
    # acharya-ai's create_app. There is no auto-discovery: a reader should be
    # able to see every route namespace and its guard in one place.

    # Sign in, sign out, me, change password. The only blueprint with routes
    # reachable without a session -- login necessarily is.
    from server.auth.routes import auth_bp
    app.register_blueprint(auth_bp)

    # Case upload, the parse review and the question editor.
    from server.cases.routes import cases_bp
    app.register_blueprint(cases_bp)

    # Faculty case labs and the console's reads. faculty_required throughout.
    from server.labs.routes import labs_bp
    app.register_blueprint(labs_bp)

    # Cohorts and the student roster, including issuing credentials.
    from server.cohorts.routes import cohorts_bp
    app.register_blueprint(cohorts_bp)

    # The school's own settings. One screen: the exam-conditions default that
    # every case created afterwards starts from.
    from server.institution.routes import institution_bp
    app.register_blueprint(institution_bp)

    # Evaluations and reports. The read side was built in Phase 1B; Phase 4's
    # publish gate, override and student-facing report attach to the same
    # blueprint, and must be imported before it is registered.
    from server.evaluation import routes as _evaluation_routes  # noqa: F401
    from server.reports.routes import reports_bp
    app.register_blueprint(reports_bp)

    # The faculty dashboard. One endpoint; nothing on the screen recomputes.
    from server.dashboard.routes import dashboard_bp
    app.register_blueprint(dashboard_bp)

    # The student surface: a list of assignments, and one session.
    # student_required refuses a faculty session as firmly as the faculty
    # guards refuse a student one.
    from server.student_portal.routes import student_bp
    app.register_blueprint(student_bp)

    # The live lab: turns, positions, the document, drafting, submit.
    from server.lab.routes import lab_bp
    app.register_blueprint(lab_bp)

    # --- routes -------------------------------------------------------------

    @app.get("/health")
    def health():
        """Liveness, plus the two facts an operator needs when a case will not
        decrypt: which master key this process holds, and which region it
        believes it is in. The fingerprint is a hash -- never the key."""
        return jsonify(
            status="ok",
            case_key_fingerprint=key_fingerprint,
            data_region=config.data_region(),
            storage_configured=config.storage_configured(),
            # Which backend this process is actually holding. A deployment
            # quietly running on the development driver is worth seeing.
            local_storage=not config.storage_configured(),
        )

    # Importing a handler module is what registers it. Retention was the only
    # one in Phase 1A; extraction and vision joined in Phase 2, the session
    # sweep in Phase 3, and the reading in Phase 4.
    from server.cases import ingest, retention  # noqa: F401
    from server.evaluation import jobs as _evaluation_jobs  # noqa: F401
    from server.lab import sweep  # noqa: F401

    logger.info("app created", case_key_fingerprint=key_fingerprint,
                data_region=config.data_region(), cors_origins=len(origins))
    return app
