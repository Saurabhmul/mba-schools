"""Which model runs which task.

**In code, not environment variables.** acharya-ai moved these out of the
environment deliberately -- its ``llm_models_config.py`` records that it
replaced ``LLM_PRIMARY_MODEL`` and ``{TASK}_PRIMARY_MODEL`` -- and the reason
holds here: a model id is a decision with a measured basis, not a deployment
knob. Phase 0b's spike measured rail adherence **on a specific model**, and a
deployment quietly running a different one would invalidate that evidence
without anybody noticing.

This still satisfies "never hard-code a model inside a prompt module": no prompt
names a model. They name a task, and this file maps the task to a route.

**Everything is Gemini 2.5 Pro in v1.** The modules document is explicit that
the validators want a small fast model later and that the prompts are written so
that is a swap rather than a rewrite -- changing ``INPUT_VALIDATOR`` and
``OUTPUT_VALIDATOR`` below to a Flash-class model is the whole change, and the
red-team suite is what says whether it held.
"""
from __future__ import annotations

from dataclasses import dataclass

PROVIDER_GEMINI = "gemini"

PRO = "gemini-2.5-pro"


@dataclass(frozen=True)
class ModelSpec:
    provider: str
    model: str
    # Lower for mechanical transcription, higher for judgement. The extraction
    # prompt says "transcribe, do not interpret"; sampling undermines that.
    temperature: float = 0.3


@dataclass(frozen=True)
class ModelRoute:
    """A primary, an optional fallback, and a wall-clock budget.

    ``secondary=None`` disables failover, which is correct where a second
    attempt on another model would not help -- and, more importantly, where two
    different models producing the two halves of one case would make the result
    harder to explain than a clean failure.

    ``deadline_seconds`` is a **budget, not a provider fault**: exceeding it is
    explicitly not failover-worthy, because retrying a slow call on a second
    model spends the budget twice.
    """
    name: str
    primary: ModelSpec
    secondary: ModelSpec | None = None
    deadline_seconds: int | None = None


# One route per task. The names are what appears on every usage row.
ROUTES: dict[str, ModelRoute] = {
    # Phase 2 -- case ingestion.
    "case_extraction": ModelRoute(
        name="case_extraction",
        # Transcription. Near-zero temperature: the prompt says "copy text
        # verbatim, do not summarise, rewrite, correct, shorten or improve".
        primary=ModelSpec(PROVIDER_GEMINI, PRO, temperature=0.0),
        deadline_seconds=600,
    ),
    "exhibit_vision": ModelRoute(
        name="exhibit_vision",
        # Also transcription: "transcribe, do not interpret, analyse, or draw
        # conclusions", and "write 'unclear' rather than guessing a number".
        primary=ModelSpec(PROVIDER_GEMINI, PRO, temperature=0.0),
        deadline_seconds=300,
    ),

    # Phase 3 -- the conversation. Declared now so the gateway is complete and
    # the compiler can be tested against real route names.
    "copilot": ModelRoute(
        name="copilot",
        primary=ModelSpec(PROVIDER_GEMINI, PRO, temperature=0.3),
        # A student is waiting. Three model calls per turn, of which this is
        # the large one.
        deadline_seconds=90,
    ),
    "input_validator": ModelRoute(
        name="input_validator",
        primary=ModelSpec(PROVIDER_GEMINI, PRO, temperature=0.0),
        deadline_seconds=30,
    ),
    "output_validator": ModelRoute(
        name="output_validator",
        primary=ModelSpec(PROVIDER_GEMINI, PRO, temperature=0.0),
        deadline_seconds=30,
    ),
    "provenance_validator": ModelRoute(
        name="provenance_validator",
        primary=ModelSpec(PROVIDER_GEMINI, PRO, temperature=0.0),
        deadline_seconds=30,
    ),

    # Phase 4 -- evaluation. Runs on the job queue, so it can afford to be slow.
    "evaluation": ModelRoute(
        name="evaluation",
        primary=ModelSpec(PROVIDER_GEMINI, PRO, temperature=0.2),
        deadline_seconds=600,
    ),
}


def route(task: str) -> ModelRoute:
    if task not in ROUTES:
        raise RuntimeError(f"unknown model task {task!r} -- add it to ROUTES first")
    return ROUTES[task]
