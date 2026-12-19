"""Configuration, read from the environment.

Two rules, both inherited from acharya-ai and both load-bearing:

**Nothing is hardcoded that a deployment might need to change** — above all the
regions. The UK/EU data-residency question is still open (see
MBA_LAB_PROGRESS.md), so ``DATA_REGION`` and ``MODEL_PROVIDER_REGION`` are
configuration that gets recorded on stored objects and model calls. Either
answer to that question is then a deploy change rather than a migration.

**A missing secret fails at boot, not at the first request.** ``SESSION_SECRET``
and ``CASE_ENCRYPTION_KEY`` are read with ``os.environ[...]`` on purpose: a
deployment that forgot one should refuse to start, loudly, rather than serve
traffic and discover it when a teacher uploads a case.

``CASE_ENCRYPTION_KEY`` being hard-required is a deliberate difference from
acharya-ai, whose equivalent is optional. Its reasoning was that adding a second
required secret would break every existing deployment on deploy. There are no
existing deployments here, and encryption of licensed third-party material is a
promise the upload screen makes to the university. See
docs/engineering/port-ledger.md section 1a.
"""
from __future__ import annotations

import os

_TRUE = {"1", "true", "yes", "y", "on"}


def _bool_env(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in _TRUE


def _int_env(name: str, default: int) -> int:
    """An int from the environment. A malformed value fails loudly rather than
    silently reverting to the default -- a typo'd worker count or upload cap
    should be a boot error, not a surprise in production."""
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw.strip())
    except ValueError as exc:
        raise RuntimeError(f"{name} must be an integer, got {raw!r}") from exc


# --- hard-required -------------------------------------------------------

def session_secret() -> str:
    return os.environ["SESSION_SECRET"]


def case_encryption_key() -> str:
    return os.environ["CASE_ENCRYPTION_KEY"]


# --- optional, and the asymmetry with the case key is deliberate ---------

def credential_encryption_key() -> str | None:
    """Encrypts the passwords faculty issue to students, so they can be read
    back and handed over. There is no mailer in this product.

    **Optional, unlike CASE_ENCRYPTION_KEY, because losing it is survivable.**
    A lost credential key costs nothing but a round of password resets -- the
    hash is still the authority and nobody is locked out of the product. A lost
    case key means unrecoverable licensed material. So the case key is
    hard-required and must never be rotated; this one may be.

    Absent, the feature reports itself unavailable and no password is issued.
    Nothing falls back to storing plaintext.
    """
    return os.getenv("CREDENTIAL_ENCRYPTION_KEY") or None


# --- database ------------------------------------------------------------

def database_url() -> str | None:
    return os.getenv("DATABASE_URL")


# --- regions, for the open residency question ----------------------------

def data_region() -> str:
    """Where stored data lives. Recorded on cases and reported in the runbook."""
    return os.getenv("DATA_REGION", "unset")


def model_provider_region() -> str:
    """Where the model provider processes a request. Recorded on every turn, so
    a session stays explainable if residency rules change later."""
    return os.getenv("MODEL_PROVIDER_REGION", "unset")


# --- case ingestion limits (Phase 2 uses these; fixed here) --------------

def case_max_upload_mb() -> int:
    """40 MB, which is the number the design file promises the teacher."""
    return _int_env("CASE_MAX_UPLOAD_MB", 40)


def case_max_pages() -> int:
    return _int_env("CASE_MAX_PAGES", 60)


def max_content_length() -> int:
    """The WSGI body ceiling, deliberately ABOVE the case cap.

    If the two were equal, a 40.1 MB upload would be cut off by the server with
    a bare 413 and no explanation. Set higher, our own check refuses it with a
    message naming the limit.
    """
    return (case_max_upload_mb() + 8) * 1024 * 1024


# --- retention -----------------------------------------------------------

def default_retention_months() -> int:
    """12 months, the middle of the design file's 6 / 12 / 24 choice. A tenant
    policy overrides it, and an assignment's window sets the actual date."""
    return _int_env("DEFAULT_RETENTION_MONTHS", 12)


# --- background jobs -----------------------------------------------------

def job_worker_enabled() -> bool:
    return _bool_env("JOB_WORKER_ENABLED", True)


def job_worker_count(kind: str, default: int = 1) -> int:
    """Workers for one job kind. One pool per concern, never one shared pool --
    'a shared pool is a shared failure domain'."""
    return _int_env(f"JOB_WORKER_COUNT_{kind.upper()}", default)


