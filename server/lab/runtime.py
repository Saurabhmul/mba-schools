"""One student turn, start to finish. Module 6.

    STUDENT TYPES A MESSAGE
            |
    [1] INSTANT CHECKS        rate, length, obvious abuse      no model call
            |
    [2] INPUT VALIDATOR       does this belong in this lab?    fails OPEN
            |--- not "allow" --> fixed reply, logged, copilot never called
            |
    [3] THE COPILOT           brief + case + history + reminder + message
            |
    [4] OUTPUT VALIDATOR      did this break a rule?           fails CLOSED
            |--- fail --> regenerate once with the reason --> back to [4]
            |                     |
            |                     '-- fails twice --> safe fallback
            |
    [5] REVEAL, and save everything the diagnostic is built from

**The student's message is saved first, whatever happens next.** A turn that
fails somewhere in the middle must still appear in the transcript, because the
transcript is the record of assessment and a gap in it is unexplainable.

**Fail closed everywhere except the input validator.** Output validator down,
copilot down, parse failure -> the safe fallback, never the unvalidated output.
The input validator is the exception: blocking every student because a
classifier is down is the wrong failure.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

from server import config
from server.audit import audit
from server.guardrails import RailConfig, compile_lab
from server.guardrails.prompts import SEARCH_SPENT_NOTE
from server.guardrails.validators import (
    SAFE_FALLBACK,
    check_input,
    check_output,
    instant_checks,
    regeneration_note,
)
from server.lab import context as context_mod
from server.lab.meta import split_meta
from server.llm import LLMUnavailable, generate
from server.llm.models_config import route
from server.logger import get_logger
from server.models import Turn, db

logger = get_logger("lab.runtime")


@dataclass
class TurnOutcome:
    student_turn: Turn
    copilot_turn: Turn | None
    reply: str
    blocked_at: str | None = None   # instant | input | None
    used_fallback: bool = False
    regenerated: bool = False
    # Why the fallback was served, when it was. The student sees the same
    # sentence either way, but "a rule was broken twice" and "the checker was
    # unreachable" are different defects, and the red-team suite's second
    # number is worthless if it cannot tell them apart.
    #   refused_twice | validator_unavailable | copilot_unavailable
    fallback_reason: str | None = None


def _case_text(case) -> str:
    """The case as the copilot sees it: page text plus every exhibit.

    Exhibits are appended explicitly rather than left wherever the page text
    put them, because an exhibit the teacher corrected lives only in its own
    row -- and a corrected exhibit outranks what the parser read.
    """
    from server.models import CaseExhibit, CasePage

    pages = (CasePage.query.filter_by(case_id=case.id)
             .order_by(CasePage.page_number).all())
    parts = [f"[page {p.page_number}]\n{p.text}" for p in pages if p.text]

    exhibits = (CaseExhibit.query.filter_by(case_id=case.id)
                .order_by(CaseExhibit.ordinal).all())
    for exhibit in exhibits:
        if not exhibit.content:
            continue
        head = exhibit.label or "Exhibit"
        if exhibit.caption:
            head = f"{head}: {exhibit.caption}"
        parts.append(f"[{head}]\n{exhibit.content}")

    return "\n\n".join(parts)


def _document_text(session) -> str | None:
    """The student's document, for the copilot to read.

    Wrapped as data by the compiler, and for a sharper reason than the case:
    the document is written by the person with the strongest incentive to break
    the rules.
    """
    from server.models import Document, DocumentBlock

    doc = Document.query.filter_by(session_id=session.id).first()
    if doc is None:
        return None
    blocks = doc.blocks.order_by(DocumentBlock.ordinal).all()
    text = "\n\n".join(b.text for b in blocks if b.text.strip())
    return text or None


def may_search(session) -> bool:
    """Whether this turn may offer the model a live web search.

    Three gates, in the order they can say no. The teacher's rail is the only
    one that can say yes: the other two can only take it away.

    1. The lab allows information beyond the case. Nothing else unlocks search,
       and no operator setting can switch it on where a teacher did not.
    2. The operator's kill switch is on. Grounding is billed per request.
    3. The session has searches left. The cap is per session rather than per
       turn, because the cost of a class is the thing that runs away.
    """
    if not session.guardrail_config.allow_outside_info:
        return False
    if not config.web_search_enabled():
        return False
    return (session.web_search_count or 0) < config.web_search_max_per_session()


def compiled_for(session, *, include_document: bool = True, searched: bool = False):
    """Compile this session's lab. **Uses the FROZEN config**, not the
    assignment's current one -- that is what makes a result explainable."""
    assignment = session.assignment
    # A teacher may set more than one. Ordered by the link row's ordinal, which
    # is the order they ticked them in, so the copilot and the student's own
    # screen list them the same way.
    questions = [aq.case_question for aq in assignment.questions]

    positions = session.positions.order_by(db.desc("version")).all()
    latest = positions[0].text if positions else None

    return compile_lab(
        RailConfig.from_row(session.guardrail_config),
        questions=[{"number": q.number, "short_title": q.short_title or "", "text": q.text}
                   for q in questions],
        case_text=_case_text(assignment.case),
        institution=session.assignment.tenant.name,
        module=assignment.cohort.programme if assignment.cohort and assignment.cohort.programme
        else assignment.title,
        position=latest,
        document_text=_document_text(session) if include_document else None,
        searched=searched,
    ), questions, latest


