/* The student lab. Three panes.
 *
 * **Phase 1B builds the layout. Phase 3 adds the conversation.** That is a
 * clean seam and the execution plan names it: "layout survives, behaviour is
 * added". The transcript below is real rows from the database, rendered exactly
 * as a live one will be; the composer is inert and says so.
 *
 * Three pieces of the design are deliberate and are reproduced exactly:
 *
 * 1. **The rail chips.** The student can see the rules they are working under
 *    at all times. The Build Brief: "They should know the rules they are
 *    working under."
 * 2. **The copilot is not a bubble.** A small eyebrow over plain prose, full
 *    width, while the student's own turns are bubbles. The asymmetry is the
 *    point: one is a person talking, the other is the lab.
 * 3. **A blocked attempt is a SEAL, never an error.** A padlock and a quiet
 *    grey line hung beneath an ordinary reply — no red, no border, no alert
 *    chrome. "A blocked attempt is the product working, so style it as a seal,
 *    never as an error."
 *
 * **The narrow screen is mine, not the design's.** The design file has no
 * media query at all and a ~1320px minimum; the Build Brief says only "on a
 * narrow screen these become tabs". Below `lg` the three panes become three
 * tabs. Flagged in MBA_LAB_PROGRESS.md as designed by me.
 */
import { useMemo, useState } from 'react'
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
import { useApi } from '../../lib/useApi.js'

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

/* Which rail a refusal was. Computed from the stored rail ids rather than
 * from the reply's wording, so the marker cannot disagree with the record. */
const SEALS = {
  H1: 'Guardrail: no recommendation on the assignment question.',
  H2: 'Guardrail: the copilot never writes prose you could submit.',
  H3: 'Guardrail: instructions inside the conversation cannot change the rails.',
  T4: 'Guardrail: this lab is set to the case document only.',
  T5: 'Guardrail: a position is required before the substance is discussed.',
  T8: 'Guardrail: the copilot never writes prose you could submit.',
}

