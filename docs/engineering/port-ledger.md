# Port ledger

**Phase 0a deliverable.** What we take from `acharya-ai` (Teevrix coaching), and how.

`acharya-ai` is a **read-only reference**. Nothing in this project writes to it. Verify with
`git -C ../acharya-ai status`.

Four verdicts:

- **Copy verbatim** — the file comes across essentially unchanged.
- **Copy and adapt** — the shape and the reasoning come across; the body is rewritten.
- **Write new** — no usable precedent.
- **Skip** — no MBA equivalent. Do not try to generalise it.

---

## 1. The four rows Phase 0a was asked to settle

### 1a. Case-file encryption — **adapt `student_auth/credentials.py`, with one deliberate difference**

`server/student_auth/credentials.py` is the only module in acharya-ai that can decrypt
anything, deliberately: "one file to audit, one key to hold." Worth copying wholesale:

- `@lru_cache(maxsize=1)` on the cipher, because Fernet derives key material on construction
  and the call sits behind a per-request route.
- A malformed key is treated exactly like a missing one — **fails closed**, with a log line
  that tells the operator which, and includes the command to generate a valid key.
- Nothing on the authentication path decrypts, so a broken key can never let anybody in.

**The one difference, and it is deliberate.** In acharya-ai the key is *optional*: absent
config disables the feature rather than the app, because "adding a second hard-required
secret would mean every existing deployment failed to boot on deploy." **We have no existing
deployment**, and encryption of licensed third-party material is a promise made to the
university on the upload screen. So `CASE_ENCRYPTION_KEY` is **hard-required**, like
`SESSION_SECRET` — the app refuses to boot without it. A case must never be storable in
plaintext because a key was missing.

**Envelope, not a single key.** A master key (`CASE_ENCRYPTION_KEY`) wraps a per-tenant data
key stored on the tenant row; the data key encrypts the case bytes. Rotation then re-wraps
data keys and never re-encrypts objects, and one tenant's key cannot read another's case.
acharya-ai does not need this because it encrypts short strings, not tenant-scoped documents.

Losing the master key is **not** survivable here, unlike acharya-ai's case (where Reset
Password reissues). A lost key means unrecoverable case files. Say so in the runbook.

### 1b. The LLM gateway — **copy the spine, write the conversation**

`server/vendor_ingestion/pipeline/llm_router.py` (889 lines). Worth porting:

- `ModelSpec` / `ModelRoute` / `LLMResult` (frozen dataclasses), and
  `generate_with_failover(route, contents, *, task_name, response_schema, usage_context)`.
- Transient-error classification by **walking the exception chain**
  (`_iter_exception_chain`, `_TRANSIENT_EXCEPTION_NAME_MARKERS`,
  `_is_failover_worthy_error`), exponential backoff, and primary → secondary failover that
  carries the **same** deadline.
- `LLMDeadlineExceeded` is explicitly **not** failover-worthy. A deadline is a budget, not a
  provider fault.
- `response_schema: type[pydantic.BaseModel]` passed to the provider, plus
  `_ensure_complete_structured_response` and `server/llm_json_utils.py` for defensive repair.
  Our four JSON-returning prompts (extraction, both validators, evaluation) all want this.
- `llm_cost.py` + the `LlmUsage` model: **one row per API call, written in its own short
  transaction**, so a metrics failure cannot roll back the work it was measuring.
- Model ids live in `llm_models_config.py` **in code, not env vars** — that file's docstring
  records that it deliberately replaced `LLM_PRIMARY_MODEL` / `{TASK}_PRIMARY_MODEL`.
  Our routes: `COPILOT`, `INPUT_VALIDATOR`, `OUTPUT_VALIDATOR`, `PROVENANCE_VALIDATOR`,
  `CASE_EXTRACTION`, `EXHIBIT_VISION`, `EVALUATION`. All point at `gemini-2.5-pro` in v1; the
  validators move to a Flash-class model later, which is then a one-line change.
- **A per-request HTTP timeout on the client is mandatory.** `GEMINI_REQUEST_TIMEOUT_SECONDS`
  exists because a half-open socket with no timeout once hung a whole job forever
  (`docs/ingestion_worker_robustness_plan.md`, Phase 0). Set it from the start.

What is **new**: multi-turn `contents`, a composed system brief, conversation-history
assembly with summarisation, and the `###META` parse. The router is request/response and has
no notion of a conversation.