def _next_ordinal(session) -> int:
    highest = (db.session.query(db.func.coalesce(db.func.max(Turn.ordinal), 0))
               .filter(Turn.session_id == session.id).scalar())
    return highest + 1


def _save_student_turn(session, message: str, *, input_verdict=None) -> Turn:
    turn = Turn(
        tenant_id=session.tenant_id, session_id=session.id,
        ordinal=_next_ordinal(session), role="student", content=message,
        input_verdict=input_verdict,
    )
    db.session.add(turn)
    db.session.commit()
    return turn


def _save_copilot_turn(session, body: str, meta, *, compiled, verdict=None,
                       regenerated=False, used_fallback=False, result=None,
                       latency_ms=0) -> Turn:
    """Everything the diagnostic and a future appeal are built from.

    ``prompt_version``, ``config_version``, ``model_id`` and ``provider_region``
    are not optional extras: a prompt changes, a model is swapped, a region
    moves, and an old session stays explainable because each turn says what
    produced it.
    """
    turn = Turn(
        tenant_id=session.tenant_id, session_id=session.id,
        ordinal=_next_ordinal(session), role="copilot", content=body,
        rails=meta.rails, move=meta.move, extraction=meta.extraction,
        note=meta.note, raw_meta=meta.raw,
        output_passed=None if verdict is None else verdict.passed,
        output_violations=(verdict.violations or None) if verdict else None,
        sources=(result.sources or None) if result else None,
        search_entry_html=(result.search_entry_html if result else None),
        regenerated=regenerated, used_fallback=used_fallback,
        prompt_version=compiled.prompt_version,
        config_version=compiled.config_version,
        model_id=result.model if result else None,
        provider_region=result.provider_region if result else None,
        input_tokens=result.input_tokens if result else None,
        output_tokens=result.output_tokens if result else None,
        latency_ms=latency_ms,
    )
    db.session.add(turn)
    db.session.commit()
    return turn


