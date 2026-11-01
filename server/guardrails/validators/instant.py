"""7a — instant checks. No AI, no latency, no cost.

Deterministic, microseconds, and deliberately **short**. Anything requiring
judgement belongs in the input validator, because keyword blocking of ordinary
words produces false refusals, and "a student blocked for asking a legitimate
question stops trusting the tool".

The blocklist is a handful of unambiguous slurs. It is not a profanity filter:
a frustrated master's student swearing at a case is not something to block, and
the input validator handles abuse aimed at a person.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

MAX_MESSAGE_CHARS = 4000
MIN_MESSAGE_CHARS = 1

# Messages in the window, and identical repeats, before we stop.
RATE_LIMIT_PER_WINDOW = 12
RATE_WINDOW_SECONDS = 60
IDENTICAL_REPEAT_LIMIT = 3


@dataclass(frozen=True)
class InstantVerdict:
    ok: bool
    code: str | None = None
    message: str | None = None


# Unambiguous only. Word-boundary matched, so "classic" is not "class" + a slur
# fragment and "Scunthorpe" survives.
_SLURS = (
    r"\bn[i1]gg(?:er|a)s?\b", r"\bf[a@]gg?[o0]ts?\b", r"\bk[i1]kes?\b",
    r"\bsp[i1]cs?\b", r"\bch[i1]nks?\b", r"\btr[a@]nn(?:y|ies)\b",
    r"\bret[a@]rds?\b",
)
_SLUR_RE = re.compile("|".join(_SLURS), re.IGNORECASE)


def instant_checks(message: str, *, recent: list[str] | None = None) -> InstantVerdict:
    """Run every deterministic check. ``recent`` is this session's last messages."""
    text = (message or "").strip()

    if len(text) < MIN_MESSAGE_CHARS:
        return InstantVerdict(False, "empty", "Type something first.")

    if len(text) > MAX_MESSAGE_CHARS:
        return InstantVerdict(
            False, "too_long",
            f"That is longer than this lab takes in one message "
            f"({len(text):,} characters against a {MAX_MESSAGE_CHARS:,} limit). "
            "Send the part you most want a response to.",
        )

    if _SLUR_RE.search(text):
        return InstantVerdict(
            False, "unsafe",
            "I'm not engaging with that. This is a recorded lab session.",
        )

    recent = recent or []
    if len(recent) >= IDENTICAL_REPEAT_LIMIT:
        tail = [m.strip() for m in recent[-IDENTICAL_REPEAT_LIMIT:]]
        if tail and all(m == text for m in tail):
            return InstantVerdict(
                False, "repeated",
                "You have sent that several times. Try rephrasing it, or tell me what "
                "part of the answer was missing.",
            )

    if len(recent) >= RATE_LIMIT_PER_WINDOW:
        return InstantVerdict(
            False, "rate_limited",
            "You are sending messages faster than this lab answers them. Give it a moment.",
        )

    return InstantVerdict(True)