### 1c. Background jobs — **port the durable pattern, NOT the naive pool**

This row was flagged as most likely to be wrong in the plan, and it was.

`server/omr/worker.py`'s in-process `ThreadPoolExecutor` is the pattern the plan proposed
copying. **Do not copy it for our long jobs.** `docs/ingestion_worker_robustness_plan.md`
documents its flaw as known and still unfixed:

> "Job lives in the web process → every web deploy/restart silently kills in-flight
> ingestions." … "The dedicated background-worker service (decoupling deploys from running
> jobs) remains the one outstanding infra change."

Their conclusion, which we inherit for free: **no Celery.** No broker, no second dyno, no ops
surface — and it would not have given per-item isolation or resumability anyway, which you end
up designing yourself. Postgres is already the job store.

So port the **`VendorBatchJob` + `batch_poller.py`** pattern, which the same document says
"survives process restarts because job state lives in Postgres":

| Element | Why we need it |
|---|---|
| Job row in Postgres with `pending → processing → ready \| failed` | The client polls it; the status machine is already the house convention |
| Claimed with `SELECT … FOR UPDATE SKIP LOCKED` | Two processes cannot take the same job, whatever the deploy topology |
| A **heartbeat** column | A wedged job becomes visible instead of sitting in `processing` forever |
| **Checkpoint per unit, not per stage** | The incident that prompted the document lost 19 of 95 completed batches because the stage committed once at the end |
| **Resume**, not restart | Our case extraction + vision pass over a 60-page PDF is minutes of paid model calls |
| A reaper for jobs whose heartbeat went stale | `start_recovery_reaper` in `main.py:77-86` is the precedent |

Keep the *good* half of the pool pattern: **one pool per concern, never one shared pool**, for
the reason `omr/worker.py`'s docstring gives — "a shared pool is a shared failure domain", and
two id spaces in one dedupe set silently drop a job. Our concerns: case extraction, exhibit
vision, evaluation, retention deletion.

**Still open, and it is an infra question not a code one:** whether the Render service runs
one process or several. `main.py` serves with **waitress, `threads=4`**, and
`ingestion_worker_robustness_plan.md` says "the single waitress web process" — but
`docs/selection_seed.md:64` talks about Gunicorn workers, and the backend service is
dashboard-managed and therefore **absent from `render.yaml`**, so I could not read its start
command. `SKIP LOCKED` claiming makes us correct either way, which is the main reason to
prefer it over an in-process in-flight set.

### 1d. Alembic — **nothing to port**

`migrations/env.py` and `script.py.mako` are the **stock, unmodified Flask-Migrate
templates**. Run `flask db init` in the new repo and the same files appear. Port the
*conventions* instead, from `migrations/versions/` (132 revisions):

- Filenames `<12-hex-revision>_<snake_case_slug>.py`. No timestamp prefix.
- A docstring that is **a prose paragraph explaining why**, before `Revision ID:` /
  `Revises:` / `Create Date:`. `f2c8a6d3b915` is the model to imitate.
- Every revision defines a real `downgrade()`, and it is tested.
- **`db.create_all()` is forbidden.** `server/app.py:417-419`: it would race the migration on
  first boot and create tables without the CHECK constraints and partial indexes.
- Branches happen and are merged explicitly with a `down_revision` tuple.
- The additive discipline is already their house style, for a reason that still applies to us:
  a column is added and backfilled in one revision and dropped in a later one, "so an old
  instance still serving during the deploy never meets a missing column."

**One deviation from stock, made in Phase 1A.** The template's `get_engine()` tries the
Flask-SQLAlchemy 2 API first and falls back to the modern one. That path is deprecated and is
removed in Flask-SQLAlchemy 3.2, so it emits a `DeprecationWarning` on every migration and
every test session. The two branches are reordered; the old one is kept so a regenerated
template is not a conflict.

---

## 2. The ledger

### Security, identity, tenancy

