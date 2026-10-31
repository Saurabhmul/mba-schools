"""Response security headers."""
from __future__ import annotations

from server.security_headers import BASE_HEADERS, security_response_headers


def test_base_headers_always_sent():
    h = security_response_headers(is_secure=False)
    for name in BASE_HEADERS:
        assert h[name] == BASE_HEADERS[name]


def test_hsts_only_over_https():
    """Over plain HTTP it is meaningless, and in local development it would pin
    localhost to HTTPS in the developer's browser for a year."""
    assert "Strict-Transport-Security" not in security_response_headers(is_secure=False)
    assert "Strict-Transport-Security" in security_response_headers(is_secure=True)


def test_api_denies_framing():
    assert security_response_headers(True)["X-Frame-Options"] == "DENY"
