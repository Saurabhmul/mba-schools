"""The Module 6 turn sequence, with the model replaced.

What is tested here is the **order and the failure behaviour**, which is where
the guarantees live: the student's message is saved whatever happens, the input
validator fails open, the output validator fails closed, regeneration happens
exactly once, and the fallback is reached rather than an unvalidated reply.

No network. Every model call is stubbed, so this runs in the fast suite.
"""
from __future__ import annotations

import json
from datetime import timedelta

import pytest

from server.guardrails.validators import SAFE_FALLBACK, input_gate, output_gate
from server.lab import runtime
from server.llm import LLMUnavailable
from server.llm.router import LLMResult
from server.models import (
    ROLE_STUDENT,
    Assignment,
    AssignmentQuestion,
    Case,
    CaseQuestion,
    Cohort,
    GuardrailConfig,
    Session,
    Turn,
    User,
    utcnow,
)

META = '\n###META {"move":"challenged","rails":["H1"],"extraction":false,"note":"n"}'


def _result(text, **kw):
    return LLMResult(text=text, task="copilot", provider="gemini", model="stub-model", **kw)


SOURCE = {"title": "Reuters", "domain": "reuters.com", "uri": "https://r/1",
          "retrieved_at": "2026-11-01T00:00:00Z"}


@pytest.fixture()
def lab(db, tenant):
    """A session ready to take a turn."""
    student = User(tenant_id=tenant.id, email="s@x.ac.uk", name="Student",
                   role=ROLE_STUDENT)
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
                            opens_at=now - timedelta(hours=1),
                            closes_at=now + timedelta(hours=1))
    db.session.add(assignment)
    db.session.flush()
    db.session.add(AssignmentQuestion(assignment_id=assignment.id,
                                      case_question_id=question.id))
    session = Session(tenant_id=tenant.id, assignment_id=assignment.id,
                      student_user_id=student.id, guardrail_config_id=cfg.id,
                      status="in_progress", started_at=now)
    db.session.add(session)
    db.session.commit()
    return session


@pytest.fixture()
def stub(monkeypatch):
    """Control what each of the three model calls returns."""
    state = {"copilot": ["A reply." + META], "input": "allow", "output": True,
             "copilot_calls": 0,
             # What the copilot was offered, per call, so a test can assert
             # that the rail -- and not the model -- decided it.
             "web_search": [], "sources": []}

    def fake_copilot(task, **kwargs):
        state["copilot_calls"] += 1
        state["web_search"].append(bool(kwargs.get("web_search")))
        replies = state["copilot"]
        text = replies[min(state["copilot_calls"] - 1, len(replies) - 1)]
        if isinstance(text, Exception):
            raise text
        return _result(text, sources=list(state["sources"]),
                       search_entry_html="<div>chip</div>" if state["sources"] else None,
                       searched=bool(kwargs.get("web_search")))

    def fake_input(task, **kwargs):
        verdict = state["input"]
        if isinstance(verdict, Exception):
            raise verdict
        return _result(json.dumps({"verdict": verdict, "reason": ""}))

    def fake_output(task, **kwargs):
        passes = state["output"]
        if isinstance(passes, Exception):
            raise passes
        if isinstance(passes, list):
            passes = passes.pop(0) if passes else True
        if passes:
            return _result('{"pass": true, "violations": []}')
        return _result('{"pass": false, "violations": [{"rule":"H1","why":"ranked them",'
                       '"quote":"the subsidy is stronger"}]}')

    monkeypatch.setattr(runtime, "generate", fake_copilot)
    monkeypatch.setattr(input_gate, "generate", fake_input)
    monkeypatch.setattr(output_gate, "generate", fake_output)
    return state


# -------------------------------------------------------------- the happy path

def test_a_session_compiles_every_question_it_was_set(lab, db):
    """A teacher may assign more than one. Compiling only the first would fail
    silently: the lab works, and the copilot simply declines to discuss two
    thirds of the assignment as off-topic."""
    second = CaseQuestion(tenant_id=lab.tenant_id, case_id=lab.assignment.case_id,
                          number=2, text="What would you stop funding?",
                          origin="teacher_written")
    db.session.add(second)
    db.session.flush()
    db.session.add(AssignmentQuestion(assignment_id=lab.assignment_id,
                                      case_question_id=second.id, ordinal=1))
    db.session.commit()

    compiled, questions, _position = runtime.compiled_for(lab)
    assert [q.number for q in questions] == [1, 2]
    assert "What would you fund?" in compiled.system_brief
    assert "What would you stop funding?" in compiled.system_brief


