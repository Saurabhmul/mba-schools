"""The live lab: turns, positions, the document, drafting, and submit.

**The window and the clock are the server's.** Past the deadline the copilot
will not answer and the document will not take new writing — but the student can
still commit a position and submit what they have. A closed window is a hard
stop on new work, not on saving work already done, and nothing a student wrote
is lost because a clock ran out.

Everything here is ``student_required``, which refuses a faculty session as
firmly as the faculty guards refuse a student one. A module leader driving a
student's session would corrupt the record of assessment silently.
"""
from __future__ import annotations

from flask import Blueprint, jsonify, request

from server.audit import audit
from server.auth.guards import student_required
from server.auth.session import current_user
from server.guardrails import RailConfig
from server.guardrails import drafting as drafting_mod
from server.guardrails.validators import check_provenance
from server.lab import integrity, integrity_log, submission
from server.lab.runtime import compiled_for, run_turn
from server.llm import LLMUnavailable, generate
from server.logger import get_logger
from server.models import (
    Document,
    DocumentBlock,
    DocumentSnapshot,
    Position,
    ProvenanceCheck,
    Session,
    Turn,
    db,
    utcnow,
)

logger = get_logger("lab.routes")

lab_bp = Blueprint("lab", __name__, url_prefix="/api/student/sessions")

# Authorship values a student's own editing may set. ai_drafted and ai_edited
# are set by the server when the copilot writes, never accepted from a client:
# a client that could claim "the student typed this" would make the whole
# integrity record worthless.
STUDENT_AUTHORS = ("student_typed", "student_dictated")


def _session_or_404(session_id: int):
    user = current_user()
    return Session.query.filter_by(id=session_id, student_user_id=user.id).first()


def _window_state(session, now=None):
    """Open, closed, or not yet open. Derived, with ``now`` an argument."""
    now = now or utcnow()
    assignment = session.assignment
    if assignment.opens_at and now < assignment.opens_at:
        return "not_open"
    if assignment.closes_at and now >= assignment.closes_at:
        return "closed"
    if session.deadline_at and now >= session.deadline_at:
        return "closed"
    return "open"


def _refuse_if_locked(session):
    """Why this session cannot take new work, or None."""
    if session.status in ("submitted", "evaluated", "published"):
        return jsonify(error="submitted",
                       message="You have submitted this session, so it is locked."), 409
    state = _window_state(session)
    if state == "not_open":
        return jsonify(error="not_open", message="This lab has not opened yet."), 409
    if state == "closed":
        return jsonify(
            error="window_closed",
            message="This lab's window has closed, so the copilot will not answer. "
                    "You can still commit a position and submit what you have.",
        ), 409
    return None


# ------------------------------------------------------------------- turns

@lab_bp.post("/<int:session_id>/turns")
@student_required
def send_turn(session_id: int):
    """One message, through the whole Module 6 sequence."""
    session = _session_or_404(session_id)
    if session is None:
        return jsonify(error="not_found"), 404
    refusal = _refuse_if_locked(session)
    if refusal:
        return refusal

    message = (request.get_json(silent=True) or {}).get("message") or ""
    if not message.strip():
        return jsonify(error="empty", message="Type something first."), 400

    # Shared with the portal's open-a-lab endpoint, so a first message in a
    # session that was never formally opened still gets a clock, an audit row
    # and -- the one that matters -- its exam conditions frozen. The platform is
    # unknown here, which is fine: a NULL platform means *do not enforce*, and
    # the next departure stamps the device onto the event.
    submission.begin(session)

    outcome = run_turn(session, message.strip())

    return jsonify(
        # What the student sees. Deliberately not to_teacher_dict: the rails
        # that shaped a reply and the note about their reasoning are not theirs.
        student_turn=outcome.student_turn.to_dict(),
        reply=outcome.copilot_turn.to_dict() if outcome.copilot_turn else None,
        # The marker the lab hangs beneath a refusal. Computed from the stored
        # rail ids, so the seal can never disagree with the record.
        rails=outcome.copilot_turn.rails if outcome.copilot_turn else None,
        blocked_at=outcome.blocked_at,
        session={"turn_count": session.turn_count},
    )


# --------------------------------------------------------------- positions

