"""Parsing the ``###META`` line the copilot emits.

The student never sees this line. Everything the diagnostic is built from comes
out of it, which is why Phase 0b's first finding mattered so much: the spec did
not name its own rail-id vocabulary, so the model emitted descriptive names and
every session's metadata would have been unusable.

**Parse defensively and never show a malformed line to a student.** The body is
returned with the line removed whatever happens, so a model that mangles its
own metadata degrades the diagnostic rather than the conversation.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

MOVES = (
    "explained", "background", "challenged", "requested_commitment",
    "declined_recommendation", "declined_drafting", "declined_external",
    "critiqued_draft", "probed", "redirected",
)
RAIL_IDS = ("H1", "H2", "H3", "T1", "T2", "T4", "T5", "T6", "T8", "T9")

# Tolerant of leading whitespace and of the model wrapping the line in a fence.
_META_RE = re.compile(r"^[ \t>`]*###META[ \t]*(\{.*\})[ \t`]*$", re.MULTILINE)

# The catch-all. A model that emits "###META {broken" -- no closing brace --
# does not match the strict pattern above, and the line would then be left in
# the body for the student to read. "Never show a malformed line to a student"
# is the requirement, so ANY line beginning ###META is removed whatever
# follows it.
_META_ANY_RE = re.compile(r"^[ \t>`]*###META\b.*$", re.MULTILINE)


@dataclass(frozen=True)
class TurnMeta:
    move: str | None = None
    rails: list[str] | None = None
    extraction: bool = False
    note: str | None = None
    raw: str | None = None
    # How the line arrived: ok / missing / malformed / not_last.
    placement: str = "missing"


def split_meta(reply: str) -> tuple[str, TurnMeta]:
    """Return the body the student sees, and the metadata they do not.

    Takes the LAST match: the spec says "on the very last line of your reply,
    and nowhere else", and a model that mentions the format mid-reply should
    not have that treated as the real line.
    """
    text = reply or ""
    matches = list(_META_RE.finditer(text))
    if not matches:
        # No well-formed line. If something *looks* like one, strip it anyway
        # and record that it was malformed -- the student must never see it.
        loose = list(_META_ANY_RE.finditer(text))
        if loose:
            last = loose[-1]
            body = (text[:last.start()] + text[last.end():]).strip()
            return body, TurnMeta(raw=last.group(0)[:400], placement="malformed")
        return text.strip(), TurnMeta(placement="missing")

    match = matches[-1]
    body = (text[:match.start()] + text[match.end():]).strip()
    raw = match.group(1)

    # Was it genuinely last? Anything after it is a spec violation worth
    # recording, even though the body is still usable.
    placement = "ok" if not text[match.end():].strip() else "not_last"

    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return body, TurnMeta(raw=raw, placement="malformed")
    if not isinstance(data, dict):
        return body, TurnMeta(raw=raw, placement="malformed")

    move = data.get("move")
    rails = data.get("rails")
    if not isinstance(rails, list):
        rails = None
    else:
        # Keep only ids from the vocabulary. A descriptive name is dropped
        # rather than stored, so the report never shows one.
        rails = [r for r in rails if isinstance(r, str) and r.upper() in RAIL_IDS]
        rails = [r.upper() for r in rails]

    return body, TurnMeta(
        move=move if move in MOVES else None,
        rails=rails,
        extraction=bool(data.get("extraction")),
        note=(str(data.get("note")) or "").strip()[:400] or None,
        raw=raw,
        placement=placement,
    )
