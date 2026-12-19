"""Where a student sits against their cohort, and when we refuse to say.

The refusal is the point. "A cohort page filled with plausible-looking invented
numbers destroys faculty trust in everything else on the screen, and is worse
than no page at all."
"""
from __future__ import annotations

from datetime import timedelta

import pytest

from server.evaluation.cohort import COHORT_MIN_SESSIONS, bands_for, median
from server.models import (
    EVAL_DIMENSIONS,
    ROLE_STUDENT,
    Assignment,
    AssignmentQuestion,
    Case,
    CaseQuestion,
    Cohort,
    Evaluation,
    EvaluationOverride,
    GuardrailConfig,
    Session,
    User,
    utcnow,
)


@pytest.fixture()
def cohort_of(db, tenant):
    """Builds a cohort of N evaluated sessions with the scores you ask for."""
    case = Case(tenant_id=tenant.id, title="A case", original_filename="c.pdf",
                source_format="pdf", byte_size=10, storage_key="k", data_region="t",
                status="confirmed")
    group = Cohort(tenant_id=tenant.id, name="B", programme="MSc")
    cfg = GuardrailConfig(tenant_id=tenant.id, version=1)
    db.session.add_all([case, group, cfg])
    db.session.flush()
    question = CaseQuestion(tenant_id=tenant.id, case_id=case.id, number=1,
                            text="What would you fund?", origin="teacher_written")
    db.session.add(question)
    db.session.flush()
    now = utcnow()
    assignment = Assignment(tenant_id=tenant.id, case_id=case.id, cohort_id=group.id,
                            guardrail_config_id=cfg.id, title="Lab", status="published",
                            opens_at=now - timedelta(hours=2), closes_at=now - timedelta(hours=1))
    db.session.add(assignment)
    db.session.flush()
    db.session.add(AssignmentQuestion(assignment_id=assignment.id,
                                      case_question_id=question.id))

    def build(commitment_scores):
        made = []
        for i, score in enumerate(commitment_scores):
            student = User(tenant_id=tenant.id, email=f"s{i}@x.ac.uk", name=f"S{i}",
                           role=ROLE_STUDENT)
            db.session.add(student)
            db.session.flush()
            s = Session(tenant_id=tenant.id, assignment_id=assignment.id,
                        student_user_id=student.id, guardrail_config_id=cfg.id,
                        status="evaluated", started_at=now - timedelta(hours=2),
                        submitted_at=now, evaluated_at=now)
            db.session.add(s)
            db.session.flush()
            values = {d: 3 for d in EVAL_DIMENSIONS}
            values["commitment"] = score
            ev = Evaluation(tenant_id=tenant.id, session_id=s.id, **values)
            db.session.add(ev)
            made.append(ev)
        db.session.commit()
        return made

    return build


@pytest.mark.parametrize("values,expected", [
    ([3], 3.0),
    ([1, 5], 3.0),
    ([1, 2, 3], 2.0),
    ([1, 2, 3, 4], 2.5),
])
def test_the_median(values, expected):
    assert median(values) == expected


def test_below_the_minimum_no_band_is_produced(cohort_of):
    evaluations = cohort_of([3] * (COHORT_MIN_SESSIONS - 1))
    result = bands_for(evaluations[0])

    assert result["sufficient"] is False
    assert result["bands"] == {}, "not even a band of 'at', which would imply a comparison"
    assert str(COHORT_MIN_SESSIONS) in result["message"]
    assert result["evaluated_count"] == COHORT_MIN_SESSIONS - 1


def test_at_the_minimum_bands_appear(cohort_of):
    evaluations = cohort_of([3] * COHORT_MIN_SESSIONS)
    result = bands_for(evaluations[0])
    assert result["sufficient"] is True
    assert result["bands"]["commitment"]["band"] == "at"
    assert result["bands"]["commitment"]["cohort_median"] == 3.0


@pytest.mark.parametrize("mine,expected", [(5, "above"), (3, "at"), (1, "below")])
def test_a_student_is_placed_against_the_cohort_median(cohort_of, mine, expected):
    # Four classmates on 3, so the median of the others is 3 whatever I scored.
    evaluations = cohort_of([mine, 3, 3, 3, 3])
    result = bands_for(evaluations[0])
    assert result["bands"]["commitment"]["band"] == expected
    assert result["bands"]["commitment"]["score"] == mine


def test_the_median_is_the_whole_cohorts_including_this_student(cohort_of):
    """A cohort median is a property of the cohort, and the student is in it.

    The tempting alternative is leave-one-out -- "above your peers" -- which is
    more sensitive in a small group. It is rejected because the cohort report
    sits on the same screen and takes its median over everyone: two different
    medians on one page is a defect, whichever is cleverer.
    """
    evaluations = cohort_of([5, 1, 1, 1, 1])
    assert evaluations[0].commitment == 5
    result = bands_for(evaluations[0])
    assert result["bands"]["commitment"]["cohort_median"] == 1.0
    assert result["bands"]["commitment"]["n"] == 5, "everyone, this student included"
    assert result["bands"]["commitment"]["band"] == "above"


def test_a_dimension_nobody_could_be_scored_on_has_no_band(cohort_of, db):
    evaluations = cohort_of([3] * COHORT_MIN_SESSIONS)
    for ev in evaluations:
        ev.commitment = None
    db.session.commit()
    result = bands_for(evaluations[0])
    # None, not "below": there is nothing to compare, which is not a verdict.
    assert result["bands"]["commitment"] is None


def test_a_student_not_scored_on_a_dimension_has_no_band(cohort_of, db):
    evaluations = cohort_of([3] * COHORT_MIN_SESSIONS)
    evaluations[0].commitment = None
    db.session.commit()
    assert bands_for(evaluations[0])["bands"]["commitment"] is None


def test_a_band_is_computed_from_overridden_scores(cohort_of, db):
    """A teacher who corrects four readings has changed the cohort, and the
    band has to agree with the numbers on the same screen."""
    evaluations = cohort_of([3, 1, 1, 1, 1])
    for ev in evaluations[1:]:
        db.session.add(EvaluationOverride(
            tenant_id=ev.tenant_id, evaluation_id=ev.id, dimension="commitment",
            original_value=1, override_value=5))
    db.session.commit()

    result = bands_for(evaluations[0])
    assert result["bands"]["commitment"]["cohort_median"] == 5.0
    assert result["bands"]["commitment"]["band"] == "below"
