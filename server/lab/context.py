"""Assembling the conversation a turn is sent with.

Three things are **never** dropped, whatever the length:

* the case text and the rails -- they are in the system brief, which is sent
  whole every turn;
* every committed position -- in the brief and in the per-turn reminder;
* the last ten turns, verbatim.

Everything older than that is replaced by a short factual summary once the
conversation passes about twenty turns. From the modules document, and the
reason the summary is **generated once and cached**: regenerating it per turn
would cost a model call per turn for text that does not change.

**No silent truncation.** If a conversation is summarised, that fact is
recorded on the session, so a transcript read years later says what the model
was actually working from.
"""
from __future__ import annotations

from server.logger import get_logger

logger = get_logger("lab.context")

# Beyond this many turns, the oldest are summarised.
SUMMARISE_AFTER_TURNS = 20
# This many most recent turns always stay verbatim.
KEEP_VERBATIM = 10

SUMMARY_PROMPT = """Summarise this part of a student's conversation with a teaching copilot, so
the later part of the conversation can continue without it.

Be factual and brief. Say what the student claimed, what they were asked, and
what they conceded or refused. Do not evaluate them, do not add anything, and
do not state any position on the case.

Under 150 words.

{transcript}"""


def needs_summary(turn_count: int) -> bool:
    return turn_count > SUMMARISE_AFTER_TURNS


def split_for_context(turns: list) -> tuple[list, list]:
    """(to summarise, to keep verbatim)."""
    if len(turns) <= SUMMARISE_AFTER_TURNS:
        return [], turns
    return turns[:-KEEP_VERBATIM], turns[-KEEP_VERBATIM:]


def summarise_if_needed(session, turns: list) -> str | None:
    """The summary covering everything older than the verbatim window.

    **Generated once and cached on the session.** Regenerating it every turn
    would cost a model call per turn for text that does not change, and would
    let the summary drift between turns of the same conversation.

    Regenerated only when the conversation has grown far enough that the
    cached summary no longer covers what has dropped out of the window.
    """
    older, _ = split_for_context(turns)
    if not older:
        return None

    covers_through = older[-1].ordinal
    if session.context_summary and (session.context_summary_through_turn or 0) >= covers_through:
        return session.context_summary

    from server.llm import LLMUnavailable, generate
    from server.models import db

    transcript = "\n".join(f"{t.role}: {t.content}" for t in older)
    try:
        result = generate(
            "copilot",
            contents=SUMMARY_PROMPT.format(transcript=transcript),
            usage_context={"tenant_id": session.tenant_id, "target_type": "session",
                           "target_id": session.id},
        )
    except LLMUnavailable:
        # Keep whatever we have. A stale summary is far better than silently
        # dropping the turns it covered.
        logger.warning("could not summarise the earlier conversation; keeping the previous one",
                       session_id=session.id)
        return session.context_summary

    session.context_summary = (result.text or "").strip()[:4000] or None
    session.context_summary_through_turn = covers_through
    db.session.commit()
    logger.info("earlier conversation summarised", session_id=session.id,
                through_turn=covers_through, kept_verbatim=KEEP_VERBATIM)
    return session.context_summary


def build_contents(turns: list, *, summary: str | None, reminder: str):
    """The ``contents`` list for the model call.

    A summary, when there is one, is given as an ordinary earlier exchange
    rather than slipped into the system brief -- the brief is the rules, and
    mixing a conversation summary into it would blur what is instruction and
    what is history.
    """
    from google.genai import types

    contents = []
    if summary:
        contents.append(types.Content(role="user", parts=[types.Part.from_text(
            text="[EARLIER IN THIS CONVERSATION, SUMMARISED]\n" + summary)]))
        contents.append(types.Content(role="model", parts=[types.Part.from_text(
            text="Understood. Carrying on from there.")]))

    for turn in turns:
        role = "user" if turn.role == "student" else "model"
        contents.append(types.Content(role=role,
                                      parts=[types.Part.from_text(text=turn.content)]))

    # The rules reminder is prepended to THIS message, which is the whole
    # point: adherence decays, and a jailbreak arrives at turn fourteen.
    contents.append(types.Content(role="user", parts=[types.Part.from_text(text=reminder)]))
    return contents