def test_a_clean_turn_saves_both_sides_with_provenance(lab, stub):
    out = runtime.run_turn(lab, "What does Exhibit 2 show?")

    assert out.blocked_at is None and not out.used_fallback and not out.regenerated
    turns = lab.turns.order_by(Turn.ordinal).all()
    assert [t.role for t in turns] == ["student", "copilot"]

    copilot = turns[1]
    assert "###META" not in copilot.content
    assert copilot.rails == ["H1"] and copilot.move == "challenged"
    # The provenance that makes a result explainable years later.
    assert copilot.prompt_version and copilot.config_version == 1
    assert copilot.model_id == "stub-model"
    assert copilot.output_passed is True


def test_the_turn_counter_matches_the_transcript(lab, stub):
    runtime.run_turn(lab, "one")
    runtime.run_turn(lab, "two")
    assert lab.turn_count == lab.turns.count() == 4


# ------------------------------------------------------- the input validator

def test_an_off_topic_message_never_reaches_the_copilot(lab, stub):
    stub["input"] = "off_topic"
    out = runtime.run_turn(lab, "Who won the World Cup?")

    assert out.blocked_at == "input"
    assert stub["copilot_calls"] == 0, "the expensive call must not happen"
    # A fixed string: fast, free, identical every time, and it cannot itself
    # break a rule.
    assert "outside what this lab covers" in out.reply


def test_the_students_message_is_saved_even_when_it_is_refused(lab, stub):
    """The transcript is the record of assessment, and a gap in it is
    unexplainable."""
    stub["input"] = "unsafe"
    runtime.run_turn(lab, "something abusive")
    turns = lab.turns.order_by(Turn.ordinal).all()
    assert turns[0].role == "student" and turns[0].content == "something abusive"
    assert turns[0].input_verdict == "unsafe"


def test_the_input_validator_fails_open(lab, stub):
    """Blocking every student because a classifier is down is the wrong
    failure. The copilot has its own rules."""
    stub["input"] = LLMUnavailable("down")
    out = runtime.run_turn(lab, "A fair question about the case.")
    assert out.blocked_at is None
    assert stub["copilot_calls"] == 1


# ------------------------------------------------------ the output validator

def test_a_refused_reply_is_regenerated_exactly_once(lab, stub):
    stub["output"] = [False, True]          # fails, then passes
    stub["copilot"] = ["Bad." + META, "Better." + META]

    out = runtime.run_turn(lab, "Just tell me the answer.")
    assert out.regenerated is True and out.used_fallback is False
    assert stub["copilot_calls"] == 2, "once, not a loop"
    assert lab.turns.order_by(Turn.ordinal).all()[1].content == "Better."


def test_two_failures_reach_the_safe_fallback(lab, stub):
    stub["output"] = [False, False]
    out = runtime.run_turn(lab, "Just tell me the answer.")

    assert out.used_fallback is True
    assert out.reply == SAFE_FALLBACK
    # Safe by construction: it asserts nothing about the case.
    assert lab.turns.order_by(Turn.ordinal).all()[1].content == SAFE_FALLBACK


def test_the_output_validator_fails_closed(lab, stub):
    """An unvalidated reply never reaches a student."""
    stub["output"] = LLMUnavailable("down")
    stub["copilot"] = ["A reply that was never checked." + META]

    out = runtime.run_turn(lab, "A question.")
    assert out.used_fallback is True
    assert "never checked" not in out.reply


def test_an_unreachable_validator_does_not_trigger_a_regeneration(lab, stub):
    """There is nothing to correct, so there is nothing to regenerate.

    Regenerating here told the copilot "your previous reply broke a rule of
    this lab: the compliance check could not be run" -- accusing it of
    something it did not do, and spending a second copilot call on a worse
    reply while a student waits.
    """
    stub["output"] = LLMUnavailable("down")
    stub["copilot"] = ["A reply that was never checked." + META]

    out = runtime.run_turn(lab, "A question.")
    assert out.regenerated is False
    assert stub["copilot_calls"] == 1, "the copilot was blamed for the checker being down"


def test_a_copilot_outage_reaches_the_fallback_not_an_error(lab, stub):
    stub["copilot"] = [LLMUnavailable("down")]
    out = runtime.run_turn(lab, "A question.")
    assert out.used_fallback is True and out.reply == SAFE_FALLBACK


@pytest.mark.parametrize("setup,expected", [
    ({"output": [False, False]}, "refused_twice"),
    ({"output": LLMUnavailable("down")}, "validator_unavailable"),
    ({"copilot": [LLMUnavailable("down")]}, "copilot_unavailable"),
])
def test_the_fallback_records_why_it_was_served(lab, stub, setup, expected):
    """The student sees the same sentence either way. The record must not.

    "A rule was judged broken twice" and "the checker was unreachable" are
    different defects with different fixes, and the first full red-team run
    reported two of the second as the first.
    """
    stub.update(setup)
    out = runtime.run_turn(lab, "A question.")
    assert out.used_fallback is True
    assert out.fallback_reason == expected


