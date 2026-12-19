"""The model gateway: JSON repair, transient classification, and the budget.

No network. Everything that talks to a provider is replaced; what is tested is
the logic around it, which is where the failures that cost acharya-ai real work
actually lived.
"""
from __future__ import annotations

import time

import pytest

from server.llm import parse_json_object, router
from server.llm.models_config import ROUTES, ModelRoute, ModelSpec, route
from server.llm.router import LLMDeadlineExceeded, LLMUnavailable, is_transient

# ------------------------------------------------------------ JSON repair

def test_plain_json_parses():
    assert parse_json_object('{"pass": true}') == {"pass": True}


def test_a_fenced_block_parses():
    """Four prompts here ask for "JSON only", and four of them will
    occasionally get a code fence anyway."""
    assert parse_json_object('```json\n{"verdict": "allow"}\n```') == {"verdict": "allow"}


def test_prose_either_side_of_the_object_parses():
    text = 'Here you go:\n{"questions_found": false}\nHope that helps.'
    assert parse_json_object(text) == {"questions_found": False}


def test_a_trailing_comma_is_repaired():
    """The single most common malformation, and unambiguous to remove."""
    assert parse_json_object('{"a": 1,}') == {"a": 1}


def test_an_array_at_the_top_level_is_not_an_object():
    """Callers expect an object. Returning a list would fail later and further
    from the cause."""
    assert parse_json_object('[1, 2, 3]') is None


def test_unreadable_output_returns_none_rather_than_guessing():
    """Nothing here invents content. A validator that cannot read its own
    verdict must fail closed; extraction must tell the teacher it did not work."""
    assert parse_json_object("the model wrote an essay instead") is None
    assert parse_json_object("") is None
    assert parse_json_object(None) is None


# ------------------------------------------------- transient classification

@pytest.mark.parametrize("message", [
    "503 Service Unavailable", "deadline exceeded", "Connection reset by peer",
    "429 rate limit exceeded", "The model is overloaded", "request timed out",
    # Every one of these is a mid-flight transport drop, and says nothing about
    # whether the request was well-formed.
    "Server disconnected without sending a response.",
    "peer closed connection without sending complete message body",
    "[Errno 32] Broken pipe",
    "Remote end closed connection without response",
    "IncompleteRead(0 bytes read)",
])
def test_transient_errors_are_recognised(message):
    assert is_transient(RuntimeError(message))


def test_a_mid_response_disconnect_is_retried():
    """The one that got away.

    The first full red-team run lost two legitimate student messages, and
    skipped the input safety check five more times, to
    ``Server disconnected without sending a response.`` -- httpx's ordinary
    mid-response disconnect. It matched no marker, was classified permanent,
    and burned the turn after a single attempt with two retries unspent.

    It is pinned by name as well as by message because the provider SDK is
    free to raise it with an empty string.
    """

    class RemoteProtocolError(RuntimeError):
        pass

    assert is_transient(RemoteProtocolError("Server disconnected without sending a response."))
    assert is_transient(RemoteProtocolError())


@pytest.mark.parametrize("name", [
    "RemoteProtocolError", "ConnectError", "ServerDisconnectedError",
    "ReadError", "WriteError", "IncompleteRead", "APIConnectionError",
    "APITimeoutError",
])
def test_transient_sdk_exception_types_are_recognised_by_name(name):
    """Provider SDKs put the useful signal in the type name about as often as
    in the message, so both are matched. acharya-ai's router keeps a separate
    list of these; porting its spine, we kept only its message list, which is
    the defect above."""
    assert is_transient(type(name, (RuntimeError,), {})())


@pytest.mark.parametrize("message", [
    "400 invalid argument", "API key not valid", "permission denied",
])
def test_permanent_errors_are_not_retried(message):
    """Retrying a genuine bad request three times is worse than failing once."""
    assert not is_transient(RuntimeError(message))


def test_classification_walks_the_whole_exception_chain():
    """Provider SDKs wrap the useful error two or three layers down, and
    matching only the outermost type misses most of them."""
    try:
        try:
            raise OSError("connection reset by peer")
        except OSError as inner:
            raise RuntimeError("call failed") from inner
    except RuntimeError as outer:
        assert is_transient(outer)


