"""Turning one finished session into one reading of how the student reasoned.

Three rules from Module 11 are enforced here rather than merely asked for in
the prompt, because a prompt is a request and this is a record of assessment.

**Every justification must quote the student.** Checked against the student's
own turns, deterministically. A reading that scores a dimension without
quoting anybody gets one correction; if it still cannot quote, that dimension
is scored NULL with a note saying so. The alternative -- keeping an unquoted
score -- puts a number on a teacher's screen with nothing behind it, and the
teacher has no way to tell which numbers are which.

**A dimension that cannot be assessed is NULL, not zero.** Zero reads as "did
this badly" when the truth is "there was not enough here to read". The
database refuses anything but 1-5 or NULL, so a malformed reply cannot write a
7 or a 0.

**The authorship proportion is context, never a score.** It is computed and
stored beside the dimensions, and it is deliberately not one of them. A student
who dictated everything and a student who typed everything both did the work.
"""
from __future__ import annotations

import re

from server.evaluation.prompts import EVAL_PROMPT_VERSION, EVALUATION_PROMPT, REQUOTE_NOTE
from server.llm import LLMUnavailable, generate, parse_json_object
from server.logger import get_logger
from server.models import (
    EVAL_DIMENSIONS,
    Document,
    DocumentBlock,
    Evaluation,
    Position,
    Turn,
    db,
)

logger = get_logger("evaluation")

# A quoted span shorter than this is not evidence of anything -- "it" and "the
# subsidy" appear in every transcript ever written.
_MIN_QUOTE_CHARS = 8

# Straight and curly pairs, because models use both and a reading should not
# fail on typography.
_QUOTE_RE = re.compile(r'"([^"]{2,400})"|“([^”]{2,400})”|\'([^\']{8,400})\'')


class EvaluationRefused(RuntimeError):
    """The model could not produce a readable reading. The session stays
    unevaluated and the job retries, rather than a half-formed row being
    written that a teacher would read as complete."""


# ----------------------------------------------------------------- the payload

def render_positions(session) -> str:
    rows = session.positions.order_by(Position.version).all()
    if not rows:
        return "The student never committed a position."
    return "\n\n".join(
        f"Version {p.version} (committed after turn {p.committed_at_turn}):\n{p.text}"
        for p in rows
    )


def render_transcript(turns) -> str:
    """The conversation as the assessor reads it.

    Turn numbers are included because ``position_movement`` is asked to say
    what caused each change, and "after turn 7" is the only way to point at it.
    """
    lines = []
    for t in turns:
        who = "STUDENT" if t.role == "student" else "COPILOT"
        lines.append(f"[turn {t.ordinal}] {who}: {t.content}")
    return "\n\n".join(lines) if lines else "The session has no turns."


def student_authored_fraction(session) -> float | None:
    """The proportion of the document the student wrote themselves.

    None when there is no document or it is empty -- which is different from
    zero, and the report says so. Measured in characters rather than blocks,
    because one long dictated block and one short typed one are not half each.
    """
    doc = Document.query.filter_by(session_id=session.id).first()
    if doc is None:
        return None
    blocks = doc.blocks.order_by(DocumentBlock.ordinal).all()
    total = sum(len(b.text or "") for b in blocks)
    if not total:
        return None
    own = sum(len(b.text or "") for b in blocks if (b.author or "").startswith("student"))
    return round(own / total, 4)


def assigned_questions(session):
    """The questions this session was actually set.

    Resolved the same way ``lab.runtime.compiled_for`` resolves them, through
    the assignment's link rows and in the same order, so the assessor reads
    what the copilot was briefed on. A teacher may set more than one.
    """
    assignment = session.assignment
    if assignment is None:
        return []
    return [aq.case_question for aq in assignment.questions]


def render_questions(session) -> str:
    """The assigned questions for the assessor's prompt.

    Numbered only when there is more than one: a lone "1." in front of a
    single question invites the assessor to score an answer that was never
    asked for.
    """
    questions = assigned_questions(session)
    if not questions:
        return "No question was recorded."
    if len(questions) == 1:
        return questions[0].text
    return "\n\n".join(f"{n}. {q.text}" for n, q in enumerate(questions, start=1))


def build_prompt(session, turns) -> str:
    return EVALUATION_PROMPT.format(
        question_text=render_questions(session),
        positions=render_positions(session),
        transcript=render_transcript(turns),
    )


# ------------------------------------------------------- the quote requirement

