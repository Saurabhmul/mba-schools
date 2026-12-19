/* What the AI understood of a case, and the controls to correct it.
 *
 * **The teacher is choosing the questions**, and confirming in passing that
 * the AI understood the case — not that we reproduced it prettily, since the
 * student reads the original document either way. That is why nothing here
 * tries to render a facsimile, and why the tick box, not the prose, is the
 * primary control on each row.
 *
 * **The question editor is the only path.** Most licensed cases carry no
 * assignment questions at all — Harvard and Stanford keep them in the teaching
 * note — so the empty state here is a normal outcome, and says so.
 *
 * This lives in components/ rather than in the page because the page is a
 * five-hundred-line wizard and this is the one step with real editing in it.
 */
import { useState } from 'react'

import { Icon } from './Icons.jsx'
import {
  BTN_DASHED,
  BTN_PRIMARY,
  BTN_SECONDARY,
  Badge,
  Card,
  INPUT,
  Strip,
} from './ui.jsx'
import { apiFetch, apiUrl } from '../lib/api.js'
import { plural } from '../lib/format.js'

function QuestionRow({ caseId, question, onChanged, checked, onToggle }) {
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
    <li
      className={`rounded-lg border px-3.5 py-3 transition ${
        checked ? 'border-blue-200 bg-blue-50' : 'border-slate-200 bg-white'
      }`}
    >
      {/* The tick is the assignment. Editing the wording is the secondary act,
          which is why the label wraps the whole header rather than the row:
          clicking "Edit wording" must not also untick the question. */}
      <label className="mb-1.5 flex cursor-pointer flex-wrap items-center gap-2">
        <input
          type="checkbox"
          className="h-4 w-4 flex-none accent-blue-500"
          checked={checked}
          onChange={onToggle}
        />
        <span className="text-sm font-semibold text-slate-800">Question {question.number}</span>
        {/* The provenance tag. An edited extraction becomes "Written by you",
            because once a person has changed the words that is what it is. */}
        <Badge tone={question.origin === 'extracted' ? 'neutral' : 'indigo'}>
          {question.origin === 'extracted' ? 'Extracted from the document' : 'Written by you'}
        </Badge>
      </label>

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

/** The parse, in two columns: the questions to confirm on the left, what to
 *  skim on the right. `data` is the `/api/cases/:id` payload; `reload`
 *  refetches it.
 *
 *  Exhibits are counted but not listed: the count tells the teacher the
 *  tables and figures were seen at all, while reading twenty of them back is
 *  not a decision they have to make, and it buried the one that is. Their
 *  text is still parsed and still reaches the copilot. */
export function CaseReviewPanel({ caseId, data, reload, selected, onToggle }) {
  const [adding, setAdding] = useState(false)
  const [draft, setDraft] = useState({ short_title: '', text: '' })
  const [busy, setBusy] = useState(false)
  const [page, setPage] = useState(1)

  const c = data.case
  const pageMeta = data.pages.find((p) => p.page_number === page)
  const exhibitCount = data.exhibits?.length || 0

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

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-[1fr_380px]">
      <div className="min-w-0 space-y-6">
        <Card
          title="The questions"
          subtitle="Tick the ones your students are to answer. Those are the only ones the copilot treats as the assignment — it will discuss the rest of the document, but not do the work."
          right={
            <span className="tvx-nums text-sm text-slate-500">
              {selected.length} of {plural(data.questions.length, 'question')} chosen
            </span>
          }
        >
          {data.questions.length === 0 && (
            <div className="mb-3">
              <Strip tone="caution">
                No assignment questions were found in this document — which is normal. Harvard
                and Stanford keep them in the teaching note, which is sold separately and is not
                in the student’s copy. Write your own below.
              </Strip>
            </div>
          )}

          <ol className="space-y-3">
            {data.questions.map((q) => (
              <QuestionRow
                key={q.id}
                caseId={caseId}
                question={q}
                onChanged={reload}
                checked={selected.includes(q.id)}
                onToggle={() => onToggle(q.id)}
              />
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
                <button type="button" className={BTN_PRIMARY} onClick={addQuestion} disabled={busy}>
                  Add question
                </button>
                <button type="button" className={BTN_SECONDARY} onClick={() => setAdding(false)}>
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
      </div>

      <div className="min-w-0 space-y-6 lg:sticky lg:top-6 lg:self-start">
        <Card title="What the AI can see" subtitle="Skim this in a minute.">
          <dl className="space-y-2 text-sm">
            {[
              ['Pages', c.page_count],
              ['Questions', `${data.questions.length} found, ${selected.length} chosen`],
              // Only when there are some: a flat "0" on a case with no tables
              // reads as a failure to find them rather than as nothing to find.
              ...(exhibitCount > 0 ? [['Exhibits', exhibitCount]] : []),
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

        {/* The original page, beside what was read off it. New uploads are
            PDFs and always have page images; a case uploaded as Word before
            that rule has no pages to render, which is what the guard is for. */}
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
            Set from your school’s policy. It moves to run from the case’s closing date once you
            open it to a cohort.
          </p>
        </Card>
      </div>
    </div>
  )
}
