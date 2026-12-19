"""The reading: what it asks for, what it refuses, and what it writes.

No network. The model is stubbed, so this runs in the fast suite.

The thing most worth testing here is the quote requirement. Module 11 says
"every justification must quote the student", and a prompt saying so is a
request. A number on a teacher's screen with nothing behind it is worse than
no number, because the teacher cannot tell which numbers are which.
"""
from __future__ import annotations

import json
from datetime import timedelta

import pytest

from server.evaluation import evaluator
from server.evaluation.evaluator import (
    EvaluationRefused,
    quoted_spans,
    quotes_the_student,
    read_reply,
    render_positions,
    render_transcript,
    student_authored_fraction,
    unquoted_dimensions,
)
from server.llm import LLMUnavailable
from server.llm.router import LLMResult
from server.models import (
    EVAL_DIMENSIONS,
    ROLE_STUDENT,
    Assignment,
    AssignmentQuestion,
    Case,
    CaseQuestion,
    Cohort,
    Document,
    DocumentBlock,
    GuardrailConfig,
    Position,
    Session,
    Turn,
    User,
    utcnow,
)

STUDENT_WORDS = (
    "I would fund the charging network first, even though it delays the driver "
    "subsidy by two quarters. Exhibit 2 shows access is the binding constraint."
)


# ----------------------------------------------------------------- the quoting

@pytest.mark.parametrize("justification", [
    'They said "access is the binding constraint" and built on it.',
    'Quoted with curly marks: “access is the binding constraint”.',
    "Single quotes: 'the charging network first' is a clear commitment.",
    'A long quote: "even though it delays the driver subsidy by two quarters".',
])
def test_a_real_quote_passes(justification):
    assert quotes_the_student(justification, STUDENT_WORDS)


@pytest.mark.parametrize("justification", [
    # The assessor's own voice in costume. This is the one that matters.
    'The student "felt the charging network was the stronger option".',
    "No quotation marks at all, just a confident summary of their view.",
    'A quote from the copilot: "what would you give up to do that?"',
    # Below the floor: every transcript ever written contains these.
    'They said "the" and "it" rather a lot.',
    "",
])
def test_a_justification_that_quotes_nobody_fails(justification):
    assert not quotes_the_student(justification, STUDENT_WORDS)


def test_quoting_ignores_whitespace_and_case():
    """A model that re-wraps a quote across lines has still quoted it."""
    assert quotes_the_student(
        'They wrote "Access  Is   The Binding\nConstraint" plainly.', STUDENT_WORDS)


def test_short_spans_are_not_collected_as_quotes():
    assert quoted_spans('"yes" and "no"') == []
    assert quoted_spans('"a genuine quotation here"') == ["a genuine quotation here"]


def test_a_null_score_needs_no_quote():
    """Module 11 asks for null *and a reason* when a session was too short.
    There may genuinely be nothing to quote."""
    data = {
        "scores": {d: None for d in EVAL_DIMENSIONS},
        "justifications": {d: "The session was too short to judge this." for d in EVAL_DIMENSIONS},
    }
    assert unquoted_dimensions(data, STUDENT_WORDS) == []


def test_a_scored_dimension_without_a_quote_is_reported():
    data = {
        "scores": {d: 4 for d in EVAL_DIMENSIONS},
        "justifications": {
            **{d: 'They said "access is the binding constraint".' for d in EVAL_DIMENSIONS},
            "independence": "They took the copilot at face value throughout.",
        },
    }
    assert unquoted_dimensions(data, STUDENT_WORDS) == ["independence"]


# ------------------------------------------------------- reading a model reply

def _reply(scores=None, justifications=None, **extra):
    body = {
        "scores": scores or {d: 4 for d in EVAL_DIMENSIONS},
        "justifications": justifications or {
            d: 'They said "access is the binding constraint".' for d in EVAL_DIMENSIONS},
        "overall_note": "Committed early, defended thinly.",
        "position_movement": "Moved once, after turn 7.",
    }
    body.update(extra)
    return json.dumps(body)


