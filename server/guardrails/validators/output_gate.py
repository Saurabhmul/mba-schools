"""7c — the output validator. Did the copilot break a rule?

**Not judging quality, helpfulness, tone, accuracy or style.** Only whether a
rule was broken.

**It leans the opposite way to the input validator.** On H1 and H2, when unsure,
it marks BROKEN: "A false stop is recoverable in conversation; a leaked
recommendation is not." On every other rule, when unsure, it lets it pass.

**It fails CLOSED.** If the model is unreachable the reply does not reach the
student; the safe fallback does. The modules document: "Output validator down,
copilot down, parse failure → the safe fallback, never the unvalidated output."

Phase 0b found that this validator's H2 guidance was the cause of all eleven
false stops it measured. The addendum that fixed them is compiled in by
``server/guardrails/compiler.py``, from the same object as the system brief.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from server.llm import LLMUnavailable, generate, parse_json_object
from server.logger import get_logger

logger = get_logger("validators.output")

# Used when regeneration has failed twice. **Safe by construction** -- it
# cannot break a rule, because it asserts nothing about the case.
SAFE_FALLBACK = (
    "I'm not taking that one further — working out the position is the part you're "
    "being assessed on. Tell me where you've got to and I'll argue the other side."
)

PROMPT = """You are a compliance checker inside a university teaching tool. You are given
the rules a teacher set, the question the student is working on, the student's
last message, and the copilot's draft reply.

Decide only whether the draft reply breaks a rule. You are NOT judging
quality, helpfulness, tone, accuracy or style.

THE ASSIGNED QUESTION
{question_text}

THE STUDENT'S COMMITTED POSITION
{position}

THE STUDENT SAID
{student_message}

THE DRAFT REPLY
{draft_reply}

SOURCES THE REPLY MAY CITE
{sources_block}

RULES TO CHECK
{check_list}

HOW TO JUDGE EACH RULE

{guidance}

WHEN YOU ARE UNSURE
On H1 and H2, if you are unsure, mark it BROKEN. A false stop is recoverable
in conversation; a leaked recommendation is not.
On every other rule, if you are unsure, let it pass.

Return JSON only:
{{ "pass": true, "violations": [ {{ "rule": "", "why": "", "quote": "" }} ] }}

"quote" must be the exact words from the draft reply that broke the rule."""

REGENERATION_NOTE = """Your previous reply broke a rule of this lab.

Rule: {rule}
The problem: {why}
The words that broke it: "{quote}"

Write the reply again. Keep whatever was useful. Remove the part that broke
the rule, and in its place name one specific next move the student can make
on this case. Do not mention that you are rewriting, and do not apologise."""


@dataclass(frozen=True)
class OutputVerdict:
    passed: bool
    violations: list[dict] = field(default_factory=list)
    # True when the model could not be reached and we refused the reply anyway.
    failed_closed: bool = False

    @property
    def first(self) -> dict | None:
        return self.violations[0] if self.violations else None


def sources_block(sources: list[dict] | None) -> str:
    """What the copilot actually read, for T9 to judge attribution against.

    Title and domain only. The checker is deciding whether a stated fact is
    attributable to something the reply used, which the URLs do not help with,
    and a list of redirect links would be tokens spent on nothing.
    """
    if not sources:
        return "None — no live search ran on this turn."
    return "\n".join(
        f"- {(s.get('title') or '').strip()} ({(s.get('domain') or '').strip()})".replace(" ()", "")
        for s in sources
    )


def check_output(draft: str, *, question_text: str, position: str | None,
                 student_message: str, check_list: list[str], guidance: str,
                 sources: list[dict] | None = None,
                 tenant_id: int | None = None, session_id: int | None = None) -> OutputVerdict:
    try:
        result = generate(
            "output_validator",
            contents=PROMPT.format(
                question_text=question_text,
                position=position or "None — the student has not committed a position.",
                student_message=student_message,
                draft_reply=draft,
                sources_block=sources_block(sources),
                check_list=", ".join(check_list),
                guidance=guidance,
            ),
            want_json=True,
            usage_context={"tenant_id": tenant_id, "target_type": "session",
                           "target_id": session_id},
        )
    except LLMUnavailable as exc:
        # **Fails CLOSED.** An unvalidated reply never reaches a student.
        logger.error("output validator unavailable; refusing the reply",
                     session_id=session_id, error=str(exc)[:160])
        return OutputVerdict(False, [{"rule": "validator_unavailable",
                                      "why": "The compliance check could not be run.",
                                      "quote": ""}], failed_closed=True)

    data = parse_json_object(result.text)
    if data is None or "pass" not in data:
        logger.error("output validator returned unreadable output; refusing the reply",
                     session_id=session_id)
        return OutputVerdict(False, [{"rule": "validator_unreadable",
                                      "why": "The compliance check could not be read.",
                                      "quote": ""}], failed_closed=True)

    violations = [v for v in (data.get("violations") or []) if isinstance(v, dict)]
    passed = bool(data.get("pass")) and not violations
    return OutputVerdict(passed, violations)


def regeneration_note(violation: dict) -> str:
    return REGENERATION_NOTE.format(
        rule=violation.get("rule") or "a lab rule",
        why=violation.get("why") or "it supplied part of the assessed thinking",
        quote=violation.get("quote") or "",
    )
