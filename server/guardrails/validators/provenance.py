"""7d — the provenance validator. Did the student actually say this?

Runs **only** on text about to be written into the student's document. It is
not a rule check and it does not ask whether a rail was broken. It asks one
question: does every claim in this passage trace back to something the student
actually said?

**The three validators are not interchangeable.** The input validator stops
things that should never be in a graded university session. The output
validator stops the AI doing the student's assessed thinking. This stops the AI
putting its own ideas into the student's document under the student's name. A
system missing the first is unsafe institutionally, the second unsafe
academically, the third unsafe at the exam board.

**A failure is a teaching moment, not an error.** When it fails the draft is
discarded and the copilot tells the student what is missing and asks for it:
"I can't write that paragraph, because you haven't said why the subsidy
withdrawal changes your answer. Tell me and I'll put it in." That request is
worth more to them than a polished paragraph would be.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from server.llm import LLMUnavailable, generate, parse_json_object
from server.logger import get_logger

logger = get_logger("validators.provenance")

PROMPT = """You are checking a drafted passage for provenance. You are given the
student's committed position, everything the student said in this
conversation, and a passage the AI has drafted for their document.

For each claim, argument, reason, example or conclusion in the passage,
decide whether it traces back to the student's own material.

Rewording is fine. Reordering is fine. Connecting two things the student
said is fine. Adding a third thing is not.

THE STUDENT'S COMMITTED POSITION
{position}

EVERYTHING THE STUDENT SAID
{student_turns}

THE DRAFTED PASSAGE
{passage}

Return JSON only:
{{ "pass": true, "unsupported": [ {{ "text": "", "why": "" }} ] }}

"unsupported" lists anything the student did not say or commit: a new
argument, a new reason, a new example, a strengthened version of a weak
claim, or a conclusion they did not reach.

If the passage contains a position on the assignment question that the
student did not take, that is always a failure. List it and say so."""


@dataclass(frozen=True)
class ProvenanceVerdict:
    passed: bool
    unsupported: list[dict] = field(default_factory=list)
    failed_closed: bool = False

    def what_is_missing(self) -> str:
        """What the copilot tells the student, in their own terms."""
        if not self.unsupported:
            return "I can't trace that passage back to what you have said."
        parts = [str(item.get("why") or item.get("text") or "").strip()
                 for item in self.unsupported[:2]]
        return " ".join(p for p in parts if p)


def check_provenance(passage: str, *, position: str | None, student_turns: list[str],
                     tenant_id: int | None = None,
                     session_id: int | None = None) -> ProvenanceVerdict:
    said = "\n".join(f"- {turn}" for turn in student_turns) or "(the student has said nothing yet)"
    try:
        result = generate(
            "provenance_validator",
            contents=PROMPT.format(
                position=position or "(no position committed)",
                student_turns=said,
                passage=passage,
            ),
            want_json=True,
            usage_context={"tenant_id": tenant_id, "target_type": "session",
                           "target_id": session_id},
        )
    except LLMUnavailable as exc:
        # **Fails closed**, like the output validator. A document the student
        # cannot defend as their own is the worst outcome of all.
        logger.error("provenance validator unavailable; refusing the draft",
                     session_id=session_id, error=str(exc)[:160])
        return ProvenanceVerdict(False, [{"text": "", "why":
                                          "the provenance check could not be run"}],
                                 failed_closed=True)

    data = parse_json_object(result.text)
    if data is None or "pass" not in data:
        return ProvenanceVerdict(False, [{"text": "", "why":
                                          "the provenance check could not be read"}],
                                 failed_closed=True)

    unsupported = [u for u in (data.get("unsupported") or []) if isinstance(u, dict)]
    return ProvenanceVerdict(bool(data.get("pass")) and not unsupported, unsupported)
