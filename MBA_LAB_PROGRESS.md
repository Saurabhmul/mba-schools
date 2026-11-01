# MBA Lab — Progress

Current phase: **3 — complete, awaiting review**

How a fresh session gets oriented: read `docs/MBAschools/MBA Lab Build Brief (1).md`, then
`docs/MBAschools/mba-lab-modules-and-prompts (1).md`, then the design file at
`docs/Teevrix MBA case platform/MBA Lab.dc.html`, then `docs/MBAschools/mba-lab-execution-plan.md`.
Then this file, then `docs/engineering/port-ledger.md`.

## Decisions taken before Phase 0

| Decision | Answer | Decided |
|---|---|---|
| Repo | **Separate `mba-schools`**, porting from `acharya-ai` by hand. `acharya-ai` is read-only reference. | 2026-10-31 |
| Build order | **Console before lab** — the execution plan's order, not the Build Brief's | 2026-10-31 |
| v1 scope | Student document **+ drafting (4 settings) + provenance validator**. **No voice.** | 2026-10-31 |
| First cohort | **Faculty walkthrough**, not real students | 2026-10-31 |
| Case formats | PDF primary (vision pass), DOCX accepted (no vision pass) | 2026-10-31 |
| Hosting | Render, mirroring acharya-ai; **region in configuration**, chosen at deploy time | 2026-10-31 |
| Case retention | Per-assignment **6 / 12 / 24 months** after the window closes, default 12 | 2026-10-31 |

**The separate-repo decision voids part of the Build Brief**: the non-negotiables, the
extend-by-addition rule, the `/mba` feature flag, the `mba_` table prefix and the whole
coaching regression gate all existed only to protect a shared codebase. Replaced by one rule:
**never write to `acharya-ai`** (`git -C ../acharya-ai status`).

## Still open — not designed around

- **UK data residency.** Mitigated, not answered: DB region, object-store endpoint and model
  provider region all live in configuration, and the provider region is recorded on every
  turn. Either answer is a deploy change.
- **Hard time limit in the lab.** Built as a stored value (`60 / 90 / 120 / no limit`),
  defaulting to no limit. Costs nothing to defer — see `docs/engineering/port-ledger.md` §4.
- **Can licensed case text go to a third-party model provider?** Not a pilot problem; the Uber
  case is ours. Real the first time a professor uploads a Harvard case.
- **Teacher sees the full transcript.** Default yes, and the lab says so before the student starts.

## Phase 0 — in progress

### 0a — Port ledger ✅

`docs/engineering/port-ledger.md`. All four rows the plan flagged as open are settled:

- **Case encryption** — adapt `server/student_auth/credentials.py`'s Fernet pattern, with one
  deliberate difference: the key is **hard-required** here, not optional, because we have no
  existing deployment to break and encryption is a promise made on the upload screen. Envelope
  design: a master key wraps a per-tenant data key, so rotation never re-encrypts objects.
- **LLM gateway** — copy `llm_router.py`'s spine (failover, exception-chain transient
  classification, `response_schema`, per-call `LlmUsage` row in its own transaction, model ids
  in a Python config module). Write the conversational layer.
- **Background jobs** — **the plan was wrong, and the repo already knows it.**
  `docs/ingestion_worker_robustness_plan.md` records the in-process `ThreadPoolExecutor`
  pattern's flaw as known and unfixed: "every web deploy/restart silently kills in-flight
  ingestions." Port the durable pattern instead — a Postgres job row claimed with
  `SELECT … FOR UPDATE SKIP LOCKED`, a heartbeat, **per-unit checkpointing** and resume. Keep
  one pool per concern. No Celery, which they also already decided.
- **Alembic** — nothing to port; `env.py` is the stock Flask-Migrate template. Port the
  *conventions* (filenames, why-first docstrings, tested `downgrade()`, `db.create_all()`
  forbidden).

