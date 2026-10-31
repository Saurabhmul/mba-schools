/* My cohorts. The batch equivalent.
 *
 * The student count links through to a pre-filtered roster, which is how
 * acharya-ai's two screens are wired together.
 */
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'

import {
  BTN_PRIMARY,
  Badge,
  Card,
  EmptyState,
  Field,
  INPUT,
  PageHeader,
  Spinner,
  Strip,
  TD,
  TH,
  TableShell,
} from '../../components/ui.jsx'
import { apiFetch } from '../../lib/api.js'
import { useApi } from '../../lib/useApi.js'

export default function CohortsPage() {
  const navigate = useNavigate()
  const { data, error, loading, reload } = useApi('/api/cohorts')
  const [adding, setAdding] = useState(false)
  const [form, setForm] = useState({ name: '', programme: '' })
  const [formError, setFormError] = useState(null)
  const [busy, setBusy] = useState(false)

  async function create(e) {
    e.preventDefault()
    setBusy(true)
    setFormError(null)
    try {
      await apiFetch('/api/cohorts', { method: 'POST', body: form })
      setForm({ name: '', programme: '' })
      setAdding(false)
      reload()
    } catch (err) {
      setFormError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <PageHeader
        title="My cohorts"
        lede="A cohort is the group of students a lab is assigned to."
        right={
          <button type="button" className={BTN_PRIMARY} onClick={() => setAdding((v) => !v)}>
            {adding ? 'Cancel' : 'Add cohort'}
          </button>
        }
      />
      {error && <Strip tone="danger">{error}</Strip>}

      {adding && (
        <Card className="mb-6" title="New cohort">
          <form onSubmit={create} className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <Field label="Name" error={formError}>
              <input
                className={INPUT}
                required
                autoFocus
                maxLength={120}
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
                placeholder="Batch B"
              />
            </Field>
            <Field label="Programme" hint="Optional.">
              <input
                className={INPUT}
                maxLength={200}
                value={form.programme}
                onChange={(e) => setForm({ ...form, programme: e.target.value })}
                placeholder="MSc Strategy"
              />
            </Field>
            <div className="sm:col-span-2">
              <button type="submit" className={BTN_PRIMARY} disabled={busy}>
                {busy ? 'Saving…' : 'Create cohort'}
              </button>
            </div>
          </form>
        </Card>
      )}

      {loading && <Spinner />}
      {data &&
        (data.cohorts.length === 0 ? (
          <EmptyState title="No cohorts yet">
            Create one, then add your students to it. A lab is assigned to a cohort rather than
            to individuals.
          </EmptyState>
        ) : (
          <TableShell>
            <thead>
              <tr>
                <th className={TH}>Cohort</th>
                <th className={TH}>Programme</th>
                <th className={TH}>Students</th>
                <th className={TH}>Case labs</th>
                <th className={TH}>Status</th>
              </tr>
            </thead>
            <tbody>
              {data.cohorts.map((c) => (
                <tr key={c.id} className="hover:bg-slate-50">
                  <td className={`${TD} font-medium text-slate-800`}>{c.name}</td>
                  <td className={TD}>{c.programme || '—'}</td>
                  <td className={TD}>
                    <button
                      type="button"
                      className="tvx-nums text-sm font-medium text-primary hover:text-primary-dark"
                      onClick={() => navigate(`/students?cohort=${c.id}`)}
                    >
                      {c.student_count}
                    </button>
                  </td>
                  <td className={`${TD} tvx-nums`}>{c.assignment_count}</td>
                  <td className={TD}>
                    <Badge tone={c.status === 'enabled' ? 'success' : 'neutral'}>
                      {c.status === 'enabled' ? 'Active' : 'Disabled'}
                    </Badge>
                  </td>
                </tr>
              ))}
            </tbody>
          </TableShell>
        ))}
    </>
  )
}