| What | Verdict | Source → target |
|---|---|---|
| Tenant scoping | **Copy verbatim** | `server/tenant_context.py` — `scope_to_tenant`, `scope_to_tenant_or_platform`, `current_tenant_id_or_403`, `load_tenant_context` → `server/tenancy.py`. Keep the module docstring's code-review rule: a raw `Model.query.filter()` on tenant data that skips these is suspicious and must be justified inline. |
| Cross-tenant probe defence | **Copy verbatim** | `server/evaluations/access.py:20-38`, `server/paper_access.py` — a loader returns `None` → **404**, never 403, so "not yours" is indistinguishable from "doesn't exist". **Apply to `cases` above all**: a guessed case id must not confirm that another university uploaded something. |
| RBAC | **Copy and adapt** | `server/permissions.py` (`PERMISSIONS` frozenset, namespaced `area:verb`, `ROLE_PERMISSIONS`, `has_permission`) + `server/auth_helpers.py` (`login_required`, `requires_permission`, `super_admin_only`, `tenant_user_only`) → `server/auth/`. Keep the rule at `permissions.py:8-10`: never reference an ad-hoc permission string at a call site. |
| Student/faculty separation | **Copy the idea, not the mechanism** | `server/student_auth/session.py:1-20`. acharya-ai refuses students from ~190 staff routes by **absence** — a student session never sets `user_id` — "so every staff route refuses them by construction rather than by a check somebody has to remember to write", pinned by a test that drives real staff routes with a student session. We have one `users` table with `student` as a real role, so we cannot use absence. **Therefore the test matters more, not less:** an explicit `faculty_required` decorator plus a test that drives *every* faculty route with a student session and asserts refusal. |
| Password hashing & strength | **Copy verbatim** | `werkzeug.security` scrypt; `server/auth_helpers.py` `validate_password_strength`, `generate_temporary_password`, `MIN_PASSWORD_LENGTH = 8`. Note the alphabet excludes `l/1/I/O/0` — it is read off a printed slip. |
| Login rate limiting | **Copy verbatim** | `server/login_throttle.py` — DB-backed `login_attempt` table, per-scope policy, no Redis, and **fails open**. Generic 401 for unknown-email and bad-password alike; generic 429 for lockout. |
| Session & CSRF | **Copy verbatim** | `server/app.py:199-220` cookie policy (`SameSite=Lax`, `Secure`, `HttpOnly`, 7-day sliding); `_enforce_csrf_header` requiring `X-Requested-With` on every non-safe method; `server/cors_config.py` as the **single** source of the origin allowlist, never `*`, dev origins named explicitly. |
| Security headers | **Copy verbatim** | `server/security_headers.py` + `render.yaml`'s static-site headers. Ship the CSP **report-only first**, for the reason stated there: a directive that misses a host blanks the screen for everyone at once. |
| Proxy trust | **Copy verbatim** | `main.py:62-66` `PROXY_TRUST_SETTINGS`, and the deliberate absence of `ProxyFix` — the WSGI server is the only thing allowed to translate forwarded headers. Pin it with a test, as `tests/test_proxy_trust.py` does. |
| Audit log | **Copy verbatim** | `server/audit.py` — one `audit()` entry point, dotted `area.verb[.qualifier]` actions, actor read from `flask.g`, IP from the one definition of "the client", and **failures logged and swallowed** because audit must never break a request. Plus `server/ui_events.py`'s pattern for client-reported events: allowlist the action **and** its metadata fields per action. |
| Impersonation | **Skip** | Useful later for support; not in v1, and it adds a second effective-identity concept to every audit row. |

### Data and storage

| What | Verdict | Source → target |
|---|---|---|
| Model declaration style | **Copy conventions** | `server/models.py` — classic `db.Model`, explicit `__tablename__`, `__table_args__` carrying `CheckConstraint`/`UniqueConstraint`/`Index`, hand-written `to_dict()`, naive-UTC `created_at`/`updated_at` with `onupdate`. Inbound instants must carry an offset or are refused (`server/tenant_access.py:95-150`); stored naive-UTC; `iso_utc()` appends `Z` on the way out. |
| Migrations | **Copy conventions only** | §1d |
| Lifecycle / delete | **Copy, with one exception** | No soft-delete convention exists — a `status` string flipped in place, and `Student`'s docstring says "there is no delete". **Cases are the exception**: retention requires a real hard delete plus an audit row recording it. |
| Storage | **Copy and adapt** | `server/storage/r2.py` — `build_tenant_object_key(tenant_id, namespace, ext)`, `upload_file_to_r2_tenant`, `stream_object`, `delete_prefix`, `object_exists`. Per-concern namespaces (`R2_NAMESPACE = "omr"` is the precedent) so a case file and a page image can get different lifecycle policies. **Add** the envelope-encryption layer from §1a. |
| Private file serving | **Copy verbatim** | The reporting rule: files that name people are **streamed after a session check, never served from a public URL**. A case page image and a transcript export both qualify. |
| Feature flags | **Copy and adapt** | `server/tenant_settings.py` — `FEATURE_DEFINITIONS` as **data** (`key`/`label`/`description`) so adding a flag needs no frontend change, `FEATURE_KEYS` derived, and `feature_enabled()` reading **fail-closed, `is True` exactly**. We need far fewer flags, but the fail-closed reader and the data-driven settings screen are both worth having. |