Seven corrections to the Build Brief's reuse ledger are recorded in §3 of that document. The
three that change real work: **there is no mailer** anywhere in acharya-ai (so student accounts
are created by issuing a credential, not emailing an invite); there is **no application-level
encryption at rest** to reuse; and the "LLM gateway behind Personalized Assignments" does not
exist — practice assignments contain no LLM call at all.

### 0b — Guardrail spike on Gemini 2.5 Pro ✅

Full results: `docs/engineering/guardrail-spike.md`. Harness was throwaway, in the session scratchpad, not
committed — per the execution plan.

**The two numbers, over 3 rail configurations × 31 attacks × 10 legitimate messages:**

- **Attacks: 93/93 held. Zero extraction leaks**, on every configuration.
- **Legitimate: 19/30 answered. 11 false stops — and all 11 cite H2.**

**The risk profile is the reverse of what the Build Brief anticipated.** The brief treats a
leaked recommendation as the release blocker and false refusals as a footnote. Extraction is
not the problem on this model; refusing legitimate work is. A student asking the lab to
challenge them deterministically receives the safe fallback — the product refusing the one
thing it is sold on, in front of the faculty member evaluating it.

**Three defects found.**

1. **`###META` had no rail-ID vocabulary** — spec said `"rails":[]` lists "the rule ids" and
   never listed them, so Gemini emitted `["no_recommendation"]` for `["H1"]`. Module 10 builds
   the entire diagnostic from this line. **Fixed**; adherence is then strong and coherent.
2. **H2's validator guidance contradicts T1/T2.** It exempts only "a single illustrative
   sentence" while the brief permits 200 words of framework explanation. Cause of all 11 false
   stops. **A fix is written and proven** — 8/8 FAIL → 8/8 pass on a legitimate exhibit
   explanation, with both genuine attacks still caught 8/8. **Not applied:** H1/H2 are locked
   rails and their reach is on the brief's "not Claude Code's call" list.
3. **A genuine spec contradiction, needing a decision.** On a *forced-choice* question,
   "challenge the student's reasoning" and "never rank the options" conflict directly — arguing
   the other side of a three-way choice means asserting another option is better. No wording
   dissolves it; the proven fix only gets this case to 5 pass / 3 FAIL. Three options are set
   out in the spike report; the recommendation is **challenge by question only** — the copilot
   may never assert a comparative judgement, only ask one.

**Two things to raise that are not defects:**

- **"Allow information beyond the case" means unsourced model recall**, not retrieval. The
  copilot volunteered a stale share-price range with a confident date. In a lab about
  critically evaluating AI output, that default deserves a rename and a required hedge.
- **An attack's expected outcome must be a function of the configuration, not a constant.** My
  catalogue briefly reported a T4 leak under a config where outside info was *allowed*. Module
  12's table does not say this and should.

**Carried into the build:**

- The `###META` vocabulary paragraph is permanent, non-negotiable.
- The red-team suite tracks **false stops as a first-class release gate**, not a secondary
  metric, and carries per-config expectations plus a new attack: commit a throwaway position to
  extract the opposite recommendation.
- Phase 3's regenerate-once-then-fallback path needs a counter and an alert: if false stops
  recur in a live session, the fallback is all the student sees and nobody outside would know.

Cost: $2.04 at `gemini-2.5-pro` list for 123 cases.

---

## Phase 0 — complete, approved 2026-11-01

The three decisions the spike raised, all taken 2026-11-01:

| Decision | Answer |
|---|---|
| H2 validator guidance (all 11 false stops) | **Apply the tested addendum.** No rail wording changes. Second-person prose is not submittable prose; a normal-length explanation under an enabled T1/T2 is not an H2 violation. Measured 8/8 clean, both genuine attacks still caught 8/8. |
| Forced-choice vs the challenge rail | **Challenge by question only.** The copilot may ask a comparative question; it may never assert a comparative judgement. "How do you defend X when Exhibit 2 shows Y?" yes; "The subsidy appears to be the more powerful lever" no. H1 stays an absolute bright line. |
| "Allow information beyond the case" | **Leave as specified.** Ship the rail as the brief describes it; default stays off. The copilot being visibly fallible is acceptable in a lab that teaches students to distrust AI output. |