def _normalise(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip().lower()


def quoted_spans(justification: str) -> list[str]:
    """Every quoted span in a justification, in order."""
    spans = []
    for match in _QUOTE_RE.finditer(justification or ""):
        span = next((g for g in match.groups() if g), "")
        if len(span.strip()) >= _MIN_QUOTE_CHARS:
            spans.append(span.strip())
    return spans


def quotes_the_student(justification: str, student_text: str) -> bool:
    """Whether a justification quotes words the student actually wrote.

    Deliberately strict about the quoting and lenient about everything else:
    the span must appear in the student's own turns after whitespace and case
    are normalised, but it may be any length above the floor and may be lifted
    from anywhere in the session. Paraphrase inside quotation marks does not
    pass, which is the whole point -- "the student felt the subsidy was
    stronger" is not a quote, it is the assessor's own voice in costume.
    """
    haystack = _normalise(student_text)
    return any(_normalise(span) in haystack for span in quoted_spans(justification))


def unquoted_dimensions(data: dict, student_text: str) -> list[str]:
    """Dimensions that carry a score but no quote from the student.

    A NULL score needs no quote: Module 11 asks for null *and a reason* when a
    session was too short to judge, and there may genuinely be nothing to
    quote.
    """
    scores = data.get("scores") or {}
    justifications = data.get("justifications") or {}
    missing = []
    for d in EVAL_DIMENSIONS:
        if scores.get(d) is None:
            continue
        if not quotes_the_student(str(justifications.get(d) or ""), student_text):
            missing.append(d)
    return missing


# -------------------------------------------------------------- reading a reply

def _clean_score(value) -> int | None:
    """1-5, or None. Anything else becomes None rather than being clamped.

    Clamping a 7 to a 5 would invent a reading the model did not give.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    as_int = int(value)
    return as_int if 1 <= as_int <= 5 and as_int == value else None


def read_reply(text: str, student_text: str) -> dict:
    """The model's reply, as a shape this module will write to the database."""
    data = parse_json_object(text)
    if data is None or not isinstance(data.get("scores"), dict):
        raise EvaluationRefused("the reading could not be read as JSON")

    scores = {d: _clean_score((data.get("scores") or {}).get(d)) for d in EVAL_DIMENSIONS}
    justifications = {d: str((data.get("justifications") or {}).get(d) or "").strip()
                      for d in EVAL_DIMENSIONS}

    # A score whose justification quotes nobody is dropped to NULL and says so.
    # This is the state after the correction has already been tried.
    for d in unquoted_dimensions({"scores": scores, "justifications": justifications},
                                 student_text):
        scores[d] = None
        justifications[d] = (
            "Not assessed: the reading could not point at the student's own words for this."
        )

    return {
        "scores": scores,
        "justifications": justifications,
        "overall_note": str(data.get("overall_note") or "").strip() or None,
        "position_movement": str(data.get("position_movement") or "").strip() or None,
    }


# ------------------------------------------------------------------- the public

def evaluate_session(session, *, heartbeat=None) -> Evaluation:
    """Read one session, once, and store the reading.

    Idempotent by the unique constraint on ``session_id``: an existing
    evaluation is updated in place rather than duplicated, so a retried job
    cannot leave a teacher with two readings of the same session.
    """
    turns = session.turns.order_by(Turn.ordinal).all()
    student_text = "\n".join(t.content or "" for t in turns if t.role == "student")
    prompt = build_prompt(session, turns)

    def ask(note: str | None = None):
        return generate(
            "evaluation",
            contents=prompt if note is None else f"{prompt}\n\n{note}",
            want_json=True,
            usage_context={"tenant_id": session.tenant_id, "target_type": "session",
                           "target_id": session.id},
        )

    try:
        result = ask()
    except LLMUnavailable as exc:
        # Nothing is written. The job retries; a session with no evaluation is
        # an honest state, and the dashboard already counts it.
        raise EvaluationRefused(f"the model was unreachable: {exc}") from exc

    data = parse_json_object(result.text) or {}
    missing = unquoted_dimensions(data, student_text)
    if missing:
        # One correction, naming only the rule that was broken.
        logger.info("reading did not quote the student; asking again",
                    session_id=session.id, dimensions=missing)
        if heartbeat:
            heartbeat()
        try:
            result = ask(REQUOTE_NOTE.format(dimensions=", ".join(missing)))
        except LLMUnavailable:
            # Keep the first reading and let read_reply NULL what it must.
            logger.warning("could not ask again; unquoted dimensions will be null",
                           session_id=session.id)

    reading = read_reply(result.text, student_text)

    ev = Evaluation.query.filter_by(session_id=session.id).first()
    if ev is None:
        ev = Evaluation(tenant_id=session.tenant_id, session_id=session.id)
        db.session.add(ev)

    for d in EVAL_DIMENSIONS:
        setattr(ev, d, reading["scores"][d])
    ev.justifications = reading["justifications"]
    ev.overall_note = reading["overall_note"]
    ev.position_movement = reading["position_movement"]
    ev.student_authored_fraction = student_authored_fraction(session)
    ev.prompt_version = EVAL_PROMPT_VERSION
    ev.model_id = result.model

    assessed = [d for d in EVAL_DIMENSIONS if reading["scores"][d] is not None]
    logger.info("session evaluated", session_id=session.id,
                assessed=len(assessed), of=len(EVAL_DIMENSIONS))
    return ev
