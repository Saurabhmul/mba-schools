/* My students.
 *
 * **This is where the no-mailer decision is visible.** There is no invite
 * email anywhere in this product, so adding a student issues a password that
 * you read once and hand over. It is stored encrypted so you can read it back
 * later; once the student changes it, the stored copy is dropped and the screen
 * says so rather than showing something stale.
 */
import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'

import {
  BTN_PRIMARY,
  BTN_SECONDARY,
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

export default function StudentsPage() {
  const [params] = useSearchParams()
  const cohortFilter = params.get('cohort')
  const path = cohortFilter ? `/api/students?cohort_id=${cohortFilter}` : '/api/students'
  const { data, error, loading, reload } = useApi(path)
  const cohorts = useApi('/api/cohorts')

  const [adding, setAdding] = useState(false)
  const [form, setForm] = useState({ name: '', email: '', cohort_id: '' })
  const [issued, setIssued] = useState(null)
  const [formError, setFormError] = useState(null)
  const [busy, setBusy] = useState(false)
  const [revealed, setRevealed] = useState({})

  async function create(e) {
    e.preventDefault()
    setBusy(true)
    setFormError(null)
    try {
      const res = await apiFetch('/api/students', {
        method: 'POST',
        body: { ...form, cohort_id: Number(form.cohort_id) || null },
      })
      setIssued({ email: res.student.email, password: res.password })
      setForm({ name: '', email: '', cohort_id: form.cohort_id })
      reload()
    } catch (err) {
      setFormError(err.message)
    } finally {
      setBusy(false)
    }
  }

  async function reveal(id) {
    try {
      const res = await apiFetch(`/api/students/${id}/credential`)
      setRevealed((r) => ({ ...r, [id]: res.credential }))
    } catch (err) {
      setRevealed((r) => ({ ...r, [id]: { error: err.message } }))
    }
  }

  return (
    <>
      <PageHeader
        title="My students"
        lede="Students sign in with their university email and a password you issue them."
        right={
          <button type="button" className={BTN_PRIMARY} onClick={() => setAdding((v) => !v)}>
            {adding ? 'Cancel' : 'Add student'}
          </button>
        }
      />
      {error && <Strip tone="danger">{error}</Strip>}

      {issued && (
        <div className="mb-6">
          <Strip tone="info">
            <strong>Give this to {issued.email} now.</strong>{' '}
            {issued.password ? (
              <>
                Password: <code className="tvx-nums font-semibold">{issued.password}</code>. You
                can read it back from the table below until they change it.
              </>
            ) : (
              <>
                The account exists, but no password could be issued — this server has no
                credential key configured. Nothing was stored in plain text.
              </>
            )}
          </Strip>
        </div>
      )}

      {adding && (
        <Card className="mb-6" title="Add a student">
          <form onSubmit={create} className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <Field label="Name" error={formError}>
              <input
                className={INPUT}
                required
                autoFocus
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
              />
            </Field>
            <Field label="University email">
              <input
                className={INPUT}
                type="email"
                required
                value={form.email}
                onChange={(e) => setForm({ ...form, email: e.target.value })}
                placeholder="name@university.ac.uk"
              />
            </Field>
            <Field label="Cohort" hint="Optional — you can add them later.">
              <select
                className={INPUT}
                value={form.cohort_id}
                onChange={(e) => setForm({ ...form, cohort_id: e.target.value })}
              >
                <option value="">No cohort</option>
                {(cohorts.data?.cohorts || []).map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </select>
            </Field>
            <div className="sm:col-span-3">
              <button type="submit" className={BTN_PRIMARY} disabled={busy}>
                {busy ? 'Adding…' : 'Add and issue a password'}
              </button>
            </div>
          </form>
        </Card>
      )}

      {loading && <Spinner />}
      {data &&
        (data.students.length === 0 ? (
          <EmptyState title="No students yet">
            Add them individually, or import a roster — the CSV import arrives with the console
            in a later phase.
          </EmptyState>
        ) : (
          <>
            <TableShell>
              <thead>
                <tr>
                  <th className={TH}>Student</th>
                  <th className={TH}>Email</th>
                  <th className={TH}>Cohorts</th>
                  <th className={TH}>Status</th>
                  <th className={TH}>Credential</th>
                </tr>
              </thead>
              <tbody>
                {data.students.map((s) => {
                  const cred = revealed[s.id]
                  return (
                    <tr key={s.id} className="hover:bg-slate-50">
                      <td className={`${TD} font-medium text-slate-800`}>{s.name}</td>
                      <td className={TD}>{s.email}</td>
                      <td className={TD}>
                        <span className="flex flex-wrap gap-1">
                          {s.cohorts.length === 0 ? (
                            <span className="text-slate-400">—</span>
                          ) : (
                            s.cohorts.map((c) => (
                              <Badge key={c.id} tone="indigo">
                                {c.name}
                              </Badge>
                            ))
                          )}
                        </span>
                      </td>
                      <td className={TD}>
                        <Badge tone={s.status === 'active' ? 'success' : 'neutral'}>
                          {s.status === 'active' ? 'Active' : 'Inactive'}
                        </Badge>
                      </td>
                      <td className={TD}>
                        {!cred ? (
                          <button
                            type="button"
                            className={BTN_SECONDARY}
                            onClick={() => reveal(s.id)}
                          >
                            Show
                          </button>
                        ) : cred.error ? (
                          <span className="text-xs text-red-600">{cred.error}</span>
                        ) : cred.password ? (
                          <code className="tvx-nums text-sm font-semibold text-slate-800">
                            {cred.password}
                          </code>
                        ) : cred.password_changed_by_student ? (
                          <span className="text-xs text-slate-500">
                            Changed by the student — reset to issue a new one
                          </span>
                        ) : (
                          <span className="text-xs text-slate-500">No password issued</span>
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </TableShell>
            <p className="mt-3 tvx-nums text-xs text-slate-500">
              {data.total} student{data.total === 1 ? '' : 's'} · page {data.page} of {data.pages}
            </p>
          </>
        ))}
    </>
  )
}
