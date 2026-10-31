"""The CSRF gate, the security headers and the health endpoint."""
from __future__ import annotations


def test_safe_methods_need_no_csrf_header(raw_client):
    assert raw_client.get("/health").status_code == 200


def test_a_mutating_request_without_the_header_is_refused(raw_client):
    """Asserted with the client that deliberately omits the header. A gate
    nothing tests is a gate that gets removed."""
    r = raw_client.post("/api/anything", json={})
    assert r.status_code == 403
    assert r.get_json()["error"] == "missing_requested_with"


def test_the_same_request_with_the_header_passes_the_gate(client):
    """404, not 403: it reached routing. The route does not exist yet -- Phase
    1A has no product routes -- but the gate let it through."""
    assert client.post("/api/anything", json={}).status_code == 404


def test_security_headers_are_on_every_response(client):
    h = client.get("/health").headers
    assert h["X-Frame-Options"] == "DENY"
    assert h["X-Content-Type-Options"] == "nosniff"
    assert h["Referrer-Policy"] == "strict-origin-when-cross-origin"


def test_api_responses_are_never_cached(client):
    """Everything is tenant-scoped and most of it names a person."""
    assert client.post("/api/anything", json={}).headers["Cache-Control"] == "no-store"


def test_health_reports_the_key_fingerprint_not_the_key(client):
    """The two facts an operator needs when a case will not decrypt."""
    body = client.get("/health").get_json()
    assert body["status"] == "ok"
    assert len(body["case_key_fingerprint"]) == 12
    import os
    assert body["case_key_fingerprint"] not in os.environ["CASE_ENCRYPTION_KEY"]
    assert body["data_region"] == "unset"


def test_the_session_cookie_is_scoped_to_this_product(app):
    """Its own name, so nothing shares this browser's session scope. SameSite
    is Lax, which is why the SPA and the API must stay on one registrable
    domain -- otherwise login appears to work and every later request 401s."""
    assert app.config["SESSION_COOKIE_NAME"] == "mba_lab_session"
    assert app.config["SESSION_COOKIE_SAMESITE"] == "Lax"
    assert app.config["SESSION_COOKIE_HTTPONLY"] is True
    assert app.config["SESSION_COOKIE_SECURE"] is True
