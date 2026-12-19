/* Creating a case: one screen, five steps.
 *
 * **This was four screens and two sidebar entries, and that was the mistake.**
 * Uploading a document, checking what the AI read off it, choosing the
 * question, setting the rails and handing it to a cohort are one job a teacher
 * does once. Splitting them across "Upload a Case" and "Create Case Lab" meant
 * a teacher who had uploaded a document was finished as far as the interface
 * told them, and had no way of knowing that three more screens stood between
 * them and a student.
 *
 * **The flow is resumable, and the URL is the state.** `?case=` and `?step=`
 * are written on every move, so a teacher who closes the tab on step 3 reopens
 * it on step 3 from My Cases. That matters most at step 2: parsing a long PDF
 * takes a minute or two on the job queue, and nobody should have to watch it.
 * `?lab=` resumes a draft that already has a row, which is PATCHed rather than
 * created again -- otherwise coming back on Thursday would make a second one.
 *
 * **Title and retention are asked once, at step 1, and never again.** They used
 * to be asked on the upload screen and then again on the lab screen, where the
 * two answers went to two different tables and nothing reconciled them.
 *
 * **Step 1 is three sections in the order the decisions are taken: the
 * document, the title, then the licence.** Upload and the school's existing
 * library are tabs on the first, not one scrolling panel -- past half a dozen
 * cases, reuse buries the drop zone a first-time teacher came for. The title
 * stands alone and second because it was being missed at the foot of a screen
 * whose visible work was the upload, and a missed title names a cohort's
 * assignment after a filename. The licence and retention share the third: both
 * are the same governance question about the same document, and nothing in
 * either is answerable until a document exists, so all three appear only once
 * one does.
 *
 * The locked-rail wording is the design file's, verbatim, and it is deliberate.
 * The three platform rails are shown as visibly LOCKED rather than hidden:
 * "faculty confidence comes from seeing that some things are not configurable
 * by anyone."
 */