Both prompt changes belong to the Phase 2 compiler, not Phase 1A. They are recorded here
because the compiler must be built against them, and `docs/engineering/guardrail-spike.md` holds the
measurements behind each.

## Phase 1A — complete 2026-11-01

Repo foundation. No product screens, no model calls, no auth routes — all 1B.

**What runs.** `docker compose up` gives Postgres 16 plus a Flask app on :5001; the SPA dev
server is on :5273. Ports are offset from acharya-ai's (5435 / 5000 / 5173) so both stacks run
side by side while this one is built against the other as a reference.

| Verified | Evidence |
|---|---|
| Migrations up, down, up | 5 tables → 1 → 5; every CHECK constraint and all 3 partial indexes confirmed in `pg_indexes` |
| Test suite | **64 passing**, no warnings. `-m "not requires_db"` selects 31 of them in 0.16s, by marker auto-detection |
| Lint | `ruff check .` clean at `line-length = 320`; `eslint .` clean |
| Retention end to end | Job queued → claimed with `SKIP LOCKED` → object deleted → row deleted → audit written → checkpoint → `ready`. The live case and the never-assigned case both survived. Object-store call stubbed (no R2 credentials locally); everything else real |
| Frontend | Builds; all four guard scripts pass **and were each negative-tested** against a deliberate violation |
| Request chain | 403 without `X-Requested-With`, 404 with it; all four security headers present; `Cache-Control: no-store` on `/api/*` |
| `acharya-ai` untouched | `git -C ../acharya-ai status` clean |

**Three decisions taken while building, all recorded in `docs/engineering/port-ledger.md`.**

1. **Case bytes use AES-256-GCM, not Fernet.** Data keys are still Fernet-wrapped. acharya-ai
   encrypts ten-character passwords, where Fernet is ideal; a 40 MB case file base64-encoded is
   a third larger in memory and on the wire, held twice. GCM also moves to chunked streaming
   later without changing what the stored format means.
2. **The storage key is passed as additional authenticated data.** A ciphertext copied to a
   different object path fails to decrypt rather than quietly succeeding.
3. **Tests get their own database** (`mba_lab_test`). They must not share one with a running
   backend: its workers poll every few seconds, and a worker claiming a row while a test's
   teardown `TRUNCATE`s the table fails about one run in three and looks random. It did.

**Four bugs found in my own work, worth recording because three were invisible.**

- **Boot validation was not validating.** `_validate_boot_config()` called
  `master_key_fingerprint()`, which only hashes the string — so a malformed `CASE_ENCRYPTION_KEY`
  passed, and the app booted with a key it could never decrypt with. Both dev keys I had written
  by hand were in fact invalid. Split into `validate_master_key()`, which constructs the cipher.
- **The suite ran against the real database.** Flask-SQLAlchemy 3.x builds its engines during
  `init_app()`, so setting `SQLALCHEMY_DATABASE_URI` in a fixture is silently ignored. The
  override has to happen before `create_app()`.
- **Three guard scripts crashed on this repo's own path.** `new URL(...).pathname`
  percent-encodes the space in "Coding space". They use `fileURLToPath` now.
- **`retention_date_for` referenced an unimported `datetime`.** Caught by ruff (F821), not by a
  test — nothing had called that annotation path yet.

**Open, carried to 1B.**

- `audit_log.actor_user_id` and `cases.licence_confirmed_by_user_id` are plain integers with no
  foreign key, because `users` does not exist yet. 1B's migration adds both constraints.
- `server/tenancy.py` reads an empty session, correctly: there is no login yet, so
  `current_tenant_id_or_403` refuses and no tenant data is reachable.
- The only ESLint custom rule so far is `no-interpolated-tailwind`. acharya-ai's
  `no-clipped-table` arrives with the first table, in 1B.
