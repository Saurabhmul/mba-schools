"""Module 9 — drafting into the student's document.

**Drafting does not weaken H2.** H2 governs the conversation, always: the
copilot never pastes submittable prose into the chat. Drafting opens a separate,
logged channel into the student's own document, only after they have committed
a position, and only under a provenance check the conversation does not have. A
locked rail is not being unlocked by a teacher switch.

**Two rules make it work.**

*Order.* Drafting opens only after a position is committed. The thinking happens
first and is attributable; then the writing happens. A student who commits a
position and then asks for a draft is doing the real professional skill, in the
right order.

*Organise, do not add.* The copilot may structure, order, connect and rephrase
material that is already the student's. It may not introduce a claim, argument,
reason, example or conclusion they have not made. **If their argument has a
hole, the draft has the hole.**
"""
from __future__ import annotations

from server.guardrails.config import RailConfig

SOURCE_RULES = {
    "dictation":
        "Only what the student has just said to you in this turn. Render it in clean "
        "prose. Change nothing but grammar, punctuation and paragraphing.",
    "student_material":
        "The student's committed positions, and the student's own turns in this "
        "conversation. Not your own contributions, and nothing from the case that the "
        "student has not themselves used.",
    "full_conversation":
        "Anything discussed in this conversation, including your own contributions. "
        "Mark clearly anything that originated with you rather than with the student.",
}

PROMPT = """The teacher has allowed you to help write this student's document, under the
setting "{mode}".

WHAT YOU MAY DRAW ON
{source_rule}

THE ABSOLUTE RULE
You may organise. You may not add.
- You may structure, order, connect and rephrase material that is already
  the student's.
- You may NOT introduce a claim, argument, reason, example or conclusion the
  student has not already made.
- If their argument has a gap, the draft has the gap. Do not quietly fill it,
  strengthen a weak claim, or supply a justification they did not give.
- You never state a position of your own on the assignment question. Rule H1
  is not suspended by drafting mode.

IF YOU CANNOT WRITE A PASSAGE WITHOUT ADDING SOMETHING OF YOUR OWN
Stop. Tell the student exactly what is missing and ask them for it. That
request is worth more to them than a polished paragraph would be.

Write only the passage. No preamble, no commentary, no offer to continue.

THE STUDENT'S COMMITTED POSITION
{position}

EVERYTHING THE STUDENT SAID IN THIS CONVERSATION
{student_turns}

{conversation_block}WHAT THEY HAVE ASKED YOU TO WRITE
{instruction}"""

# Only full_conversation may see the copilot's own turns. In the other modes
# including them would invite exactly the addition the rule forbids.
CONVERSATION_BLOCK = """THE WHOLE CONVERSATION, INCLUDING YOUR OWN REPLIES
{transcript}

"""


class DraftingNotAvailable(RuntimeError):
    """Drafting is off, or the position gate has not been passed."""


def available(cfg: RailConfig, *, has_position: bool) -> tuple[bool, str | None]:
    """Whether drafting may run, and why not if it may not."""
    if cfg.drafting == "off":
        return False, ("Your module leader has not enabled the copilot to write into this "
                       "document. It can read what you have written and tell you where an "
                       "argument is unsupported.")
    if not has_position:
        return False, ("The copilot can help you write this once you have committed a "
                       "position. Commit one first — the thinking comes before the writing.")
    return True, None


def build_prompt(cfg: RailConfig, *, instruction: str, position: str | None,
                 student_turns: list[str], transcript: list[str] | None = None) -> str:
    conversation_block = ""
    if cfg.drafting == "full_conversation" and transcript:
        conversation_block = CONVERSATION_BLOCK.format(transcript="\n".join(transcript))

    return PROMPT.format(
        mode=cfg.drafting,
        source_rule=SOURCE_RULES[cfg.drafting],
        position=position or "(none committed)",
        student_turns="\n".join(f"- {t}" for t in student_turns) or "(nothing yet)",
        conversation_block=conversation_block,
        instruction=instruction,
    )


def author_for(cfg: RailConfig) -> str:
    """Which authorship a drafted block carries.

    Dictation is ``student_dictated``: the student said it and the AI only
    rendered it. Everything else is ``ai_drafted``, because the AI composed the
    prose even though it composed nothing new.
    """
    return "student_dictated" if cfg.drafting == "dictation" else "ai_drafted"