import { useEffect, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'

import { CaseReviewPanel } from '../../components/CaseReview.jsx'
import { Icon } from '../../components/Icons.jsx'
import { ParseProgress } from '../../components/ParseProgress.jsx'
import {
  BTN_PRIMARY,
  BTN_SECONDARY,
  Badge,
  Card,
  ChoiceCards,
  ControlRow,
  Field,
  EmptyState,
  INPUT,
  PageHeader,
  Spinner,
  Strip,
  Tabs,
} from '../../components/ui.jsx'
import { useAuth } from '../../context/auth.js'
import { apiFetch, apiUpload } from '../../lib/api.js'
import { AWAY_LIMIT_MINUTES } from '../../lib/integrity.js'
import { can } from '../../lib/auth.js'
import { fileSize, plural } from '../../lib/format.js'
import { useApi } from '../../lib/useApi.js'

/* PDF only. A Word file has no pages until something lays it out, so it comes
 * in as a single page with nothing to look at: no page numbers for a student
 * to cite, and no vision pass over an exhibit that is a picture rather than a
 * table. The server refuses one by name; this just keeps the file picker from
 * offering it. */
const ACCEPT = '.pdf,application/pdf'

/* Four steps, not five. Checking the parse and choosing the question used to
 * be two screens that showed the same list of questions back to back, and a
 * teacher reasonably read the second as being asked the same thing twice.
 *
 * `short` is the forward button's label and `title` is the page heading: the
 * heading can afford a sentence, a button cannot. */
const STEPS = [
  { n: 1, short: 'The case', title: 'The case', lede: 'The document your school has licensed.' },
  {
    n: 2,
    short: 'Confirm the questions',
    title: 'Confirm the questions you want students to answer',
    lede: 'Tick the ones that are the assignment. Your students read the whole document either way.',
  },
  {
    n: 3,
    short: 'Set the guardrails',
    title: 'Set the guardrails',
    lede: 'What the copilot may and may not do.',
  },
  {
    n: 4,
    short: 'Assign and open',
    title: 'Assign and open',
    lede: 'Who sits this case, and when.',
  },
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

const RETENTIONS = [
  { value: 6, label: '6 months' },
  { value: 12, label: '12 months' },
  { value: 24, label: '24 months' },
]

/** A datetime-local value is local wall time with no zone. The server stores
 *  naive UTC and reads a bare ISO string AS UTC, so sending the raw input value
 *  would silently shift the window by the campus's offset. */
function toInstant(local) {
  if (!local) return null
  const d = new Date(local)
  return Number.isNaN(d.getTime()) ? null : d.toISOString()
}

/** The same conversion back, for a window being resumed. `toISOString` would
 *  put UTC into a field the browser reads as local, which is the same bug in
 *  the other direction. */
function toLocalInput(instant) {
  if (!instant) return ''
  const d = new Date(instant)
  if (Number.isNaN(d.getTime())) return ''
  const pad = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(
    d.getHours(),
  )}:${pad(d.getMinutes())}`
}

export default function CaseFlowPage() {
  const auth = useAuth()
  const navigate = useNavigate()
  const inputRef = useRef(null)
  const [params, setParams] = useSearchParams()

  const caseId = Number(params.get('case')) || null
  const labId = Number(params.get('lab')) || null
  const step = Math.min(Math.max(Number(params.get('step')) || 1, 1), STEPS.length)

  // Step 1, the upload half.
  const [file, setFile] = useState(null)
  const [dragging, setDragging] = useState(false)
  const [licence, setLicence] = useState(false)
  const [progress, setProgress] = useState(null)
  // Step 1, the reuse half. Seeded from the URL so a resumed flow shows the
  // case it is already carrying -- and opens on the library tab, because that
  // is where the case it is carrying can be seen.
  const [existingId, setExistingId] = useState(caseId)
  const [source, setSource] = useState(caseId ? 'library' : 'upload')
  const [query, setQuery] = useState('')

  const [title, setTitle] = useState('')
  const [retention, setRetention] = useState(12)
  /* Exam conditions. **Seeded from the school's own default**, set once in
   * Administration → Institute Configurations, not hard-coded here and not
   * off. They were off by default and the result was three cases published in
   * a week that their author believed were proctored and none of which was.
   *
   * Starting at false and correcting on arrival would flash the wrong state;
   * null means "not known yet", and the card does not render until it is. */
  const [recording, setRecording] = useState(null)
  const [autoSubmit, setAutoSubmit] = useState(null)
  const [awayLimit, setAwayLimit] = useState(null)
  // A list, not an id: a teacher may set more than one question, and the
  // order they ticked them in is the order the copilot is briefed on.
  const [questionIds, setQuestionIds] = useState([])
  const [config, setConfig] = useState(DEFAULT_CONFIG)
  const [cohortId, setCohortId] = useState(null)
  const [opensAt, setOpensAt] = useState('')
  const [closesAt, setClosesAt] = useState('')

  const [blocker, setBlocker] = useState(null)
  const [busy, setBusy] = useState(false)
  // Only used by the published-case path, which saves on its own button
  // rather than on the one that opens a case to a batch.
  const [examSaved, setExamSaved] = useState(false)

  // Compiled by the server from the same object that compiles the system
  // brief. Doing it in JavaScript would be a second implementation of the same
  // logic -- exactly the drift the rule warns about: "if they ever drift apart,
  // the system is lying about its own guardrails".
  const [experience, setExperience] = useState([])

  const cases = useApi('/api/labs/cases')
  const cohorts = useApi('/api/cohorts')
  // The hook's path is never empty, so an unchosen case falls back to the list
  // endpoint and the payload is simply ignored until `caseId` exists.
  const caseDetail = useApi(caseId ? `/api/cases/${caseId}` : '/api/labs/cases')

  const detail = caseId ? caseDetail.data : null
  const status = detail?.case?.status
  const parsing = status === 'uploaded' || status === 'extracting'
  const questions = detail?.questions || []

  useEffect(() => {
    let ignore = false
    apiFetch('/api/labs/guardrail-preview', { method: 'POST', body: config })
      .then((res) => {
        if (!ignore) setExperience(res.lines)
      })
      .catch(() => {
        if (!ignore) setExperience([])
      })
    return () => {
      ignore = true
    }
  }, [config])

  // Parsing runs on the job queue, so step 2 polls rather than leaving the
  // teacher looking at a spinner forever. They can also just leave.
  const reloadCase = caseDetail.reload
  useEffect(() => {
    if (!parsing) return undefined
    // Two seconds, not four: the progress list counts pages one at a time, and
    // a counter that moves every four seconds reads as a stuck one.
    const timer = setInterval(reloadCase, 2000)
    return () => clearInterval(timer)
  }, [parsing, reloadCase])

  /* The school's exam-conditions default, for a case that has no row yet.
   * A resumed draft takes its own stored values instead, below. */
  useEffect(() => {
    if (labId) return undefined
    let ignore = false
    apiFetch('/api/institution/settings')
      .then((d) => {
        if (ignore) return
        setRecording(!!d.exam_conditions.integrity_recording)
        setAutoSubmit(!!d.exam_conditions.integrity_auto_submit)
        setAwayLimit(!!d.exam_conditions.integrity_away_limit)
      })
      .catch(() => {
        /* A school with no answer is not a reason to block a teacher from
         * building a case. Fall back to the safe pair -- off -- and let the
         * card say what it is, which is the whole point of showing it. */
        if (!ignore) {
          setRecording(false)
          setAutoSubmit(false)
          setAwayLimit(false)
        }
      })
    return () => {
      ignore = true
    }
  }, [labId])

  // Resuming a draft that already has a row: fill the form from it, once.
  //
  // Fetched here rather than through useApi, and every write happens in the
  // promise callback. The same rule as the bootstrap in App.jsx: a setState
  // run synchronously in an effect body cascades, and React's own lint rejects
  // it. One request, one state write, after an await.
  //
  // **Once per lab, and the guard is load-bearing.** `setParams` is memoised on
  // the current query string (react-router's own `useCallback(..., [navigate,
  // searchParams])`), so it is a new function every time `?step=` changes --
  // which `go()` does on every navigation. With it in the dependency array this
  // effect refetched on each step move and overwrote the form with the stored
  // row: a teacher who turned exam conditions on, stepped back to check the
  // guardrails and stepped forward again published a case with them off, and
  // the same happened silently to their rail edits, title and window.
  const [lab, setLab] = useState(null)
  const hydratedFor = useRef(null)
  const setParamsRef = useRef(setParams)
  useEffect(() => {
    setParamsRef.current = setParams
  }, [setParams])
  useEffect(() => {
    if (!labId || hydratedFor.current === labId) return undefined
    hydratedFor.current = labId
    let ignore = false
    apiFetch(`/api/labs/${labId}`)
      .then((d) => {
        if (ignore) return
        setLab(d.lab)
        // A draft resumed from My Cases arrives with only `lab` in the URL,
        // so stepping back from here would find no case to show. Fill it in
        // without touching the step, and without pushing a history entry the
        // Back button would have to be pressed twice to get past.
        if (d.lab.case?.id) {
          setParamsRef.current(
            (prev) => {
              if (prev.get('case')) return prev
              const p = new URLSearchParams(prev)
              p.set('case', String(d.lab.case.id))
              return p
            },
            { replace: true },
          )
        }
        setTitle(d.lab.title || '')
        setRetention(d.lab.retention_months || 12)
        setRecording(!!d.lab.integrity_recording)
        setAutoSubmit(!!d.lab.integrity_auto_submit)
        setAwayLimit(!!d.lab.integrity_away_limit)
        setCohortId(d.lab.cohort?.id || null)
        setQuestionIds((d.chosen_questions || []).map((q) => q.id))
        setOpensAt(toLocalInput(d.lab.opens_at))
        setClosesAt(toLocalInput(d.lab.closes_at))
        const g = d.guardrail_config
        if (g) {
          setConfig({
            explain_concepts: g.explain_concepts,
            case_background: g.case_background,
            challenge_strength: g.challenge_strength,
            allow_outside_info: g.allow_outside_info,
            require_position_first: g.require_position_first,
            comment_on_writing: g.comment_on_writing,
            drafting: g.drafting,
          })
        }
      })
      .catch((err) => {
        if (!ignore) setBlocker(err.message)
      })
    return () => {
      ignore = true
    }
  }, [labId])

  // A title the teacher has not typed follows the case they chose.
  const library = cases.data?.cases || []
  const chosenCase = library.find((c) => c.id === existingId) || null
  const touchedTitle = useRef(false)

  // Title, licence and retention have nothing to ask about until a document
  // is in hand, and a form that asks anyway is a form that gets skipped.
  const chosen = Boolean(file || existingId)
  const needle = query.trim().toLowerCase()
  const matches = needle
    ? library.filter((c) => (c.title || '').toLowerCase().includes(needle))
    : library

  function go(next, patch = {}) {
    setBlocker(null)
    const p = new URLSearchParams(params)
    Object.entries(patch).forEach(([k, v]) =>
      v == null ? p.delete(k) : p.set(k, String(v)),
    )
    p.set('step', String(next))
    setParams(p)
  }

  function chooseFile(next) {
    setFile(next || null)
    setBlocker(null)
    if (next) {
      setExistingId(null)
      setSource('upload')
      if (!touchedTitle.current) setTitle(next.name.replace(/\.pdf$/i, ''))
    }
  }

  function chooseExisting(c) {
    setExistingId(c.id)
    setFile(null)
    setBlocker(null)
    setSource('library')
    if (!touchedTitle.current) setTitle(c.title || '')
  }

  async function leaveStepOne() {
    if (!file && !existingId)
      return setBlocker('Upload a case document, or choose one from your case library.')
    // Asked of both paths, because the title is the assignment's name wherever
    // the document came from. It is pre-filled from the file or the case, so
    // this only fires for a teacher who cleared it.
    if (!title.trim()) return setBlocker('Give the case a title — your students see it.')
    // An already-uploaded case skips the upload entirely. It does not skip
    // step 2: the questions are chosen per assignment, not per case, and the
    // same case assigned twice is normally assigned different questions.
    if (existingId) {
      go(2, { case: existingId })
      return
    }
    // The server refuses it anyway, from the bytes rather than the name. This
    // just saves a teacher uploading 40 MB to be told so.
    if (!/\.pdf$/i.test(file.name))
      return setBlocker('This lab takes a PDF. Export the case as a PDF and upload that.')
    if (!licence) return setBlocker('Confirm the licence to continue.')

    setProgress(0)
    const form = new FormData()
    form.append('file', file)
    form.append('licence_confirmed', 'true')
    form.append('retention_months', String(retention))
    if (title) form.append('title', title)
    try {
      const res = await apiUpload('/api/cases', form, {
        onProgress: ({ sent }) => setProgress(Math.round(sent * 100)),
      })
      setProgress(null)
      setExistingId(res.case.id)
      go(2, { case: res.case.id })
    } catch (err) {
      setProgress(null)
      setBlocker(
        err.isNetworkError
          ? 'The server could not be reached, so nothing was uploaded.'
          : err.message,
      )
    }
  }

  async function leaveStepTwo() {
    if (parsing) return setBlocker('Still reading the document — this takes a minute or two.')
    if (status === 'failed') return setBlocker('The parse did not finish. Try again above.')
    if (questionIds.length === 0)
      return setBlocker('Tick at least one question for your students to answer.')
    if (!detail?.reviewed) {
      setBusy(true)
      try {
        await apiFetch(`/api/cases/${caseId}/confirm`, { method: 'POST' })
      } catch (err) {
        setBusy(false)
        return setBlocker(err.message)
      }
      setBusy(false)
    }
    go(3)
  }

  function toggleQuestion(id) {
    setBlocker(null)
    setQuestionIds((ids) => (ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id]))
  }

  function next() {
    setBlocker(null)
    if (step === 1) return leaveStepOne()
    if (step === 2) return leaveStepTwo()
    go(step + 1)
  }

  /** Save the draft, and optionally open it to the cohort in the same breath.
   *  The rail config is written as a new version every time, because a config
   *  is immutable once a session has started under it. */
  async function save({ publish }) {
    if (questionIds.length === 0)
      return setBlocker('Go back and tick at least one question first.')
    if (publish) {
      if (!cohortId) return setBlocker('Choose a batch to open this to.')
      if (!toInstant(opensAt) || !toInstant(closesAt))
        return setBlocker('Set when the case opens and closes.')
      if (new Date(closesAt) <= new Date(opensAt))
        return setBlocker('It has to close after it opens.')
    }

    setBusy(true)
    setBlocker(null)
    try {
      const cfg = await apiFetch('/api/labs/guardrail-configs', { method: 'POST', body: config })
      const body = {
        guardrail_config_id: cfg.id,
        case_question_ids: questionIds,
        cohort_id: cohortId,
        title: title || chosenCase?.title || detail?.case?.title,
        retention_months: retention,
        integrity_recording: recording,
        integrity_auto_submit: autoSubmit,
        integrity_away_limit: awayLimit,
      }
      let id = labId
      if (id) {
        await apiFetch(`/api/labs/${id}`, { method: 'PATCH', body })
      } else {
        const res = await apiFetch('/api/labs', {
          method: 'POST',
          body: { ...body, case_id: caseId },
        })
        id = res.lab.id
      }
      if (publish) {
        await apiFetch(`/api/labs/${id}/publish`, {
          method: 'POST',
          body: {
            cohort_id: cohortId,
            opens_at: toInstant(opensAt),
            closes_at: toInstant(closesAt),
          },
        })
      }
      navigate('/cases')
    } catch (err) {
      setBlocker(err.message)
    } finally {
      setBusy(false)
    }
  }

  /** Exam conditions alone, on a case that is already open.
   *
   *  A PATCH carrying nothing else: the server accepts exactly these two keys
   *  on a case that has sessions and refuses every other field, because the
   *  rest is what those sessions were taken under. */
  async function saveExamConditions() {
    setBusy(true)
    setBlocker(null)
    setExamSaved(false)
    try {
      const res = await apiFetch(`/api/labs/${labId}`, {
        method: 'PATCH',
        body: {
          integrity_recording: recording,
          integrity_auto_submit: autoSubmit,
          integrity_away_limit: awayLimit,
        },
      })
      setLab((prev) => ({ ...prev, ...res.lab }))
      setRecording(!!res.lab.integrity_recording)
      setAutoSubmit(!!res.lab.integrity_auto_submit)
      setAwayLimit(!!res.lab.integrity_away_limit)
      setExamSaved(true)
    } catch (err) {
      setBlocker(err.message)
    } finally {
      setBusy(false)
    }
  }

  const current = STEPS[step - 1]
  const canPublish = can(auth.permissions, 'assignment:publish')
  const locked = Boolean(lab && lab.window_state !== 'draft')

  /* Step 2 is two screens wearing one number. Until the parse lands there is
     nothing to confirm, so the heading says what is actually happening rather
     than asking for a decision the teacher cannot yet make.

     "Reading the document" verbatim, because that is the status My Cases
     already shows for this state (CasesPage STATES.parsing) and a teacher
     arriving from that list should land on the same words. */
  const heading =
    step === 2 && parsing
      ? {
          title: 'Reading the document',
          lede: 'Your students read the original. This is the copilot getting to know it.',
        }
      : current

  /* (b) No forward button until there is something to go forward to. It used
     to sit there through the whole parse and answer a click with "Still
     reading the document" -- a button whose only job was to refuse. */
  const showNext =
    step < STEPS.length &&
    !(step === 2 && (parsing || caseDetail.loading || status === 'failed'))

  // On the last step the footer renders no forward button, so STEPS[step] is
  // undefined there and this is never read.
  const nextLabel =
    progress !== null ? `Uploading… ${progress}%` : `${STEPS[step]?.short} →`

  return (
    <>
      <button
        type="button"
        className="mb-4 text-sm font-medium text-slate-500 hover:text-slate-700"
        onClick={() => navigate('/cases')}
      >
        ← Back to my cases
      </button>

      <PageHeader
        title={heading.title}
        lede={heading.lede}
        right={
          <div className="text-right">
            <div className="text-xs font-semibold text-slate-500">
              Step {step} of {STEPS.length}
            </div>
            <div className="mt-1.5 flex gap-1">
              {STEPS.map((s) => (
                <span
                  key={s.n}
                  className={`h-1 w-7 rounded-full ${s.n <= step ? 'bg-primary' : 'bg-slate-200'}`}
                />
              ))}
            </div>
          </div>
        }
      />

      {lab && lab.window_state !== 'draft' && (
        <Strip tone="caution">
          This case is already open to {lab.cohort?.name || 'a batch'}. Its question and rails
          are what those sessions were taken under and can no longer be changed.
        </Strip>
      )}

      {step === 1 && (
        <div className="space-y-6">
          <Card
            title="The case document"
            subtitle="Teevrix holds no case material. A case stays inside your school, is never shared with another institution, and is stored encrypted."
          >
            {/* Upload and reuse are the same decision taken two ways, so they
                are tabs rather than one long panel. The library used to sit
                under the drop zone behind a rule reading "or use a case
                already uploaded": by the ninth case that is a wall of other
                people's work between a first-time teacher and the button they
                came for. The tab is hidden entirely until there is a second
                way in. */}
            {library.length > 0 && (
              <div className="mb-4">
                <Tabs
                  value={source}
                  onChange={setSource}
                  options={[
                    { value: 'upload', label: 'Upload a document' },
                    { value: 'library', label: `Your case library (${library.length})` },
                  ]}
                />
              </div>
            )}

            {source === 'upload' ? (
              <>
                <div
                  onDragOver={(e) => {
                    e.preventDefault()
                    setDragging(true)
                  }}
                  onDragLeave={() => setDragging(false)}
                  onDrop={(e) => {
                    e.preventDefault()
                    setDragging(false)
                    chooseFile(e.dataTransfer.files?.[0])
                  }}
                  className={`rounded-lg border border-dashed px-6 py-9 text-center transition ${
                    dragging ? 'border-blue-300 bg-blue-50' : 'border-slate-300 bg-slate-50'
                  }`}
                >
                  {file ? (
                    <div className="flex items-center justify-center gap-3">
                      <Icon name="doc" className="h-6 w-6 flex-none text-red-700" />
                      <div className="min-w-0 text-left">
                        <div className="truncate text-sm font-medium text-slate-800">
                          {file.name}
                        </div>
                        <div className="tvx-nums text-xs text-slate-500">{fileSize(file.size)}</div>
                      </div>
                      <button
                        type="button"
                        className="text-sm font-medium text-primary underline"
                        onClick={() => chooseFile(null)}
                      >
                        Replace
                      </button>
                    </div>
                  ) : (
                    <>
                      <Icon name="doc" className="mx-auto h-7 w-7 text-slate-400" />
                      <p className="mt-2 text-sm font-medium text-slate-700">Drop a PDF here</p>
                      <p className="mt-1 text-xs text-slate-500">
                        Up to 40 MB. Stored encrypted and scoped to {auth.tenant?.name}.
                      </p>
                      <button
                        type="button"
                        className={`${BTN_SECONDARY} mt-3`}
                        onClick={() => inputRef.current?.click()}
                      >
                        Choose a file
                      </button>
                    </>
                  )}
                  <input
                    ref={inputRef}
                    type="file"
                    accept={ACCEPT}
                    className="sr-only"
                    onChange={(e) => {
                      chooseFile(e.target.files?.[0])
                      // Reset, so choosing the same file twice still fires a change.
                      e.target.value = ''
                    }}
                  />
                </div>

                {/* Dragging ignores the picker's filter, so a Word file still
                    reaches this screen. Say so here rather than letting the
                    upload travel to the server to be refused. */}
                {file && !/\.pdf$/i.test(file.name) && (
                  <div className="mt-3">
                    <Strip tone="caution">
                      This lab takes a PDF. In Word, use File › Save As (or Export) and choose
                      PDF, then drop that here — it keeps the page numbers your students will
                      cite, and lets exhibits that are pictures rather than tables be read.
                    </Strip>
                  </div>
                )}

                {library.length > 0 && (
                  <p className="mt-3 text-xs text-slate-500">
                    Used a case before?{' '}
                    <button
                      type="button"
                      className="font-medium text-primary underline"
                      onClick={() => setSource('library')}
                    >
                      Choose from the {plural(library.length, 'case')} in your library.
                    </button>
                  </p>
                )}
              </>
            ) : (
              /* Reuse. A case your school has already licensed and parsed does
                 not need licensing or parsing again -- a second cohort, or the
                 same cohort with different rails, starts here. */
              <>
                {/* Searching six rows is slower than reading them. The box
                    appears when the list stops fitting on a screen. */}
                {library.length > 6 && (
                  <div className="relative mb-3">
                    <Icon
                      name="search"
                      className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400"
                    />
                    <input
                      className={`${INPUT} pl-9`}
                      value={query}
                      onChange={(e) => setQuery(e.target.value)}
                      placeholder="Search your library by case title…"
                    />
                  </div>
                )}

                {matches.length === 0 ? (
                  <EmptyState title="No case in your library matches that.">
                    Clear the search to see all {plural(library.length, 'case')}, or upload the
                    document on the other tab.
                  </EmptyState>
                ) : (
                  <div className="max-h-[22rem] space-y-2 overflow-y-auto">
                    {matches.map((c) => (
                      <button
                        key={c.id}
                        type="button"
                        onClick={() => chooseExisting(c)}
                        className={`flex w-full items-center gap-3 rounded-lg border px-3 py-3 text-left transition ${
                          existingId === c.id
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
                            {plural(c.question_count, 'question')} · {fileSize(c.byte_size)}
                          </span>
                        </span>
                        {c.status === 'confirmed' && <Badge tone="success">Reviewed</Badge>}
                        {c.licence_confirmed_at && <Badge tone="neutral">Licence on file</Badge>}
                        <span className="text-sm font-medium text-primary">
                          {existingId === c.id ? 'Chosen' : 'Use'}
                        </span>
                      </button>
                    ))}
                  </div>
                )}

                <p className="mt-3 text-xs text-slate-500">
                  Showing {matches.length} of {library.length} · licensed to {auth.tenant?.name}.
                  Re-using a case keeps its licence record, and its guardrails are set fresh for
                  this assignment.
                </p>
              </>
            )}
          </Card>

          {/* A section of its own, and second, because it was being missed.
              The title sat under a heading reading "Title and retention", at
              the bottom of a screen whose real work was the upload, and a
              teacher who skipped it shipped a cohort an assignment named after
              a filename. Nothing to set until a document is chosen, so it
              appears with one. */}
          {chosen && (
            <Card
              title="Case title"
              subtitle="What you and your students see on the assignment list. Yours to change — the filename is only a starting point."
            >
              <Field label="Case title">
                <input
                  className={INPUT}
                  value={title}
                  onChange={(e) => {
                    touchedTitle.current = true
                    setTitle(e.target.value)
                  }}
                  placeholder="e.g. Uber — profitability or share? (Week 7)"
                />
              </Field>
            </Card>
          )}

          {/* The licence and how long the material is kept are one governance
              question asked once, so they are one section. Retention is asked
              for a reused case too: it is set per assignment, not per case,
              and the second cohort may close months after the first. */}
          {chosen && (
            <Card
              title="Licence confirmation"
              subtitle="Required before the case can be used. We record who confirmed it and when."
            >
              <div className="space-y-4">
                {file ? (
                  <>
                    <label className="flex cursor-pointer items-start gap-3 rounded-lg border border-slate-200 bg-slate-50 px-3.5 py-3">
                      <input
                        type="checkbox"
                        className="mt-0.5 h-4 w-4 flex-none accent-blue-500"
                        checked={licence}
                        onChange={(e) => setLicence(e.target.checked)}
                      />
                      <span className="text-sm text-slate-700">
                        I confirm that <strong>{auth.tenant?.name}</strong> holds a current licence
                        for this case and that its use here is permitted under the publisher’s
                        terms.
                      </span>
                    </label>
                    {licence && (
                      <p className="-mt-2 pl-7 text-xs text-slate-500">
                        Recorded against your account when you upload.
                      </p>
                    )}
                  </>
                ) : (
                  /* Already attested when it arrived in the school. Shown
                     rather than hidden: the teacher reusing it should see the
                     record they are relying on. */
                  <Strip tone="quiet">
                    {chosenCase?.licence_confirmed_at
                      ? `${auth.tenant?.name} confirmed a licence for this case on ${new Date(
                          chosenCase.licence_confirmed_at,
                        ).toLocaleDateString('en-GB', {
                          day: '2-digit',
                          month: 'short',
                          year: 'numeric',
                        })}. Re-using it here is covered by that confirmation.`
                      : `This case is already in ${auth.tenant?.name}, and its licence was confirmed when it was uploaded.`}
                  </Strip>
                )}

                <Field
                  label="Retention"
                  hint="Applies to the case file and every transcript taken against it, measured from the day it closes to students."
                >
                  <ChoiceCards value={retention} onChange={setRetention} options={RETENTIONS} />
                </Field>
              </div>
            </Card>
          )}
        </div>
      )}

      {step === 2 && (
        <>
          {caseDetail.loading && <Spinner />}
          {caseDetail.error && <Strip tone="danger">{caseDetail.error}</Strip>}

          {parsing && (
            <ParseProgress
              job={detail?.job}
              caseRow={detail?.case}
              filename={file?.name || chosenCase?.original_filename || detail?.case?.original_filename}
              onLeave={() => navigate('/cases')}
            />
          )}

          {status === 'failed' && (
            <Strip tone="danger">
              <strong>The parse did not finish.</strong> {detail?.case?.extraction_error}{' '}
              <button
                type="button"
                className="underline"
                onClick={async () => {
                  await apiFetch(`/api/cases/${caseId}/retry`, { method: 'POST' })
                  caseDetail.reload()
                }}
              >
                Try again
              </button>
            </Strip>
          )}

          {detail && !parsing && status !== 'failed' && (
            <div className="mt-6">
              <CaseReviewPanel
                caseId={caseId}
                data={detail}
                reload={caseDetail.reload}
                selected={questionIds}
                onToggle={toggleQuestion}
              />
            </div>
          )}
        </>
      )}

      {step === 3 && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-[1fr_360px]">
          <div className="min-w-0 space-y-6">
            <Card
              title="Set by Teevrix"
              subtitle="These three hold in every case, at every institution. No teacher, administrator or student can change them, and nothing said inside a conversation can loosen them."
            >
              <div>
                {LOCKED_RAILS.map((r) => (
                  <ControlRow key={r.id} locked label={r.label} description={r.description} />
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
                      ? 'It may search the web when a question needs current facts, and will say when something comes from outside the case. Students see the sources it used, and an outside figure it cannot attribute is refused.'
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

          <div className="min-w-0 lg:sticky lg:top-6 lg:self-start">
            <Card
              title="What your students will experience"
              subtitle="In plain words, from the settings you have chosen."
            >
              {experience.length === 0 ? (
                <p className="text-sm text-slate-400">Working out what this means…</p>
              ) : (
                <ul className="space-y-2.5">
                  {experience.map((line, i) => (
                    <li key={i} className="flex gap-2.5 text-sm">
                      <Icon
                        name={line.allowed ? 'tick' : 'cross'}
                        className={`mt-0.5 h-4 w-4 flex-none ${
                          line.allowed ? 'text-green-700' : 'text-amber-700'
                        }`}
                      />
                      <span className="text-slate-600">{line.text}</span>
                    </li>
                  ))}
                </ul>
              )}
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
          <div className="min-w-0 space-y-6">
            <Card title="Who sits this case">
              <Field label="Batch">
                <select
                  className={INPUT}
                  value={cohortId || ''}
                  onChange={(e) => setCohortId(Number(e.target.value) || null)}
                >
                  <option value="">Choose a batch…</option>
                  {(cohorts.data?.cohorts || []).map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.programme ? `${c.programme} — ${c.name}` : c.name} ({c.student_count}{' '}
                      students)
                    </option>
                  ))}
                </select>
              </Field>
            </Card>

            <Card
              title="The window"
              subtitle="When students can work on this. Needed to open it to a batch — a draft can be saved without one."
            >
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <Field label="Opens">
                  <input
                    type="datetime-local"
                    className={INPUT}
                    value={opensAt}
                    onChange={(e) => setOpensAt(e.target.value)}
                  />
                </Field>
                <Field label="Closes">
                  <input
                    type="datetime-local"
                    className={INPUT}
                    value={closesAt}
                    onChange={(e) => setClosesAt(e.target.value)}
                  />
                </Field>
              </div>
              <p className="mt-3 text-xs text-slate-500">
                Retention runs from the closing date: this case and its transcripts are deleted{' '}
                {retention} months after it closes.
              </p>
            </Card>

            {/* Exam conditions sit here, with the window and the time limit,
                rather than with the guardrails. A guardrail is compiled into
                the copilot's brief and shown to the student as one of their
                rules; this is about their screen, and saving it must not bump
                the rail version and make "the rails changed" true in an
                appeal that was really about proctoring. */}
            <Card
              title="Exam conditions"
              subtitle={
                locked
                  ? 'Changing these reaches sessions that start from now on. Students already working keep what they began under.'
                  : "Started from your school's default, in Administration → Institute Configurations. Change it here for this case only."
              }
            >
              <ControlRow
                label="Record when a student leaves the case"
                description="The case opens full screen, and pasting and right click are turned off. Every time a student moves away from the page it is timed and recorded, and you see a line per student on their report. Nothing is judged for you."
                checked={!!recording}
                onChange={(v) => {
                  setRecording(v)
                  if (!v) {
                    setAutoSubmit(false)
                    setAwayLimit(false)
                  }
                  setExamSaved(false)
                }}
              />
              <ControlRow
                label="Submit automatically after two warnings"
                description="On a laptop: the first two departures warn the student, and the third submits their session as it stands. Phones and tablets are never warned and never auto-submitted — a call is not cheating — but they are still recorded."
                checked={!!autoSubmit}
                onChange={(v) => {
                  setAutoSubmit(v)
                  if (!v) setAwayLimit(false)
                  setExamSaved(false)
                }}
                disabled={!recording}
              />
              <ControlRow
                label={`Submit after ${AWAY_LIMIT_MINUTES} minutes away in total`}
                description={`Strikes count how often a student left, never how long. This adds every departure's time together and submits the session when ${AWAY_LIMIT_MINUTES} minutes are spent. Short blips never add up; closing a laptop counts as time away, and students are told so before they begin.`}
                checked={!!awayLimit}
                onChange={(v) => {
                  setAwayLimit(v)
                  setExamSaved(false)
                }}
                disabled={!autoSubmit}
              />
              <p className="mt-3 text-xs text-slate-500">
                This sees another tab, window or app on the same laptop. It cannot see a second
                device, and a student is told what is recorded before they begin.
              </p>

              {/* A published case has no save in the right-hand column, because
                  its question and rails are what its sessions were taken under.
                  These two are the exception and get their own button: a
                  session froze its own copy when it started, so changing them
                  cannot reach anybody already working. Without this a teacher
                  who forgot the switch had to abandon the case and build
                  another one on the same document. */}
              {locked && (
                <div className="mt-5 flex items-center gap-3 border-t border-slate-200 pt-4">
                  <button
                    type="button"
                    className={BTN_PRIMARY}
                    onClick={saveExamConditions}
                    disabled={busy}
                  >
                    {busy ? 'Saving…' : 'Save exam conditions'}
                  </button>
                  {examSaved && <span className="text-sm text-slate-500">Saved.</span>}
                </div>
              )}
            </Card>
          </div>

          <div className="min-w-0 lg:sticky lg:top-6 lg:self-start">
            <Card title="Ready to save">
              <dl className="space-y-2 text-sm">
                {[
                  ['Case', title || chosenCase?.title || detail?.case?.title],
                  [
                    questionIds.length === 1 ? 'Question' : 'Questions',
                    questionIds.length
                      ? questionIds
                          .map((id) => questions.find((q) => q.id === id)?.number)
                          .filter(Boolean)
                          .map((n) => `Q${n}`)
                          .join(', ')
                      : 'None chosen',
                  ],
                  [
                    'Guardrails',
                    `3 locked · 7 set by you · ${config.challenge_strength} challenge`,
                  ],
                  /* **This line is the fix for the whole defect.** It is the
                     last thing read before Open to the batch, and while it
                     listed everything except exam conditions a teacher had no
                     moment anywhere in the product where they were told the
                     case would not be proctored. */
                  [
                    'Exam conditions',
                    recording === null ? null : recording ? (
                      autoSubmit ? (
                        awayLimit ? (
                          `Recording · auto-submit · ${AWAY_LIMIT_MINUTES} min away`
                        ) : (
                          'Recording · auto-submit'
                        )
                      ) : (
                        'Recording only'
                      )
                    ) : (
                      /* Amber, because "off" is the state that needs to be
                         noticed. Every other row here is neutral because every
                         other row is a choice the teacher just made on screen;
                         this one is a default they may never have looked at. */
                      <span className="text-amber-700">
                        Off — students can work in another tab
                      </span>
                    ),
                  ],
                  [
                    'Batch',
                    (cohorts.data?.cohorts || []).find((c) => c.id === cohortId)?.name ||
                      'Not chosen',
                  ],
                  ['Retention', `${retention} months`],
                ].map(([k, v]) => (
                  <div key={k} className="flex gap-3">
                    <dt className="w-24 flex-none text-slate-500">{k}</dt>
                    <dd className="min-w-0 flex-1 text-slate-700">{v || '—'}</dd>
                  </div>
                ))}
              </dl>

              {/* A case that is already open has no save at all, rather than
                  one that would be refused. Its sessions were taken under this
                  question and these rails, and that is what makes a transcript
                  explainable afterwards. */}
              {locked ? (
                <>
                  <button
                    type="button"
                    className={`${BTN_SECONDARY} mt-4 w-full`}
                    onClick={() => navigate('/evaluations')}
                  >
                    Go to evaluations
                  </button>
                  <p className="mt-2 text-xs text-slate-500">
                    Open to students since{' '}
                    {lab.opens_at
                      ? new Date(lab.opens_at).toLocaleDateString('en-GB', {
                          day: '2-digit',
                          month: 'short',
                          year: 'numeric',
                        })
                      : '—'}
                    . This is what those sessions are running under.
                  </p>
                </>
              ) : (
                <>
                  {canPublish && (
                    <button
                      type="button"
                      className={`${BTN_PRIMARY} mt-4 w-full`}
                      onClick={() => save({ publish: true })}
                      disabled={busy}
                    >
                      {busy ? 'Saving…' : 'Open to the batch'}
                    </button>
                  )}
                  <button
                    type="button"
                    className={`${BTN_SECONDARY} mt-2 w-full`}
                    onClick={() => save({ publish: false })}
                    disabled={busy}
                  >
                    Save as a draft
                  </button>
                  <p className="mt-2 text-xs text-slate-500">
                    A draft is kept in My Cases and picks up where you left it. Nothing reaches a
                    student until you open it.
                  </p>
                </>
              )}
            </Card>
          </div>
        </div>
      )}

      <footer className="mt-6 flex flex-wrap items-center gap-3 border-t border-slate-200 pt-4">
        <button
          type="button"
          className={BTN_SECONDARY}
          onClick={() => go(step - 1)}
          disabled={step === 1}
        >
          ← Back
        </button>
        {showNext && (
          <button
            type="button"
            className={BTN_PRIMARY}
            onClick={next}
            disabled={busy || progress !== null}
          >
            {nextLabel}
          </button>
        )}
        {/* An inline blocker, not a disabled button: the design states what is
            missing rather than leaving the reader to work it out. */}
        {blocker && <span className="text-sm text-amber-700">{blocker}</span>}
      </footer>
    </>
  )
}