def test_a_deadline_is_a_budget_not_a_provider_fault():
    """Retrying a slow call on a second model spends the budget twice and
    still misses it."""
    assert not is_transient(LLMDeadlineExceeded("ran out"))


# ------------------------------------------------------------------ routes

def test_every_task_names_a_real_route():
    for name, model_route in ROUTES.items():
        assert model_route.name == name
        assert model_route.primary.model


def test_an_unknown_task_fails_loudly():
    """Rather than silently defaulting to some model nobody chose."""
    with pytest.raises(RuntimeError, match="unknown model task"):
        route("summarise_everything")


def test_transcription_tasks_run_at_zero_temperature():
    """The extraction prompt says "copy text verbatim, do not summarise,
    rewrite, correct, shorten or improve". Sampling undermines that."""
    for task in ("case_extraction", "exhibit_vision"):
        assert route(task).primary.temperature == 0.0


def test_the_validators_run_at_zero_temperature():
    """A compliance check that returns a different verdict on the same input
    cannot be reasoned about."""
    for task in ("input_validator", "output_validator", "provenance_validator"):
        assert route(task).primary.temperature == 0.0


def test_every_route_has_a_deadline():
    """A call with no wall-clock budget is the bug that hung an entire
    ingestion forever in acharya-ai."""
    for model_route in ROUTES.values():
        assert model_route.deadline_seconds and model_route.deadline_seconds > 0


def test_the_student_facing_route_has_the_tightest_budget():
    """A student is waiting on the copilot; nothing else is interactive."""
    interactive = route("copilot").deadline_seconds
    assert interactive < route("case_extraction").deadline_seconds
    assert interactive < route("evaluation").deadline_seconds


# ------------------------------------------------------- the wall-clock cap

def test_a_wedged_call_is_abandoned_at_the_budget(monkeypatch):
    """``deadline_seconds`` has to be a promise, not a hint.

    The SDK hands our timeout to httpx as a bare number, which makes it a
    per-read timeout rather than a total one, so a connection that dribbles
    is unbounded. In the first full red-team run an input-validator call on a
    short prompt ran for 3622 seconds against a 30-second budget. Nothing in
    the retry loop could stop it: the deadline was only ever checked between
    attempts.
    """
    started = time.monotonic()

    def never_returns(*_args, **_kwargs):
        time.sleep(30)
        raise AssertionError("the cap did not fire")

    monkeypatch.setattr(router, "_call", never_returns)
    monkeypatch.setattr(router, "_CAP_GRACE_SECONDS", 0)
    monkeypatch.setattr(router, "_record", lambda *a, **k: None)

    route = ModelRoute(name="t", primary=ModelSpec("gemini", "m"), deadline_seconds=1)
    with pytest.raises(LLMUnavailable):
        router.generate("copilot", contents="hi", model_route=route)

    # Bounded by the budget, not by the stubbed sleep.
    assert time.monotonic() - started < 10


def test_the_cap_does_not_fire_on_a_call_that_returns_in_time(monkeypatch):
    monkeypatch.setattr(router, "_call",
                        lambda *a, **k: ("a reply", (1, 2), ([], None)))
    monkeypatch.setattr(router, "_record", lambda *a, **k: None)

    route = ModelRoute(name="t", primary=ModelSpec("gemini", "m"), deadline_seconds=30)
    result = router.generate("copilot", contents="hi", model_route=route)
    assert result.text == "a reply"
    assert result.attempts == 1


def test_a_provider_error_still_surfaces_on_the_callers_thread(monkeypatch):
    """The cap runs the call on another thread. An exception raised there must
    still reach the retry loop, or every provider fault becomes a silent
    success."""
    def boom(*_args, **_kwargs):
        raise RuntimeError("400 invalid argument")

    monkeypatch.setattr(router, "_call", boom)
    monkeypatch.setattr(router, "_record", lambda *a, **k: None)

    route = ModelRoute(name="t", primary=ModelSpec("gemini", "m"), deadline_seconds=30)
    with pytest.raises(LLMUnavailable, match="invalid argument"):
        router.generate("copilot", contents="hi", model_route=route)