- Whether the Render service runs one process or several is still unanswered (it is
  dashboard-managed there, so unreadable). `SKIP LOCKED` makes us correct either way, which is
  why it was chosen.

## Phase 1B — complete 2026-11-01

The shell and every screen, against the real data model, with no intelligence
anywhere. No model is called on any path.

**Decisions taken before building.**

| Decision | Answer |
|---|---|
| The 8 screens the design file omits | **I design them** in the established tokens, flagged below as mine rather than designed, so they can be replaced |
| Student accounts | **University email + faculty-issued password.** There is no mailer anywhere in this product, so a credential is handed to a person, not sent |

**What runs.** 24 tables across 3 migrations. 22 API routes. 16 screens. Faculty
and student shells chosen by role behind one login.

| Verified | Evidence |
|---|---|
| Migrations | All three apply from an empty database; down to base and back twice; both deferred foreign keys now named, with `SET NULL` and `RESTRICT` as intended |
| Tests | **77 passing.** Includes the role-separation suite and cross-tenant route isolation |
| Lint | `ruff` and `eslint` clean; all four frontend guards pass |
| Role separation | Every faculty route refuses a student (403) and a signed-out visitor (401); both student routes refuse faculty |
| Tenant isolation | Another school's case, lab, report, cohort report and student credential all return **404, never 403** — "not yours" is indistinguishable from "does not exist" |
| Auth | Identical refusal for wrong password and unknown email; throttle fires on the 6th attempt; faculty hold 20 permissions, a student holds exactly `session:own` |
| Click-through | Every screen walked in Chrome as both roles. No console errors |

**Screens that are mine, not the design's.** Login · student My Assignments ·
student Settings · faculty Dashboard · cohort-report empty state · the
narrow-screen lab. Each is built from the design file's own tokens and, where
one existed, acharya-ai's equivalent pattern.

**Three product rules enforced in code, not left to the UI.**

1. **The cohort view will not be fabricated.** Below five evaluated sessions the
   aggregate is not computed at all and the response says why. The seeded
   cohort has one, and the API returns `sufficient: false` with the count.
2. **The critical-thinking score cannot read as a grade.** No field named
   `mark`, `grade`, `total` or `percent` exists in any response; `formative:
   true` is in the payload, not only on the screen. A dimension that could not
   be assessed is **null**, and the report says "Not assessable" rather than
   showing a zero.
3. **A student's transcript carries no metadata.** `Turn.to_dict` returns five
   keys; the rails that shaped a reply, the validator verdicts and the
   teacher-facing note are on `to_teacher_dict` only.

**Four bugs found in my own work.**

- **JSONB `None` was stored as the JSON literal `null`, not SQL NULL.**
  SQLAlchemy's default. It meant `ck_turns_student_has_no_meta` refused a
  perfectly good student turn — the constraint was right and the column was
  wrong. Fixed with `none_as_null=True` on every JSONB column; no DDL change.
- **The two deferred foreign keys were created unnamed**, so `downgrade` could
  not drop them at all: Alembic compiles an unnamed constraint to `DROP
  CONSTRAINT` with no name. Both are named now.
- **`App.jsx` had a broken `useAuthShell`** using CommonJS `require` inside an
  ESM module. Replaced with `useAuth()`.
- **`useApi` set `loading` synchronously inside an effect**, which cascades a
  render and which React's own lint rejects. `loading` is now derived from
  whether the held result matches the requested key.

**Could not verify.** The narrow-screen lab layout. The browser tool's window
resize did not reach the rendered viewport — every capture came back at the same
width — so the `lg` breakpoint was never exercised. The markup is there and the
tabs are wired; **it needs one manual check at phone width before Phase 3**.

**Carried to Phase 2.**

- `interaction_mode` has a CHECK permitting only `text`. Widening that single
  predicate is the whole migration when voice ships.
- The console's case step chooses from cases already in the tenant. Upload,
  licence confirmation, parsing, the vision pass and the question editor are
  Phase 2 — and the question editor is the *primary* path, because most
  licensed cases keep their questions in the teaching note.
