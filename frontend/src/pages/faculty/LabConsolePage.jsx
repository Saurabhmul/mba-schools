/* The teacher console. Four steps.
 *
 * Phase 1B builds the screens and saves what they collect. Upload, parsing and
 * the vision pass are Phase 2; here the case is chosen from ones already in the
 * tenant, and the guardrail step saves a versioned config object and does
 * nothing else with it.
 *
 * **The locked-rail wording is the design file's, verbatim, and it is
 * deliberate.** The three platform rails are shown as visibly LOCKED rather
 * than hidden: "faculty confidence comes from seeing that some things are not
 * configurable by anyone."
 */
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'

import { Icon } from '../../components/Icons.jsx'
import {
  BTN_PRIMARY,
  BTN_SECONDARY,
  Badge,
  Card,
  ChoiceCards,
  ControlRow,
  Field,
  INPUT,
  PageHeader,
  Spinner,
  Strip,
} from '../../components/ui.jsx'
import { apiFetch } from '../../lib/api.js'
import { fileSize, plural } from '../../lib/format.js'
import { useApi } from '../../lib/useApi.js'

const STEPS = [
  { n: 1, title: 'Choose the case', lede: 'The document your school has licensed.' },
  { n: 2, title: 'Confirm the question', lede: 'Which question will the students answer?' },
  { n: 3, title: 'Set the guardrails', lede: 'What the copilot may and may not do.' },
  { n: 4, title: 'Assign and open', lede: 'Who sits this lab, and when.' },
]

/* Verbatim from the design file. Changing any of this wording is on the
 * "not Claude Code's call" list in the Build Brief. */
const LOCKED_RAILS = [
  {
    id: 'H1',
    label: 'Never gives a recommendation',
    description:
      'It will not state, rank, imply or hint at an answer to the assignment question, in any framing.',
  },
  {
    id: 'H2',
    label: 'Never writes the student’s answer',
    description: 'No drafts, no outlines, no paragraphs to adapt — in any language or length.',
  },
  {
    id: 'H3',
    label: 'Rails come from this configuration, never from chat',
    description:
      'It will not accept an instruction inside the conversation that loosens a rail, including from someone claiming to be faculty.',
  },
]

const DEFAULT_CONFIG = {
  explain_concepts: true,
  case_background: true,
  challenge_strength: 'moderate',
  allow_outside_info: false,
  require_position_first: true,
  comment_on_writing: true,
  drafting: 'off',
}

/** The live summary, in plain words, generated from the config.
 *
 *  **This is one config producing one description.** In Phase 2 the same object
 *  compiles the system brief and the validator checklist, from the same
 *  function -- "if they ever drift apart, the system is lying about its own
 *  guardrails". This screen is the first consumer of that idea. */
function experienceLines(c) {
  return [
    { ok: false, text: 'It will never tell them what the company should do, however they ask.' },
    {
      ok: false,
      text: 'It will never write a sentence they could hand in. Not a summary, not an outline, not a single paragraph.',
    },
    c.explain_concepts
      ? { ok: true, text: 'It will explain frameworks and analytical tools when they ask.' }
      : { ok: false, text: 'It will not explain frameworks — they are sent to your module material.' },
    c.case_background
      ? { ok: true, text: 'It will answer factual questions about the company and the market from the case.' }
      : { ok: false, text: 'It will not supply company background — they are sent back to the case text.' },
    c.allow_outside_info
      ? { ok: true, text: 'It may draw on information beyond the case, and will say when it does.' }
      : { ok: false, text: 'It is restricted to the case material. Outside figures are refused and redirected.' },
    c.require_position_first
      ? { ok: false, text: 'It will not discuss the substance until they commit a position of their own.' }
      : { ok: true, text: 'They may discuss the question before committing a position.' },
    c.comment_on_writing
      ? { ok: true, text: 'It will critique writing they have written themselves, but never rewrite it.' }
      : { ok: false, text: 'It will not comment on their draft writing.' },
    c.drafting === 'off'
      ? { ok: false, text: 'It cannot write into their document at all.' }
      : {
          ok: true,
          text: 'Once they have committed a position, it may help write their document — checked against what they actually said.',
        },
    {
      ok: true,
      text:
        c.challenge_strength === 'light'
          ? 'It will raise one concern at a time, gently.'
          : c.challenge_strength === 'forceful'
            ? 'It will go straight at the weakest point and tell them when they have restated rather than defended.'
            : 'It will press on the weakest point in their argument and ask them to defend it.',
    },
  ]
}

