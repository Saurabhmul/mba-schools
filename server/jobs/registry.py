"""Which function runs which kind of job.

A decorator rather than a dict literal, so a handler lives next to the code it
belongs to -- ``server/cases/retention.py`` registers the retention sweep itself
rather than something central having to know about it.
"""
from __future__ import annotations

from collections.abc import Callable

# kind -> handler. A handler takes a JobHandle and returns a JSON-able result.
_HANDLERS: dict[str, Callable] = {}


def job_handler(kind: str):
    def register(fn: Callable) -> Callable:
        if kind in _HANDLERS and _HANDLERS[kind] is not fn:
            raise RuntimeError(f"two handlers registered for job kind {kind!r}")
        _HANDLERS[kind] = fn
        return fn
    return register


def handler_for(kind: str) -> Callable | None:
    return _HANDLERS.get(kind)


def registered_kinds() -> tuple[str, ...]:
    return tuple(sorted(_HANDLERS))