@lab_bp.post("/<int:session_id>/positions")
@student_required
def commit_position(session_id: int):
    """Commit a position, or a revision. **Every version is kept.**

    Allowed even when the window has closed: committing a position is saving
    work the student has already done, not starting new work.
    """
    session = _session_or_404(session_id)
    if session is None:
        return jsonify(error="not_found"), 404
    if session.status in ("submitted", "evaluated", "published"):
        return jsonify(error="submitted", message="This session is locked."), 409

    text = ((request.get_json(silent=True) or {}).get("text") or "").strip()
    if not text:
        return jsonify(error="empty",
                       message="State the position you are taking, in your own words."), 400

    highest = (db.session.query(db.func.coalesce(db.func.max(Position.version), 0))
               .filter(Position.session_id == session.id).scalar())
    position = Position(
        tenant_id=session.tenant_id, session_id=session.id,
        version=highest + 1, text=text,
        # Which turn they were on. The report reads "committed at turn 11",
        # and how a position moved is the first thing on it.
        committed_at_turn=session.turn_count or 0,
    )
    db.session.add(position)
    audit("lab.position_committed", target_type="session", target_id=session.id,
          tenant_id=session.tenant_id, meta={"version": position.version})
    # The draft has become a commitment; there is nothing half-written left.
    session.position_draft = None
    session.position_draft_at = None
    db.session.commit()
    return jsonify(position=position.to_dict()), 201


@lab_bp.put("/<int:session_id>/position-draft")
@student_required
def save_position_draft(session_id: int):
    """Autosave the position the student is still writing.

    This exists because it did not. The box was component state, so closing the
    tab, the timeout sweep, and a third proctoring strike each threw away a
    half-written position in silence -- and a position is two or three
    sentences a student may have spent ten minutes on.

    Deliberately **not** a commitment: it does not open the drafting gate, does
    not appear in the position history, and does not count as "has committed a
    position" anywhere. It is the textarea, saved.

    Allowed on a locked session? No -- but it answers 200 rather than 409, so
    a flush racing a submit cannot make the lab show "Not saved" for work that
    is already safely part of a submitted session.
    """
    session = _session_or_404(session_id)
    if session is None:
        return jsonify(error="not_found"), 404
    if submission.is_closed(session):
        return jsonify(saved=False, locked=True)

    text = (request.get_json(silent=True) or {}).get("text")
    session.position_draft = (text or "").strip() or None
    session.position_draft_at = utcnow()
    db.session.commit()
    return jsonify(saved=True, locked=False)


# ---------------------------------------------------------------- document

def _document(session) -> Document:
    doc = Document.query.filter_by(session_id=session.id).first()
    if doc is None:
        doc = Document(tenant_id=session.tenant_id, session_id=session.id)
        db.session.add(doc)
        db.session.flush()
    return doc


def _snapshot(doc, session) -> None:
    """The whole document, on meaningful change, so the teacher sees how it grew.

    A thin conversation beside a document that appeared fully formed is the
    pattern worth being able to see.
    """
    blocks = [b.to_dict() for b in doc.blocks.order_by(DocumentBlock.ordinal)]
    db.session.add(DocumentSnapshot(
        tenant_id=session.tenant_id, document_id=doc.id,
        at_turn=session.turn_count or 0, blocks=blocks,
    ))


@lab_bp.put("/<int:session_id>/document")
@student_required
def save_document(session_id: int):
    """Autosave the student's own writing.

    **Only the student's own authorship values are accepted from the client.**
    ``ai_drafted`` and ``ai_edited`` are set by the server when the copilot
    writes; a client able to claim "the student typed this" would make the
    integrity record worthless.
    """
    session = _session_or_404(session_id)
    if session is None:
        return jsonify(error="not_found"), 404
    if session.status in ("submitted", "evaluated", "published"):
        return jsonify(error="submitted", message="This session is locked."), 409

    incoming = (request.get_json(silent=True) or {}).get("blocks")
    if not isinstance(incoming, list):
        return jsonify(error="invalid_request", message="Send the document's blocks."), 400

    doc = _document(session)
    existing = {b.id: b for b in doc.blocks}
    kept: set[int] = set()
    changed = False

    for ordinal, raw in enumerate(incoming):
        if not isinstance(raw, dict):
            continue
        text = str(raw.get("text") or "")
        block_id = raw.get("id")
        block = existing.get(block_id) if isinstance(block_id, int) else None

        if block is not None:
            kept.add(block.id)
            if block.text != text or block.ordinal != ordinal:
                # Editing a block the copilot drafted makes it the student's
                # again -- they have taken it over, and the record should say so.
                if block.author == "ai_drafted" and block.text != text:
                    block.author = "student_typed"
                block.text = text
                block.ordinal = ordinal
                changed = True
        else:
            author = raw.get("author")
            db.session.add(DocumentBlock(
                tenant_id=session.tenant_id, document_id=doc.id, ordinal=ordinal,
                author=author if author in STUDENT_AUTHORS else "student_typed",
                text=text,
            ))
            changed = True

    for block_id, block in existing.items():
        if block_id not in kept:
            db.session.delete(block)
            changed = True

    if changed:
        _snapshot(doc, session)
    db.session.commit()

    blocks = [b.to_dict() for b in doc.blocks.order_by(DocumentBlock.ordinal)]
    return jsonify(blocks=blocks, authorship=_authorship(blocks))