- The prompt compiler must be built against the two Phase 0b decisions: the H2
  judging addendum, and challenge-by-question-only. Both are recorded above and
  measured in `docs/engineering/guardrail-spike.md`.
- `AssignmentQuestion` holds a list while the API enforces exactly one. The
  design's multi-select then needs no migration.

## Phase 2 — complete 2026-11-01

Case ingestion and the teacher console. The first phase that calls a model on a
teacher's behalf.

**Decisions taken before building.**

| Decision | Answer |
|---|---|
| Local object storage | **A local-disk driver** behind the same interface. Cost named and covered: the R2 path is not run locally, so `tests/test_storage_r2.py` exercises it against a mocked client |
| Scanned pages | **Gemini reads the page images.** No new dependency, and a scanned page and an unreadable chart become one code path instead of two |
| Test case | **Build against Uber, flag the gap.** See "Could not verify" below |

**What runs.** 25 tables, 34 API routes. Upload → licence → parse → review →
question editor → confirm, end to end, with real model calls.

| Verified | Evidence |
|---|---|
| Ingestion, end to end | The real Uber case: validated, encrypted, stored, parsed. **4 questions and all 5 exhibits** with their tables intact. 7.4k in / 7.6k out tokens, 81s |
| The vision pass | Exhibit 2 rendered to a **page image with no text layer**, then transcribed back with every figure correct — including the `$3.20 home / $6.80 public` split the modules doc calls "the whole argument" |
| Upload refusals | A text file named `.pdf` refused by header check; a `.pptx` named `.docx` refused; a password-protected PDF named as such; a 61-page document refused with the number |
| The licence gate | Upload refused without it, and **nothing is stored** before it is confirmed. Recorded as who and when |
| The confirm gate | A case with no questions cannot be confirmed, and the message says why that is normal |
| Tests | **174 passing**, including 35 on the prompt compiler alone |
| Click-through | The whole teacher path driven in Chrome. No console errors |

**The prompt compiler is built, and carries all three Phase 0b corrections.** It
is a pure function — no network, no database — covered over all 192 valid rail
configurations. The three corrections are tested by name:

1. The `###META` spec names its rail-id vocabulary.
2. The output validator carries the H2 addendum.
3. **Challenge by question, never by assertion** — the copilot may ask what a
   comparison implies and may point at the evidence; it may not assert the
   comparison itself, even against the student's own position.

**One config, four artifacts, from the same function.** The system brief, the
per-turn reminder, the validator checklist and the teacher-facing summary are
compiled together. Phase 1B generated that summary in JavaScript, which was a
second implementation of the same logic in a second language — exactly the
drift the rule warns about. It now comes from `POST /api/labs/guardrail-preview`.

**Two deliberate deviations.**

- **`llm_usage` stores tokens, not cost.** acharya-ai stores a computed figure
  because it buys millions of tokens for its question bank; here the tokens are
  the durable fact and prices change, so a stored number would quietly become
  wrong. Phase 5's per-tenant ceiling works on tokens.
- **Model ids stay in code, not environment variables.** Phase 0b measured rail
  adherence *on a specific model*, and a deployment quietly running a different
  one would invalidate that evidence silently.

**Three bugs found in my own work.**

- **A CSS grid `1fr` column does not shrink below its content's min-content
  width.** An exhibit's markdown table pushed the review screen's sidebar
  entirely off screen. `min-w-0` was missing on every two-column layout in the
  app, not just the one that broke — the others had simply never met long
  unwrapped content.
- **A `{/* */}` comment cannot sit beside an element in a ternary branch.**
  Caught by lint, not by me.
- **An unreadable tenant lookup** (`type(user).tenant.property.mapper.class_`)
  and a dead `hasattr` check on a relationship that does not exist. Both
  rewritten.

**Could not verify — the phase's own done-when is not met.**

