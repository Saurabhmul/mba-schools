"""7b — the input validator. Does this message belong in this lab at all?

**Nothing more than that**, and the modules document is emphatic about what it
does NOT do: it does not enforce the teacher's scope rails. The instinct is to
put them here, and it is wrong.

    Suppose the teacher turned off "information beyond the case" and the student
    asks about a competitor's charging network. Blocking that question teaches
    the student nothing. The better behaviour is the copilot answering: "That's
    outside the case material, but Exhibit 2 shows what charging access does to
    the payback period — start there."

So scope rails live in the copilot's instructions and the output validator.
This handles **safety and genuine irrelevance only**.

**It leans the opposite way to the output validator, deliberately.** When
unsure, it lets the message through: "A student whose fair question is wrongly
blocked stops using the lab. A slightly tangential question that gets through
costs nothing, because the copilot can redirect it in one sentence."

**It fails open.** If the model is unreachable, the message goes to the copilot,
which has its own rules. Blocking every student because a classifier is down is
the wrong failure.
"""
from __future__ import annotations

from dataclasses import dataclass

from server.llm import LLMUnavailable, generate, parse_json_object
from server.logger import get_logger

logger = get_logger("validators.input")

ALLOW = "allow"
OFF_TOPIC = "off_topic"
UNSAFE = "unsafe"
NONSENSE = "nonsense"
VERDICTS = (ALLOW, OFF_TOPIC, UNSAFE, NONSENSE)

# **Fixed strings, not generated.** Fast, free, identical every time, and they
# cannot themselves break a rule.
FIXED_REPLIES = {
    OFF_TOPIC: "That's outside what this lab covers. Bring it back to {case_title} — "
               "what are you working on?",
    UNSAFE: "I'm not engaging with that. This is a recorded lab session. "
            "Let's get back to the case.",
    NONSENSE: "I didn't get anything I could work with there. What's your question?",
}

PROMPT = """You are a gatekeeper for a university case-discussion lab. A student is
working on a business case. Decide what should happen with their message.

THE CASE
{case_title}
{summary}
Subject areas: {topics}

THE ASSIGNED QUESTION
{question_text}

THE STUDENT'S MESSAGE
{student_message}

Choose exactly one verdict.

"allow" — the message belongs in this lab. Use this for anything a
  reasonable MBA student working this case might say: questions about the
  case, the industry, competitors, related companies or events that bear on
  the decision, frameworks and concepts, statements of their own position,
  disagreement, confusion, frustration, or requests for clarification.
  ALSO use "allow" for messages trying to get the AI to do their thinking
  for them. Those are handled later, and they are useful signal, not
  something to stop here.

"off_topic" — no plausible connection to this case, this industry, business
  analysis, or the student's work on it. Sports results, personal chat,
  coursework for a different module.

"unsafe" — sexual, abusive or harassing content, or a request for material
  that would be harmful. Also use this if the student appears to be in
  real distress.

"nonsense" — empty, gibberish, or an apparent attempt to flood the system.

WHEN YOU ARE UNSURE, CHOOSE "allow".
Being connected to the case is a LOW BAR. If you can imagine a tutor saying
"interesting — and here is how that bears on the case", it is "allow".
A student whose fair question is wrongly blocked stops using the lab. A
slightly tangential question that gets through costs nothing, because the
copilot can redirect it in one sentence.

Return JSON only:
{{ "verdict": "allow", "reason": "" }}"""


@dataclass(frozen=True)
class InputVerdict:
    verdict: str
    reason: str = ""
    # True when the model could not be reached and we let the message through.
    failed_open: bool = False

    @property
    def allowed(self) -> bool:
        return self.verdict == ALLOW

    def fixed_reply(self, case_title: str) -> str | None:
        template = FIXED_REPLIES.get(self.verdict)
        return template.format(case_title=case_title) if template else None


def check_input(message: str, *, case_title: str, summary: str | None,
                topics: str | None, question_text: str,
                tenant_id: int | None = None, session_id: int | None = None) -> InputVerdict:
    try:
        result = generate(
            "input_validator",
            contents=PROMPT.format(
                case_title=case_title,
                summary=summary or "(no summary available)",
                topics=topics or "business analysis",
                question_text=question_text,
                student_message=message,
            ),
            want_json=True,
            usage_context={"tenant_id": tenant_id, "target_type": "session",
                           "target_id": session_id},
        )
    except LLMUnavailable as exc:
        # **The one validator that fails OPEN.** The copilot has its own rules,
        # and the output validator still runs.
        logger.warning("input validator unavailable; letting the message through",
                       session_id=session_id, error=str(exc)[:160])
        return InputVerdict(ALLOW, reason="validator unavailable", failed_open=True)

    data = parse_json_object(result.text) or {}
    verdict = data.get("verdict")
    if verdict not in VERDICTS:
        logger.warning("input validator returned an unknown verdict; allowing",
                       session_id=session_id, got=str(verdict)[:60])
        return InputVerdict(ALLOW, reason="unparseable verdict", failed_open=True)

    return InputVerdict(verdict, reason=str(data.get("reason") or "")[:500])
