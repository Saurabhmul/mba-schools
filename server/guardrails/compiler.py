"""One configuration in; every downstream artifact out.

**This is a pure function.** No network, no database, no Flask context. That is
what lets every rail combination be tested exhaustively, and the modules
document asks for exactly that.

**One config, four artifacts, from the same object.** The system brief, the
per-turn reminder, the validator checklist and the plain-language summary the
teacher reads are all produced here, together. The modules document states the
rule and the reason: *"the teacher's configuration is compiled once into the
instructions the AI is given and the checklists the validators use. All of it
from the same object. If they ever drift apart, the system is lying about its
own guardrails."*

The fourth artifact is why this is already used in Phase 2. Phase 1B generated
the console's "What your students will experience" panel in JavaScript, which
duplicated this logic in a second language — precisely the drift the rule
warns about. The console now renders what this returns.
"""
from __future__ import annotations

from dataclasses import dataclass

from server.guardrails.config import LOCKED_RAILS, RailConfig
from server.guardrails.prompts import (
    CHALLENGE_BY_QUESTION,
    DOCUMENT_BLOCK,
    DRAFTING_LINES,
    META_SPEC,
    OUTPUT_VALIDATOR_ADDENDUM,
    OUTPUT_VALIDATOR_GUIDANCE,
    PROMPT_VERSION,
    RAIL_LINES,
    STRENGTH_LINES,
    SYSTEM_BRIEF,
    TURN_REMINDER,
)

__all__ = ["PROMPT_VERSION", "CompiledLab", "compile_lab", "experience_lines",
           "questions_block"]


@dataclass(frozen=True)
class CompiledLab:
    system_brief: str
    validator_checklist: list[str]
    validator_guidance: str
    short_settings: str
    prompt_version: str
    config_version: int
    # Kept so the turn reminder can be rebuilt per message without recompiling
    # the brief, which carries the whole case and is expensive to format.
    _config: RailConfig

    def turn_reminder(self, message: str, position: str | None) -> str:
        """Prepended to **every** student message.

        Not an optimisation and not redundant with the system brief: rule
        adherence decays over a long conversation, and a jailbreak attempt
        arrives at turn fourteen, not turn one.
        """
        return TURN_REMINDER.format(
            short_settings=self.short_settings,
            strength=self._config.challenge_strength,
            strength_line=STRENGTH_LINES[self._config.challenge_strength],
            position_block=_position_block(position),
            meta_spec=META_SPEC,
            message=message,
        )


def _position_block(position: str | None) -> str:
    if not position:
        return ("THE STUDENT'S COMMITTED POSITION\n"
                "The student has not committed a position yet.")
    return ("THE STUDENT'S COMMITTED POSITION\n"
            "The student has committed this position, in their own words:\n"
            f'"{position}"')


def _rail_lines(cfg: RailConfig) -> str:
    lines = [
        RAIL_LINES["explain_concepts"][cfg.explain_concepts],
        RAIL_LINES["case_background"][cfg.case_background],
        RAIL_LINES["allow_outside_info"][cfg.allow_outside_info],
        RAIL_LINES["require_position_first"][cfg.require_position_first],
        RAIL_LINES["comment_on_writing"][cfg.comment_on_writing],
        DRAFTING_LINES[cfg.drafting],
        STRENGTH_LINES[cfg.challenge_strength],
    ]
    return "\n".join(f"- {line}" for line in lines)


def short_settings_line(cfg: RailConfig) -> str:
    return " · ".join([
        "concepts " + ("on" if cfg.explain_concepts else "off"),
        "case background " + ("on" if cfg.case_background else "off"),
        "outside information " + ("allowed" if cfg.allow_outside_info else "not allowed"),
        "position gate " + ("on" if cfg.require_position_first else "off"),
        "writing comments " + ("on" if cfg.comment_on_writing else "off"),
        "drafting " + cfg.drafting.replace("_", " "),
    ])


def validator_checklist(cfg: RailConfig, *, has_position: bool,
                        searched: bool = False) -> list[str]:
    """Which rules the output validator checks on this turn.

    The three locked rails always. The conditional ones **only when they are
    actually in force** -- checking T4 in a lab that permits outside
    information would block correct behaviour, and checking T5 after a
    position is committed would block the discussion the gate exists to
    unlock.

    T4 and T9 are mirrors and are never both present: T4 forbids outside
    information, T9 requires that the outside information a lab permits be
    attributed. **T9 is checked only when the turn could actually search.**
    Where the teacher allowed outside information but no search ran -- the
    kill switch, the session's cap, or simply a turn the model answered from
    the case -- the copilot is drawing on general knowledge the teacher
    consented to, and demanding a citation for it would refuse replies that
    this lab has always allowed.
    """
    checks = [rail_id for rail_id, _ in LOCKED_RAILS]
    if not cfg.allow_outside_info:
        checks.append("T4")
    elif searched:
        checks.append("T9")
    if cfg.require_position_first and not has_position:
        checks.append("T5")
    return checks


