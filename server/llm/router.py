"""The model gateway. One interface, every model call in the product.

Ported from acharya-ai's ``vendor_ingestion/pipeline/llm_router.py``, whose
spine transfers almost unchanged. What is new here is that it is conversational:
this takes a message list and a system instruction, where that one takes a
single prompt.

Four things are load-bearing, and each is there because its absence cost
acharya-ai something real.

**A per-request HTTP timeout is mandatory, and it is not sufficient.** Its
``docs/ingestion_worker_robustness_plan.md`` opens with an incident where "a
single Gemini call wedged on a half-open socket with no request timeout" and
hung an entire ingestion forever. A client is never constructed without one --
but the SDK hands that number to ``httpx`` as a bare value, which makes it a
**per-read** timeout, not a total one. A connection that produces any traffic
at all inside each window is unbounded.

That is not theoretical. In the first full red-team run an ``input_validator``
call on a short prompt ran for **3622 seconds** against a 30-second budget,
and a ``copilot`` call for **3761** against 90, each ending in a disconnect
that had never sent a response. So the budget is also enforced here, as a hard
wall-clock cap on each attempt, which is what makes ``deadline_seconds`` a
promise rather than a hint. acharya-ai reached the same conclusion from the
other direction and added an outer backstop that abandons the stuck thread.

**A deadline is a budget, not a provider fault.** ``LLMDeadlineExceeded`` is
explicitly **not** failover-worthy: retrying a slow call on a second model
spends the budget twice and still misses it.

**Transient errors are classified by walking the exception chain**, not by
matching the top-level type. Provider SDKs wrap the useful error two or three
layers down.

**Every call writes one usage row, in its own short transaction**, so a metrics
failure can never roll back the work it was measuring.
"""
from __future__ import annotations

import random
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from server import config
from server.llm.models_config import ModelRoute, ModelSpec, route
from server.logger import get_logger

logger = get_logger("llm")

MAX_ATTEMPTS_PER_MODEL = 3
_BASE_DELAY_SECONDS = 1.0
_MAX_DELAY_SECONDS = 8.0

# Matched against the whole exception chain -- **both the type name and the
# message**, lower-cased -- because provider SDKs put the useful signal in
# whichever of the two they feel like. Deliberately short: anything not
# recognised is treated as permanent, because retrying a genuine bad-request
# three times is worse than failing once.
#
# The transport-drop group is not optional. The first full red-team run lost a
# legitimate student message to ``httpx.RemoteProtocolError: Server
# disconnected without sending a response.`` -- a plain mid-response
# disconnect, which matched nothing here, was therefore classified permanent,
# and burned the student's turn on the safe fallback after a single attempt.
# acharya-ai's router carries exactly these markers for exactly that reason
# ("recover from mid-response disconnects"); porting its spine, we dropped its
# **exception-type-name** list and kept only its message list.
_TRANSIENT_MARKERS = (
    # Provider service faults.
    "timeout", "timed out", "deadline", "temporarily", "unavailable",
    "503", "502", "504", "429", "rate limit", "resource exhausted",
    "internal error", "overloaded",
    # Transport drops. A connection that died mid-flight says nothing about
    # whether the request was well-formed, so another attempt can succeed.
    "connection reset", "connection aborted", "connection error",
    "broken pipe", "remote end closed", "peer closed connection",
    "server disconnected", "incomplete read", "incomplete chunked read",
    # The same faults as SDK exception *type* names.
    "connecterror", "remoteprotocolerror", "remote protocol error",
    "serverdisconnected", "incompleteread", "readerror", "writeerror",
    "apiconnectionerror", "apitimeouterror",
)


class LLMUnavailable(RuntimeError):
    """The model could not be reached, or refused permanently.

    Callers fail closed on this. For a validator that means blocking; for case
    extraction it means telling the teacher the parse did not run, never
    showing them a half-parsed case as though it were complete.
    """


class LLMDeadlineExceeded(LLMUnavailable):
    """The wall-clock budget for this task ran out. Not failover-worthy."""


