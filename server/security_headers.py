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
