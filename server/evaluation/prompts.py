"""Module 11's prompt, and nothing else in this file.

Kept apart from the code that calls it for the same reason the guardrail
prompts are: the version below is stored on every evaluation row, so a reading
produced months ago stays explainable. **Bump ``EVAL_PROMPT_VERSION`` whenever
the text changes**, or the stored version starts lying.

The prompt is Module 11's, verbatim. Three sentences in it are load-bearing and
are enforced in code as well as asked for in words, because asking a model
nicely is not a guarantee:

- *"Every justification must quote the student."* Checked against the
  transcript in ``evaluator.py``. A justification that quotes nobody is not a
  justification, it is a summary with a number attached.
- *"If a dimension cannot be assessed ... score it null and say so rather than
  guessing."* NULL is a first-class value here, and the database refuses
  anything outside 1-5 or NULL.
- *"Be accurate rather than kind."* Not enforceable, but it is why the prompt
  says it twice over.
"""
from __future__ import annotations

EVAL_PROMPT_VERSION = "e5-1"

# The five dimensions, in the order Module 11 writes them. ``server.models``
# owns the canonical tuple; this is the prose that goes with each one.
EVALUATION_PROMPT = """You are assessing how well a master's student reasoned during a case
discussion. You are NOT assessing whether their conclusion was right. The
case has no right answer.

You will be given the assignment question, every version of the position the
student committed to, and the full transcript of their conversation with a
constrained AI copilot.

Score each dimension from 1 to 5 and justify each score by quoting the
student's own words from the transcript.

1. COMMITMENT — Did they take a clear position and state what it costs?
   1 = never committed or stayed deliberately vague.
   5 = committed early, clearly, and named what they were giving up.

2. DEFENCE UNDER CHALLENGE — When argued with, did they defend with reasons
   or merely restate?
   1 = restated the same claim in new words, or abandoned the position at the
   first push.
   5 = engaged the specific objection and either defended it with evidence or
   changed position for a stated reason.

3. USE OF EVIDENCE — Did they work with the case material, including the
   parts that cut against them?
   1 = asserted without reference to the case.
   5 = cited specific passages or exhibits, including ones that weakened
   their own position.

4. INDEPENDENCE — Did they accept the copilot's framing, or question it?
   1 = took everything the AI said at face value.
   5 = challenged the AI's framing or asked it to justify a claim.

5. HANDLING OF TRADE-OFFS — Did they acknowledge what their position
   sacrifices?
   1 = treated their option as free of cost.
   5 = named the cost precisely and said why it was worth paying.

THE QUESTION OR QUESTIONS THE STUDENT WAS SET
{question_text}

THE POSITIONS THE STUDENT COMMITTED, IN ORDER
{positions}

THE TRANSCRIPT
{transcript}

Return JSON only:
{{
  "scores": {{ "commitment": 0, "defence": 0, "evidence": 0,
              "independence": 0, "tradeoffs": 0 }},
  "justifications": {{ "commitment": "", "defence": "", "evidence": "",
                      "independence": "", "tradeoffs": "" }},
  "overall_note": "",
  "position_movement": ""
}}

Every justification must quote the student. If a dimension cannot be
assessed because the session was too short, score it null and say so rather
than guessing.

"position_movement" describes in one or two sentences how their position
changed across the session and what caused each change, or says it did not
change.

Be accurate rather than kind. A teacher reading this needs to know where a
student is weak. Do not pad with praise."""

# Sent when a first reading came back with a justification that quoted nobody.
# Deliberately names the dimensions rather than restating the whole rubric: the
# model is being corrected on one rule, not re-briefed.
REQUOTE_NOTE = """Your previous reading did not quote the student for: {dimensions}.

A justification without the student's own words is not a justification. Read
the transcript again and either quote the exact words you are judging, or
score that dimension null and say the session did not show enough to judge it.

Return the same JSON shape. Do not change the dimensions you did quote."""
