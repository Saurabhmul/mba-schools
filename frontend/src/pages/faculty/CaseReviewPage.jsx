/* The parse review.
 *
 * **The teacher is confirming that the AI understood the case**, not that we
 * reproduced it prettily — the student reads the original document either way.
 * That is what this screen is for, and it is why nothing here tries to render
 * a facsimile.
 *
 * **Nothing becomes a lab until this is confirmed.** A misread exhibit is the
 * single most likely cause of a bad session, and the teacher is the only person
 * who can catch it before students arrive. Parsing is an aid; the teacher is the
 * authority.
 *
 * **The question editor is the primary path.** Most licensed cases carry no
 * assignment questions at all — Harvard and Stanford keep them in the teaching
 * note — so the empty state here is a normal outcome, and says so.
 */
import { useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'

import { Icon } from '../../components/Icons.jsx'
import {
  BTN_DASHED,
  BTN_PRIMARY,
  BTN_SECONDARY,
  Badge,
  Card,
  EmptyState,
  INPUT,
  PageHeader,
  Spinner,
  Strip,
} from '../../components/ui.jsx'
import { apiFetch, apiUrl } from '../../lib/api.js'
import { plural } from '../../lib/format.js'
import { useApi } from '../../lib/useApi.js'

function QuestionRow({ caseId, question, onChanged }) {
  const [editing, setEditing] = useState(false)
  const [text, setText] = useState(question.text)
  const [title, setTitle] = useState(question.short_title || '')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)

  async function save() {
    setBusy(true)
    setError(null)
    try {
      await apiFetch(`/api/cases/${caseId}/questions/${question.id}`, {
        method: 'PATCH',
        body: { text, short_title: title },
      })
      setEditing(false)
      onChanged()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  async function remove() {
    setBusy(true)
    setError(null)
    try {
      await apiFetch(`/api/cases/${caseId}/questions/${question.id}`, { method: 'DELETE' })
      onChanged()
    } catch (err) {
      setError(err.message)
      setBusy(false)
    }
  }

  return (
    <li className="rounded-lg border border-slate-200 px-3.5 py-3">
      <div className="mb-1.5 flex flex-wrap items-center gap-2">
        <span className="text-sm font-semibold text-slate-800">Question {question.number}</span>
        {/* The provenance tag. An edited extraction becomes "Written by you",
            because once a person has changed the words that is what it is. */}
        <Badge tone={question.origin === 'extracted' ? 'neutral' : 'indigo'}>
          {question.origin === 'extracted' ? 'Extracted from the document' : 'Written by you'}
        </Badge>
      </div>

      {editing ? (
        <div className="space-y-2">
          <input
            className={INPUT}
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="A few words naming what this question is about"
          />
          <textarea
            className={`${INPUT} resize-y`}
            rows={4}
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Write the question as your students should read it…"
          />
          {error && <p className="text-xs text-red-600">{error}</p>}
          <div className="flex gap-2">
            <button type="button" className={BTN_PRIMARY} onClick={save} disabled={busy}>
              Save wording
            </button>
            <button type="button" className={BTN_SECONDARY} onClick={() => setEditing(false)}>
              Cancel
            </button>
          </div>
        </div>
      ) : (
        <>
          {question.short_title && (
            <p className="mb-1 text-sm font-medium text-slate-700">{question.short_title}</p>
          )}
          <p className="text-sm text-slate-600">{question.text}</p>
          {error && <p className="mt-1 text-xs text-red-600">{error}</p>}
          <div className="mt-2 flex gap-3">
            <button
              type="button"
              className="text-sm font-medium text-primary hover:text-primary-dark"
              onClick={() => setEditing(true)}
            >
              Edit wording
            </button>
            <button
              type="button"
              className="text-sm font-medium text-red-700 hover:text-red-800"
              onClick={remove}
              disabled={busy}
            >
              Remove
            </button>
          </div>
        </>
      )}
    </li>
  )
}

function ExhibitRow({ caseId, exhibit, onChanged }) {
  const [editing, setEditing] = useState(false)
  const [content, setContent] = useState(exhibit.content || '')
  const [busy, setBusy] = useState(false)

  async function save() {
    setBusy(true)
    try {
      await apiFetch(`/api/cases/${caseId}/exhibits/${exhibit.id}`, {
        method: 'PATCH',
        body: { content },
      })
      setEditing(false)
      onChanged()
    } finally {
      setBusy(false)
    }
  }

  const unreadable = !exhibit.content
  const readBy = {
    text: { label: 'Read from the text', tone: 'neutral' },
    vision: { label: 'Read from the page image', tone: 'info' },
    teacher: { label: 'Corrected by you', tone: 'indigo' },
  }[exhibit.read_by] || { label: exhibit.read_by, tone: 'neutral' }

  return (
    <li className="rounded-lg border border-slate-200 px-3.5 py-3">
      <div className="mb-1.5 flex flex-wrap items-center gap-2">
        <span className="text-sm font-semibold text-slate-800">
          {exhibit.label || 'Untitled exhibit'}
        </span>
        <Badge tone={readBy.tone}>{readBy.label}</Badge>
        {exhibit.page_number && (
          <span className="tvx-nums text-xs text-slate-500">page {exhibit.page_number}</span>
        )}
      </div>
      {exhibit.caption && <p className="mb-2 text-sm text-slate-600">{exhibit.caption}</p>}

      {editing ? (
        <div className="space-y-2">
          <textarea
            className={`${INPUT} resize-y font-mono text-xs`}
            rows={8}
            value={content}
            onChange={(e) => setContent(e.target.value)}
            placeholder="Type the table or describe the chart, so the copilot can discuss it."
          />
          <div className="flex gap-2">
            <button type="button" className={BTN_PRIMARY} onClick={save} disabled={busy}>
              Save correction
            </button>
            <button type="button" className={BTN_SECONDARY} onClick={() => setEditing(false)}>
              Cancel
            </button>
          </div>
        </div>
      ) : (
        <>
          {unreadable ? (
            <Strip tone="caution">
              Nothing could be read off this exhibit. The copilot cannot discuss what it cannot
              see — type the table, or describe the chart in a sentence or two.
            </Strip>
          ) : (
            // whitespace-pre-wrap, not overflow-auto: a markdown table row is
            // long, and a horizontal scrollbar inside a card is one nobody
            // finds. break-words stops it widening the grid column, which is
            // what pushed the sidebar off screen.
            <pre className="max-h-56 overflow-y-auto whitespace-pre-wrap break-words rounded-lg bg-slate-50 p-2.5 text-xs text-slate-700">
              {exhibit.content}
            </pre>
          )}
          <button
            type="button"
            className="mt-2 text-sm font-medium text-primary hover:text-primary-dark"
            onClick={() => setEditing(true)}
          >
            {unreadable ? 'Type what it shows' : 'Correct this'}
          </button>
        </>
      )}
    </li>
  )
}

export default function CaseReviewPage() {
  const { caseId } = useParams()
  const navigate = useNavigate()
  const { data, error, loading, reload } = useApi(`/api/cases/${caseId}`)
  const [adding, setAdding] = useState(false)
  const [draft, setDraft] = useState({ short_title: '', text: '' })
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState(null)
  const [page, setPage] = useState(1)

  const status = data?.case?.status
  const parsing = status === 'uploaded' || status === 'extracting'

  // Parsing takes a minute or two and runs on the job queue, so the screen
  // polls rather than leaving the teacher looking at a spinner forever.
  useEffect(() => {
    if (!parsing) return undefined
    const timer = setInterval(reload, 4000)
    return () => clearInterval(timer)
  }, [parsing, reload])

  async function addQuestion() {
    if (!draft.text.trim()) return
    setBusy(true)
    try {
      await apiFetch(`/api/cases/${caseId}/questions`, { method: 'POST', body: draft })
      setDraft({ short_title: '', text: '' })
      setAdding(false)
      reload()
    } finally {
      setBusy(false)
    }
  }

  async function confirm() {
    setBusy(true)
    setNotice(null)
    try {
      await apiFetch(`/api/cases/${caseId}/confirm`, { method: 'POST' })
      navigate('/cases')
    } catch (err) {
      setNotice(err.message)
    } finally {
      setBusy(false)
    }
  }

  if (loading) return <Spinner />
  if (error) return <Strip tone="danger">{error}</Strip>
  if (!data) return null

  const c = data.case
  const pageMeta = data.pages.find((p) => p.page_number === page)

  return (
    <>
      <button
        type="button"
        className="mb-4 text-sm font-medium text-slate-500 hover:text-slate-700"
        onClick={() => navigate('/cases')}
      >
        ← Back to cases
      </button>

      <PageHeader
        title="Check what the AI understood"
        lede="Your students read the original document. This is what the copilot will be working from — correct anything it got wrong."
        right={
          data.reviewed ? (
            <Badge tone="success">Confirmed</Badge>
          ) : (
            <button
              type="button"
              className={BTN_PRIMARY}
              onClick={confirm}
              disabled={busy || parsing || status === 'failed'}
            >
              Confirm and use this case
            </button>
          )
        }
      />

      {notice && <Strip tone="caution">{notice}</Strip>}

      {parsing && (
        <Strip tone="info">
          Reading the document. This takes a minute or two for a long case — you can leave this
          page and come back.
        </Strip>
      )}

      {status === 'failed' && (
        <Strip tone="danger">
          <strong>The parse did not finish.</strong> {c.extraction_error}{' '}
          <button
            type="button"
            className="underline"
            onClick={async () => {
              await apiFetch(`/api/cases/${caseId}/retry`, { method: 'POST' })
              reload()
            }}
          >
            Try again
          </button>
        </Strip>
      )}

      {!parsing && status !== 'failed' && (
        <div className="mt-6 grid grid-cols-1 gap-6 lg:grid-cols-[1fr_380px]">
          <div className="min-w-0 space-y-6">
            <Card
              title="The questions"
              subtitle="These are what your students are asked to answer, and the only ones the copilot treats as the assignment."
              right={
                <span className="text-sm text-slate-500">
                  {plural(data.questions.length, 'question')}
                </span>
              }
            >
              {data.questions.length === 0 && (
                <div className="mb-3">
                  <Strip tone="caution">
                    No assignment questions were found in this document — which is normal.
                    Harvard and Stanford keep them in the teaching note, which is sold
                    separately and is not in the student’s copy. Write your own below.
                  </Strip>
                </div>
              )}

              <ol className="space-y-3">
                {data.questions.map((q) => (
                  <QuestionRow key={q.id} caseId={caseId} question={q} onChanged={reload} />
                ))}
              </ol>

              {adding ? (
                <div className="mt-3 space-y-2 rounded-lg border border-blue-200 bg-blue-50 p-3">
                  <input
                    className={INPUT}
                    autoFocus
                    value={draft.short_title}
                    onChange={(e) => setDraft({ ...draft, short_title: e.target.value })}
                    placeholder="A few words naming what this question is about"
                  />
                  <textarea
                    className={`${INPUT} resize-y`}
                    rows={4}
                    value={draft.text}
                    onChange={(e) => setDraft({ ...draft, text: e.target.value })}
                    placeholder="Write the question as your students should read it…"
                  />
                  <div className="flex gap-2">
                    <button
                      type="button"
                      className={BTN_PRIMARY}
                      onClick={addQuestion}
                      disabled={busy}
                    >
                      Add question
                    </button>
                    <button
                      type="button"
                      className={BTN_SECONDARY}
                      onClick={() => setAdding(false)}
                    >
                      Cancel
                    </button>
                  </div>
                </div>
              ) : (
                <button
                  type="button"
                  className={`${BTN_DASHED} mt-3 w-full`}
                  onClick={() => setAdding(true)}
                >
                  Add a question of your own
                </button>
              )}
            </Card>

            <Card
              title="The exhibits"
              subtitle="What the copilot can see. An exhibit it cannot read is one it cannot discuss."
            >
              {data.exhibits.length === 0 ? (
                <EmptyState title="No exhibits found">
                  If this case has tables or charts the copilot should be able to discuss, add
                  them as questions’ context or re-upload the case as a PDF.
                </EmptyState>
              ) : (
                <ol className="space-y-3">
                  {data.exhibits.map((e) => (
                    <ExhibitRow key={e.id} caseId={caseId} exhibit={e} onChanged={reload} />
                  ))}
                </ol>
              )}
            </Card>
          </div>

          <div className="min-w-0 space-y-6 lg:sticky lg:top-6 lg:self-start">
            <Card title="What the AI can see" subtitle="Skim this in a minute.">
              <dl className="space-y-2 text-sm">
                {[
                  ['Pages', c.page_count],
                  ['Questions', data.questions.length],
                  ['Exhibits', data.exhibits.length],
                  ['From a scan', c.from_scan ? 'yes — check harder' : 'no'],
                ].map(([k, v]) => (
                  <div key={k} className="flex gap-3">
                    <dt className="w-24 flex-none text-slate-500">{k}</dt>
                    <dd className="tvx-nums text-slate-700">{v}</dd>
                  </div>
                ))}
              </dl>
              {c.topics && (
                <div className="mt-3 border-t border-slate-100 pt-3">
                  <div className="mb-1 text-xs font-semibold uppercase tracking-wider text-slate-400">
                    Subject areas
                  </div>
                  <p className="text-sm text-slate-600">{c.topics}</p>
                </div>
              )}
              {c.summary && (
                <div className="mt-3 border-t border-slate-100 pt-3">
                  <div className="mb-1 text-xs font-semibold uppercase tracking-wider text-slate-400">
                    In one paragraph
                  </div>
                  <p className="text-sm text-slate-600">{c.summary}</p>
                </div>
              )}
              {data.job?.notes?.length > 0 && (
                <div className="mt-3 border-t border-slate-100 pt-3">
                  <div className="mb-1 text-xs font-semibold uppercase tracking-wider text-slate-400">
                    Notes from the parse
                  </div>
                  <ul className="space-y-1 text-xs text-slate-500">
                    {data.job.notes.map((n, i) => (
                      <li key={i}>• {n}</li>
                    ))}
                  </ul>
                </div>
              )}
            </Card>

            {/* The original page, beside what was read off it. Only a PDF has
                page images; a Word file has no pages to render. */}
            {pageMeta?.has_image && (
              <Card
                title="The original page"
                right={
                  <div className="flex items-center gap-2 text-sm">
                    <button
                      type="button"
                      className="px-1.5 text-slate-500 disabled:opacity-40"
                      onClick={() => setPage((p) => Math.max(p - 1, 1))}
                      disabled={page <= 1}
                    >
                      ‹
                    </button>
                    <span className="tvx-nums text-slate-600">
                      {page} / {data.pages.length}
                    </span>
                    <button
                      type="button"
                      className="px-1.5 text-slate-500 disabled:opacity-40"
                      onClick={() => setPage((p) => Math.min(p + 1, data.pages.length))}
                      disabled={page >= data.pages.length}
                    >
                      ›
                    </button>
                  </div>
                }
              >
                <img
                  src={apiUrl(`/api/cases/${caseId}/pages/${page}/image`)}
                  alt={`Page ${page} of the case`}
                  className="w-full rounded-lg border border-slate-200"
                />
              </Card>
            )}

            <Card title="Licence and retention">
              <dl className="space-y-2 text-sm">
                <div className="flex gap-3">
                  <dt className="w-24 flex-none text-slate-500">Licence</dt>
                  <dd className="flex items-center gap-1.5 text-slate-700">
                    <Icon name="lock" className="h-3.5 w-3.5 text-slate-400" />
                    Confirmed
                  </dd>
                </div>
                <div className="flex gap-3">
                  <dt className="w-24 flex-none text-slate-500">Deleted</dt>
                  <dd className="text-slate-700">
                    {c.retention_until
                      ? new Date(c.retention_until).toLocaleDateString('en-GB', {
                          day: '2-digit',
                          month: 'long',
                          year: 'numeric',
                        })
                      : '—'}
                  </dd>
                </div>
              </dl>
              <p className="mt-2 text-xs text-slate-500">
                Set from your school’s policy. It moves to run from the lab’s closing date once
                you publish one.
              </p>
            </Card>
          </div>
        </div>
      )}
    </>
  )
}