class IncompleteResponseError(LLMUnavailable):
    """The provider returned nothing usable -- an empty body, or a truncation.

    Transient: a reply cut off by a length or safety stop is worth one more
    attempt, and is very different from a malformed request.
    """


@dataclass
class LLMResult:
    text: str
    task: str
    provider: str
    model: str
    attempts: int = 1
    used_fallback: bool = False
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0
    # Recorded on every turn, so a session stays explainable if residency
    # rules change later.
    provider_region: str = field(default_factory=config.model_provider_region)


def _chain(exc: BaseException):
    """Every exception in the chain, following both __cause__ and __context__."""
    seen, stack = set(), [exc]
    while stack:
        current = stack.pop()
        if current is None or id(current) in seen:
            continue
        seen.add(id(current))
        yield current
        stack.extend([current.__cause__, current.__context__])


def is_transient(exc: BaseException) -> bool:
    """Whether another attempt could plausibly succeed.

    Walks the chain because provider SDKs wrap the useful error two or three
    layers down, and matching only the outermost type misses most of them.
    """
    if isinstance(exc, LLMDeadlineExceeded):
        return False
    for link in _chain(exc):
        blob = f"{type(link).__name__} {link}".lower()
        if any(marker in blob for marker in _TRANSIENT_MARKERS):
            return True
    return False


def _backoff(attempt: int) -> float:
    """Exponential, with jitter. Without jitter, several workers that failed
    together retry together and fail together again."""
    delay = min(_BASE_DELAY_SECONDS * (2 ** (attempt - 1)), _MAX_DELAY_SECONDS)
    return delay * (0.5 + random.random() / 2)


# --------------------------------------------------------------- the client

_clients: dict[int, Any] = {}


def _client(timeout_seconds: int):
    """A Gemini client, cached per timeout.

    **Never constructed without a request timeout.** See the module docstring.
    """
    if timeout_seconds in _clients:
        return _clients[timeout_seconds]
    key = config.gemini_api_key()
    if not key:
        raise LLMUnavailable(
            "GEMINI_API_KEY is not set, so no model can be called. Case parsing and "
            "the student lab are unavailable until it is."
        )
    from google import genai

    _clients[timeout_seconds] = genai.Client(
        api_key=key,
        http_options={"timeout": timeout_seconds * 1000},  # the SDK wants milliseconds
    )
    return _clients[timeout_seconds]


def _call(spec: ModelSpec, contents, system_instruction, want_json, timeout_seconds):
    from google.genai import types

    cfg = types.GenerateContentConfig(
        system_instruction=system_instruction,
        temperature=spec.temperature,
        response_mime_type="application/json" if want_json else "text/plain",
    )
    response = _client(timeout_seconds).models.generate_content(
        model=spec.model, contents=contents, config=cfg,
    )
    text = (response.text or "").strip()
    if not text:
        finish = None
        if getattr(response, "candidates", None):
            finish = getattr(response.candidates[0], "finish_reason", None)
        raise IncompleteResponseError(f"the model returned nothing (finish_reason={finish})")

    usage = getattr(response, "usage_metadata", None)
    return text, (getattr(usage, "prompt_token_count", 0) or 0,
                  getattr(usage, "candidates_token_count", 0) or 0)


# A small grace on top of the HTTP timeout, so that when the transport does
# its job its own error -- a ReadTimeout, which is transient and therefore
# retried -- surfaces instead of our cap, which is not. The cap is the
# backstop for when the transport does not.
_CAP_GRACE_SECONDS = 5


