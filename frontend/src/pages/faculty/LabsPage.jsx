/* Case labs: every lab the school has set.
 *
 * The third KPI tile is the retention policy made visible, and that is
 * deliberate rather than incidental -- it is the only place a teacher sees that
 * cases expire before one actually does.
 */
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

const STATE_TONES = {
  draft: 'neutral',
  scheduled: 'info',
  open: 'info',
  closed: 'warning',
}
const STATE_LABELS = {
  draft: 'Draft',
  scheduled: 'Scheduled',
  open: 'Live',
  closed: 'Awaiting evaluation',
}

function windowText(lab) {
  const { opens_at: o, closes_at: c } = lab
  if (!o || !c) return '—'
  const fmt = (s) => new Date(s).toLocaleDateString('en-GB', { day: '2-digit', month: 'short' })
  return `${fmt(o)} – ${fmt(c)}`
}

export default function LabsPage() {
  const navigate = useNavigate()
  const { data, error, loading } = useApi('/api/labs')

  return (
    <>
      <PageHeader
        title="Case labs"
        lede="Every case lab your school has set. Open a lab to change its window, or go to an evaluation once a cohort has finished."
        right={
          <button type="button" className={BTN_PRIMARY} onClick={() => navigate('/labs/new')}>
            Create case lab
          </button>
        }
      />
      {error && <Strip tone="danger">{error}</Strip>}
      {loading && <Spinner />}

      {data && (
        <>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <StatTile label="Labs this term" value={data.kpis.labs_this_term} />
            <StatTile
              label="Sessions awaiting evaluation"
              value={data.kpis.sessions_awaiting_evaluation}
            />
            <StatTile
              label="Cases due for deletion"
              value={data.kpis.cases_due_for_deletion_in_30_days}
              caption="within 30 days"
            />
          </div>

          <div className="mb-3 mt-6 flex flex-wrap items-center gap-2">
            <input className={`${INPUT} max-w-xs`} placeholder="Search labs…" readOnly />
            <span className="ml-auto text-xs text-slate-500">
              Showing {data.labs.length} of {data.labs.length}
            </span>
          </div>

          {data.labs.length === 0 ? (
            <EmptyState title="No labs yet">
              Create one: upload a case your school has licensed, choose the question, set the
              rails, and assign it to a cohort.
            </EmptyState>
          ) : (
            <TableShell>
              <thead>
                <tr>
                  <th className={TH}>Lab</th>
                  <th className={TH}>Cohort</th>
                  <th className={TH}>Sessions</th>
                  <th className={TH}>Rails</th>
                  <th className={TH}>Status</th>
                  <th className={TH}>Window</th>
                  <th className={TH} />
                </tr>
              </thead>
              <tbody>
                {data.labs.map((lab) => (
                  <tr key={lab.id} className="hover:bg-slate-50">
                    <td className={TD}>
                      <div className="font-medium text-slate-800">{lab.title}</div>
                      <div className="text-xs text-slate-500">{lab.case?.title}</div>
                    </td>
                    <td className={TD}>
                      {lab.cohort ? (
                        <>
                          <div>{lab.cohort.name}</div>
                          <div className="text-xs text-slate-500">{lab.cohort.programme}</div>
                        </>
                      ) : (
                        <span className="text-slate-400">Not assigned</span>
                      )}
                    </td>
                    <td className={`${TD} tvx-nums`}>
                      {lab.sessions.submitted} / {lab.sessions.total}
                    </td>
                    <td className={TD}>
                      <span className="text-xs text-slate-500">
                        3 locked · {lab.rails_set} set
                      </span>
                    </td>
                    <td className={TD}>
                      <Badge tone={STATE_TONES[lab.window_state]}>
                        {STATE_LABELS[lab.window_state]}
                      </Badge>
                    </td>
                    <td className={`${TD} tvx-nums whitespace-nowrap`}>{windowText(lab)}</td>
                    <td className={TD}>
                      <button
                        type="button"
                        className="text-sm font-medium text-primary hover:text-primary-dark"
                        onClick={() => navigate(`/labs/${lab.id}`)}
                      >
                        Open
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </TableShell>
          )}
        </>
      )}
    </>
  )
}