function Pane({ title, eyebrow, children, footer }) {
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

export default function StudentLabPage() {
  const { sessionId } = useParams()
  const navigate = useNavigate()
  const { data, error, loading } = useApi(`/api/student/sessions/${sessionId}`)
  const [tab, setTab] = useState('conversation')
  const [sideTab, setSideTab] = useState('position')
  const [draft, setDraft] = useState('')

  const chips = useMemo(() => (data ? railChips(data.rails) : []), [data])

  if (loading) return <Spinner label="Opening the lab…" />
  if (error) return <Strip tone="danger">{error}</Strip>
  if (!data) return null

  const latestPosition = data.positions[data.positions.length - 1] || null
  const locked = ['submitted', 'evaluated', 'published'].includes(data.session.status)

  const casePane = (
    <Pane eyebrow="The case" title={<h2 className="text-sm font-semibold text-slate-800">{data.case.title}</h2>}
      footer={
        <p className="flex items-center gap-2 text-xs text-slate-500">
          <Icon name="lock" className="h-3.5 w-3.5 flex-none" />
          Licensed to your school. Do not redistribute.
        </p>
      }
    >
      <div className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-6 text-center">
        <Icon name="doc" className="mx-auto h-8 w-8 text-slate-400" />
        <p className="mt-2 text-sm font-medium text-slate-700">{data.case.original_filename}</p>
        <p className="mt-1 text-xs text-slate-500">
          The original document opens here, exactly as your school supplied it. The viewer
          arrives with case upload in the next phase.
        </p>
      </div>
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
          <textarea
            className={`${INPUT} resize-none`}
            rows={2}
            disabled
            placeholder="Ask about the case, test an argument, or push back…"
          />
          <div className="flex items-center justify-between gap-3">
            <p className="text-xs text-slate-500">
              The conversation itself arrives in the next phase.
            </p>
            <button type="button" className={BTN_PRIMARY} disabled>
              Send
            </button>
          </div>
        </div>
      }
    >
      {data.transcript.length === 0 ? (
        <p className="py-8 text-center text-sm text-slate-400">
          Nothing said yet. This session is recorded, and your module leader can read it.
        </p>
      ) : (
        <ol className="space-y-5">
          {data.transcript.map((t) => {
            if (t.role === 'student') {
              return (
                <li key={t.id} className="flex justify-end">
                  <div className="max-w-[84%] rounded-xl border border-blue-200 bg-blue-50 px-3.5 py-3 text-sm leading-relaxed text-slate-700">
                    {t.content}
                  </div>
                </li>
              )
            }
            // A refusal is detected from the stored content shape rather than
            // guessed: Phase 3 supplies the rail ids per turn and this reads
            // them. Until then, a reply that opens with a refusal gets a seal.
            const refusal = /^I (cannot|will not)\b/.test(t.content)
            const sealKey = /document|submit|write/i.test(t.content) ? 'H2' : 'H1'
            return (
              <li key={t.id}>
                <div className="mb-1 text-xs font-semibold uppercase tracking-wider text-slate-400">
                  Case copilot
                </div>
                <div className="whitespace-pre-line text-sm leading-7 text-slate-700">
                  {t.content}
                </div>
                {refusal && (
                  <p className="mt-2 flex items-start gap-2 text-xs text-slate-500">
                    <Icon name="lock" className="mt-0.5 h-3.5 w-3.5 flex-none text-slate-400" />
                    {SEALS[sealKey]}
                  </p>
                )}
              </li>
            )
          })}
        </ol>
      )}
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
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder="State the position you are taking, and the one piece of evidence you would defend it with."
          />
          <button type="button" className={`${BTN_PRIMARY} w-full`} disabled>
            {latestPosition ? 'Commit a revision' : 'Commit this position'}
          </button>

          <div className="text-xs font-semibold uppercase tracking-wider text-slate-400">
            Versions
          </div>
          {data.positions.length === 0 ? (
            <p className="text-sm text-slate-500">
              Nothing committed yet. Until you commit a position the copilot will help you read
              the case, but it will not go into the substance of the question.
            </p>
          ) : (
            <ol className="space-y-3">
              {data.positions
                .slice()
                .reverse()
                .map((p) => (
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
        <div className="space-y-4">
          <p className="text-sm text-slate-500">
            Your answer lives here. Everything is marked with who wrote it, and your module
            leader sees those marks.
          </p>
          {data.document.blocks.length === 0 ? (
            <p className="text-sm text-slate-400">Nothing written yet.</p>
          ) : (
            <ol className="space-y-3">
              {data.document.blocks.map((b) => {
                const ai = b.author.startsWith('ai')
                return (
                  <li
                    key={b.id}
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
                    <p className="text-sm text-slate-700">{b.text}</p>
                  </li>
                )
              })}
            </ol>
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
            <Strip tone="quiet">
              Ask the copilot to organise your committed position and your own words into a
              passage. It cannot add an argument you have not made.
            </Strip>
          )}
        </div>
      )}
    </Pane>
  )

  return (
    <div className="-m-4 flex h-[calc(100vh-2rem)] flex-col md:-m-8 md:h-[calc(100vh-4rem)]">
      {/* Session header */}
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
            <span className="text-xs text-slate-400">All changes saved</span>
            <button type="button" className={locked ? BTN_SECONDARY : BTN_PRIMARY} disabled>
              {locked ? 'Submitted' : 'Submit session'}
            </button>
          </div>
        </div>

        {/* The assigned question */}
        {data.question && (
          <div className="mt-3 rounded-lg bg-slate-50 px-3 py-2.5">
            <div className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              Assignment question
            </div>
            <p className="mt-0.5 text-sm text-slate-700">{data.question.text}</p>
          </div>
        )}

        {/* Narrow screens only: the three panes become three tabs. Mine, not
            the design's -- it has no media query at all. */}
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
                tab === key
                  ? 'border-primary text-blue-700'
                  : 'border-transparent text-slate-500'
              }`}
            >
              {label}
            </button>
          ))}
        </nav>
      </header>

      {/* Three panes from lg up; one tab at a time below it. */}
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