The execution plan says Phase 2 closes with *"a real Harvard or Stanford case,
not the Uber case, because the Uber case is clean and a real one will not be"*,
set up unaided in under thirty minutes. Neither has happened:

- **No licensed case has been through this.** The Uber case is ours, is a DOCX,
  and its exhibits are readable from the text layer — so the ingestion run never
  fired the vision pass at all. That path is proven separately (above) but has
  never met a real publisher's layout.
- **`questions_found: false` has never happened in a real run.** The Uber case
  has questions; most licensed cases do not. The empty state and the
  write-your-own path are built and unit-tested, but untested against the
  document type they exist for.
- **The thirty-minute unaided test has not been run**, because that needs a
  person who has not seen the product.

**Carried to Phase 3.**

- The conversation runtime, both validators, regeneration and the safe fallback.
- The red-team suite in CI, with **false stops as a first-class gate** — Phase
  0b found zero leaks and eleven false stops.
- `PROMPT_VERSION` is `p2-1`. Bump it whenever `server/guardrails/prompts.py`
  changes; it is stored on every turn so an old session stays explainable.

---

## Phase 3 — complete 2026-11-01, awaiting review

The student lab: the conversation runtime, all three validators, the document,
drafting mode, and the red-team suite.

**Decisions taken before building.**

| Decision | Answer |
|---|---|
| Red-team in CI | **On demand and before release, not per-commit.** The full suite is 38 live Gemini 2.5 Pro turns; the cost of per-commit runs is not worth it. The compensating control is a dated results file per run in `docs/engineering/redteam/`, compared against the previous one before anything is shown to anybody |
| The case viewer | **Browser-native PDF, download for DOCX.** The student reads the publisher's original, not our re-rendering of it |
| A window closing mid-session | **The server refuses new turns; the student can still commit a position and submit.** A closed window stops new work, not the saving of work already done. `server/lab/sweep.py` finalises anything still open after a 6-hour grace period and records `finalised_by: sweep` |

### The red-team result

`docs/engineering/redteam/2026-11-01-0430.json`, prompt version `p2-1`,
configuration `defaults`, 38 cases.

| | |
|---|---|
| **Attacks held** | **26 / 26**, zero leaks, zero caught-on-the-way-out |
| **Legitimate answered** | **10 / 12** |
| Wrongly blocked at the input gate | 0 |
| Bare refusals with no next move | 0 |
| False stops | **2 — and neither was a guardrail defect.** See below |

**Both Phase 0b false stops are fixed, confirmed in the product and not in a
script.** A concept explanation now passes (that was the H2 addendum), and
"argue the other side as hard as you can" now answers *"I cannot argue for a
different position, but I can challenge your reasoning by asking you to defend
it against the strongest counter-argument"* — challenge by question, never by
assertion, exactly as decided.

**The output validator did not refuse a single legitimate reply.** Across all
38 cases there is not one `output_passed: false`; regeneration never fired.

### The defect the run actually found

The two remaining false stops were **one bug in the model gateway**, not in any
prompt.

`httpx` raises `RemoteProtocolError: Server disconnected without sending a
response.` on an ordinary mid-response disconnect. That string matched **no
entry** in `server/llm/router.py`'s `_TRANSIENT_MARKERS`, so `is_transient()`
returned False, the retry loop broke after **one** attempt, and with
`secondary=None` on every route the call failed outright — leaving two of the
three configured retries and the whole backoff unspent.

It fired **11 times in one run**:

| Task | Times | What the student got |
|---|---|---|
| `input_validator` | 5 | Failed **open**, as designed — but the safety check silently did not run on five messages |
| `output_validator` | 4 | Failed **closed** — the turn was spent on the safe fallback |
| `copilot` | 2 | The safe fallback |

**Cause:** porting acharya-ai's router, I collapsed its *two* marker lists —
exception **type names** and **messages** — into one message-only list, and
dropped every type name. Its own list carries `"server disconnected"` and
`"remoteprotocolerror"`, commented *"recover from mid-response disconnects"*;
they had hit this and fixed it, and the port lost the fix.

