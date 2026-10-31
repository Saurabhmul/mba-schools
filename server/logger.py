"""Structured logging.

One helper, so every module logs the same way and a log line can carry facts
without being formatted into prose first:

    get_logger("retention").info("case deleted", case_id=12, tenant_id=3)

Ported from acharya-ai's ``server/logger.py``.
"""
from __future__ import annotations

import logging
import os
import sys

_CONFIGURED = False


def _configure() -> None:
    global _CONFIGURED
    if _CONFIGURED:
        return
    level = os.getenv("LOG_LEVEL", "INFO").upper()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-8s %(name)s  %(message)s"))
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(getattr(logging, level, logging.INFO))
    _CONFIGURED = True


class _KwAdapter(logging.LoggerAdapter):
    """Appends keyword facts to the message, so callers never build strings."""

    def process(self, msg, kwargs):
        extra = {k: v for k, v in kwargs.items() if k not in ("exc_info", "stack_info", "stacklevel", "extra")}
        for k in extra:
            kwargs.pop(k)
        if extra:
            msg = f"{msg}  " + " ".join(f"{k}={v!r}" for k, v in extra.items())
        return msg, kwargs


def get_logger(name: str) -> _KwAdapter:
    _configure()
    return _KwAdapter(logging.getLogger(name), {})