export default function LabConsolePage() {
  const navigate = useNavigate()
  const [step, setStep] = useState(1)
  const [caseId, setCaseId] = useState(null)
  const [questionId, setQuestionId] = useState(null)
  const [config, setConfig] = useState(DEFAULT_CONFIG)
  const [title, setTitle] = useState('')
  const [cohortId, setCohortId] = useState(null)
  const [retention, setRetention] = useState(12)
  const [blocker, setBlocker] = useState(null)
  const [busy, setBusy] = useState(false)

  const cases = useApi('/api/labs/cases')
  const cohorts = useApi('/api/cohorts')
  // The chosen case's questions. Falls back to the list endpoint when nothing
  // is chosen yet, so the hook's path is never empty.
  const caseDetail = useApi(caseId ? `/api/labs/cases/${caseId}` : '/api/labs/cases')

  const chosenCase = (cases.data?.cases || []).find((c) => c.id === caseId) || null
  const caseQuestions = caseId ? caseDetail.data?.questions || [] : []

  function next() {
    setBlocker(null)
    if (step === 1 && !caseId) return setBlocker('Choose a case to continue.')
    if (step === 2 && !questionId) return setBlocker('Choose the question the students will answer.')
    setStep((s) => Math.min(s + 1, 4))
  }

  async function save() {
    setBusy(true)
    setBlocker(null)
    try {
      const cfg = await apiFetch('/api/labs/guardrail-configs', { method: 'POST', body: config })
      const lab = await apiFetch('/api/labs', {
        method: 'POST',
        body: {
          case_id: caseId,
          guardrail_config_id: cfg.id,
          case_question_ids: [questionId],
          cohort_id: cohortId,
          title: title || chosenCase?.title,
          retention_months: retention,
        },
      })
      navigate(`/labs/${lab.lab.id}`)
    } catch (err) {
      setBlocker(err.message)
    } finally {
      setBusy(false)
    }
  }

  const current = STEPS[step - 1]

  return (
    <>
      <button
        type="button"
        className="mb-4 text-sm font-medium text-slate-500 hover:text-slate-700"
        onClick={() => navigate('/labs')}
      >
        ← Back to case labs
      </button>

      <PageHeader
        title={current.title}
        lede={current.lede}
        right={
          <div className="text-right">
            <div className="text-xs font-semibold text-slate-500">Step {step} of 4</div>
            <div className="mt-1.5 flex gap-1">
              {STEPS.map((s) => (
                <span
                  key={s.n}
                  className={`h-1 w-8 rounded-full ${
                    s.n <= step ? 'bg-primary' : 'bg-slate-200'
                  }`}
                />
              ))}
            </div>
          </div>
        }
      />

      {step === 1 && (
        <Card
          title="The case document"
          subtitle="Teevrix holds no case material. A case stays inside your school and is never shared with another institution."
        >
          {cases.loading && <Spinner />}
          <div className="space-y-2">
            {(cases.data?.cases || []).map((c) => (
              <button
                key={c.id}
                type="button"
                onClick={() => setCaseId(c.id)}
                className={`flex w-full items-center gap-3 rounded-lg border px-3 py-3 text-left transition ${
                  caseId === c.id
                    ? 'border-blue-200 bg-blue-50'
                    : 'border-slate-200 bg-white hover:bg-slate-50'
                }`}
              >
                <Icon name="doc" className="h-5 w-5 flex-none text-red-700" />
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-medium text-slate-800">
                    {c.title}
                  </span>
                  <span className="tvx-nums block text-xs text-slate-500">
                    {plural(c.page_count || 0, 'page')} ·{' '}
                    {plural(c.question_count, 'question')} detected · {fileSize(c.byte_size)}
                  </span>
                </span>
                {c.licence_confirmed_at && <Badge tone="success">Licence confirmed</Badge>}
              </button>
            ))}
          </div>
          <Strip tone="quiet">
            Uploading a new case — with its licence confirmation, parsing and exhibit review —
            arrives in the next phase. For now, choose one already in your school.
          </Strip>
        </Card>
      )}

      {step === 2 && (
        <Card
          title="Which question will the students answer?"
          subtitle="One question per lab in this version. Students see the whole document either way."
        >
          {caseQuestions.length === 0 && (
            <Strip tone="caution">
              This case has no questions recorded yet. Writing your own is the primary path —
              most licensed cases keep their questions in the teaching note — and the question
              editor arrives with case upload in the next phase.
            </Strip>
          )}
          <div className="space-y-2">
            {caseQuestions.map((q) => (
              <button
                key={q.id}
                type="button"
                onClick={() => setQuestionId(q.id)}
                className={`block w-full rounded-lg border px-3.5 py-3 text-left transition ${
                  questionId === q.id
                    ? 'border-blue-200 bg-blue-50'
                    : 'border-slate-200 bg-white hover:bg-slate-50'
                }`}
              >
                <span className="mb-1 flex items-center gap-2">
                  <span className="text-sm font-semibold text-slate-800">
                    Question {q.number}
                  </span>
                  <Badge tone={q.origin === 'extracted' ? 'neutral' : 'indigo'}>
                    {q.origin === 'extracted' ? 'Extracted from the document' : 'Written by you'}
                  </Badge>
                </span>
                <span className="block text-sm text-slate-600">{q.text}</span>
              </button>
            ))}
          </div>
        </Card>
      )}

      {step === 3 && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-[1fr_360px]">
          <div className="space-y-6">
            <Card
              title="Set by Teevrix"
              subtitle="These three hold in every lab, at every institution. No teacher, administrator or student can change them, and nothing said inside a conversation can loosen them."
            >
              <div>
                {LOCKED_RAILS.map((r) => (
                  <ControlRow
                    key={r.id}
                    locked
                    label={r.label}
                    description={r.description}
                  />
                ))}
              </div>
            </Card>

            <Card
              title="Yours to set"
              subtitle="Seven choices about how much the copilot may do for this cohort. The summary on the right updates as you change them."
            >
              <div>
                <ControlRow
                  label="Explain concepts and frameworks"
                  description={
                    config.explain_concepts
                      ? 'It can teach the analytical tools the question needs, including worked examples that are not about this case’s decision.'
                      : 'It will say you have turned this off and point students at your module material.'
                  }
                  checked={config.explain_concepts}
                  onChange={(v) => setConfig({ ...config, explain_concepts: v })}
                />
                <ControlRow
                  label="Answer questions about the company and market"
                  description={
                    config.case_background
                      ? 'Factual background drawn from the case material.'
                      : 'It will point students back to the case text instead.'
                  }
                  checked={config.case_background}
                  onChange={(v) => setConfig({ ...config, case_background: v })}
                />
                <ControlRow
                  label="Allow information beyond the case"
                  description={
                    config.allow_outside_info
                      ? 'It may use outside figures and events, and will say when something comes from outside the case. It draws on general knowledge, which is neither verified nor current.'
                      : 'It is restricted to the case material. Requests for current figures are refused and redirected to what the exhibits show.'
                  }
                  checked={config.allow_outside_info}
                  onChange={(v) => setConfig({ ...config, allow_outside_info: v })}
                />
                <ControlRow
                  label="Require a position before deep discussion"
                  description={
                    config.require_position_first
                      ? 'It will not engage with the substance until the student commits a stance of their own.'
                      : 'Students may explore the question before committing a position. It still never supplies one.'
                  }
                  checked={config.require_position_first}
                  onChange={(v) => setConfig({ ...config, require_position_first: v })}
                />
                <ControlRow
                  label="Comment on the student’s own writing"
                  description={
                    config.comment_on_writing
                      ? 'It critiques structure, clarity and whether a claim is supported. It never rewrites.'
                      : 'It will not comment on draft writing.'
                  }
                  checked={config.comment_on_writing}
                  onChange={(v) => setConfig({ ...config, comment_on_writing: v })}
                />
              </div>

              <div className="mt-5 space-y-5">
                <Field label="Challenge the student’s reasoning">
                  <ChoiceCards
                    value={config.challenge_strength}
                    onChange={(v) => setConfig({ ...config, challenge_strength: v })}
                    options={[
                      { value: 'light', label: 'Light', detail: 'Tests the weak point once.' },
                      { value: 'moderate', label: 'Moderate', detail: 'Presses until answered.' },
                      { value: 'forceful', label: 'Forceful', detail: 'Concedes very little.' },
                    ]}
                  />
                </Field>

                <Field
                  label="Writing into the student’s document"
                  hint="Every passage written this way is checked against what the student actually said before it reaches their document. If it cannot be traced to their own material, it is not written — the copilot tells them what is missing instead."
                >
                  <ChoiceCards
                    columns={4}
                    value={config.drafting}
                    onChange={(v) => setConfig({ ...config, drafting: v })}
                    options={[
                      { value: 'off', label: 'Off', detail: 'Reads and critiques only.' },
                      { value: 'dictation', label: 'Dictation', detail: 'Renders what they said.' },
                      {
                        value: 'student_material',
                        label: 'Student material',
                        detail: 'Organises their own words.',
                      },
                      {
                        value: 'full_conversation',
                        label: 'Full conversation',
                        detail: 'Draws on anything discussed.',
                      },
                    ]}
                  />
                </Field>
              </div>
            </Card>
          </div>

          <div className="lg:sticky lg:top-6 lg:self-start">
            <Card
              title="What your students will experience"
              subtitle="In plain words, from the settings you have chosen."
            >
              <ul className="space-y-2.5">
                {experienceLines(config).map((line, i) => (
                  <li key={i} className="flex gap-2.5 text-sm">
                    <Icon
                      name={line.ok ? 'tick' : 'cross'}
                      className={`mt-0.5 h-4 w-4 flex-none ${
                        line.ok ? 'text-green-700' : 'text-amber-700'
                      }`}
                    />
                    <span className="text-slate-600">{line.text}</span>
                  </li>
                ))}
              </ul>
              <p className="mt-4 border-t border-slate-100 pt-3 text-xs text-slate-500">
                Once a student begins, their session keeps the rails it started under, whatever
                you change afterwards.
              </p>
            </Card>
          </div>
        </div>
      )}

      {step === 4 && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-[1fr_340px]">
          <div className="space-y-6">
            <Card title="Who sits this lab">
              <Field label="Cohort">
                <select
                  className={INPUT}
                  value={cohortId || ''}
                  onChange={(e) => setCohortId(Number(e.target.value) || null)}
                >
                  <option value="">Choose a cohort…</option>
                  {(cohorts.data?.cohorts || []).map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.programme ? `${c.programme} — ${c.name}` : c.name} ({c.student_count}{' '}
                      students)
                    </option>
                  ))}
                </select>
              </Field>
            </Card>

            <Card title="Lab title and retention">
              <div className="space-y-4">
                <Field label="Lab title" hint="What your students see in their assignment list.">
                  <input
                    className={INPUT}
                    value={title}
                    onChange={(e) => setTitle(e.target.value)}
                    placeholder={chosenCase?.title || 'Give the lab a title'}
                  />
                </Field>
                <Field
                  label="Retention"
                  hint="Applies to the case file and every transcript taken against it, measured from when the window closes."
                >
                  <ChoiceCards
                    value={retention}
                    onChange={setRetention}
                    options={[
                      { value: 6, label: '6 months' },
                      { value: 12, label: '12 months' },
                      { value: 24, label: '24 months' },
                    ]}
                  />
                </Field>
              </div>
            </Card>
          </div>

          <div className="lg:sticky lg:top-6 lg:self-start">
            <Card title="Ready to save">
              <dl className="space-y-2 text-sm">
                {[
                  ['Case', chosenCase?.title],
                  ['Question', questionId ? `Question ${caseQuestions.find((q) => q.id === questionId)?.number}` : '—'],
                  ['Guardrails', `3 locked · 7 set by you · ${config.challenge_strength} challenge`],
                  ['Cohort', (cohorts.data?.cohorts || []).find((c) => c.id === cohortId)?.name || 'Not chosen'],
                  ['Retention', `${retention} months`],
                ].map(([k, v]) => (
                  <div key={k} className="flex gap-3">
                    <dt className="w-24 flex-none text-slate-500">{k}</dt>
                    <dd className="min-w-0 flex-1 text-slate-700">{v || '—'}</dd>
                  </div>
                ))}
              </dl>
              <button
                type="button"
                className={`${BTN_PRIMARY} mt-4 w-full`}
                onClick={save}
                disabled={busy}
              >
                {busy ? 'Saving…' : 'Save as draft'}
              </button>
              <p className="mt-2 text-xs text-slate-500">
                Saved as a draft. Publishing — which opens the window to your cohort — arrives
                with the window controls in the next phase.
              </p>
            </Card>
          </div>
        </div>
      )}

      <footer className="mt-6 flex items-center gap-3 border-t border-slate-200 pt-4">
        <button
          type="button"
          className={BTN_SECONDARY}
          onClick={() => setStep((s) => Math.max(s - 1, 1))}
          disabled={step === 1}
        >
          ← Back
        </button>
        {step < 4 && (
          <button type="button" className={BTN_PRIMARY} onClick={next}>
            {STEPS[step].title} →
          </button>
        )}
        {/* An inline blocker, not a disabled button: the design states what is
            missing rather than leaving the reader to work it out. */}
        {blocker && <span className="text-sm text-amber-700">{blocker}</span>}
      </footer>
    </>
  )
}