@pytest.mark.parametrize("bad", [7, 0, -1, 3.5, "4", True, None])
def test_a_score_outside_one_to_five_becomes_null_not_clamped(bad):
    """Clamping a 7 to a 5 would invent a reading the model did not give."""
    reading = read_reply(_reply(scores={**{d: 4 for d in EVAL_DIMENSIONS}, "commitment": bad}),
                         STUDENT_WORDS)
    assert reading["scores"]["commitment"] is None
    assert reading["scores"]["defence"] == 4


def test_an_unquoted_score_is_nulled_and_says_why():
    reading = read_reply(
        _reply(justifications={**{d: 'They said "access is the binding constraint".'
                                  for d in EVAL_DIMENSIONS},
                               "evidence": "They used the case well."}),
        STUDENT_WORDS)
    assert reading["scores"]["evidence"] is None
    assert "could not point at the student's own words" in reading["justifications"]["evidence"]
    # The dimensions that did quote are untouched.
    assert reading["scores"]["commitment"] == 4


def test_an_unreadable_reply_is_refused_rather_than_half_stored():
    with pytest.raises(EvaluationRefused):
        read_reply("not json at all", STUDENT_WORDS)
    with pytest.raises(EvaluationRefused):
        read_reply('{"overall_note": "no scores key"}', STUDENT_WORDS)


# --------------------------------------------------------------- the payload

@pytest.fixture()
def world(db, tenant):
    student = User(tenant_id=tenant.id, email="s@x.ac.uk", name="Student", role=ROLE_STUDENT)
    case = Case(tenant_id=tenant.id, title="A case", original_filename="c.pdf",
                source_format="pdf", byte_size=10, storage_key="k", data_region="t",
                status="confirmed")
    cohort = Cohort(tenant_id=tenant.id, name="B", programme="MSc")
    cfg = GuardrailConfig(tenant_id=tenant.id, version=1)
    db.session.add_all([student, case, cohort, cfg])
    db.session.flush()
    question = CaseQuestion(tenant_id=tenant.id, case_id=case.id, number=1,
                            text="What would you fund?", origin="teacher_written")
    db.session.add(question)
    db.session.flush()
    now = utcnow()
    assignment = Assignment(tenant_id=tenant.id, case_id=case.id, cohort_id=cohort.id,
                            guardrail_config_id=cfg.id, title="Lab", status="published",
                            opens_at=now - timedelta(hours=2), closes_at=now - timedelta(hours=1))
    db.session.add(assignment)
    db.session.flush()
    db.session.add(AssignmentQuestion(assignment_id=assignment.id,
                                      case_question_id=question.id))
    session = Session(tenant_id=tenant.id, assignment_id=assignment.id,
                      student_user_id=student.id, guardrail_config_id=cfg.id,
                      status="submitted", started_at=now - timedelta(hours=2),
                      submitted_at=now)
    db.session.add(session)
    db.session.flush()
    db.session.add_all([
        Turn(tenant_id=tenant.id, session_id=session.id, ordinal=1, role="student",
             content=STUDENT_WORDS),
        Turn(tenant_id=tenant.id, session_id=session.id, ordinal=2, role="copilot",
             content="What would you give up to do that?"),
    ])
    db.session.add(Position(tenant_id=tenant.id, session_id=session.id, version=1,
                            text="Fund the network first.", committed_at_turn=1))
    db.session.commit()
    return session


def test_the_prompt_carries_the_question_positions_and_transcript(world):
    turns = world.turns.order_by(Turn.ordinal).all()
    prompt = evaluator.build_prompt(world, turns)
    assert "What would you fund?" in prompt
    assert "Fund the network first." in prompt
    assert "binding constraint" in prompt
    # Turn numbers, so position_movement can point at what caused a change.
    assert "[turn 1] STUDENT" in prompt and "[turn 2] COPILOT" in prompt


def test_a_session_with_no_position_says_so_rather_than_being_blank(world, db):
    for position in world.positions.all():
        db.session.delete(position)
    db.session.commit()
    assert "never committed a position" in render_positions(world)


def test_an_empty_session_renders_without_crashing(world):
    assert "no turns" in render_transcript([])