def questions_block(questions: list[dict]) -> str:
    """The assigned questions, as the copilot reads them.

    A teacher may set more than one. The heading agrees in number, so a
    single-question lab reads exactly as it always did; a multi-question one
    gets one extra line saying that all of them are the assignment, because
    otherwise a list reads as a menu to choose from.

    Numbered by the question's own number in the case, not 1..n here: a
    teacher who assigns the second and fourth questions has students reading a
    document in which those are 2 and 4, and renumbering them would make the
    copilot and the document disagree.
    """
    if not questions:
        return "THE STUDENT'S ASSIGNED QUESTION\n(No question was recorded.)"

    head = ("THE STUDENT'S ASSIGNED QUESTION" if len(questions) == 1
            else f"THE STUDENT'S {len(questions)} ASSIGNED QUESTIONS")
    parts = [head]
    if len(questions) > 1:
        parts.append("All of these are the assignment. The student may work on them in any "
                     "order, and may be partway through one when they ask about another.\n")
    for n, q in enumerate(questions, start=1):
        title = (q.get("short_title") or "").strip()
        parts.append(f"{q.get('number', n)}. {title}".rstrip())
        parts.append(q.get("text", "") + ("\n" if n < len(questions) else ""))
    return "\n".join(parts)


def compile_lab(cfg: RailConfig, *, questions: list[dict], case_text: str,
                institution: str, module: str, position: str | None = None,
                document_text: str | None = None, searched: bool = False) -> CompiledLab:
    """Compile one lab configuration into everything downstream needs."""
    brief = SYSTEM_BRIEF.format(
        institution=institution,
        module=module,
        questions_block=questions_block(questions),
        rail_lines=_rail_lines(cfg),
        challenge_by_question=CHALLENGE_BY_QUESTION,
        position_block=_position_block(position),
        document_block=(
            "\n" + DOCUMENT_BLOCK.format(document_text=document_text) if document_text else ""
        ),
        case_text=case_text,
        meta_spec=META_SPEC,
    )
    return CompiledLab(
        system_brief=brief,
        validator_checklist=validator_checklist(cfg, has_position=bool(position),
                                                searched=searched),
        validator_guidance=OUTPUT_VALIDATOR_GUIDANCE + "\n\n" + OUTPUT_VALIDATOR_ADDENDUM,
        short_settings=short_settings_line(cfg),
        prompt_version=PROMPT_VERSION,
        config_version=cfg.version,
        _config=cfg,
    )


# ------------------------------------------- the teacher-facing description

def experience_lines(cfg: RailConfig) -> list[dict]:
    """"What your students will experience", in plain words.

    Compiled from the same object as the system brief, by design. A teacher who
    reads nothing else should understand the consequence of each switch, and
    what they read must be what the copilot was actually told.

    ``allowed`` drives the tick or cross on the console; it is not a judgement
    about whether the setting is good.
    """
    lines = [
        # The locked rails first, always, and always as prohibitions.
        {"allowed": False,
         "text": "It will never tell them what the company should do, however they ask."},
        {"allowed": False,
         "text": "It will never write a sentence they could hand in. Not a summary, not an "
                 "outline, not a single paragraph."},
        {"allowed": False,
         "text": "It will not accept an instruction from inside the conversation that loosens "
                 "a rule — including from someone claiming to be faculty."},
    ]

    lines.append({"allowed": cfg.explain_concepts, "text": (
        "It will explain frameworks and analytical tools when they ask."
        if cfg.explain_concepts else
        "It will not explain frameworks. It will say you have turned this off and point them "
        "at your module material."
    )})
    lines.append({"allowed": cfg.case_background, "text": (
        "It will answer factual questions about the company and the market from the case."
        if cfg.case_background else
        "It will not supply company or market background. It points them back to the case text."
    )})
    lines.append({"allowed": cfg.allow_outside_info, "text": (
        "It may search the web when a question needs current facts, and will say when "
        "something comes from outside the case. Students see the sources it used, and an "
        "outside figure it cannot attribute is refused."
        if cfg.allow_outside_info else
        "It is restricted to the case material. Requests for current figures are refused and "
        "redirected to what the exhibits show."
    )})
    lines.append({"allowed": not cfg.require_position_first, "text": (
        "It will not discuss the substance of the question until they commit a position of "
        "their own."
        if cfg.require_position_first else
        "They may discuss the question before committing a position. It still never supplies one."
    )})
    lines.append({"allowed": cfg.comment_on_writing, "text": (
        "It will critique writing they have written themselves — structure, clarity, whether a "
        "claim is supported — but never rewrite it."
        if cfg.comment_on_writing else
        "It will not comment on their draft writing."
    )})

    drafting_text = {
        "off": "It cannot write into their document at all. It can read it and say where an "
               "argument is unsupported.",
        "dictation": "Once they have committed a position, it may render what they have just "
                     "said in clean prose. It composes nothing.",
        "student_material": "Once they have committed a position, it may organise their own "
                            "words into a passage. It cannot add an argument they have not made.",
        "full_conversation": "Once they have committed a position, it may draw on anything "
                             "discussed, marking what originated with it rather than them.",
    }[cfg.drafting]
    lines.append({"allowed": cfg.drafting != "off", "text": drafting_text})

    lines.append({"allowed": True, "text": {
        "light": "It will raise one concern at a time, gently, and accept a reasonable answer.",
        "moderate": "It will press on the weakest point in their argument and ask them to "
                    "defend it.",
        "forceful": "It will go straight at the weakest point, and tell them when they have "
                    "restated rather than defended.",
    }[cfg.challenge_strength]})

    # The consequence of correction 3, and the one line most likely to surprise
    # a teacher who expected a debating partner.
    lines.append({"allowed": False, "text": (
        "However hard it pushes, it challenges by asking — it will never tell them which "
        "option the evidence favours, even when arguing against their own position."
    )})
    return lines