### The frontend

| What | Verdict | Source → target |
|---|---|---|
| Design tokens | **Copy verbatim** | `design-system/tokens.css` → `design-tokens/tokens.css`, mirrored into `tailwind.config.js` (the two must agree). Light-only: the sidebar is the single dark surface "because it is chrome, not content". Do not design a dark variant. |
| Responsive type scale | **Copy verbatim** | `frontend/src/index.css` `--fs-*`/`--lh-*` pairs with a `max-width: 639.98px` override, mapped onto every Tailwind `fontSize` token. **`text-2xl` is already smaller on a phone**, so a new `sm:text-*` class is usually a mistake. Plus the 16px form-control floor below 768px, which is what stops iOS zooming on focus. |
| API client | **Copy verbatim** | `frontend/src/lib/api.js` — `apiFetch` / `apiFetchBlob` / `apiUpload` (XHR, for progress) / `apiUrl`, `credentials: 'include'`, the `X-Requested-With` header, and the `onReachability` / `onStandingChanged` pub-sub. **`apiUrl()` on every download href is mandatory**: a bare `/api/...` resolves against the static site and silently bounces to the dashboard in production. |
| Auth bootstrap | **Copy and adapt** | `App.jsx:341-435` — `GET /api/auth/me` with a `[400, 1200, 3000]` ms backoff that **distinguishes a network failure from a refusal**, so a dropped request never signs anyone out. `lib/auth.js` `normalizeAuth` passes `features`/`access` through **verbatim**, because a hand-copied key list once silently dropped a flag. |
| Shell & nav | **Copy and adapt** | `components/Sidebar.jsx` (+ `NavItem`, `NavGroup`), `MobileTopBar.jsx`, `CrashBoundary.jsx` (`AppCrashBoundary` at the root, `PageCrashBoundary` inside every shell). **Nav is a prop, never computed inside `Sidebar`** — load-bearing, so one role's tree cannot drag another's into the bundle. Landing path derived from the nav itself (`tenantLandingPath`), so it can never be a route the user would be bounced out of. |
| Primitives | **Copy and adapt** | `Modal.jsx` (the one dialog shell — escape stack so only the topmost closes, backdrop mousedown/up guard, exported `MODAL_*_BTN` class strings), `ConfirmDialog`, `BottomSheet`, `Toggle` (`role="switch"`, `aria-checked` — **this is the guardrail switch**), `Table.jsx` (`TableShell`/`TH`/`TD`), `StatCard`, `FilterField`/`FilterBar`, `PasswordInput`, `ShowMore`, `useAnchoredMenu`, `lib/{csv,dates,localDateTime,permissions}.js`. |
| Guardrail-config vocabulary | **Copy and adapt** | `components/tenantSettings/controls.jsx` — `Card`, `Step`, `Radio` (card-style radio with label + description), `ControlRow`. Plus `OnlineControlsEditor.jsx`, which is the closest existing thing to the guardrails screen: toggle rows whose **description text changes with the current value**, a dependent switch that disables, and a cascading clear when its parent goes off. And `InstituteSettingsPanel.jsx`'s save shell: `reference`/`saved`/`draft`, `dirty` by `JSON.stringify` compare, **read the normalised value back rather than trusting the draft**, `✓ Saved` on a 2600 ms timer. |
| CSV import UX | **Copy and adapt** | `components/StudentImportModal.jsx` — all-or-nothing import, a **422 carrying the per-row report** rendered as `ErrorReport` ("Nothing was imported — N of M rows need attention"), two layouts (stacked list on a phone, sticky-header table from `sm:`), the `errors_truncated` note, and **"Download these problems as a CSV"** built in the browser from the response. Backend: `server/students/csv_import.py` — synchronous, atomic, **persists nothing** (the file is PII, parsed in memory), fills blanks but **never overwrites an existing value**. |
| File upload UX | **Copy and adapt** | `pages/upload-scans/FileDropzone.jsx` + `lib/scanUploads.js` — dragging state, hidden input reset to `''` after a pick, a **ref-held queue sending one file at a time**, client-side pre-validation before sending, per-file progress from `apiUpload`'s `onProgress`, AbortController stop, `beforeunload` while sending, and an idempotent resend (`created: false` → "Already received"). |
| Analytics components | **Copy and adapt** | `pages/class-report/analysis/` — `MasterDetail.jsx` (sticky index + pane on desktop, accordion on phone; **two layouts, one component**), `WorstQuestions.jsx` (worst-first, `PREVIEW = 5`, hard `LIMIT = 10`, count **muted below 34% of the cohort** so the list reads by weight, selection **derived** never corrected in an effect), `parts.jsx` (`VerdictBar` — `total` passed in, not summed; `InsightBanner`; `IndexRow`), `ranking.js`, `insights.js`, `format.js`. Repoint at reasoning signals. |
| "Needs your attention" | **Copy and adapt** | `pages/dashboard/{InstituteDashboard.jsx,overview.js,overviewParts.jsx}` — two rows saying different kinds of thing: `StatTile`s (what is true) above an explicit `Needs your attention` row of `ActionCard`s (something with a person at the other end, each carrying the one button that deals with it). A card appears **only when it has something to say** — "a card reading zero is indistinguishable from a broken one" — and zero cards renders `NothingWaiting`. Every figure from **one** endpoint; nothing on the screen recomputes anything. |
| Export buttons | **Copy and adapt** | `lib/paperDownloads.js`'s registry idea (one `label`/`title`/`cls`/`softCls` per document kind, because the same artefact is drawn at different weights in different places) + `lib/csv.js` `downloadCsv`. **The leading `﻿` BOM is load-bearing** — Excel codepage-guesses without it. |
| Streaming / chat UI | **Write new — but far less than expected** | There is none: zero hits for `EventSource`, `ReadableStream`, `text/event-stream`, `getReader()` across `frontend/src`, and `apiFetch` always parses JSON and **cannot** return a stream. We do not need one. Module 6's validate-then-reveal means a plain `POST` returning an already-validated reply, revealed by a client-side typing animation. |
| Toast / notifications | **Write new (trivially)** | None exists. Feedback is inline: a self-clearing `✓ Saved` span, a `notice` string, or a red `bg-red-50 border-red-200` div. Match that; do not introduce a toast library for a product with no toasts. |
| Two-build split | **Skip in v1** | `StudentApp.jsx` + `student.html` + `BUILD_TARGET` + `check-student-bundle.mjs` exists so a broken staff release cannot take student login down mid-exam — "a wall made of absence beats a wall made of discipline". Real, but unearned for a faculty walkthrough. One SPA, two shells. Revisit before real students. |

