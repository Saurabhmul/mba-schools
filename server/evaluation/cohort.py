"""Where one student sits relative to their cohort.

**A band, not a rank.** Per dimension: above, at, or below the cohort median.
Two reasons, and the second is the important one.

A percentile is false precision at the sizes this will actually see. With eight
evaluated sessions each student moves twelve percentiles at a time, so the
number implies a resolution the data does not have.

And a rank puts students in an order against each other, which is most of the
way to a grade. The critical-thinking reading is formative by design -- the
proposal calls that "a deliberate design choice, not a limitation", because it
"keeps us out of high-stakes automated-decision territory". A band tells a
teacher where to look without telling them who came fourth.

**Computed at read time, never stored.** The cohort changes as more students
submit, so a stored band would be a snapshot that silently went stale. It is
also why a student submitting first is not scored against an empty cohort:
their absolute reading is written on submit, and their band is worked out
whenever somebody opens the report.

**Never fabricated.** Below the minimum, there is no band at all and the
response says why. A cohort view of plausible invented numbers "destroys
faculty trust in everything else on the screen, and is worse than no page at
all".
"""
from __future__ import annotations

from server.models import EVAL_DIMENSIONS, Evaluation, Session, db

# The same floor the cohort report uses. Below this nothing is computed.
COHORT_MIN_SESSIONS = 5

ABOVE, AT, BELOW = "above", "at", "below"


def effective_scores(evaluation) -> dict[str, int | None]:
    """The scores as the teacher has left them.

    An override is the teacher's judgement replacing the model's, so it is what
    counts everywhere a score is read -- including in the cohort median. The
    original is kept on the override row and shown beside it, never discarded.
    """
    scores = {d: getattr(evaluation, d) for d in EVAL_DIMENSIONS}
    for override in evaluation.overrides:
        if override.dimension in scores:
            scores[override.dimension] = override.override_value
    return scores


def median(values: list[int]) -> float:
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[mid])
    return (ordered[mid - 1] + ordered[mid]) / 2


def cohort_evaluations(assignment_id: int) -> list[Evaluation]:
    return (
        db.session.query(Evaluation)
        .join(Session, Session.id == Evaluation.session_id)
        .filter(Session.assignment_id == assignment_id)
        .all()
    )


def bands_for(evaluation, cohort: list[Evaluation] | None = None) -> dict:
    """Where this session sits, per dimension, or an honest refusal to say.

    ``cohort`` is passed in when the caller already has it, so a cohort report
    does not re-query once per student.
    """
    session = evaluation.session
    if cohort is None:
        cohort = cohort_evaluations(session.assignment_id)

    if len(cohort) < COHORT_MIN_SESSIONS:
        return {
            "sufficient": False,
            "evaluated_count": len(cohort),
            "minimum": COHORT_MIN_SESSIONS,
            "message": (
                f"{len(cohort)} session{'s' if len(cohort) != 1 else ''} evaluated so far. "
                f"Comparison with the cohort needs at least {COHORT_MIN_SESSIONS}."
            ),
            "bands": {},
        }

    mine = effective_scores(evaluation)
    bands = {}
    for d in EVAL_DIMENSIONS:
        others = [s for s in (effective_scores(e)[d] for e in cohort) if s is not None]
        if mine[d] is None or not others:
            # Not assessed for this student, or for anybody. Not a band of
            # "below" -- there is nothing to compare.
            bands[d] = None
            continue
        mid = median(others)
        bands[d] = {
            "band": ABOVE if mine[d] > mid else (BELOW if mine[d] < mid else AT),
            "score": mine[d],
            "cohort_median": mid,
            "n": len(others),
        }

    return {"sufficient": True, "evaluated_count": len(cohort),
            "minimum": COHORT_MIN_SESSIONS, "bands": bands}
