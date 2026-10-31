"""The CORS allowlist. Pure, no app.

The rule being defended: ``FRONTEND_URL`` is the only source of allowed
origins, nothing is appended implicitly, and an empty value means no origins --
never a wildcard.
"""
from __future__ import annotations

from server.cors_config import ALLOWED_REQUEST_HEADERS, HEADER_REQUESTED_WITH, resolve_allowed_origins


def test_empty_means_no_origins_not_a_wildcard():
    assert resolve_allowed_origins(None) == []
    assert resolve_allowed_origins("") == []
    assert resolve_allowed_origins("   ") == []


def test_a_wildcard_is_dropped():
    """'*' with credentials is rejected by every browser. Refusing it here makes
    the intent explicit instead of mysterious."""
    assert resolve_allowed_origins("*") == []
    assert resolve_allowed_origins("https://a.test,*") == ["https://a.test"]


def test_both_localhost_spellings_are_kept():
    """A browser treats these as distinct origins, so both must be named."""
    got = resolve_allowed_origins("http://localhost:5173,http://127.0.0.1:5173")
    assert got == ["http://localhost:5173", "http://127.0.0.1:5173"]


def test_whitespace_trailing_slashes_and_duplicates():
    got = resolve_allowed_origins(" https://a.test/ , https://a.test , https://b.test ")
    assert got == ["https://a.test", "https://b.test"]


def test_the_csrf_header_is_on_the_allowlist():
    """If it were not, the browser would drop it before the request was sent --
    and there would be no server log to debug."""
    assert HEADER_REQUESTED_WITH in ALLOWED_REQUEST_HEADERS