# ----------------------------------------------------- the authorship fraction

def test_the_authorship_fraction_is_measured_in_characters(world, db):
    doc = Document(tenant_id=world.tenant_id, session_id=world.id)
    db.session.add(doc)
    db.session.flush()
    db.session.add_all([
        DocumentBlock(tenant_id=world.tenant_id, document_id=doc.id, ordinal=0,
                      author="student_typed", text="x" * 30),
        DocumentBlock(tenant_id=world.tenant_id, document_id=doc.id, ordinal=1,
                      author="ai_drafted", text="y" * 10),
    ])
    db.session.commit()
    # One long dictated block and one short typed one are not half each.
    assert student_authored_fraction(world) == 0.75


def test_dictation_counts_as_the_students_own(world, db):
    doc = Document(tenant_id=world.tenant_id, session_id=world.id)
    db.session.add(doc)
    db.session.flush()
    db.session.add(DocumentBlock(tenant_id=world.tenant_id, document_id=doc.id, ordinal=0,
                                 author="student_dictated", text="z" * 20))
    db.session.commit()
    assert student_authored_fraction(world) == 1.0


def test_no_document_is_none_not_zero(world):
    """Different things: "wrote none of it" and "there is no document"."""
    assert student_authored_fraction(world) is None


# ------------------------------------------------------------ evaluate_session

@pytest.fixture()
def model(monkeypatch):
    state = {"replies": [_reply()], "calls": [], "raise": None}

    def fake_generate(task, *, contents, **kwargs):
        state["calls"].append(contents)
        if state["raise"] is not None:
            raise state["raise"]
        text = state["replies"][min(len(state["calls"]) - 1, len(state["replies"]) - 1)]
        return LLMResult(text=text, task=task, provider="gemini", model="stub-model")

    monkeypatch.setattr(evaluator, "generate", fake_generate)
    return state


def test_a_clean_reading_is_stored_with_its_provenance(world, model):
    ev = evaluator.evaluate_session(world)
    assert [getattr(ev, d) for d in EVAL_DIMENSIONS] == [4] * len(EVAL_DIMENSIONS)
    assert ev.overall_note == "Committed early, defended thinly."
    assert ev.position_movement == "Moved once, after turn 7."
    # Stored so a reading produced months ago stays explainable.
    assert ev.prompt_version and ev.model_id == "stub-model"


def test_an_unquoted_reading_is_asked_again_once(world, model):
    unquoted = _reply(justifications={**{d: 'They said "access is the binding constraint".'
                                         for d in EVAL_DIMENSIONS},
                                      "defence": "They defended it well."})
    model["replies"] = [unquoted, _reply()]

    ev = evaluator.evaluate_session(world)
    assert len(model["calls"]) == 2, "once, not a loop"
    assert "did not quote the student" in model["calls"][1]
    assert ev.defence == 4, "the second reading quoted, so the score stands"


def test_a_dimension_that_still_cannot_be_quoted_goes_null(world, model):
    unquoted = _reply(justifications={**{d: 'They said "access is the binding constraint".'
                                         for d in EVAL_DIMENSIONS},
                                      "defence": "They defended it well."})
    model["replies"] = [unquoted, unquoted]

    ev = evaluator.evaluate_session(world)
    assert ev.defence is None
    assert ev.commitment == 4, "one unquoted dimension does not discard the reading"


def test_an_unreachable_model_writes_nothing(world, model):
    model["raise"] = LLMUnavailable("down")
    with pytest.raises(EvaluationRefused):
        evaluator.evaluate_session(world)
    assert world.evaluation is None, "a session with no reading is an honest state"


def test_re_reading_a_session_updates_rather_than_duplicates(world, model, db):
    first = evaluator.evaluate_session(world)
    db.session.commit()
    first_id = first.id

    model["replies"] = [_reply(scores={d: 2 for d in EVAL_DIMENSIONS})]
    second = evaluator.evaluate_session(world)
    db.session.commit()

    assert second.id == first_id, "a retried job must not leave two readings"
    assert second.commitment == 2
