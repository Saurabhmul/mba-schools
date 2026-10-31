"""CORS, and the single source of the origin allowlist.

Two rules from acharya-ai, both of which cost it a bug once:

**``FRONTEND_URL`` is the only source of allowed origins. Nothing is appended
implicitly, and it is never ``*``.** Dev origins have to be named, in both
spellings, because a browser treats ``localhost`` and ``127.0.0.1`` as distinct.

**Every custom request header must be listed here.** A header the browser is not
told it may send is dropped *before the request leaves the browser*, so there is
no server log and nothing to debug. ``frontend/scripts/check-cors-headers.mjs``
fails the build if the frontend sends one that is missing.
"""
from __future__ import annotations

# The CSRF gate. Every non-safe request carries it; its absence is a 403.
HEADER_REQUESTED_WITH = "X-Requested-With"

ALLOWED_REQUEST_HEADERS = [
    "Content-Type",
    "Accept",
    HEADER_REQUESTED_WITH,
]


def resolve_allowed_origins(raw: str | None) -> list[str]:
    """Parse ``FRONTEND_URL`` into an explicit allowlist.

    An empty value yields an empty list, not a wildcard. A deployment with no
    configured origin serves no browser -- which is the safe reading, and is
    visible immediately rather than silently permissive.
    """
    if not raw:
        return []
    seen, out = set(), []
    for part in raw.split(","):
        origin = part.strip().rstrip("/")
        if not origin or origin == "*":
            # "*" with credentials is rejected by every browser anyway; refusing
            # it here makes the intent explicit rather than mysterious.
            continue
        if origin not in seen:
            seen.add(origin)
            out.append(origin)
    return out
