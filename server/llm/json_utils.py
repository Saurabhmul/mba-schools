"""Defensive JSON parsing for model output.

Four of this product's prompts ask for "JSON only", and four of them will
occasionally not get it: a fenced code block, a sentence of preamble, a trailing
comma. acharya-ai carries ``llm_json_utils.py`` for exactly this.

**Repair, then give up honestly.** Nothing here guesses at content. If the text
cannot be read as the object the caller expected, this returns None and the
caller decides -- which for a validator means failing closed, and for extraction
means telling the teacher the parse did not work rather than showing them
invented structure.
"""
from __future__ import annotations

import json
import re

_FENCE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.S)


def parse_json_object(text: str | None) -> dict | None:
    """The first JSON object in ``text``, or None.

    Tries, in order: the whole string; the contents of a fenced block; the
    outermost braces. Never raises.
    """
    if not text:
        return None
    candidates = [text.strip()]

    fenced = _FENCE.search(text)
    if fenced:
        candidates.append(fenced.group(1).strip())

    # The outermost {...}, for a reply with prose either side of it.
    first, last = text.find("{"), text.rfind("}")
    if first != -1 and last > first:
        candidates.append(text[first:last + 1])

    for candidate in candidates:
        try:
            value = json.loads(candidate)
        except (ValueError, TypeError):
            # One narrow repair: a trailing comma before a closing brace or
            # bracket, which is the single most common malformation and is
            # unambiguous to remove.
            try:
                value = json.loads(re.sub(r",(\s*[}\]])", r"\1", candidate))
            except (ValueError, TypeError):
                continue
        if isinstance(value, dict):
            return value
    return None