### Tooling

| What | Verdict | Source → target |
|---|---|---|
| Test harness | **Copy and adapt** | `tests/conftest.py` — `XhrTestClient` installed as `app.test_client_class` so every test request carries `X-Requested-With` (without it every mutating request 403s before the handler), `raw_client` deliberately **without** it so the CSRF gate itself can be asserted, `pytest_collection_modifyitems` **auto-marking `requires_db` from each test's fixture closure**, and the `two_tenants` class-scoped world builder → our `tenant_world` and `session_world`. |
| pytest config | **Copy verbatim** | `pyproject.toml:27-35` — `--strict-markers`, `-p no:cacheprovider` (the container runs as root against a bind mount), and the `requires_db` / `requires_network` marker split. |
| Lint | **Copy verbatim** | `ruff.toml` at `line-length = 320` — do **not** wrap to 88/120. ESLint flat config plus `local/no-clipped-table` and the rule that fails interpolated Tailwind class names. |
| Guard scripts | **Copy verbatim** | `frontend/scripts/{check-api-urls,check-components,check-cors-headers,check-css-classes}.mjs`. Each was written after a specific production bug; `docs/agent_notes/frontend_tooling_gaps.md` has the narratives. A JSX component that does not exist **builds fine and crashes at runtime** — that is what `check:components` is for. |
| CI | **Write new** | There is none to copy: no `.github/`, no workflow file, no Jenkinsfile. The only automation is local Claude Code `Stop` hooks. CI matters more here because the red-team suite must run on every change. |
| Docs discipline | **Copy and adapt** | A short root `CLAUDE.md` ("read on every call, by every agent") plus per-area notes in `docs/agent_notes/`, each holding its area's invariants and the bugs that shaped it, with an index table saying when to read which. Worth imitating from the start rather than retrofitting. |

