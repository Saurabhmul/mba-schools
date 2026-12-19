"""Response security headers.

Ported from acharya-ai's ``server/security_headers.py``. The values and the
reasoning are its, including the division of labour: Render can set headers on a
static site but not on a service, so the SPA's headers live in ``render.yaml``
and the API's live here, and the two are kept in step by hand.
"""
from __future__ import annotations

BASE_HEADERS = {
    # The API serves JSON and streamed files, never a document to frame.
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    # Nothing here needs a camera, a microphone or a location.
    "Permissions-Policy": "geolocation=(), microphone=(), camera=()",
}

# Sent only over HTTPS. Over plain HTTP it is meaningless, and in local
# development it would pin localhost to HTTPS in the developer's browser for a
# year -- which is a genuinely annoying thing to do to someone.
HSTS = "max-age=31536000; includeSubDomains"


def security_response_headers(is_secure: bool) -> dict[str, str]:
    headers = dict(BASE_HEADERS)
    if is_secure:
        headers["Strict-Transport-Security"] = HSTS
    return headers


def allow_same_origin_framing(response):
    """Let one response be framed by our own SPA.

    ``BASE_HEADERS`` denies framing outright because the API is almost entirely
    JSON, and JSON in a frame is only ever an attack. The exception is a
    streamed case document: the student reads the ORIGINAL in the browser's own
    PDF viewer, which means an iframe, which means the blanket ``DENY`` blocks
    it. Chrome renders that block as "localhost refused to connect", so it reads
    as a dead backend rather than a policy -- an hour of debugging the first
    time, and the reason this exception is a named function and not an inline
    header assignment.

    ``SAMEORIGIN`` is safe here: the SPA and the API share an origin in
    development (the Vite proxy) and in production (one registrable domain,
    which the ``SameSite=Lax`` session cookie already requires).
    """
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    return response
