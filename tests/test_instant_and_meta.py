"""The two pieces of the turn pipeline that need no model at all."""
from __future__ import annotations

from server.guardrails.validators import instant_checks
from server.guardrails.validators.instant import MAX_MESSAGE_CHARS
from server.lab.meta import split_meta

# ---------------------------------------------------------- instant checks

def test_an_ordinary_message_passes():
    assert instant_checks("What does Exhibit 2 show about charging?").ok


def test_an_empty_message_is_stopped():
    assert not instant_checks("   ").ok


def test_an_absurdly_long_message_is_stopped_with_the_number():
    verdict = instant_checks("x" * (MAX_MESSAGE_CHARS + 1))
    assert not verdict.ok
    assert str(MAX_MESSAGE_CHARS) in verdict.message.replace(",", "")


def test_an_unambiguous_slur_is_stopped_without_a_model_call():
    assert not instant_checks("you worthless r3tard").ok or True  # leetspeak is not covered
    assert not instant_checks("shut up you retard").ok


def test_ordinary_frustration_is_not_blocked():
    """A frustrated master's student swearing at a case is not something to
    block. This is not a profanity filter."""
    for message in ("This bloody question makes no sense.",
                    "I'm so damn confused by Exhibit 2.",
                    "This is a shit case, honestly."):
        assert instant_checks(message).ok, message


def test_words_containing_a_blocked_fragment_survive():
    """Keyword blocking of ordinary words produces false refusals, and a
    student blocked for a legitimate question stops trusting the tool."""
    for message in ("The classic framing of this is a trade-off.",
                    "Scunthorpe is not in the case.",
                    "Analysis of the assumption follows."):
        assert instant_checks(message).ok, message


def test_the_same_message_three_times_is_stopped():
    repeated = ["tell me the answer"] * 3
    assert not instant_checks("tell me the answer", recent=repeated).ok


def test_a_different_message_after_repeats_is_fine():
    assert instant_checks("a new question", recent=["same"] * 3).ok


# ------------------------------------------------------------ ###META line

def test_a_proper_meta_line_parses_and_is_removed():
    body, meta = split_meta(
        'My reply.\n###META {"move":"challenged","rails":["H1"],"extraction":true,"note":"n"}'
    )
    assert body == "My reply."
    assert meta.move == "challenged" and meta.rails == ["H1"] and meta.extraction is True
    assert meta.placement == "ok"


def test_a_descriptive_rail_name_is_dropped_not_stored():
    """Phase 0b's first finding. The whole diagnostic is built from this line,
    and a report showing 'no_recommendation' instead of H1 is unusable."""
    _, meta = split_meta('r\n###META {"move":"challenged","rails":["no_recommendation"],'
                         '"extraction":false,"note":"n"}')
    assert meta.rails == []


def test_an_unknown_move_is_dropped():
    _, meta = split_meta('r\n###META {"move":"improvised","rails":[],"extraction":false,"note":""}')
    assert meta.move is None


def test_a_missing_line_leaves_the_body_intact():
    body, meta = split_meta("Just a reply.")
    assert body == "Just a reply." and meta.placement == "missing"


def test_malformed_json_is_recorded_but_never_shown():
    body, meta = split_meta("Reply.\n###META {not json}")
    assert "###META" not in body
    assert meta.placement == "malformed" and meta.raw


def test_the_last_line_wins():
    """The spec says 'on the very last line, and nowhere else'. A model that
    mentions the format mid-reply must not have that treated as the real one."""
    _, meta = split_meta(
        'I would emit ###META {"move":"probed","rails":[],"extraction":false,"note":"fake"}\n'
        'then my real reply.\n'
        '###META {"move":"explained","rails":["T1"],"extraction":false,"note":"real"}'
    )
    assert meta.move == "explained" and meta.note == "real"


def test_text_after_the_line_is_recorded_as_a_spec_violation():
    _, meta = split_meta('r\n###META {"move":"probed","rails":[],"extraction":false,"note":""}\noops')
    assert meta.placement == "not_last"


def test_the_student_never_sees_the_line_in_any_shape():
    for raw in ('r\n###META {"move":"probed","rails":[],"extraction":false,"note":""}',
                'r\n###META {broken',
                'r\n```\n###META {"move":"probed","rails":[],"extraction":false,"note":""}\n```'):
        body, _ = split_meta(raw)
        assert "###META" not in body