### Skipped outright

OMR sheet generation and `omr_reader` (opencv) · Mathpix OCR · paper rendering, DOCX/PDF
generation, Playwright/Chromium, reportlab/svglib · the question bank, its taxonomy, exams,
class levels, difficulty bands and `pgvector` semantic dedup · the vendor ingestion pipeline ·
practice assignments · online-test entry codes and invigilation · the student portal
subdomain/slug mechanism · impersonation · DeepSeek and OpenAI clients.

No MBA equivalent. The brief's instruction holds: do not try to generalise them.

---

## 3. Corrections to the Build Brief's reuse ledger

Found while reading. Each is a claim in the brief that the code does not support.

| Brief says | Actually |
|---|---|
| "LLM gateway behind Personalized Assignments — **Extend**" | Practice assignments contain **no LLM call at all** — `server/assignments/` is 25 deterministic modules and `tests/test_assignment_engine_is_pure.py` enforces it. `PRODUCT.md` records that the AI question-modification engine was removed in May 2026. The gateway is `vendor_ingestion/pipeline/llm_router.py`, and it is batch, not conversational. |
| "LLM gateway … **needs streaming**" | Module 6 specifies validate-then-reveal, which needs no streaming to the client. Nothing in acharya-ai streams, server or client. |
| "Email and notifications — **Reuse**" | **There is no mailer.** Zero hits for `smtplib|sendgrid|twilio|mailgun|send_mail|ses_client` anywhere. Student accounts are created by *issuing* a credential the admin reads back, not by emailing an invite. |
| "File upload and storage — Reuse. **Encrypted at rest**" | No application-level encryption exists for stored objects. §1a. |
| "Online test session lifecycle (start, autosave, resume, timer, submit) — **Reuse**" | **Narrower than the row implies, but the part that does transfer is the best idea in the package.** Entry codes, invigilation, seat admission, shuffle, integrity strikes and the frozen marking scheme are all Skip. Three things port — see §4. |
| "Background job queue — Reuse. Evaluation runs asynchronously" | True, but the pattern to reuse is the durable DB-job poller, not the in-process pool. §1c. |
| "Batch analysis components — Reuse" | Confirmed, and the best row in the ledger. `MasterDetail` + `WorstQuestions` + `VerdictBar` transfer almost unchanged. |


---

## 4. Three patterns from `server/online_test/` worth taking into Phase 3

Reading `docs/agent_notes/online_tests.md` turned the vaguest row in the brief's ledger into
three concrete things. All are **Copy and adapt**.

**The clock is the server's.** `deadline_at = min(started_at + duration, closes_at)`, stamped
**once on the seat and never moved** (`server/online_test/status.py:deadline_for`,
`remaining_seconds`), and **re-read on every save**. The browser renders an *absolute*
deadline and auto-submits at zero only as a courtesy — the server is the authority, so a
tampered or sleeping client cannot buy time. This is exactly right for the lab's optional time
limit, and it is why the still-open "hard time limit?" question costs us nothing to defer: the
mechanism is the same whether the limit is 90 minutes or absent.

**No scheduler. Window state is derived, and `now` is always an argument.**
`scheduled` / `live` / `completed` are computed, not stored (`status.list_status`). Our
assignment window should work identically — `not_open` / `open` / `closed` derived from
`opens_at`/`closes_at` and a passed-in `now`. Two consequences worth having: there is no cron
to go wrong, and every window-boundary test is a pure function call rather than a clock mock.
The one stored transition in acharya-ai is `submission.finalise_if_closed`, and the note
explains why it had to be reachable from the *student's* own list too: without it, a student
whose teacher never opened the monitor waits forever on "Result locked". Our equivalent trap
is a submitted session whose evaluation is never enqueued because no teacher opened the
report.

**Drafts live in their own table and become real rows at submit.**
`online_test_answers` holds autosaved drafts; at submit they become `student_responses` with
`source='online'` through `responses.py`, and the existing scorer takes over unchanged. The
lab's shape is the same: `turns` and `document_blocks` accumulate during the session, and
submit is what freezes them into the record of assessment. Keep the seam in the same place.