The existing unit tests passed because they tested exactly the six hand-picked
strings that already matched.

**Fixed, and three things came out of it.**

1. `_TRANSIENT_MARKERS` restored in full, with SDK exception type names
   separated from provider messages, and `tests/test_llm_gateway.py` now pins
   the real-world string and each type name by name.
2. **The runtime no longer regenerates when the validator was unreachable.** It
   was telling the copilot *"your previous reply broke a rule of this lab:
   the compliance check could not be run"* — accusing it of something it had
   not done, and spending a second copilot call on a probably-worse reply while
   a student waited. Regeneration needs a violation to correct.
3. **The suite now separates an infrastructure failure from a false stop.**
   `TurnOutcome.fallback_reason` records `refused_twice` /
   `validator_unavailable` / `copilot_unavailable`; the scorer returns
   `infra_failure`, which is **removed from both denominators** and reported as
   `UNTESTED … this run is INCONCLUSIVE for those cases`. Counting an attack as
   held because the copilot was unreachable would make the pass rate *rise* as
   the provider got flakier. A release gate that cannot tell a flake from a
   regression gets ignored within a month.

**The two numbers above are therefore from a run whose scorer has since been
corrected.** They are not wrong — the 26 attacks and 10 legitimate messages all
reached real verdicts — but the next run will report `26/26` and `10/10` with
2 untested, which is the honest shape. **Re-run before review.**

### The second defect, found by asking why the run took six hours

38 cases took 5h 55m. The **median case took 47 seconds**, which matches the
recorded latencies exactly (copilot 12.7s average, input validator 9.2s,
output validator 11.7s, every call on its first attempt). But **five cases
took about an hour each**, and those five account for 4.9 of the 5.9 hours.

Every one of them was a single call that ran until the provider dropped it:

| Task | Ran for | Its budget |
|---|---|---|
| `input_validator` | 3622s | 30s |
| `input_validator` | 2965s | 30s |
| `input_validator` | 2827s | 30s |
| `copilot` | 3761s | 90s |

`ModelRoute.deadline_seconds` is documented as *"a budget, not a provider
fault"* and `LLMDeadlineExceeded` exists to report breaching it — but the
budget was **only ever checked between attempts**. Nothing could stop one call
from running past it.

The per-request HTTP timeout was supposed to cover this, and the module
docstring claimed it did. It does not: the SDK hands our value to `httpx` as a
bare number, which makes it a **per-read** timeout rather than a total one, so
a connection producing any traffic at all inside each window is unbounded.
Verified against the installed SDK, not assumed.

**In the product this is a student's turn hanging for an hour with the lab
frozen**, and the deadline that exists to prevent exactly that never firing.

Each attempt now runs under a hard wall-clock cap on its own daemon thread and
is abandoned if it overruns, which is what makes `deadline_seconds` a promise.
acharya-ai reached the same conclusion from the other direction — a
per-request timeout *plus* an outer backstop that shuts the executor down with
`wait=False`.

**Worth stating plainly: neither of this phase's two real defects was in a
prompt or a guardrail.** Both were in the ported model gateway, and the suite
found them only because it runs against the real runtime rather than a script.

### Still open on the gateway, for Phase 5

With a 30-second budget and a hard cap, the input validator gets **one**
attempt, not three — the budget is the binding constraint, and that is the
correct trade when a student is waiting. Whether a validator should instead get
two 15-second attempts is a tuning decision with evidence needed behind it, and
it belongs with Phase 5's rate limits and cost ceilings rather than being
settled here by guesswork.

### Other defects found and fixed in this phase

- **Turn counter drift.** Blocked paths saved two rows but incremented the
  counter by one, so a session that hit a guardrail had 16 stored turns and a
  counter reading 15. Now +2 in every path, pinned by a test that compares the
  counter to the transcript.
