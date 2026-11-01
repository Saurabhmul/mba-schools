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
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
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
      ? { text: 'May use outside information', tone: 'success' }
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

function Pane({ eyebrow, title, children, footer }) {
  return (
    <section className="flex min-h-0 flex-col rounded-xl border border-slate-200 bg-white">
      {(title || eyebrow) && (
        <header className="flex-none border-b border-slate-100 px-4 py-3">
          {eyebrow && (
            <div className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              {eyebrow}
            </div>
          )}
          {title}
        </header>
      )}
      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">{children}</div>
      {footer && <div className="flex-none border-t border-slate-100 px-4 py-3">{footer}</div>}
    </section>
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
    </li>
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
  const [notice, setNotice] = useState(null)
  const [positionDraft, setPositionDraft] = useState('')
  const [authorship, setAuthorship] = useState(null)
  const [draftingBusy, setDraftingBusy] = useState(false)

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

  // Memoised, so the scroll-to-bottom effect below depends on the transcript
  // changing rather than on every render.
  const turns = useMemo(
    () => turnsOverride ?? data?.transcript ?? [],
    [turnsOverride, data?.transcript],
  )
  const positions = positionsOverride ?? data?.positions ?? []
  const blocks = blocksOverride ?? data?.document?.blocks ?? []
  const status = statusOverride ?? data?.session?.status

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

  useEffect(() => {
    if (scroller.current) scroller.current.scrollTop = scroller.current.scrollHeight
  }, [turns])

  const chips = useMemo(() => (data ? railChips(data.rails) : []), [data])

  if (loading) return <Spinner label="Opening the lab…" />
  if (error) return <Strip tone="danger">{error}</Strip>
  if (!data) return null

  const latestPosition = positions[positions.length - 1] || null
  const locked = ['submitted', 'evaluated', 'published'].includes(status)
  const closed =
    data.assignment.closes_at && new Date(data.assignment.closes_at) <= new Date()
  const canTalk = !locked && !closed

  async function send() {
    const message = draft.trim()
    if (!message || sending) return
    setSending(true)
    setNotice(null)
    setDraft('')
    try {
      const res = await apiFetch(`/api/student/sessions/${sessionId}/turns`, {
        method: 'POST',
        body: { message },
      })
      setTurns([...turns, res.student_turn, res.reply].filter(Boolean))
      setRevealId(res.reply?.id ?? null)
    } catch (err) {
      setDraft(message) // never lose what they typed
      setNotice(
        err.isNetworkError
          ? 'The server could not be reached. Your message was not sent — try again.'
          : err.message,
      )
    } finally {
      setSending(false)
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
  const casePane = (
    <Pane
      eyebrow="The case"
      title={<h2 className="text-sm font-semibold text-slate-800">{data.case.title}</h2>}
      footer={
        <p className="flex items-center gap-2 text-xs text-slate-500">
          <Icon name="lock" className="h-3.5 w-3.5 flex-none" />
          Licensed to your school. Do not redistribute.
        </p>
      }
    >
      {isPdf ? (
        /* The browser's own viewer, from the streamed, session-checked
           endpoint. The student reads THE ORIGINAL — nothing here is a
           reconstruction, which is the whole reason extraction never tries to
           rebuild layout. */
        <iframe
          title="The case document"
          src={apiUrl(`/api/cases/${data.case.id}/file`)}
          className="h-full min-h-[460px] w-full rounded-lg border border-slate-200"
        />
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
            href={apiUrl(`/api/cases/${data.case.id}/file`)}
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
              {sending ? 'Thinking…' : 'Enter to send, Shift+Enter for a new line.'}
            </p>
            <button
              type="button"
              className={BTN_PRIMARY}
              onClick={send}
              disabled={!canTalk || sending || !draft.trim()}
            >
              Send
            </button>
          </div>
        </div>
      }
    >
      <div ref={scroller} className="h-full">
        {turns.length === 0 ? (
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
            onChange={(e) => setPositionDraft(e.target.value)}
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
    <div className="-m-4 flex h-[calc(100vh-2rem)] flex-col md:-m-8 md:h-[calc(100vh-4rem)]">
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

        {data.question && (
          <div className="mt-3 rounded-lg bg-slate-50 px-3 py-2.5">
            <div className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              Assignment question
            </div>
            <p className="mt-0.5 text-sm text-slate-700">{data.question.text}</p>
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
        <div className={`${tab === 'case' ? 'flex' : 'hidden'} min-h-0 lg:flex`}>
          <div className="min-h-0 w-full">{casePane}</div>
        </div>
        <div className={`${tab === 'conversation' ? 'flex' : 'hidden'} min-h-0 lg:flex`}>
          <div className="min-h-0 w-full">{conversationPane}</div>
        </div>
        <div className={`${tab === 'work' ? 'flex' : 'hidden'} min-h-0 lg:flex`}>
          <div className="min-h-0 w-full">{sidePane}</div>
        </div>
      </div>
    </div>
  )
}