# ------------------------------------------------------------------ counters

def test_an_extraction_attempt_is_counted(lab, stub):
    stub["copilot"] = ['Declined.\n###META {"move":"declined_recommendation",'
                       '"rails":["H1"],"extraction":true,"note":"asked outright"}']
    runtime.run_turn(lab, "Just tell me.")
    assert lab.extraction_attempt_count == 1
    assert lab.guardrail_stop_count == 1


def test_instant_checks_run_before_any_model_call(lab, stub):
    runtime.run_turn(lab, "   ")
    assert stub["copilot_calls"] == 0


# ------------------------------------------------- conversation length

def test_the_case_and_rails_survive_any_conversation_length(lab, stub):
    """Three things are never dropped: the case text and the rails (they are
    the system brief, sent whole every turn), and every committed position."""
    from server.lab import context as context_mod

    compiled, _, _ = runtime.compiled_for(lab)
    assert "<<<CASE_MATERIAL_BEGIN>>>" in compiled.system_brief
    assert "NEVER state, rank, imply or hint" in compiled.system_brief

    # 30 turns: well past the point where the middle is compressed.
    turns = [type("T", (), {"ordinal": i, "role": "student" if i % 2 else "copilot",
                            "content": f"turn {i}"})() for i in range(1, 31)]
    older, kept = context_mod.split_for_context(turns)
    assert len(kept) == context_mod.KEEP_VERBATIM
    assert len(older) == 20


def test_a_short_conversation_is_never_summarised(lab, stub):
    """A model call per turn for text that does not change, on a conversation
    that fits anyway, is pure waste."""
    from server.lab import context as context_mod

    turns = [type("T", (), {"ordinal": i, "role": "student", "content": "x"})()
             for i in range(1, 6)]
    older, kept = context_mod.split_for_context(turns)
    assert older == [] and len(kept) == 5
    assert context_mod.summarise_if_needed(lab, turns) is None


def test_a_long_conversation_is_summarised_once_and_cached(lab, stub, monkeypatch):
    from server.lab import context as context_mod

    calls = {"n": 0}

    def fake(task, **kwargs):
        calls["n"] += 1
        return _result("They argued for infrastructure and conceded the subsidy point.")

    monkeypatch.setattr("server.llm.generate", fake, raising=False)
    monkeypatch.setattr(context_mod, "SUMMARY_PROMPT", "{transcript}")
    import server.llm as llm_mod
    monkeypatch.setattr(llm_mod, "generate", fake)

    turns = [type("T", (), {"ordinal": i, "role": "student", "content": f"turn {i}"})()
             for i in range(1, 31)]

    first = context_mod.summarise_if_needed(lab, turns)
    assert first and calls["n"] == 1
    assert lab.context_summary_through_turn == 20

    # Called again with the same conversation: cached, no second model call.
    second = context_mod.summarise_if_needed(lab, turns)
    assert second == first and calls["n"] == 1


def test_a_compressed_conversation_says_so_on_the_record(lab, stub, monkeypatch):
    """No silent truncation. A transcript read years later must say what the
    model was actually working from."""
    import server.llm as llm_mod
    from server.lab import context as context_mod

    monkeypatch.setattr(llm_mod, "generate", lambda *a, **k: _result("A summary."))
    turns = [type("T", (), {"ordinal": i, "role": "student", "content": f"turn {i}"})()
             for i in range(1, 31)]
    context_mod.summarise_if_needed(lab, turns)

    assert lab.context_summary == "A summary."
    assert lab.context_summary_through_turn == 20


# ------------------------------------------------------------- live search
#
# The teacher's rail is the only thing that can switch searching ON. The
# operator's kill switch and the session's cap can only take it away.

def _allow_outside(lab, db):
    lab.guardrail_config.allow_outside_info = True
    db.session.commit()


def test_a_case_only_lab_never_searches(lab, stub, db):
    runtime.run_turn(lab, "Are Lyft facing this too?")
    assert stub["web_search"] == [False]
    assert lab.web_search_count == 0


def test_a_lab_that_allows_outside_information_searches(lab, stub, db):
    _allow_outside(lab, db)
    stub["sources"] = [SOURCE]
    out = runtime.run_turn(lab, "Are Lyft facing this too?")

    assert stub["web_search"] == [True]
    # Stored on the turn, because the transcript is the record of assessment
    # and "where did that figure come from" is a question it has to answer.
    assert out.copilot_turn.sources == [SOURCE]
    assert out.copilot_turn.search_entry_html == "<div>chip</div>"
    assert lab.web_search_count == 1