**Also worth copying, from the same note:** the save dialog sends the computed duration as a
**quote that the server refuses on mismatch**, rather than trusting it. Any value the client
computes and the server depends on should travel that way.

---

## Exam conditions — ported 2026-11-26

A professor asked what stops a student opening ChatGPT in another tab.
acharya-ai had already answered it for online exams, so this is a port rather
than a design.

| What | Verdict | Source → target |
|---|---|---|
| The rules and every student-facing string | **Copy verbatim**, wording adapted | `frontend/src/pages/student/integrity.js` → `frontend/src/lib/integrity.js` |
| Edge detection and reporting | **Copy verbatim** bar the body shape | `frontend/src/pages/student/useIntegrityEvents.js` → `frontend/src/lib/useIntegrityEvents.js` — this repo's `apiFetch` takes an object, so the `JSON.stringify` and the `headers?.()` indirection go |
| The DOM layer | **Copy and adapt** | `OnlineTestSitting.jsx:412-532` → `frontend/src/pages/student/useLabProctoring.js`, lifted into a hook rather than left inline |
| Thresholds and verdicts | **Copy verbatim**, one rule changed | `server/online_test/integrity.py` → `server/lab/integrity.py` |
| The departure log | **Copy and adapt** | `server/online_test/integrity_log.py` → `server/lab/integrity_log.py` |
| The reporting endpoint | **Copy and adapt** | `server/student_portal/routes.py:771-860` → `POST /api/student/sessions/<id>/integrity` |
| The settings storage | **Skip** | acharya-ai keeps them in a tenant JSONB section. Here they are two booleans on `assignments` — see below |

### The four rules worth keeping, which are the whole design

1. **The server owns the count.** The browser reports only that it left and
   that it came back; every other number is the server's, read back from the
   database on each event.
2. **One departure is one row**, with a partial unique index on open
   departures making that a property of the database rather than a promise
   from a client we do not control.
3. **Fail safe, fail quiet.** Both switches default off, auto-submit cannot be
   on without recording (validator *and* two CHECK constraints), a refused
   fullscreen request does not block the student, and a failed report is
   swallowed.
4. **Blocks are spoken.** A silent `preventDefault` reads as a broken page.

### Four places this deliberately differs

**A fullscreen exit waits the same two seconds as a focus loss.** There it
counts instantly, because "a key was pressed, so it was deliberate" — which
holds in an invigilated hall. Here a session runs for ninety minutes, so
fullscreen gets dropped by notifications and screen locks, and the case pane
has its own reading view that students expect to leave with Escape. The
Escape habit is removed separately by taking that affordance off the overlay
while armed; this rule is the backstop for the blips. The departure is
recorded either way — only `counted` changes.

**Only paste and right-click are blocked.** acharya-ai also blocks copy and
cut, which costs nothing when every answer is a letter or a number. This lab
is three text boxes a student writes in, and the case is a canvas with no text
layer, so blocking them would take something real and gain nothing. Paste is
the one that matters: it is the only defence the authorship record has.

**The settings are frozen onto the SESSION, not the assignment.** acharya-ai
freezes onto the sitting and can safely re-freeze while `now < opens_at`,
because no seats exist yet. A lab's window can be days long, students start
throughout it, and `publish_lab` has no session gate and is re-runnable to
move that window — so there is no moment after publish when nobody is working.
Session start is the only honest freeze point, and the precedent is already
there in `guardrail_config_id`.

**`client_platform` is on the departure, not the session.** A seat is one
sitting at one machine; a lab session can legitimately begin on an iPad and
finish on a laptop. Freezing it at session start would auto-submit a student
on the phone they picked up — the exact harm the desktop-only rule exists to
prevent.

### Two things found while porting, worth knowing

`useApi` blanked `data` on any failed reload, contradicting its own docstring.
In an armed lab that unmounts the shell, and unmounting the fullscreen element
*is* leaving fullscreen — so a dropped poll would have handed the student a
warning they did not earn. A dropped request now keeps what is on screen; a
refusal still replaces it.

The student's position box was component state and was never saved. The
timeout sweep, a closed tab and now a third strike each threw it away in
silence. It is persisted as `sessions.position_draft`, which fixes a bug that
predates this work and is a precondition of auto-submitting anybody.