def _authorship(blocks: list[dict]) -> dict:
    """The proportion the student wrote themselves.

    **Context for reading the rest, never a score.** A student who dictated
    everything and one who typed everything both did the work; one whose
    document is mostly ai_drafted from a three-turn conversation did not.
    """
    total = sum(len(b["text"]) for b in blocks)
    if not total:
        return {"student_fraction": None, "characters": 0}
    student = sum(len(b["text"]) for b in blocks if b["author"].startswith("student"))
    return {"student_fraction": round(student / total, 2), "characters": total}


# ---------------------------------------------------------------- drafting

@lab_bp.post("/<int:session_id>/draft")
@student_required
def draft_into_document(session_id: int):
    """Ask the copilot to write into the document.

    **Three gates, in order.** Drafting must be enabled; a position must be
    committed; and the passage must pass the provenance check. A failure at the
    third is a teaching moment -- the student is told what is missing and asked
    for it, and nothing is written.
    """
    session = _session_or_404(session_id)
    if session is None:
        return jsonify(error="not_found"), 404
    refusal = _refuse_if_locked(session)
    if refusal:
        return refusal

    cfg = RailConfig.from_row(session.guardrail_config)
    positions = session.positions.order_by(Position.version.desc()).all()
    latest = positions[0].text if positions else None

    allowed, why_not = drafting_mod.available(cfg, has_position=bool(latest))
    if not allowed:
        return jsonify(error="drafting_unavailable", message=why_not), 409

    instruction = ((request.get_json(silent=True) or {}).get("instruction") or "").strip()
    if not instruction:
        return jsonify(error="empty",
                       message="Say what you want written, and from what."), 400

    turns = session.turns.order_by(Turn.ordinal).all()
    student_turns = [t.content for t in turns if t.role == "student"]
    transcript = [f"{t.role}: {t.content}" for t in turns]

    prompt = drafting_mod.build_prompt(
        cfg, instruction=instruction, position=latest,
        student_turns=student_turns, transcript=transcript,
    )
    try:
        result = generate("copilot", contents=prompt,
                          usage_context={"tenant_id": session.tenant_id,
                                         "target_type": "session", "target_id": session.id})
    except LLMUnavailable:
        return jsonify(error="unavailable",
                       message="The copilot could not be reached. Nothing was written."), 503

    passage = (result.text or "").strip()

    # --- the provenance check. Fails closed. ------------------------------
    verdict = check_provenance(passage, position=latest, student_turns=student_turns,
                               tenant_id=session.tenant_id, session_id=session.id)
    if not verdict.passed:
        db.session.add(ProvenanceCheck(
            tenant_id=session.tenant_id, session_id=session.id,
            at_turn=session.turn_count or 0, drafting_mode=cfg.drafting,
            unsupported=verdict.unsupported, draft_text=passage,
        ))
        db.session.commit()
        logger.info("draft refused by the provenance check", session_id=session.id)
        return jsonify(
            written=False,
            # A teaching moment, not an error. The copilot says what is missing.
            message="I can't write that yet. " + verdict.what_is_missing() +
                    " Tell me, and I'll put it in.",
            unsupported=verdict.unsupported,
        ), 200

    doc = _document(session)
    ordinal = (db.session.query(db.func.coalesce(db.func.max(DocumentBlock.ordinal), -1))
               .filter(DocumentBlock.document_id == doc.id).scalar()) + 1
    block = DocumentBlock(
        tenant_id=session.tenant_id, document_id=doc.id, ordinal=ordinal,
        author=drafting_mod.author_for(cfg), text=passage,
    )
    db.session.add(block)
    _snapshot(doc, session)
    audit("lab.drafted", target_type="session", target_id=session.id,
          tenant_id=session.tenant_id, meta={"mode": cfg.drafting, "characters": len(passage)})
    db.session.commit()

    blocks = [b.to_dict() for b in doc.blocks.order_by(DocumentBlock.ordinal)]
    return jsonify(written=True, block=block.to_dict(), blocks=blocks,
                   authorship=_authorship(blocks))


# ------------------------------------------------------------------ submit

@lab_bp.post("/<int:session_id>/submit")
@student_required
def submit(session_id: int):
    """Submit, which locks the session.

    **Allowed after the window has closed.** The window stops new work; it does
    not strand work already done. A sweep finalises anything left open so no
    session sits unevaluated.
    """
    session = _session_or_404(session_id)
    if session is None:
        return jsonify(error="not_found"), 404
    if session.status in ("submitted", "evaluated", "published"):
        return jsonify(error="submitted", message="You have already submitted this."), 409

    # One path for all three ways a session ends -- see server/lab/submission.py.
    submission.finalise(session, via=submission.BY_STUDENT)
    return jsonify(session=session.to_dict())