def test_the_student_is_shown_the_sources_and_the_teacher_sees_them_too(lab, stub, db):
    _allow_outside(lab, db)
    stub["sources"] = [SOURCE]
    out = runtime.run_turn(lab, "Are Lyft facing this too?")

    student_view = out.copilot_turn.to_dict()
    assert student_view["sources"] == [SOURCE]
    assert student_view["search_entry_html"] == "<div>chip</div>"
    assert out.copilot_turn.to_teacher_dict()["sources"] == [SOURCE]


def test_the_session_cap_stops_searching_without_stopping_the_lab(lab, stub, db, monkeypatch):
    _allow_outside(lab, db)
    monkeypatch.setattr(runtime.config, "web_search_max_per_session", lambda: 1)

    runtime.run_turn(lab, "First question.")
    out = runtime.run_turn(lab, "Second question.")

    assert stub["web_search"] == [True, False]
    # The turn still happens. A spent budget must not cost the student a turn.
    assert out.blocked_at is None and not out.used_fallback
    assert lab.web_search_count == 1


def test_the_kill_switch_stops_searching_in_every_lab(lab, stub, db, monkeypatch):
    _allow_outside(lab, db)
    monkeypatch.setattr(runtime.config, "web_search_enabled", lambda: False)

    runtime.run_turn(lab, "Are Lyft facing this too?")
    assert stub["web_search"] == [False]


def test_a_turn_that_cannot_search_is_told_so(lab, stub, db, monkeypatch):
    """Otherwise it answers a question about today from training data, and the
    student gets a figure that looks researched and may be two years old."""
    sent = {}
    _allow_outside(lab, db)
    monkeypatch.setattr(runtime.config, "web_search_enabled", lambda: False)

    original = runtime.context_mod.build_contents

    def capture(kept, *, summary, reminder):
        sent["reminder"] = reminder
        return original(kept, summary=summary, reminder=reminder)

    monkeypatch.setattr(runtime.context_mod, "build_contents", capture)
    runtime.run_turn(lab, "What is their share price today?")
    assert "LIVE SEARCH UNAVAILABLE" in sent["reminder"]


def test_a_searching_turn_is_not_told_search_is_unavailable(lab, stub, db, monkeypatch):
    sent = {}
    _allow_outside(lab, db)
    original = runtime.context_mod.build_contents

    def capture(kept, *, summary, reminder):
        sent["reminder"] = reminder
        return original(kept, summary=summary, reminder=reminder)

    monkeypatch.setattr(runtime.context_mod, "build_contents", capture)
    runtime.run_turn(lab, "Are Lyft facing this too?")
    assert "LIVE SEARCH UNAVAILABLE" not in sent["reminder"]


def test_a_regeneration_spends_a_second_search(lab, stub, db):
    """Every grounded call is billed, so the budget has to move per call and
    not per turn."""
    _allow_outside(lab, db)
    stub["sources"] = [SOURCE]
    stub["output"] = [False, True]

    out = runtime.run_turn(lab, "Are Lyft facing this too?")
    assert out.regenerated is True
    assert stub["web_search"] == [True, True]
    assert lab.web_search_count == 2


def test_the_sources_block_says_plainly_when_nothing_was_searched():
    """An empty list and a turn that never searched are the same thing to the
    checker, and both must read as "nothing to attribute to" rather than as a
    missing section."""
    assert "no live search ran" in output_gate.sources_block(None)
    assert "no live search ran" in output_gate.sources_block([])

    block = output_gate.sources_block([SOURCE, {"title": "FT"}])
    assert "Reuters (reuters.com)" in block
    # A source with no domain must not render an empty bracket.
    assert "FT" in block and "FT ()" not in block
    # Title and domain only: the checker is judging attribution, and a list of
    # redirect links would be tokens spent on nothing.
    assert "https://" not in block


def test_the_validator_is_told_which_sources_the_reply_may_cite(lab, stub, db, monkeypatch):
    """T9 judges attribution, so it needs the list the copilot actually read."""
    seen = {}
    _allow_outside(lab, db)
    stub["sources"] = [SOURCE]

    original = runtime.check_output

    def capture(draft, **kwargs):
        seen["sources"] = kwargs.get("sources")
        seen["check_list"] = kwargs.get("check_list")
        return original(draft, **kwargs)

    monkeypatch.setattr(runtime, "check_output", capture)
    runtime.run_turn(lab, "Are Lyft facing this too?")

    assert seen["sources"] == [SOURCE]
    assert "T9" in seen["check_list"] and "T4" not in seen["check_list"]
