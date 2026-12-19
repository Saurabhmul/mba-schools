"""End-of-session evaluation: the critical-thinking reading, and only that.

**Formative, never a grade.** Marking the substantive answer is deferred and
stays deferred until faculty supply a rubric of their own -- a case has no
answer key, and the transcript plus the position history already hold
everything such a rubric would need. Nothing here may reach a field that could
be read as a mark.
"""
from server.evaluation.evaluator import evaluate_session  # noqa: F401
from server.evaluation.jobs import JOB_KIND, enqueue_evaluation  # noqa: F401