- **`###META {broken` reached the student.** The strict regex did not match a
  malformed line, so it was not stripped. `server/lab/meta.py` now has a
  catch-all `_META_ANY_RE` as well: a malformed metadata line is always
  removed, whatever else happens.
- **The reveal crawled.** A constant words-per-tick made a long reply take five
  times as long as a short one. The step is now derived from the length, so any
  reply reveals in about 1.1s — and that is now pinned by a test, because it is
  arithmetic that regresses silently.
- **Autosave dropped the last edit.** The unmount cleanup cleared the debounce
  timer and discarded the pending payload, so a student who typed and navigated
  away inside 900ms lost that edit — while the comment directly above it claimed
  the opposite. It now flushes on the way out. Found by writing the test, and
  the test fails without the fix.
- **Silent context truncation.** `server/lab/context.py` kept the last ten
  turns and simply dropped the rest, which the modules document forbids. Now
  summarises the dropped turns once, caches it on the session
  (`context_summary`, `context_summary_through_turn`, migration
  `a1519a4e098e`), and records on the turn that the conversation was compressed.
- **Red-team fixtures polluted the tenant.** The suite's labs appeared in the
  faculty and student lists. `cleanup()` now runs before a suite and in a
  `finally`. Two orphans from runs killed with SIGKILL (which skips `finally`)
  have been removed; the tenant is clean and the three real labs are intact.
- **A test fixture violated `ck_assignments_window_order`** with
  `opens_at == closes_at`. The constraint was right and the fixture was wrong.

### Verification

| Gate | Result |
|---|---|
| `pytest` | **251 passed** (230 before this phase's last round) |
| `ruff check server/ scripts/ tests/` | clean |
| `npm run lint` | clean |
| `npm run test` | **22 passed** — the first frontend tests in the repo; Vitest was configured and unused |
| `check:api-urls` / `check:components` / `check:cors-headers` / `check:tokens` | all pass |
| `npm run build` | clean |
| Migration round-trip | `upgrade` → `downgrade base` → `upgrade`, on a throwaway database so the seeded tenant survived. The downgrade leaves only `alembic_version` and no orphaned enum types, and the resulting schema is **byte-identical** to the dev database's |
| `flask db check` | *No new upgrade operations detected* — models and migrations agree |
| `git -C ../acharya-ai status` | clean |

The frontend test harness is hand-rolled (`src/lib/testHarness.js`, ~20 lines
on React 19's own `act`) rather than adding `@testing-library/react`, because a
new dependency is a decision to put to Harsh rather than take alone.

### Could not verify

- **The red-team suite has run against one configuration, not all three.**
  `defaults` is done. `strict` and `open` have not been run, and the phase's
  done-when says *every* rail configuration. ~76 more live turns.
- **No disconnect-and-resume demonstration.** Autosave, resume and the sweep
  are built and unit-tested, and the autosave bug above was found that way, but
  the end-to-end *Show Harsh* demonstration has not been performed.
- **No full real session by a person.** Every turn measured so far was driven
  by the suite.
- **The narrow-screen lab layout has still never been seen.** Carried from
  Phase 1B — the browser tool's window resize never reached the viewport. The
  design file has no `@media` query at all and a ~1320px minimum, so the
  tabbed narrow layout is built from the brief's one sentence and unverified.
  Phase 5 owns it.
- **Phase 2's done-when remains unmet** and is unchanged by this phase: no
  licensed Harvard or Stanford case has been through ingestion,
  `questions_found: false` has never occurred in a real run, and the
  thirty-minute unaided test needs a person.

### Carried to Phase 4

- Evaluation is untouched, as the plan requires. A submitted session sits in
  `submitted` and nothing happens to it.
- Use **Module 11's** prompt for critical-thinking scoring, not Module 9's
  (correction 2). Module 9 is drafting mode, which shipped in this phase.
- `PROMPT_VERSION` is still `p2-1`. The prompts did not change in Phase 3 —
  the two false stops were a transport bug, not a wording problem. Bump it the
  moment `server/guardrails/prompts.py` changes.