def _longest_model_call_seconds() -> int:
    """The longest a single model call may legitimately block a worker.

    Imported late: this module is the bottom of the import graph and has no
    business depending on the LLM package at module scope.
    """
    try:
        from server.llm.models_config import ROUTES
        longest = max((r.deadline_seconds or 0) for r in ROUTES.values())
    except Exception:  # noqa: BLE001 - a config lookup must never fail a boot
        longest = 600
    return longest + 5  # the router's own _CAP_GRACE_SECONDS on top of the budget


def job_heartbeat_stale_seconds() -> int:
    """How long a claimed job may go without a heartbeat before the reaper
    treats it as abandoned and makes it runnable again.

    **Never shorter than the longest single model call**, and that floor is
    derived rather than written down so it cannot drift when a route's budget
    changes. A worker inside one blocking call writes no checkpoint, and
    ``checkpoint()`` is the heartbeat -- so a window below that deadline reaps
    a job that is working perfectly well. The damage is not a stalled screen:
    ``run_case_ingestion`` restarts from scratch, deleting and re-uploading
    every page and making a second paid model call over the same document,
    while the first is still running and still writing to the same rows.

    The cost of the floor is that a genuinely dead worker stays invisible for
    longer. That is the right trade: a late reap is a delay, an early one
    corrupts a parse.
    """
    return max(_int_env("JOB_HEARTBEAT_STALE_SECONDS", 300), _longest_model_call_seconds())


def job_poll_seconds() -> int:
    return _int_env("JOB_POLL_SECONDS", 5)


def session_sweep_grace_hours() -> int:
    """How long after a lab's window closes a session is left alone before it
    is finalised. Submit is what locks a session, so this is the gap between
    "the copilot stopped answering" and "this is final"."""
    return _int_env("SESSION_SWEEP_GRACE_HOURS", 6)


# --- object storage ------------------------------------------------------

def r2_account_id() -> str | None:
    return os.getenv("R2_ACCOUNT_ID") or None


def r2_access_key_id() -> str | None:
    return os.getenv("R2_ACCESS_KEY_ID") or None


def r2_secret_access_key() -> str | None:
    return os.getenv("R2_SECRET_ACCESS_KEY") or None


def r2_bucket_name() -> str | None:
    return os.getenv("R2_BUCKET_NAME") or None


def r2_object_prefix() -> str:
    return (os.getenv("R2_OBJECT_PREFIX") or "").strip("/")


def r2_endpoint() -> str | None:
    account = r2_account_id()
    return f"https://{account}.r2.cloudflarestorage.com" if account else None


def storage_configured() -> bool:
    return all((r2_account_id(), r2_access_key_id(), r2_secret_access_key(), r2_bucket_name()))


# --- the model gateway ---------------------------------------------------

def gemini_api_key() -> str | None:
    return os.getenv("GEMINI_API_KEY") or None


def gemini_request_timeout_seconds() -> int:
    """Mandatory, and the reason is in acharya-ai's history: a half-open socket
    with no request timeout once hung an entire ingestion forever. Never let a
    model client default to no timeout."""
    return _int_env("GEMINI_REQUEST_TIMEOUT_SECONDS", 120)


# --- live web search -----------------------------------------------------
# Only ever reachable where the teacher set "information beyond the case".
# These two are the operator's controls on top of that, and neither can turn
# search ON in a lab whose rail is off.

def web_search_enabled() -> bool:
    """The kill switch. Grounding is billed per request, so a billing surprise
    or a provider incident has to be stoppable without shipping code."""
    return _bool_env("WEB_SEARCH_ENABLED", True)


def web_search_max_per_session() -> int:
    """How many turns in one session may search. Past it the copilot keeps
    working from the case and says live search is spent, rather than asserting
    a current figure it cannot source."""
    return _int_env("WEB_SEARCH_MAX_PER_SESSION", 20)


# --- CORS ----------------------------------------------------------------

def frontend_origins_raw() -> str | None:
    return os.getenv("FRONTEND_URL")


# --- exam conditions -----------------------------------------------------
# Only ever reachable where the teacher switched recording on for a lab. This
# is the operator's control on top of that, and it cannot turn proctoring ON
# in a lab whose switch is off.

def proctoring_enabled() -> bool:
    """The kill switch for fullscreen, departure recording and auto-submit.

    A feature that watches students and can end their session needs to be
    stoppable without shipping code -- a privacy question raised by one
    university should not wait for a deploy. Read when a session starts rather
    than when a departure is judged: turning this off stops new sessions being
    recorded, and deliberately does not change the rules under sessions already
    under way.
    """
    return _bool_env("PROCTORING_ENABLED", True)
