/* My Cases: everything the create flow has produced, at whatever stage it
 * stopped.
 *
 * **This was two lists, and a teacher could not tell from either one what still
 * needed doing.** "My Cases" held documents and "View My Labs" held the
 * exercises set on them, so a case uploaded on Monday and never assigned
 * appeared complete on the first list and not at all on the second. One list,
 * one status column, and the status is the whole point of the screen.
 *
 * So a row is either a lab, or a case that has not become one yet -- and the
 * second kind is a draft, because that is what it is. The two come from two
 * endpoints and are merged here rather than on the server, which keeps
 * `/api/labs` meaning exactly what it says.
 *
 * There is no browsable catalogue beyond this, by design: Teevrix holds no case
 * material, and a case belongs to exactly one tenant with no path to another.
 */
import { useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'

import {
  BTN_PRIMARY,
  Badge,
  EmptyState,
  INPUT,
  PageHeader,
  Spinner,
  StatTile,
  Strip,
  TD,
  TH,
  TableShell,
} from '../../components/ui.jsx'
import { useApi } from '../../lib/useApi.js'
import { AWAY_LIMIT_MINUTES } from '../../lib/integrity.js'

/* Every state a row can be in, in the order a teacher meets them. `resume` is
 * the step of the create flow that still needs them -- a draft always reopens
 * on the thing it is waiting for, never back at the top. */
const STATES = {
  parsing: { label: 'Reading the document', tone: 'info', action: 'Continue', resume: 2 },
  review: { label: 'Needs your review', tone: 'warning', action: 'Continue', resume: 2 },
  failed: { label: 'Parse failed', tone: 'danger', action: 'Continue', resume: 2 },
  unassigned: { label: 'Draft · not yet assigned', tone: 'neutral', action: 'Continue', resume: 2 },
  draft: { label: 'Draft · not yet open', tone: 'neutral', action: 'Continue', resume: 4 },
  scheduled: { label: 'Scheduled', tone: 'info', action: 'View', resume: 4 },
  open: { label: 'Live · students working', tone: 'info', action: 'View', resume: 4 },
  closed: { label: 'Awaiting evaluation', tone: 'warning', action: 'View', resume: 4 },
}

function dateText(value) {
  if (!value) return null
  return new Date(value).toLocaleDateString('en-GB', { day: '2-digit', month: 'short' })
}

/* Last updated is the column a teacher scans to find the row they left
 * half-finished, so it carries the year and the time: four drafts touched today
 * are indistinguishable without them. */
function updatedText(value) {
  if (!value) return { date: '—', time: null }
  const d = new Date(value)
  return {
    date: d.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' }),
    time: d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' }),
  }
}

function windowText(lab) {
  const o = dateText(lab.opens_at)
  const c = dateText(lab.closes_at)
  return o && c ? `${o} – ${c}` : '—'
}

/** One row per lab, plus one per case that no lab has claimed. A case used by
 *  two cohorts is two rows and no orphan, which is the honest reading: the
 *  document is shared, the exercises are not. */
function buildRows(labs, cases) {
  const claimed = new Set(labs.map((l) => l.case?.id).filter(Boolean))

  const labRows = labs.map((lab) => ({
    key: `lab-${lab.id}`,
    state: STATES[lab.window_state] ? lab.window_state : 'draft',
    title: lab.title,
    caseTitle: lab.case?.title,
    cohort: lab.cohort,
    window: windowText(lab),
    /* Shown on the list because it was shown nowhere at all, which is how
       three cases came to be published unproctored by someone who believed
       otherwise. A case row carries this already; nothing new is fetched. */
    exam: lab.integrity_recording
      ? lab.integrity_auto_submit
        ? lab.integrity_away_limit
          ? `Recorded · auto-submit · ${AWAY_LIMIT_MINUTES} min away`
          : 'Recorded · auto-submit'
        : 'Recorded'
      : 'Not recorded',
    updated_at: lab.updated_at || lab.created_at,
    href: `/cases/new?lab=${lab.id}${lab.case?.id ? `&case=${lab.case.id}` : ''}`,
  }))

  const caseRows = cases
    .filter((c) => !claimed.has(c.id))
    .map((c) => {
      const state =
        c.status === 'uploaded' || c.status === 'extracting'
          ? 'parsing'
          : c.status === 'failed'
            ? 'failed'
            : c.status === 'confirmed'
              ? 'unassigned'
              : 'review'
      return {
        key: `case-${c.id}`,
        state,
        title: c.title,
        caseTitle: c.original_filename,
        cohort: null,
        window: '—',
        updated_at: c.updated_at || c.created_at,
        href: `/cases/new?case=${c.id}&step=${STATES[state].resume}`,
      }
    })

  // Most recently updated first. Both endpoints already sort their own half
  // this way; merging two sorted lists needs the sort again.
  return [...labRows, ...caseRows].sort((a, b) =>
    String(b.updated_at || '').localeCompare(String(a.updated_at || '')),
  )
}

export default function CasesPage() {
  const navigate = useNavigate()
  const labs = useApi('/api/labs')
  const cases = useApi('/api/labs/cases')
  const [query, setQuery] = useState('')
  // '' is every status. The select is the only filter besides the search box.
  const [status, setStatus] = useState('')

  const rows = useMemo(
    () => buildRows(labs.data?.labs || [], cases.data?.cases || []),
    [labs.data, cases.data],
  )

  // Only the statuses actually on the list: a dropdown of eight states, six of
  // which match nothing today, is a worse control than one of two.
  const statuses = useMemo(() => {
    const present = new Set(rows.map((r) => r.state))
    return Object.keys(STATES).filter((key) => present.has(key))
  }, [rows])

  const shown = rows.filter((r) => {
    if (status && r.state !== status) return false
    const q = query.trim().toLowerCase()
    if (!q) return true
    return [r.title, r.caseTitle, r.cohort?.name].some((s) =>
      String(s || '').toLowerCase().includes(q),
    )
  })

  const loading = labs.loading || cases.loading
  const error = labs.error || cases.error
  const kpis = labs.data?.kpis

  return (
    <>
      <PageHeader
        title="View cases"
        lede="Every case your school has set up, at whatever stage it has reached. A draft picks up where you left it."
        right={
          <button type="button" className={BTN_PRIMARY} onClick={() => navigate('/cases/new')}>
            Create a case
          </button>
        }
      />
      {error && <Strip tone="danger">{error}</Strip>}
      {loading && <Spinner />}

      {!loading && !error && (
        <>
          {kpis && (
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
              <StatTile label="Cases this term" value={kpis.labs_this_term} />
              <StatTile
                label="Sessions awaiting evaluation"
                value={kpis.sessions_awaiting_evaluation}
              />
              {/* The retention policy made visible, and that is deliberate
                  rather than incidental -- it is the only place a teacher sees
                  that cases expire before one actually does. */}
              <StatTile
                label="Cases due for deletion"
                value={kpis.cases_due_for_deletion_in_30_days}
                caption="within 30 days"
              />
            </div>
          )}

          <div className="mb-3 mt-6 flex flex-wrap items-center gap-2">
            <input
              className={`${INPUT} max-w-xs`}
              placeholder="Search cases…"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
            <select
              className={`${INPUT} w-auto`}
              value={status}
              onChange={(e) => setStatus(e.target.value)}
              aria-label="Filter by status"
            >
              <option value="">Any status</option>
              {statuses.map((key) => (
                <option key={key} value={key}>
                  {STATES[key].label}
                </option>
              ))}
            </select>
            <span className="ml-auto text-xs text-slate-500">
              Showing {shown.length} of {rows.length}
            </span>
          </div>

          {rows.length === 0 ? (
            <EmptyState title="No cases yet">
              Create one: upload a case your school has licensed, check what the AI read off it,
              choose the question, set the rails, and hand it to a batch. Teevrix supplies no
              case material — and never will.
            </EmptyState>
          ) : shown.length === 0 ? (
            <EmptyState title="Nothing matches that">
              Try a different search, or set the status back to Any.
            </EmptyState>
          ) : (
            <TableShell>
              <thead>
                <tr>
                  <th className={TH}>Last updated</th>
                  <th className={TH}>Case Title</th>
                  <th className={TH}>Batch</th>
                  <th className={TH}>Status</th>
                  <th className={TH}>Scheduled on</th>
                  <th className={TH} />
                </tr>
              </thead>
              <tbody>
                {shown.map((row) => {
                  const s = STATES[row.state]
                  const updated = updatedText(row.updated_at)
                  return (
                    <tr key={row.key} className="hover:bg-slate-50">
                      {/* First column, because the list is sorted on it: the
                          row a teacher left half-finished is the one at the
                          top, and the date says so without them reading
                          across. */}
                      <td className={`${TD} tvx-nums whitespace-nowrap`}>
                        <div>{updated.date}</div>
                        {updated.time && (
                          <div className="text-xs text-slate-500">{updated.time}</div>
                        )}
                      </td>
                      {/* Capped and truncated rather than left to wrap: case
                          titles run to a dozen words and were taking half the
                          table. The full title is on the row's tooltip. */}
                      <td className={TD}>
                        <div className="max-w-[320px]">
                          <div className="truncate font-medium text-slate-800" title={row.title}>
                            {row.title}
                          </div>
                          <div className="truncate text-xs text-slate-500" title={row.caseTitle}>
                            {row.caseTitle}
                          </div>
                        </div>
                      </td>
                      <td className={TD}>
                        {row.cohort ? (
                          <>
                            <div>{row.cohort.name}</div>
                            <div className="text-xs text-slate-500">{row.cohort.programme}</div>
                          </>
                        ) : (
                          <span className="text-slate-400">Not assigned</span>
                        )}
                      </td>
                      <td className={TD}>
                        <Badge tone={s.tone}>{s.label}</Badge>
                        {row.exam && (
                          <div
                            className={`mt-1 text-xs ${
                              row.exam === 'Not recorded' ? 'text-amber-700' : 'text-slate-500'
                            }`}
                          >
                            {row.exam}
                          </div>
                        )}
                      </td>
                      <td className={`${TD} tvx-nums whitespace-nowrap`}>{row.window}</td>
                      <td className={TD}>
                        <button
                          type="button"
                          className="text-sm font-medium text-primary hover:text-primary-dark"
                          onClick={() =>
                            navigate(
                              row.href.includes('step=')
                                ? row.href
                                : `${row.href}&step=${s.resume}`,
                            )
                          }
                        >
                          {s.action}
                        </button>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </TableShell>
          )}
        </>
      )}
    </>
  )
}
