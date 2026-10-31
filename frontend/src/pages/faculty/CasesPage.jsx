/* The cases this school has uploaded.
 *
 * There is no browsable catalogue beyond this, by design: Teevrix holds no case
 * material, and a case belongs to exactly one tenant with no path to another.
 */
import { useNavigate } from 'react-router-dom'

import {
  BTN_PRIMARY,
  Badge,
  EmptyState,
  PageHeader,
  Spinner,
  Strip,
  TD,
  TH,
  TableShell,
} from '../../components/ui.jsx'
import { fileSize, plural } from '../../lib/format.js'
import { useApi } from '../../lib/useApi.js'

const STATUS = {
  uploaded: { label: 'Queued', tone: 'neutral' },
  extracting: { label: 'Reading…', tone: 'info' },
  extracted: { label: 'Needs your review', tone: 'warning' },
  confirmed: { label: 'Confirmed', tone: 'success' },
  failed: { label: 'Parse failed', tone: 'danger' },
}

export default function CasesPage() {
  const navigate = useNavigate()
  const { data, error, loading } = useApi('/api/cases')

  return (
    <>
      <PageHeader
        title="Cases"
        lede="The case documents your school has licensed. Each one stays inside your school."
        right={
          <button type="button" className={BTN_PRIMARY} onClick={() => navigate('/cases/new')}>
            Upload a case
          </button>
        }
      />
      {error && <Strip tone="danger">{error}</Strip>}
      {loading && <Spinner />}

      {data &&
        (data.cases.length === 0 ? (
          <EmptyState title="No cases yet">
            Upload a case your school has licensed. Teevrix supplies none — and never will.
          </EmptyState>
        ) : (
          <TableShell>
            <thead>
              <tr>
                <th className={TH}>Case</th>
                <th className={TH}>Format</th>
                <th className={TH}>Questions</th>
                <th className={TH}>Status</th>
                <th className={TH}>Deleted on</th>
                <th className={TH} />
              </tr>
            </thead>
            <tbody>
              {data.cases.map((c) => {
                const s = STATUS[c.status] || STATUS.uploaded
                return (
                  <tr key={c.id} className="hover:bg-slate-50">
                    <td className={TD}>
                      <div className="font-medium text-slate-800">{c.title}</div>
                      <div className="tvx-nums text-xs text-slate-500">
                        {c.original_filename} · {fileSize(c.byte_size)}
                        {c.page_count ? ` · ${plural(c.page_count, 'page')}` : ''}
                        {c.from_scan ? ' · from a scan' : ''}
                      </div>
                    </td>
                    <td className={`${TD} uppercase`}>{c.source_format}</td>
                    <td className={`${TD} tvx-nums`}>{c.question_count}</td>
                    <td className={TD}>
                      <Badge tone={s.tone}>{s.label}</Badge>
                    </td>
                    <td className={`${TD} tvx-nums whitespace-nowrap`}>
                      {c.retention_until
                        ? new Date(c.retention_until).toLocaleDateString('en-GB', {
                            day: '2-digit',
                            month: 'short',
                            year: 'numeric',
                          })
                        : '—'}
                    </td>
                    <td className={TD}>
                      <button
                        type="button"
                        className="text-sm font-medium text-primary hover:text-primary-dark"
                        onClick={() => navigate(`/cases/${c.id}`)}
                      >
                        {c.status === 'confirmed' ? 'View' : 'Review'}
                      </button>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </TableShell>
        ))}
    </>
  )
}
