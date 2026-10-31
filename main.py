"""Entrypoint.

Serving is waitress, and **waitress is the only thing allowed to translate
forwarded headers** -- there is deliberately no ``ProxyFix``. Two layers both
rewriting ``X-Forwarded-For`` is how a proxy-trust bug becomes a spoofable
client IP, and the client IP is what the audit log and the login throttle both
depend on. ``PROXY_TRUST_SETTINGS`` is module-level so a test can pin it.

The job workers start **only** in ``__main__``, so importing ``create_app`` from
a test, a migration or a script never spawns a thread.
"""
from __future__ import annotations

import os

from dotenv import load_dotenv

load_dotenv()

from server.app import create_app  # noqa: E402

app = create_app()

# Render terminates TLS at its edge and forwards. Trusting the headers is
# therefore necessary; trusting them in exactly one place is what keeps it safe.
PROXY_TRUST_SETTINGS = {
    "trusted_proxy": "*",
    "trusted_proxy_count": 2,
    "trusted_proxy_headers": {"x-forwarded-for", "x-forwarded-proto", "x-forwarded-host"},
    "clear_untrusted_proxy_headers": True,
}

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))

    from server.jobs.worker import start_workers

    start_workers(app)

    if os.environ.get("FLASK_DEBUG", "").lower() in ("1", "true", "yes"):
        app.run(host="0.0.0.0", port=port, debug=True, use_reloader=False)
    else:
        from waitress import serve

        serve(app, host="0.0.0.0", port=port, threads=4, channel_timeout=120,
              **PROXY_TRUST_SETTINGS)
