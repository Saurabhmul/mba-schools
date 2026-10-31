/* My assignments. A plain list, and nothing more.
 *
 * The Build Brief is explicit: "Students get a plain list of their assignments.
 * No weakest-topics view, no progress cards." There is no student dashboard in
 * v1, and this screen is deliberately not the beginning of one.
 *
 * Not in the design file. Built from its tokens.
 */
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'

import {
  BTN_PRIMARY,
  BTN_SECONDARY,
  Badge,
  Card,
  EmptyState,
  PageHeader,
  Spinner,
  Strip,
} from '../../components/ui.jsx'
import { useAuth } from '../../context/auth.js'
import { apiFetch } from '../../lib/api.js'
import { useApi } from '../../lib/useApi.js'

const WINDOW = {
  not_open: { label: 'Opens soon', tone: 'neutral' },
  open: { label: 'Open now', tone: 'info' },
  closed: { label: 'Closed', tone: 'neutral' },
}

function when(iso) {
  if (!iso) return null
  return new Date(iso).toLocaleString('en-GB', {
    day: '2-digit',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
  })
}

export default function AssignmentsPage() {
  const auth = useAuth()
  const navigate = useNavigate()
  const { data, error, loading, reload } = useApi('/api/student/assignments')
  const [busyId, setBusyId] = useState(null)
  const [startError, setStartError] = useState(null)

  async function open(row) {
    if (row.session) return navigate(`/lab/${row.session.id}`)
    setBusyId(row.assignment.id)
    setStartError(null)
    try {
      const res = await apiFetch(`/api/student/assignments/${row.assignment.id}/session`, {
        method: 'POST',
      })
      reload()
      navigate(`/lab/${res.session.id}`)
    } catch (err) {
      setStartError(err.message)
    } finally {
      setBusyId(null)
    }
  }

  return (
    <>
      <PageHeader
        title="My assignments"
        lede={`Your case labs at ${auth.tenant?.name || 'your school'}.`}
      />
      {error && <Strip tone="danger">{error}</Strip>}
      {startError && <Strip tone="caution">{startError}</Strip>}
      {loading && <Spinner />}

      {data &&
        (data.assignments.length === 0 ? (
          <EmptyState title="Nothing set yet">
            When your module leader opens a case lab for your cohort, it appears here.
          </EmptyState>
        ) : (
          <div className="space-y-4">
            {data.assignments.map((row) => {
              const w = WINDOW[row.window_state] || WINDOW.closed
              const submitted = ['submitted', 'evaluated', 'published'].includes(
                row.session?.status,
              )
              return (
                <Card key={row.assignment.id}>
                  <div className="flex flex-wrap items-start justify-between gap-4">
                    <div className="min-w-0 flex-1">
                      <div className="mb-1 flex flex-wrap items-center gap-2">
                        <h2 className="text-lg font-semibold text-slate-800">
                          {row.assignment.title}
                        </h2>
                        <Badge tone={w.tone}>{w.label}</Badge>
                        {submitted && <Badge tone="success">Submitted</Badge>}
                      </div>
                      {row.case && <p className="text-sm text-slate-500">{row.case.title}</p>}
                      {row.question && (
                        <p className="mt-3 rounded-lg bg-slate-50 px-3 py-2.5 text-sm text-slate-700">
                          <span className="mb-1 block text-xs font-semibold uppercase tracking-wider text-slate-400">
                            Your question
                          </span>
                          {row.question.text}
                        </p>
                      )}
                      <p className="tvx-nums mt-3 text-xs text-slate-500">
                        {row.assignment.closes_at
                          ? `Closes ${when(row.assignment.closes_at)}`
                          : 'No closing time set'}
                        {row.assignment.time_limit_minutes
                          ? ` · ${row.assignment.time_limit_minutes} minute limit once you begin`
                          : ' · no time limit'}
                      </p>
                    </div>

                    <div className="flex flex-col items-stretch gap-2">
                      <button
                        type="button"
                        className={row.window_state === 'open' ? BTN_PRIMARY : BTN_SECONDARY}
                        disabled={row.window_state === 'not_open' || busyId === row.assignment.id}
                        onClick={() => open(row)}
                      >
                        {busyId === row.assignment.id
                          ? 'Opening…'
                          : row.session
                            ? 'Open the lab'
                            : 'Begin'}
                      </button>
                      {/* The publish gate, stated plainly. */}
                      {submitted && !row.result_available && (
                        <span className="max-w-[14rem] text-xs text-slate-500">
                          Your module leader has not published feedback for this yet.
                        </span>
                      )}
                    </div>
                  </div>
                </Card>
              )
            })}
          </div>
        ))}
    </>
  )
}