def _call_within(timeout_seconds: int, task: str, *args):
    """Run one provider call under a **hard wall-clock cap**.

    The call runs on its own daemon thread and is abandoned if it overruns.
    Abandoning it is the point: a wedged socket cannot be interrupted from
    outside, and the alternative -- waiting for it -- is the hour-long hang
    this exists to prevent. The thread dies on its own when the socket does,
    and one short-lived thread per model call is affordable at three calls per
    student turn.
    """
    box: dict = {}

    def work():
        try:
            box["ok"] = _call(*args, timeout_seconds)
        except BaseException as exc:  # noqa: BLE001 - re-raised on the caller's thread
            box["err"] = exc

    worker = threading.Thread(target=work, name=f"llm-{task}", daemon=True)
    worker.start()
    worker.join(timeout_seconds + _CAP_GRACE_SECONDS)

    if worker.is_alive():
        raise LLMDeadlineExceeded(
            f"{task}: the call was still running after {timeout_seconds}s and was abandoned"
        )
    if "err" in box:
        raise box["err"]
    return box["ok"]


# ------------------------------------------------------------------- public

def generate(task: str, *, contents, system_instruction: str | None = None,
             want_json: bool = False, usage_context: dict | None = None,
             model_route: ModelRoute | None = None) -> LLMResult:
    """Call the model for one task, with retries, failover and a budget.

    ``contents`` is whatever the SDK accepts: a string, a list of parts for a
    multimodal call, or a conversation.
    """
    chosen = model_route or route(task)
    started = time.monotonic()
    deadline = chosen.deadline_seconds
    specs = [(chosen.primary, False)] + ([(chosen.secondary, True)] if chosen.secondary else [])

    attempts, last = 0, None
    for spec, is_fallback in specs:
        for _ in range(MAX_ATTEMPTS_PER_MODEL):
            elapsed = time.monotonic() - started
            if deadline is not None and elapsed >= deadline:
                raise LLMDeadlineExceeded(
                    f"{task}: the {deadline}s budget ran out after {attempts} attempts"
                )
            # The per-request timeout is whatever is LEFT of the budget, so one
            # slow call cannot overrun the whole task.
            remaining = int(deadline - elapsed) if deadline is not None else 120
            attempts += 1
            try:
                text, (tokens_in, tokens_out) = _call_within(
                    max(remaining, 5), task,
                    spec, contents, system_instruction, want_json,
                )
            except Exception as exc:  # noqa: BLE001 - classified below
                last = exc
                transient = is_transient(exc)
                logger.warning("model call failed", task=task, model=spec.model,
                               attempt=attempts, transient=transient, error=str(exc)[:200])
                if not transient:
                    break  # try the fallback model, if there is one
                time.sleep(_backoff(attempts))
                continue

            result = LLMResult(
                text=text, task=task, provider=spec.provider, model=spec.model,
                attempts=attempts, used_fallback=is_fallback,
                input_tokens=tokens_in, output_tokens=tokens_out,
                latency_ms=int((time.monotonic() - started) * 1000),
            )
            _record(result, usage_context, status="ok")
            return result

    _record(
        LLMResult(text="", task=task, provider=chosen.primary.provider,
                  model=chosen.primary.model, attempts=attempts),
        usage_context, status="failed", error=str(last)[:500] if last else None,
    )
    raise LLMUnavailable(f"{task}: no attempt succeeded after {attempts} tries ({last})")


def _record(result: LLMResult, usage_context: dict | None, *, status: str,
            error: str | None = None) -> None:
    """One usage row per call, in its own short transaction.

    Swallows its own errors. A metrics failure must never roll back the work it
    was measuring, and must never turn a successful parse into a failed one.
    """
    try:
        from server.models import LlmUsage, db

        context = usage_context or {}
        db.session.begin_nested()
        db.session.add(LlmUsage(
            tenant_id=context.get("tenant_id"),
            task=result.task,
            provider=result.provider,
            model=result.model,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            attempts=result.attempts,
            used_fallback=result.used_fallback,
            latency_ms=result.latency_ms,
            status=status,
            error=error,
            target_type=context.get("target_type"),
            target_id=str(context["target_id"]) if context.get("target_id") else None,
        ))
        db.session.commit()
    except Exception as exc:  # noqa: BLE001
        logger.error("model usage not recorded", task=result.task, error=str(exc))
        try:
            from server.models import db
            db.session.rollback()
        except Exception:  # noqa: BLE001
            pass
