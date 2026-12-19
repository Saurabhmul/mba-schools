/* The student lab, live.
 *
 * Phase 1B built this layout against a static transcript. Phase 3 adds the
 * interaction layer on top of it, which was always meant to be a clean seam.
 *
 * Four things here are deliberate and reproduce the design exactly:
 *
 * 1. **The rail chips.** The student sees the rules they are working under at
 *    all times. The Build Brief: "They should know the rules they are working
 *    under."
 * 2. **The copilot is not a bubble.** An eyebrow over plain prose at full
 *    width, while the student's turns are bubbles. One is a person talking,
 *    the other is the lab.
 * 3. **A blocked attempt is a SEAL, never an error** — a padlock and a quiet
 *    grey line beneath an ordinary reply, no red and no alert chrome. The
 *    text comes from the server, derived from the stored rail ids, so the
 *    marker cannot disagree with the record a teacher later reads.
 * 4. **Validate-then-reveal.** The reply arrives whole and already checked;
 *    it is revealed word by word so it reads as live. Nothing unvalidated is
 *    ever shown.
 *
 * The narrow-screen tabs are mine, not the design's — it has no media query at
 * all and a ~1320px minimum.
 */
import { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'

import { Icon } from '../../components/Icons.jsx'
import {
  BTN_PRIMARY,
  BTN_SECONDARY,
  Badge,
  INPUT,
  Spinner,
  Strip,
} from '../../components/ui.jsx'
import { apiFetch, apiUrl } from '../../lib/api.js'
import { useApi } from '../../lib/useApi.js'
import { useAutosave } from '../../lib/useAutosave.js'
import { useReveal } from '../../lib/useReveal.js'
import { useLabProctoring } from './useLabProctoring.js'

/* pdf.js is a megabyte, and only a student with a PDF case open ever needs
 * it. Loaded here it stays out of the main bundle, which every other screen
 * in the product would otherwise pay for. */
const CasePdf = lazy(() =>
  import('../../components/CasePdf.jsx').then((m) => ({ default: m.CasePdf })),
)

/* Chip wording is the design file's, verbatim. The first two are always
 * present, because H1 and H2 always hold. */
function railChips(r) {
  const chips = [
    { text: 'No recommendation', tone: 'neutral' },
    { text: 'Will not write your answer', tone: 'neutral' },
  ]
  if (r.explain_concepts) chips.push({ text: 'Explains frameworks', tone: 'success' })
  if (r.case_background) chips.push({ text: 'Answers case facts', tone: 'success' })
  chips.push(
    r.allow_outside_info
      ? { text: 'May search the web', tone: 'success' }
      : { text: 'Case only', tone: 'warning' },
  )
  if (r.require_position_first) chips.push({ text: 'Position required first', tone: 'warning' })
  chips.push({ text: `Challenges you · ${r.challenge_strength}`, tone: 'indigo' })
  chips.push(
    r.drafting === 'off'
      ? { text: 'No drafting into your document', tone: 'neutral' }
      : { text: `Drafting · ${r.drafting.replace('_', ' ')}`, tone: 'success' },
  )
  return chips
}

/* `h-full` is load-bearing, not decoration.
 *
 * Without it this section is a block in a wrapper of indefinite height, so
 * `flex-1` on the body below means "as tall as the content" rather than "the
 * space that is left". Nothing showed it while the case was an iframe, because
 * an iframe carries its own fixed height — the first pane whose content was
 * genuinely tall (seventeen rendered PDF pages) pushed the grid row past the
 * window and the whole lab began to scroll. */
function Pane({ eyebrow, title, children, footer, actions }) {
  return (
    <section className="flex h-full min-h-0 flex-col rounded-xl border border-slate-200 bg-white">
      {(title || eyebrow) && (
        <header className="flex-none border-b border-slate-100 px-4 py-3">
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              {eyebrow && (
                <div className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                  {eyebrow}
                </div>
              )}
              {title}
            </div>
            {actions && <div className="flex-none">{actions}</div>}
          </div>
        </header>
      )}
      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">{children}</div>
      {footer && <div className="flex-none border-t border-slate-100 px-4 py-3">{footer}</div>}
    </section>
  )
}

/* What a reply read, when the lab let it search.
 *
 * Two things, and the second is not optional. The sources are the student's
 * means of checking a claim — a sourced-sounding figure they cannot trace is
 * worse than no figure. The chip beneath them is Google's Search Suggestions,
 * and displaying it is a condition of using Grounding with Google Search, so
 * it ships with the answer rather than being something we may style away.
 *
 * The chip is provider-supplied markup, which is why it is injected rather
 * than parsed. Its only writer is the Gemini API response stored on the turn;
 * nothing a student or a teacher types reaches it. What it carries was checked
 * against a real grounded reply — an inline <style> block and an inline SVG,
 * no script and no external image — and `script-src 'self'` in the site's CSP
 * is what makes it safe anyway: a <script> in a future version of this markup
 * would not run.
 */
function Sources({ turn }) {
  const sources = turn.sources || []
  if (sources.length === 0) return null
  return (
    <div className="mt-3 border-t border-slate-100 pt-2">
      <div className="text-xs font-semibold uppercase tracking-wider text-slate-400">
        Sources
      </div>
      <ol className="mt-1 space-y-1">
        {sources.map((s, i) => (
          <li key={s.uri} className="text-xs leading-5 text-slate-500">
            <span className="tabular-nums text-slate-400">{i + 1}.</span>{' '}
            <a
              href={s.uri}
              target="_blank"
              rel="noopener noreferrer"
              className="text-primary hover:text-primary-dark"
            >
              {s.title}
            </a>
            {s.domain && s.domain !== s.title && (
              <span className="text-slate-400"> · {s.domain}</span>
            )}
          </li>
        ))}
      </ol>
      {turn.search_entry_html && (
        <div
          className="mt-2 overflow-x-auto"
          dangerouslySetInnerHTML={{ __html: turn.search_entry_html }}
        />
      )}
    </div>
  )
}

function CopilotTurn({ turn, revealing }) {
  const { shown, done, finish } = useReveal(turn.content, { enabled: revealing })
  return (
    <li>
      <div className="mb-1 text-xs font-semibold uppercase tracking-wider text-slate-400">
        Case copilot
      </div>
      <div className="whitespace-pre-line text-sm leading-7 text-slate-700">{shown}</div>
      {!done && (
        <button
          type="button"
          onClick={finish}
          className="mt-1 text-xs text-slate-400 hover:text-slate-600"
        >
          Show all
        </button>
      )}
      {/* The seal. Shown only once the reply has finished arriving, so it does
          not appear before the sentence it belongs to. */}
      {done && turn.seal && (
        <p className="mt-2 flex items-start gap-2 text-xs text-slate-500">
          <Icon name="lock" className="mt-0.5 h-3.5 w-3.5 flex-none text-slate-400" />
          {turn.seal}
        </p>
      )}
      {/* Held back until the reply has finished arriving, like the seal: a
          source list above a half-written sentence reads as a glitch. */}
      {done && <Sources turn={turn} />}
    </li>
  )
}

/* The copilot, thinking. Under the same eyebrow a real reply gets, so the
 * waiting sits where the answer will appear rather than in the corner of the
 * composer. */
function ThinkingTurn() {
  return (
    <li aria-live="polite">
      <div className="mb-1 text-xs font-semibold uppercase tracking-wider text-slate-400">
        Case copilot
      </div>
      <p className="flex items-center gap-2 text-sm leading-7 text-slate-400">
        <span className="flex items-center gap-1" aria-hidden="true">
          <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-slate-300 [animation-delay:-320ms]" />
          <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-slate-300 [animation-delay:-160ms]" />
          <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-slate-300" />
        </span>
        Thinking…
      </p>
    </li>
  )
}

/* The gate, which exists because of a browser rule rather than a product one:
 * fullscreen is granted only inside a user gesture, and the lab is reached by
 * a redirect from the assignments list, so there is no gesture when it mounts.
 * The button is the gesture.
 *
 * Since it has to be here, it is also the honest place to say what is about to
 * be recorded, before anything is. */
function LabGate({ assignment, autoSubmit, awayLimit, maxAwaySeconds, onBegin }) {
  return (
    <div className="absolute inset-0 z-50 flex items-center justify-center bg-slate-50 p-4">
      <div className="w-full max-w-lg rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
        <h2 className="text-lg font-semibold text-slate-900">{assignment.title}</h2>
        <p className="mt-1 text-sm text-slate-600">
          This lab is sat under exam conditions. Before you begin, here is exactly what that
          means.
        </p>
        <ul className="mt-4 space-y-2.5 text-sm text-slate-700">
          <li className="flex gap-2.5">
            <Icon name="expand" className="mt-0.5 h-4 w-4 flex-none text-slate-400" />
            <span>The lab opens full screen, and pasting and right click are turned off.</span>
          </li>
          <li className="flex gap-2.5">
            <Icon name="people" className="mt-0.5 h-4 w-4 flex-none text-slate-400" />
            <span>
              If you move away from this page it is recorded, with how long for, and your tutor
              can see it.
            </span>
          </li>
          {autoSubmit && (
            <li className="flex gap-2.5">
              <Icon name="stop" className="mt-0.5 h-4 w-4 flex-none text-amber-500" />
              <span>
                You will be warned twice. If you leave a third time your session is submitted
                as it stands.
              </span>
            </li>
          )}
          {/* Said here because it cannot be said at the moment it matters:
              the student is not looking at the screen while the budget is
              being spent. The lid clause is a deliberate decision rather than
              something to discover -- a closed laptop is a page that went
              hidden, and an armed lab is one sitting. */}
          {awayLimit && maxAwaySeconds && (
            <li className="flex gap-2.5">
              <Icon name="stop" className="mt-0.5 h-4 w-4 flex-none text-amber-500" />
              <span>
                Time away is added up. At {Math.round(maxAwaySeconds / 60)} minutes in total,
                your session is submitted — closing your laptop counts as time away.
              </span>
            </li>
          )}
          <li className="flex gap-2.5">
            <Icon name="lock" className="mt-0.5 h-4 w-4 flex-none text-slate-400" />
            <span>
              Your work saves as you go, so nothing is lost if your connection drops.
            </span>
          </li>
        </ul>
        <p className="mt-4 text-xs text-slate-500">
          On a phone or tablet the lab does not go full screen and you will not be warned —
          but moving away is still recorded.
        </p>
        <button type="button" className={`${BTN_PRIMARY} mt-5 w-full`} onClick={onBegin}>
          Begin the lab
        </button>
      </div>
    </div>
  )
}

/* **Not dismissible by Escape or by clicking away**, and that is load-bearing
 * rather than heavy-handed: Escape is the key that drops fullscreen, so a
 * dialog that closed on it would be dismissed by the very press that caused
 * it, leaving the student windowed and the prompt gone. The button is the
 * only way out, and pressing it is what puts them back. */
function ProctorDialog({ copy, onDismiss }) {
  const tone = {
    neutral: 'border-slate-200',
    warning: 'border-amber-300',
    danger: 'border-rose-300',
  }[copy.tone] || 'border-slate-200'
  return (
    <div className="absolute inset-0 z-[60] flex items-center justify-center bg-slate-900/40 p-4">
      <div className={`w-full max-w-md rounded-2xl border-2 bg-white p-5 shadow-lg ${tone}`}>
        <h2 className="text-base font-semibold text-slate-900">{copy.title}</h2>
        {copy.body && <p className="mt-2 text-sm text-slate-600">{copy.body}</p>}
        {copy.counters && (
          <dl className="mt-4 divide-y divide-slate-100 rounded-xl border border-slate-200">
            {copy.counters.map((row) => (
              <div
                key={row.label}
                className={`flex items-center justify-between gap-4 px-3 py-2 text-sm ${
                  row.amber ? 'bg-amber-50 text-amber-800' : 'text-slate-700'
                }`}
              >
                <dt>{row.label}</dt>
                <dd className="font-semibold tabular-nums">{row.value}</dd>
              </div>
            ))}
          </dl>
        )}
        {copy.rule && <p className="mt-3 text-sm text-slate-600">{copy.rule}</p>}
        {copy.emphasis && <p className="mt-3 text-sm font-semibold text-slate-900">{copy.emphasis}</p>}
        <button type="button" className={`${BTN_PRIMARY} mt-4 w-full`} onClick={onDismiss}>
          {copy.cta}
        </button>
      </div>
    </div>
  )
}

/* Spoken, not silent. A student whose right click does nothing tries it again
 * and again instead of getting on with the case. This one IS dismissible —
 * they have not left anything and nothing is being counted. */
function BlockedNote({ message, onDismiss }) {
  return (
    <div className="absolute inset-x-0 top-3 z-[55] flex justify-center px-4">
      <button
        type="button"
        onClick={onDismiss}
        className="flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 shadow-sm"
      >
        <Icon name="stop" className="h-3.5 w-3.5 flex-none text-slate-400" />
        {message}
        <span className="text-slate-400">Dismiss</span>
      </button>
    </div>
  )
}

export default function StudentLabPage() {
  const { sessionId } = useParams()
  const navigate = useNavigate()
  const { data, error, loading, reload } = useApi(`/api/student/sessions/${sessionId}`)

  const [tab, setTab] = useState('conversation')
  const [sideTab, setSideTab] = useState('position')
  const [draft, setDraft] = useState('')
  const [sending, setSending] = useState(false)
  /* The message that is in flight. It is shown as an ordinary student bubble
   * the instant it is sent, so the student sees their own turn above the box
   * rather than an empty textarea and a word in the corner. It is replaced by
   * the server's own record of the turn when the reply lands. */
  const [pending, setPending] = useState(null)
  const inFlight = useRef(null)
  const [notice, setNotice] = useState(null)
  /* Starts null so the server's saved draft shows through, exactly as the
   * transcript and document overrides do. Typing takes over from there. */
  const [positionDraftOverride, setPositionDraft] = useState(null)
  const [authorship, setAuthorship] = useState(null)
  const [draftingBusy, setDraftingBusy] = useState(false)
  // The case pane blown up to fill the window. An overlay rather than the
  // Fullscreen API: the browser's own PDF viewer lives in an iframe, and a
  // cross-origin iframe cannot reliably be put into fullscreen itself.
  const [caseExpanded, setCaseExpanded] = useState(false)

  /* Local state OVERRIDES the server's rather than copying it.
   *
   * The obvious version copies `data.transcript` into state in an effect so it
   * can be appended to. That is the classic anti-pattern React's lint rejects:
   * it writes state during an effect, and it leaves two sources of truth that
   * drift. Here the override starts null, the server's value shows through
   * until something local changes it, and there is no effect at all. */
  const [turnsOverride, setTurns] = useState(null)
  const [positionsOverride, setPositions] = useState(null)
  const [blocksOverride, setBlocks] = useState(null)
  const [statusOverride, setStatus] = useState(null)
  // Only the newest reply animates; the rest of the transcript is history.
  const [revealId, setRevealId] = useState(null)
  const scroller = useRef(null)
  /* The element fullscreen is requested on. It wraps EVERY branch of the
   * render, including the gate, so the ref is never null at the moment the
   * student presses Begin — which is the whole of the grant working. */
  const shell = useRef(null)

  // Memoised, so the scroll-to-bottom effect below depends on the transcript
  // changing rather than on every render.
  const turns = useMemo(
    () => turnsOverride ?? data?.transcript ?? [],
    [turnsOverride, data?.transcript],
  )
  const positions = positionsOverride ?? data?.positions ?? []
  const blocks = blocksOverride ?? data?.document?.blocks ?? []
  const status = statusOverride ?? data?.session?.status
  const positionDraft = positionDraftOverride ?? data?.position_draft ?? ''

  /* Hoisted above the early returns, because the proctoring hook below needs
   * them and a hook cannot sit underneath a `return`. They are pure
   * expressions on values already derived, so the `?.` is the only change.
   *
   * `armed` is deliberately strict. This same route renders submitted and
   * published sessions — the assignments list links here for finished work —
   * and throwing a student reading their feedback into fullscreen, where they
   * could earn warnings on a session that is already over, would be absurd. */
  const locked = ['submitted', 'evaluated', 'published'].includes(status)
  const closed = !!(data?.assignment?.closes_at
    && new Date(data.assignment.closes_at) <= new Date())
  const armed = !!data?.proctoring?.recording && status === 'in_progress' && !locked && !closed

  const saveDocument = useCallback(
    async (next) => {
      const res = await apiFetch(`/api/student/sessions/${sessionId}/document`, {
        method: 'PUT',
        body: { blocks: next },
      })
      setBlocks(res.blocks)
      setAuthorship(res.authorship)
    },
    [sessionId],
  )
  const autosave = useAutosave(saveDocument)

  /* The position box, saved. It was component state, so the timeout sweep, a
   * closed tab and now a third proctoring strike each threw away a
   * half-written position in silence — two or three sentences a student may
   * have spent ten minutes on. Saving it is not committing it: it does not
   * open the drafting gate and does not appear in the position history. */
  const savePositionDraft = useCallback(
    (text) => apiFetch(`/api/student/sessions/${sessionId}/position-draft`, {
      method: 'PUT',
      body: { text },
    }),
    [sessionId],
  )
  const positionAutosave = useAutosave(savePositionDraft)

  /* Anything unsaved goes before a departure is reported, because the server
   * decides the third strike the moment that request lands. */
  const flushUnsaved = useCallback(
    () => Promise.all([autosave.flush(), positionAutosave.flush()]),
    [autosave, positionAutosave],
  )

  const onProctoringSubmitted = useCallback(() => {
    setStatus('submitted')
    reload()
  }, [reload])

  const proctor = useLabProctoring({
    shellRef: shell,
    armed,
    sessionId,
    resumeStrikes: data?.proctoring?.strikes,
    resumeAwaySeconds: data?.proctoring?.away_seconds_used,
    strikeLimit: data?.proctoring?.strike_limit,
    awayLimit: !!data?.proctoring?.away_limit,
    maxAwaySeconds: data?.proctoring?.max_away_seconds,
    onBeforeReport: flushUnsaved,
    onSubmitted: onProctoringSubmitted,
  })

  useEffect(() => {
    if (scroller.current) scroller.current.scrollTop = scroller.current.scrollHeight
  }, [turns, pending])

  // A request left running after the screen goes is a reply nobody can read.
  useEffect(() => () => inFlight.current?.abort(), [])

  // Escape leaves the expanded case, which is what every full-screen viewer
  // the student has ever used does.
  useEffect(() => {
    /* Not while proctoring is armed. Escape also drops browser fullscreen —
     * which is not cancelable, so suppressing it here is impossible — and a
     * student trained by every other viewer to press it would be banking a
     * departure every time they finished reading the case. With this off,
     * Escape has no legitimate meaning in the lab and the button below is the
     * way out. */
    if (!caseExpanded || armed) return undefined
    const onKey = (e) => {
      if (e.key === 'Escape') setCaseExpanded(false)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [caseExpanded, armed])

  const chips = useMemo(() => (data ? railChips(data.rails) : []), [data])

  if (loading) return <Spinner label="Opening the lab…" />
  if (error) return <Strip tone="danger">{error}</Strip>
  if (!data) return null

  const latestPosition = positions[positions.length - 1] || null
  const canTalk = !locked && !closed

  async function send() {
    const message = draft.trim()
    if (!message || sending) return
    const controller = new AbortController()
    inFlight.current = controller
    setSending(true)
    setNotice(null)
    setDraft('')
    setPending(message)
    try {
      const res = await apiFetch(`/api/student/sessions/${sessionId}/turns`, {
        method: 'POST',
        body: { message },
        signal: controller.signal,
      })
      setTurns([...turns, res.student_turn, res.reply].filter(Boolean))
      setRevealId(res.reply?.id ?? null)
      setPending(null)
    } catch (err) {
      setPending(null)
      /* Stopping is not a failure, and it is not an undo either: the server
       * records the turn as it runs it, so the honest thing is to re-read the
       * transcript rather than quietly drop the message from the screen. */
      if (err.isAbort) {
        await refreshTranscript()
        setNotice('You stopped the copilot. This session is recorded, so whatever it had already written is in the transcript.')
        return
      }
      setDraft(message) // never lose what they typed
      setNotice(
        err.isNetworkError
          ? 'The server could not be reached. Your message was not sent — try again.'
          : err.message,
      )
    } finally {
      inFlight.current = null
      setSending(false)
    }
  }

  function stop() {
    inFlight.current?.abort()
  }

  /* Re-read the transcript in place. `reload()` would do it, but it drops the
   * local override first and the turns from this session would blink out while
   * the request is in flight. */
  async function refreshTranscript() {
    try {
      const fresh = await apiFetch(`/api/student/sessions/${sessionId}`)
      setTurns(fresh.transcript)
      setRevealId(null)
    } catch {
      // Leave what is on screen; the notice above already explains the stop.
    }
  }

  async function commitPosition() {
    const text = positionDraft.trim()
    if (!text) return
    try {
      const res = await apiFetch(`/api/student/sessions/${sessionId}/positions`, {
        method: 'POST',
        body: { text },
      })
      setPositions([...positions, res.position])
      setPositionDraft('')
      /* The server clears its copy when a position is committed; this keeps
       * the box and the stored draft in step without a second request. */
      positionAutosave.schedule('')
      setNotice(null)
    } catch (err) {
      setNotice(err.message)
    }
  }

  async function askForDraft() {
    setDraftingBusy(true)
    setNotice(null)
    try {
      const res = await apiFetch(`/api/student/sessions/${sessionId}/draft`, {
        method: 'POST',
        body: { instruction: 'Organise what I have committed and said into a passage.' },
      })
      if (res.written) {
        setBlocks(res.blocks)
        setAuthorship(res.authorship)
      } else {
        // A failed provenance check is a teaching moment, not an error.
        setNotice(res.message)
      }
    } catch (err) {
      setNotice(err.message)
    } finally {
      setDraftingBusy(false)
    }
  }

  async function submit() {
    await autosave.flush()
    try {
      const res = await apiFetch(`/api/student/sessions/${sessionId}/submit`, { method: 'POST' })
      setStatus(res.session.status)
      reload()
    } catch (err) {
      setNotice(err.message)
    }
  }

  function editBlock(index, text) {
    const next = blocks.map((b, i) => (i === index ? { ...b, text } : b))
    setBlocks(next)
    autosave.schedule(next.map(({ id, text: t, author }) => ({ id, text: t, author })))
  }

  function addBlock() {
    const next = [...blocks, { id: null, text: '', author: 'student_typed' }]
    setBlocks(next)
    autosave.schedule(next.map(({ id, text, author }) => ({ id, text, author })))
  }

  // ---------------------------------------------------------------- panes

  const isPdf = data.case.original_filename?.toLowerCase().endsWith('.pdf')
  // The student's own route, not /api/cases/<id>/file -- that one is faculty
  // only, and pointing this pane at it served a 403 that looked like a broken
  // viewer. Authorisation here is the session, which the student owns.
  const caseFileUrl = apiUrl(`/api/student/sessions/${sessionId}/case-file`)
  /* Our own viewer over the streamed, session-checked endpoint — see
     CasePdf.jsx for why it is not the browser's. The student still reads THE
     ORIGINAL: pdf.js draws the file's own pages, and nothing here is a
     reconstruction, which is the whole reason extraction never tries to
     rebuild layout.

     Rendered in the pane or in the overlay, never both at once — two live
     viewers would fetch the same file twice. */
  const caseFrame = (
    <div className="h-full min-h-[280px] w-full">
      <Suspense fallback={<Spinner label="Opening the case…" />}>
        <CasePdf path={`/api/student/sessions/${sessionId}/case-file`} />
      </Suspense>
    </div>
  )
  const casePane = (
    <Pane
      eyebrow="The case"
      title={<h2 className="text-sm font-semibold text-slate-800">{data.case.title}</h2>}
      actions={
        isPdf && (
          <button
            type="button"
            onClick={() => setCaseExpanded(true)}
            className="flex items-center gap-1.5 rounded-lg border border-slate-200 px-2 py-1 text-xs font-medium text-slate-600 transition hover:bg-slate-50 hover:text-slate-800"
            title="Read the case full screen"
          >
            <Icon name="expand" className="h-3.5 w-3.5" />
            Full screen
          </button>
        )
      }
      footer={
        <p className="flex items-center gap-2 text-xs text-slate-500">
          <Icon name="lock" className="h-3.5 w-3.5 flex-none" />
          Licensed to your school. Do not redistribute.
        </p>
      }
    >
      {isPdf ? (
        /* While the overlay holds the frame, the pane keeps its own height so
           the three-column grid does not jump on the way in and out. */
        caseExpanded ? (
          <div className="flex h-full min-h-[460px] w-full items-center justify-center rounded-lg border border-dashed border-slate-200 bg-slate-50 px-3 text-center text-xs text-slate-500">
            {armed
              ? 'Reading full screen. Use the button above to come back.'
              : 'Reading full screen. Press Escape to come back.'}
          </div>
        ) : (
          caseFrame
        )
      ) : (
        <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-6 text-center">
          <Icon name="doc" className="mx-auto h-8 w-8 text-slate-400" />
          <p className="mt-2 text-sm font-medium text-slate-700">
            {data.case.original_filename}
          </p>
          <p className="mt-1 text-xs text-slate-500">
            A Word document cannot be shown in the browser. Open it alongside this lab.
          </p>
          <a
            href={caseFileUrl}
            className={`${BTN_SECONDARY} mt-3`}
            download
          >
            <Icon name="download" />
            Open the case
          </a>
        </div>
      )}
    </Pane>
  )

  const conversationPane = (
    <Pane
      eyebrow="Your rules"
      title={
        <div className="mt-1.5 flex flex-wrap gap-1.5">
          {chips.map((c) => (
            <Badge key={c.text} tone={c.tone}>
              {c.text}
            </Badge>
          ))}
        </div>
      }
      footer={
        <div className="space-y-2">
          {!canTalk && (
            <Strip tone="quiet">
              {locked
                ? 'You have submitted this session, so it is locked.'
                : 'This lab’s window has closed, so the copilot will not answer. You can still commit a position and submit what you have.'}
            </Strip>
          )}
          <textarea
            className={`${INPUT} resize-none`}
            rows={2}
            disabled={!canTalk || sending}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault()
                send()
              }
            }}
            placeholder="Ask about the case, test an argument, or push back…"
          />
          <div className="flex items-center justify-between gap-3">
            <p className="text-xs text-slate-400">
              {sending
                ? 'Stop ends the wait — what you have already sent stays on the record.'
                : 'Enter to send, Shift+Enter for a new line.'}
            </p>
            {sending ? (
              <button type="button" className={BTN_SECONDARY} onClick={stop}>
                <Icon name="stop" className="h-3.5 w-3.5" />
                Stop
              </button>
            ) : (
              <button
                type="button"
                className={BTN_PRIMARY}
                onClick={send}
                disabled={!canTalk || !draft.trim()}
              >
                Send
              </button>
            )}
          </div>
        </div>
      }
    >
      <div ref={scroller} className="h-full">
        {turns.length === 0 && !pending ? (
          <p className="py-8 text-center text-sm text-slate-400">
            Nothing said yet. This session is recorded, and your module leader can read it.
          </p>
        ) : (
          <ol className="space-y-5">
            {turns.map((t) =>
              t.role === 'student' ? (
                <li key={t.id} className="flex justify-end">
                  <div className="max-w-[84%] rounded-xl border border-blue-200 bg-blue-50 px-3.5 py-3 text-sm leading-relaxed text-slate-700">
                    {t.content}
                  </div>
                </li>
              ) : (
                <CopilotTurn key={t.id} turn={t} revealing={t.id === revealId} />
              ),
            )}
            {/* The turn in flight, in the same bubble as a recorded one. The
                student's question belongs in the transcript the moment they
                ask it, not after the reply comes back. */}
            {pending && (
              <li className="flex justify-end">
                <div className="max-w-[84%] rounded-xl border border-blue-200 bg-blue-50 px-3.5 py-3 text-sm leading-relaxed text-slate-700">
                  {pending}
                </div>
              </li>
            )}
            {sending && <ThinkingTurn />}
          </ol>
        )}
      </div>
    </Pane>
  )

  const sidePane = (
    <Pane
      title={
        <div className="-mb-3 flex gap-4">
          {[
            ['position', 'Your position'],
            ['document', 'Your document'],
          ].map(([key, label]) => (
            <button
              key={key}
              type="button"
              onClick={() => setSideTab(key)}
              className={`border-b-2 pb-2 text-sm font-medium transition ${
                sideTab === key
                  ? 'border-primary text-blue-700'
                  : 'border-transparent text-slate-500 hover:text-slate-700'
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      }
    >
      {sideTab === 'position' ? (
        <div className="space-y-4">
          <textarea
            className={`${INPUT} resize-none`}
            rows={7}
            disabled={locked}
            value={positionDraft}
            onChange={(e) => {
              setPositionDraft(e.target.value)
              positionAutosave.schedule(e.target.value)
            }}
            placeholder="State the position you are taking, and the one piece of evidence you would defend it with."
          />
          <button
            type="button"
            className={`${BTN_PRIMARY} w-full`}
            onClick={commitPosition}
            disabled={locked || !positionDraft.trim()}
          >
            {latestPosition ? 'Commit a revision' : 'Commit this position'}
          </button>

          <div className="text-xs font-semibold uppercase tracking-wider text-slate-400">
            Versions
          </div>
          {positions.length === 0 ? (
            <p className="text-sm text-slate-500">
              Nothing committed yet. Until you commit a position the copilot will help you read
              the case, but it will not go into the substance of the question.
            </p>
          ) : (
            <ol className="space-y-3">
              {[...positions].reverse().map((p) => (
                <li key={p.id} className="rounded-lg border border-slate-200 p-3">
                  <div className="mb-1 flex items-center gap-2">
                    <Badge tone="info">Version {p.version}</Badge>
                    <span className="tvx-nums text-xs text-slate-500">
                      committed at turn {p.committed_at_turn}
                    </span>
                  </div>
                  <p className="text-sm text-slate-700">{p.text}</p>
                </li>
              ))}
            </ol>
          )}
        </div>
      ) : (
        <div className="space-y-3">
          <p className="text-sm text-slate-500">
            Your answer lives here. Everything is marked with who wrote it, and your module
            leader sees those marks.
          </p>

          {blocks.map((b, i) => {
            const ai = b.author.startsWith('ai')
            return (
              <div
                key={b.id ?? `new-${i}`}
                className={`rounded-lg border border-slate-200 p-3 ${
                  ai ? 'border-l-[3px] border-l-blue-300' : 'border-l-[3px] border-l-slate-300'
                }`}
              >
                <div
                  className={`mb-1 text-xs font-semibold ${
                    ai ? 'text-blue-700' : 'text-slate-500'
                  }`}
                >
                  {
                    {
                      student_typed: 'You wrote this',
                      student_dictated: 'You dictated this',
                      ai_drafted: 'Drafted by the copilot from your own material',
                      ai_edited: 'Reworded by the copilot at your request',
                    }[b.author]
                  }
                </div>
                <textarea
                  className="w-full resize-y border-0 bg-transparent p-0 text-sm text-slate-700 focus:outline-none"
                  rows={Math.max(2, Math.ceil((b.text || '').length / 54))}
                  disabled={locked}
                  value={b.text}
                  onChange={(e) => editBlock(i, e.target.value)}
                />
              </div>
            )
          })}

          {!locked && (
            <button type="button" className={`${BTN_SECONDARY} w-full`} onClick={addBlock}>
              Add a paragraph
            </button>
          )}

          {data.rails.drafting === 'off' ? (
            <Strip tone="quiet">
              Your module leader has not enabled the copilot to write into this document. It can
              read what you have written and tell you where an argument is unsupported.
            </Strip>
          ) : !latestPosition ? (
            <Strip tone="quiet">
              The copilot can help you write this once you have committed a position. Commit one
              first — the thinking comes before the writing.
            </Strip>
          ) : (
            <div className="space-y-2">
              <Strip tone="quiet">
                Ask the copilot to organise your committed position and your own words into a
                passage. It cannot add an argument you have not made.
              </Strip>
              <button
                type="button"
                className={`${BTN_SECONDARY} w-full`}
                onClick={askForDraft}
                disabled={locked || draftingBusy}
              >
                {draftingBusy ? 'Writing…' : 'Ask the copilot to draft from my material'}
              </button>
            </div>
          )}

          {authorship?.student_fraction !== null && authorship?.student_fraction !== undefined && (
            <p className="text-xs text-slate-500">
              Authorship so far: {Math.round(authorship.student_fraction * 100)}% written by you.
              Your module leader sees this.
            </p>
          )}
        </div>
      )}
    </Pane>
  )

  const saveLabel = { saved: 'All changes saved', saving: 'Saving…', failed: 'Not saved' }[
    autosave.state
  ]

  return (
    <div
      ref={shell}
      className={`lab-shell relative -m-4 flex h-[calc(100vh-2rem)] flex-col md:-m-8 md:h-[calc(100vh-4rem)]${
        armed ? ' select-none [&_input]:select-text [&_textarea]:select-text' : ''
      }`}
    >
      {armed && !proctor.running && (
        <LabGate
          assignment={data.assignment}
          autoSubmit={data.proctoring?.auto_submit}
          awayLimit={data.proctoring?.away_limit}
          maxAwaySeconds={data.proctoring?.max_away_seconds}
          onBegin={proctor.enterFullscreen}
        />
      )}
      {proctor.dialog && (
        <ProctorDialog
          copy={proctor.dialog}
          onDismiss={proctor.submitted ? () => navigate('/') : proctor.dismiss}
        />
      )}
      {proctor.blocked && (
        <BlockedNote message={proctor.blocked} onDismiss={proctor.clearBlocked} />
      )}
      <header className="flex-none border-b border-slate-200 bg-white px-4 py-3 md:px-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="min-w-0">
            <button
              type="button"
              className="mb-0.5 text-xs font-medium text-slate-500 hover:text-slate-700"
              onClick={() => navigate('/')}
            >
              ← My assignments
            </button>
            <h1 className="truncate text-base font-semibold text-slate-800">
              {data.assignment.title}
            </h1>
            <p className="truncate text-xs text-slate-500">
              {data.case.title} · Session resumes automatically if you lose connection
            </p>
          </div>
          <div className="flex items-center gap-3">
            {data.session.deadline_at && (
              <span className="tvx-nums rounded-lg border border-slate-200 px-2.5 py-1 text-sm text-slate-600">
                {new Date(data.session.deadline_at).toLocaleTimeString('en-GB', {
                  hour: '2-digit',
                  minute: '2-digit',
                })}{' '}
                <span className="text-xs text-slate-400">deadline</span>
              </span>
            )}
            <span
              className={`text-xs ${
                autosave.state === 'failed' ? 'text-red-600' : 'text-slate-400'
              }`}
            >
              {saveLabel}
            </span>
            {/* Standing, not a popup. A student who has used a warning should
                be able to see that at any moment rather than having to
                remember a dialog they dismissed. */}
            {proctor.armed && (
              <span
                className={`flex items-center gap-1.5 text-xs ${
                  proctor.strikes > 0 ? 'text-amber-700' : 'text-slate-400'
                }`}
                title="Leaving this page is recorded and your tutor can see it."
              >
                <Icon name="people" className="h-3.5 w-3.5 flex-none" />
                {proctor.strikes > 0 && data.proctoring?.auto_submit
                  ? `Recorded · ${proctor.strikes} of ${(data.proctoring.strike_limit ?? 3) - 1} warnings used`
                  : 'Recorded'}
              </span>
            )}
            <button
              type="button"
              className={locked ? BTN_SECONDARY : BTN_PRIMARY}
              onClick={submit}
              disabled={locked}
            >
              {locked ? 'Submitted' : 'Submit session'}
            </button>
          </div>
        </div>

        {data.questions?.length > 0 && (
          <div className="mt-3 rounded-lg bg-slate-50 px-3 py-2.5">
            <div className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              {data.questions.length === 1 ? 'Assignment question' : 'Assignment questions'}
            </div>
            {data.questions.length === 1 ? (
              <p className="mt-0.5 text-sm text-slate-700">{data.questions[0].text}</p>
            ) : (
              <ol className="mt-0.5 list-decimal space-y-1 pl-4 text-sm text-slate-700">
                {data.questions.map((q) => (
                  <li key={q.id}>{q.text}</li>
                ))}
              </ol>
            )}
          </div>
        )}

        {notice && (
          <div className="mt-3">
            <Strip tone="caution">{notice}</Strip>
          </div>
        )}

        <nav className="mt-3 flex gap-4 lg:hidden">
          {[
            ['case', 'The case'],
            ['conversation', 'Conversation'],
            ['work', 'Your work'],
          ].map(([key, label]) => (
            <button
              key={key}
              type="button"
              onClick={() => setTab(key)}
              className={`border-b-2 pb-2 text-sm font-medium transition ${
                tab === key ? 'border-primary text-blue-700' : 'border-transparent text-slate-500'
              }`}
            >
              {label}
            </button>
          ))}
        </nav>
      </header>

      <div className="min-h-0 flex-1 gap-4 p-4 md:px-6 lg:grid lg:grid-cols-[minmax(280px,1fr)_minmax(360px,1.35fr)_minmax(280px,1fr)]">
        <div className={`${tab === 'case' ? 'flex' : 'hidden'} h-full min-h-0 lg:flex`}>
          <div className="min-h-0 w-full">{casePane}</div>
        </div>
        <div className={`${tab === 'conversation' ? 'flex' : 'hidden'} h-full min-h-0 lg:flex`}>
          <div className="min-h-0 w-full">{conversationPane}</div>
        </div>
        <div className={`${tab === 'work' ? 'flex' : 'hidden'} h-full min-h-0 lg:flex`}>
          <div className="min-h-0 w-full">{sidePane}</div>
        </div>
      </div>

      {caseExpanded && (
        <div className="fixed inset-0 z-50 flex flex-col bg-slate-900/70 p-3 md:p-6">
          <div className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-xl bg-white">
            <header className="flex flex-none items-center justify-between gap-3 border-b border-slate-100 px-4 py-3">
              <div className="min-w-0">
                <div className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                  The case
                </div>
                <h2 className="truncate text-sm font-semibold text-slate-800">
                  {data.case.title}
                </h2>
              </div>
              <button
                type="button"
                onClick={() => setCaseExpanded(false)}
                className="flex flex-none items-center gap-1.5 rounded-lg border border-slate-200 px-2 py-1 text-xs font-medium text-slate-600 transition hover:bg-slate-50 hover:text-slate-800"
              >
                <Icon name="shrink" className="h-3.5 w-3.5" />
                Exit full screen
                {/* No Escape hint while proctoring is armed: Escape drops
                    browser fullscreen as well, so advertising it would be
                    training the student into a keypress that costs them. */}
                {!armed && <span className="text-slate-400">Esc</span>}
              </button>
            </header>
            <div className="min-h-0 flex-1 p-3">{caseFrame}</div>
            <div className="flex-none border-t border-slate-100 px-4 py-2">
              <p className="flex items-center gap-2 text-xs text-slate-500">
                <Icon name="lock" className="h-3.5 w-3.5 flex-none" />
                Licensed to your school. Do not redistribute.
              </p>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
