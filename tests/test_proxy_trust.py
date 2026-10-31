"""Pins the proxy-trust settings.

The client IP is what the audit log records and what the login throttle counts.
Two layers both rewriting ``X-Forwarded-For`` is how that becomes spoofable, so
waitress is the only translator and there is deliberately no ``ProxyFix``. This
test exists so that stays true by accident as well as on purpose.
"""
from __future__ import annotations

import main


def test_waitress_is_the_only_forwarded_header_translator():
    s = main.PROXY_TRUST_SETTINGS
    assert s["trusted_proxy"] == "*"
    assert s["trusted_proxy_count"] == 2
    assert s["trusted_proxy_headers"] == {"x-forwarded-for", "x-forwarded-proto", "x-forwarded-host"}
    assert s["clear_untrusted_proxy_headers"] is True


def test_proxyfix_is_not_installed():
    src = open(main.__file__).read()
    assert "ProxyFix" not in src.replace("no ``ProxyFix``", "")
