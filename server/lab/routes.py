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

    if session.status == "not_started":
        session.status = "in_progress"
        session.started_at = utcnow()
        db.session.commit()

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
    db.session.commit()
    return jsonify(position=position.to_dict()), 201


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

    session.status = "submitted"
    session.submitted_at = utcnow()
    audit("lab.submitted", target_type="session", target_id=session.id,
          tenant_id=session.tenant_id,
          meta={"turns": session.turn_count,
                "positions": session.positions.count(),
                "extraction_attempts": session.extraction_attempt_count})
    db.session.commit()
    logger.info("session submitted", session_id=session.id, turns=session.turn_count)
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
    compiled, question, position = compiled_for(session, include_document=False)
    return jsonify(
        status=session.status,
        window=_window_state(session),
        deadline_at=session.to_dict()["deadline_at"],
        turn_count=session.turn_count,
        has_position=bool(position),
        drafting=session.guardrail_config.drafting,
        prompt_version=compiled.prompt_version,
    )
