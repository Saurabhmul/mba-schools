/* Evaluations: one per case lab.
 *
 * The action's prominence encodes the state, as the design does: a primary
 * button when there is something to do, a quiet one when there is only
 * something to look at, and a dimmed non-button when there is nothing. A lab
 * with no sessions cannot be evaluated, and nothing is evaluated until its
 * window has closed.
 */
import { useNavigate } from 'react-router-dom'

import {
  BTN_PRIMARY,
  BTN_SECONDARY,
  Badge,
  EmptyState,
  PageHeader,
  Spinner,
  StatTile,
  Strip,
  TD,
  TH,
  TableShell,
} from '../../components/ui.jsx'
import { useApi } from '../../lib/useApi.js'

const STATE = {
  not_started: { label: 'Not started', tone: 'neutral' },
  open: { label: 'Open now', tone: 'info' },
  awaiting_evaluation: { label: 'Awaiting evaluation', tone: 'warning' },
  evaluated: { label: 'Evaluated', tone: 'success' },
  published: { label: 'Published', tone: 'success' },
}

export default function EvaluationsPage() {
  const navigate = useNavigate()
  const { data, error, loading } = useApi('/api/evaluations')
  const rows = data?.evaluations || []

  const counts = {
    awaiting: rows.filter((r) => r.state === 'awaiting_evaluation').length,
    open: rows.filter((r) => r.state === 'open').length,
    done: rows.filter((r) => ['evaluated', 'published'].includes(r.state)).length,
  }

  return (
    <>
      <PageHeader
        title="Evaluations"
        lede="One evaluation per case lab. While a lab is open you can watch the sessions come in; once the window closes, the evaluation is produced for the whole cohort at once."
      />
      {error && <Strip tone="danger">{error}</Strip>}
      {loading && <Spinner />}

      {data && (
        <>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <StatTile label="Awaiting evaluation" value={counts.awaiting} />
            <StatTile label="Open now" value={counts.open} />
            <StatTile label="Completed this term" value={counts.done} />
          </div>

          <div className="mt-6">
            {rows.length === 0 ? (
              <EmptyState title="No published labs yet">
                An evaluation appears here once a lab has been published to a cohort.
              </EmptyState>
            ) : (
              <TableShell>
                <thead>
                  <tr>
                    <th className={TH}>Case lab</th>
                    <th className={TH}>Cohort</th>
                    <th className={TH}>Sessions in</th>
                    <th className={TH}>Status</th>
                    <th className={TH} />
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => {
                    const s = STATE[r.state]
                    return (
                      <tr key={r.assignment.id} className="hover:bg-slate-50">
                        <td className={TD}>
                          <div className="font-medium text-slate-800">{r.assignment.title}</div>
                        </td>
                        <td className={TD}>{r.cohort?.name || '—'}</td>
                        <td className={`${TD} tvx-nums`}>
                          {r.sessions.submitted} of {r.sessions.total}
                        </td>
                        <td className={TD}>
                          <Badge tone={s.tone}>{s.label}</Badge>
                        </td>
                        <td className={TD}>
                          {r.can_evaluate ? (
                            <button type="button" className={BTN_PRIMARY} disabled>
                              Evaluate
                            </button>
                          ) : r.sessions.evaluated ? (
                            <button
                              type="button"
                              className={BTN_SECONDARY}
                              onClick={() => navigate('/evaluations')}
                            >
                              Open evaluation
                            </button>
                          ) : (
                            <span className="text-sm text-slate-400">Evaluate</span>
                          )}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </TableShell>
            )}
            <p className="mt-3 text-xs text-slate-500">
              A lab with no sessions yet cannot be evaluated. Nothing is evaluated until its
              window has closed — and producing the evaluation itself arrives in a later phase.
            </p>
          </div>
        </>
      )}
    </>
  )
}