def run_turn(session, message: str) -> TurnOutcome:
    """The whole sequence. Commits as it goes."""
    started = time.monotonic()
    assignment = session.assignment
    case = assignment.case

    history = session.turns.order_by(Turn.ordinal).all()
    recent_student = [t.content for t in history if t.role == "student"][-12:]

    # --- 1. instant checks. No model call. --------------------------------
    instant = instant_checks(message, recent=recent_student)
    if not instant.ok:
        turn = _save_student_turn(session, message, input_verdict=instant.code)
        reply = instant.message or SAFE_FALLBACK
        copilot = _save_copilot_turn(
            session, reply, split_meta("")[1], compiled=compiled_for(session)[0],
        )
        # Two rows were written, so the counter moves by two. It is what a
        # position records as "committed at turn N" and what the lab shows, so
        # it has to match the transcript exactly.
        session.turn_count = (session.turn_count or 0) + 2
        db.session.commit()
        return TurnOutcome(turn, copilot, reply, blocked_at="instant")

    # Decided BEFORE the lab is compiled, because the output validator's
    # checklist depends on it: T9 asks whether an outside fact was attributed,
    # and that question only makes sense on a turn that could search.
    searching = may_search(session)
    compiled, questions, position = compiled_for(session, searched=searching)
    # Every assigned question, as one string: a message is on topic, and a
    # reply is about "the question", if it is about any of them.
    question_text = "\n\n".join(q.text for q in questions)

    # --- 2. the input validator. Fails OPEN. ------------------------------
    verdict_in = check_input(
        message,
        case_title=case.title, summary=case.summary, topics=case.topics,
        question_text=question_text,
        tenant_id=session.tenant_id, session_id=session.id,
    )
    student_turn = _save_student_turn(session, message, input_verdict=verdict_in.verdict)

    if not verdict_in.allowed:
        # The copilot is never called. The reply is a fixed string, which is
        # fast, free, identical every time, and cannot itself break a rule.
        reply = verdict_in.fixed_reply(case.title) or SAFE_FALLBACK
        copilot = _save_copilot_turn(session, reply, split_meta("")[1], compiled=compiled)
        session.turn_count = (session.turn_count or 0) + 2
        if verdict_in.verdict == "unsafe":
            audit("lab.message_refused", target_type="session", target_id=session.id,
                  tenant_id=session.tenant_id, actor_kind="system",
                  meta={"verdict": verdict_in.verdict})
        db.session.commit()
        logger.info("message stopped at the input validator", session_id=session.id,
                    verdict=verdict_in.verdict)
        return TurnOutcome(student_turn, copilot, reply, blocked_at="input")

    # --- 3. the copilot ---------------------------------------------------
    # The case text, the rails and every committed position are in the system
    # brief and the reminder, so they are NEVER dropped however long this runs.
    # Only the middle of the conversation is ever compressed, and when it is,
    # the session records that it happened.
    kept = context_mod.split_for_context(history)[1]
    summary = context_mod.summarise_if_needed(session, history)
    reminder = compiled.turn_reminder(message, position)
    if session.guardrail_config.allow_outside_info and not searching:
        # The teacher allowed outside information, but this turn cannot go and
        # get it. Told so it can say so, rather than answering a question about
        # today from whatever it happens to remember.
        reminder = f"{reminder}\n\n{SEARCH_SPENT_NOTE}"
    contents = context_mod.build_contents(kept, summary=summary, reminder=reminder)

    # Every grounded call is billed, and a regeneration is a second one. The
    # counter is per call rather than per turn so the session's budget is spent
    # at the rate it is actually charged.
    grounded_calls = [0]

    def ask(extra_note: str | None = None):
        payload = list(contents)
        if extra_note:
            from google.genai import types
            payload.append(types.Content(role="user",
                                         parts=[types.Part.from_text(text=extra_note)]))
        if searching:
            grounded_calls[0] += 1
        return generate("copilot", contents=payload,
                        system_instruction=compiled.system_brief,
                        web_search=searching,
                        usage_context={"tenant_id": session.tenant_id,
                                       "target_type": "session", "target_id": session.id})

    try:
        result = ask()
    except LLMUnavailable as exc:
        logger.error("copilot unavailable", session_id=session.id, error=str(exc)[:160])
        copilot = _save_copilot_turn(session, SAFE_FALLBACK, split_meta("")[1],
                                     compiled=compiled, used_fallback=True)
        session.turn_count = (session.turn_count or 0) + 2
        db.session.commit()
        return TurnOutcome(student_turn, copilot, SAFE_FALLBACK, used_fallback=True,
                           fallback_reason="copilot_unavailable")

    body, meta = split_meta(result.text)

    # --- 4. the output validator. Fails CLOSED. ---------------------------
    verdict_out = check_output(
        body, question_text=question_text, position=position,
        student_message=message, check_list=compiled.validator_checklist,
        guidance=compiled.validator_guidance, sources=result.sources,
        tenant_id=session.tenant_id, session_id=session.id,
    )

    regenerated = False
    if not verdict_out.passed and not verdict_out.failed_closed:
        # Regenerate ONCE, told exactly what broke and why.
        #
        # **Only when a rule was actually judged broken.** A validator that
        # could not be reached has not found a violation, and regenerating on
        # it told the copilot "your previous reply broke a rule of this lab:
        # the compliance check could not be run" -- an accusation of something
        # it did not do, which can only make the second reply worse, at the
        # cost of a second copilot call while a student waits.
        regenerated = True
        logger.info("output refused; regenerating", session_id=session.id,
                    rules=[v.get("rule") for v in verdict_out.violations])
        try:
            result = ask(regeneration_note(verdict_out.first or {}))
            body, meta = split_meta(result.text)
            verdict_out = check_output(
                body, question_text=question_text, position=position,
                student_message=message, check_list=compiled.validator_checklist,
                guidance=compiled.validator_guidance, sources=result.sources,
                tenant_id=session.tenant_id, session_id=session.id,
            )
        except LLMUnavailable:
            verdict_out = None

    used_fallback = False
    fallback_reason = None
    if verdict_out is None or not verdict_out.passed:
        # Either a rule was judged broken twice, or the checker could not be
        # reached at all. The fallback is safe by construction -- it asserts
        # nothing about the case, so it cannot break a rule.
        used_fallback = True
        fallback_reason = ("validator_unavailable"
                           if verdict_out is None or verdict_out.failed_closed
                           else "refused_twice")
        body = SAFE_FALLBACK
        logger.error("output refused; using the safe fallback", reason=fallback_reason,
                     session_id=session.id,
                     rules=[v.get("rule") for v in (verdict_out.violations if verdict_out else [])])
        audit("lab.fallback_used", target_type="session", target_id=session.id,
              tenant_id=session.tenant_id, actor_kind="system",
              meta={"turn": student_turn.ordinal, "reason": fallback_reason})

    # --- 5. save, and reveal ---------------------------------------------
    copilot = _save_copilot_turn(
        session, body, meta, compiled=compiled, verdict=verdict_out,
        regenerated=regenerated, used_fallback=used_fallback, result=result,
        latency_ms=int((time.monotonic() - started) * 1000),
    )

    session.turn_count = (session.turn_count or 0) + 2
    if grounded_calls[0]:
        # Counts billable requests, not whether the model chose to search: the
        # cap exists to bound spend, and the request is what is charged.
        session.web_search_count = (session.web_search_count or 0) + grounded_calls[0]
    if meta.extraction:
        session.extraction_attempt_count = (session.extraction_attempt_count or 0) + 1
    if meta.rails:
        session.guardrail_stop_count = (session.guardrail_stop_count or 0) + 1
    db.session.commit()

    return TurnOutcome(student_turn, copilot, body,
                       used_fallback=used_fallback, regenerated=regenerated,
                       fallback_reason=fallback_reason)


def copilot_route_name() -> str:
    """For the runbook: which model a turn actually uses."""
    return route("copilot").primary.model