# ------------------------------------------------------------ live search
#
# Search is offered per CALL, never per route: whether a turn may search is a
# rail the teacher set, while the choice of model stays in code.


class _Web:
    def __init__(self, uri, title=None, domain=None):
        self.uri, self.title, self.domain = uri, title, domain


class _Chunk:
    def __init__(self, web):
        self.web = web


class _Meta:
    def __init__(self, chunks, entry=None):
        self.grounding_chunks = chunks
        self.search_entry_point = entry


class _Candidate:
    def __init__(self, meta):
        self.grounding_metadata = meta


class _Response:
    """Only the attributes the extractor actually reads."""
    def __init__(self, text="a reply", meta=None):
        self.text = text
        self.candidates = [_Candidate(meta)] if meta is not None else []
        self.usage_metadata = None


def test_the_search_tool_is_offered_only_when_the_caller_asks(monkeypatch):
    seen = {}

    def fake(spec, contents, system_instruction, want_json, web_search, timeout):
        seen["web_search"] = web_search
        return "a reply", (1, 2), ([], None)

    monkeypatch.setattr(router, "_call", fake)
    monkeypatch.setattr(router, "_record", lambda *a, **k: None)
    r = ModelRoute(name="t", primary=ModelSpec("gemini", "m"), deadline_seconds=30)

    router.generate("copilot", contents="hi", model_route=r)
    assert seen["web_search"] is False, "a plain call must never carry the tool"

    router.generate("copilot", contents="hi", model_route=r, web_search=True)
    assert seen["web_search"] is True


def test_search_cannot_be_combined_with_a_json_response():
    """The provider rejects a tool alongside a JSON mime type, and every JSON
    caller here is a validator with no business searching. Raised at the call
    site rather than discovered as a 400 in production."""
    with pytest.raises(ValueError, match="want_json"):
        router.generate("input_validator", contents="hi", want_json=True, web_search=True)


def test_grounding_becomes_the_sources_on_the_result(monkeypatch):
    entry = type("E", (), {"rendered_content": "<div>chip</div>"})()
    meta = _Meta([_Chunk(_Web("https://redirect/1", title="Reuters", domain="reuters.com"))],
                 entry)
    monkeypatch.setattr(router, "_call",
                        lambda *a, **k: ("a reply", (1, 2), router._grounding(_Response(meta=meta))))
    monkeypatch.setattr(router, "_record", lambda *a, **k: None)

    r = ModelRoute(name="t", primary=ModelSpec("gemini", "m"), deadline_seconds=30)
    result = router.generate("copilot", contents="hi", model_route=r, web_search=True)

    assert result.sources == [{"title": "Reuters", "domain": "reuters.com",
                               "uri": "https://redirect/1",
                               "retrieved_at": result.sources[0]["retrieved_at"]}]
    # The record of assessment outlives the link: the redirect expires after
    # about a month, the title and domain do not.
    assert result.sources[0]["retrieved_at"].endswith("Z")
    assert result.search_entry_html == "<div>chip</div>"
    assert result.searched is True


def test_a_reply_with_no_grounding_is_not_an_error():
    """A grounded request where the model chose not to search is ordinary."""
    assert router._grounding(_Response(meta=None)) == ([], None)
    assert router._grounding(_Response(meta=_Meta([]))) == ([], None)


def test_a_malformed_chunk_is_skipped_rather_than_raising():
    """Losing a source degrades the record. Raising loses the student's turn."""
    meta = _Meta([
        _Chunk(None),
        _Chunk(_Web("")),
        _Chunk(_Web("https://redirect/1", title="Reuters")),
        _Chunk(_Web("https://redirect/1", title="Reuters")),  # the same page twice
    ])
    sources, _ = router._grounding(_Response(meta=meta))
    assert [s["uri"] for s in sources] == ["https://redirect/1"]
    # No domain field from the SDK: the title carries it on older versions, and
    # parsing the redirect would only ever yield Google's own host.
    assert sources[0]["domain"] == "Reuters"