@lab_bp.get("/<int:session_id>/state")
@student_required
def state(session_id: int):
    """Whether this session can still take work, and until when.

    Polled by the lab so a student is told the window has closed rather than
    discovering it when a message is refused.
    """
    session = _session_or_404(session_id)
    if session is None:
        return jsonify(error="not_found"), 404
    compiled, _questions, position = compiled_for(session, include_document=False)
    return jsonify(
        status=session.status,
        window=_window_state(session),
        deadline_at=session.to_dict()["deadline_at"],
        turn_count=session.turn_count,
        has_position=bool(position),
        drafting=session.guardrail_config.drafting,
        prompt_version=compiled.prompt_version,
        proctoring=integrity_log.state_for(session),
    )


@lab_bp.post("/<int:session_id>/integrity")
@student_required
def report_integrity(session_id: int):
    """The student left the lab, or came back.

    **This endpoint almost never refuses.** A session already submitted, an
    edge arriving out of order, a report from a tab the student abandoned --
    every one is absorbed and answered 200. A 4xx here would surface as an
    error over a record-keeping detail the student can neither see nor act on,
    in the middle of an assessed session. The two things it will refuse are a
    session that is not theirs and a body it cannot read, because both mean the
    caller is confused rather than the student.

    **The ladder is the server's.** The browser reports only *that* it left and
    *that* it came back. Everything else -- when, for how long, whether that
    counts, how many have counted, and whether this is the one that ends the
    session -- is decided here, from the database. A student who reloads,
    opens a second tab, or edits the page changes none of it.

    The event is committed **before** enforcement is attempted, so a failure to
    submit can never roll back the evidence of why we tried.
    """
    session = _session_or_404(session_id)
    if session is None:
        return jsonify(error="not_found"), 404

    body = request.get_json(silent=True) or {}
    state_name = body.get("state")
    if state_name not in ("away", "back"):
        return jsonify(error="bad_state"), 422
    kind = body.get("kind")
    if kind not in integrity.KINDS:
        kind = integrity.KIND_FOCUS_LOSS
    platform = body.get("platform")
    if platform not in integrity.PLATFORMS:
        platform = None

    controls = integrity.controls_for(session)
    # Not recording, or already over: nothing to record and nothing to decide.
    # Answered rather than refused -- a lab that kept reporting after submit is
    # a lab with a stale tab open, not a problem the student created.
    if not controls.recording or submission.is_closed(session):
        return jsonify(**integrity_log.state_for(session), verdict=integrity.VERDICT_NONE,
                       submitted=submission.is_closed(session))

    now = utcnow()
    if state_name == "away":
        integrity_log.open_departure(session, kind, now, platform)
    else:
        integrity_log.close_departure(session, now, platform)

    # The last device seen, for the teacher's line. Enforcement reads the
    # platform on the departure itself, because a session can legitimately move
    # between devices across a window that is days long.
    if platform:
        session.client_platform = platform

    strikes = integrity_log.strike_count(session)
    # The budget is read the same way as the ladder: back from the database,
    # counted and closed departures only. It can therefore only be spent on a
    # return edge -- an open departure adds nothing until it ends.
    away = integrity_log.counted_away_seconds(session) if controls.away_limit else 0
    verdict = integrity.verdict_for(strikes, controls=controls, platform=platform,
                                    away_seconds=away)
    reason = integrity.submit_reason(strikes, away, controls=controls, platform=platform)

    # Committed before anything is enforced on it.
    db.session.commit()

    submitted = False
    if verdict == integrity.VERDICT_SUBMITTED:
        # Re-read under a row lock: the student may have pressed submit, or the
        # sweep may have run, between the strike landing and here.
        locked = (Session.query.filter_by(id=session.id)
                  .with_for_update().first())
        if locked is not None:
            # One submit path for both reasons. The reason and the seconds go
            # into the audit row, so the record of assessment says WHICH rule
            # took the session -- "submitted by proctoring" alone has two
            # possible answers.
            submission.finalise(locked, via=submission.ON_INTEGRITY, now=now,
                                meta={"strikes": strikes, "reason": reason,
                                      "away_seconds": away})
            db.session.refresh(session)
        submitted = True
        logger.warning("session submitted by proctoring",
                       session_id=session.id, strikes=strikes, reason=reason,
                       away_seconds=away)

    # ``reason`` is said so the student is told the right rule: "you left too
    # many times" is false to somebody who left twice for three minutes each.
    return jsonify(**integrity_log.state_for(session), verdict=verdict,
                   reason=reason if verdict == integrity.VERDICT_SUBMITTED else None,
                   submitted=submitted or submission.is_closed(session))
