/* Student settings. One thing: change your password.
 *
 * Not in the design file — the rail advertises it but no screen was drawn.
 * Built from its tokens.
 *
 * Changing a password here drops the copy the institution holds. It issued a
 * credential; once the student replaces it, it stops being the institution's to
 * read, and the roster screen says so instead of showing something stale.
 */
import { useState } from 'react'

import { BTN_PRIMARY, Card, Field, INPUT, PageHeader, Strip } from '../../components/ui.jsx'
import { useAuth } from '../../context/auth.js'
import { apiFetch } from '../../lib/api.js'

export default function SettingsPage() {
  const auth = useAuth()
  const [form, setForm] = useState({ current_password: '', new_password: '' })
  const [state, setState] = useState({ error: null, done: false, busy: false })

  async function submit(e) {
    e.preventDefault()
    setState({ error: null, done: false, busy: true })
    try {
      await apiFetch('/api/auth/change-password', { method: 'POST', body: form })
      setForm({ current_password: '', new_password: '' })
      setState({ error: null, done: true, busy: false })
    } catch (err) {
      setState({ error: err.message, done: false, busy: false })
    }
  }

  return (
    <>
      <PageHeader title="Settings" />
      <div className="max-w-lg space-y-6">
        <Card title="Your account">
          <dl className="space-y-1.5 text-sm">
            <div className="flex gap-3">
              <dt className="w-20 flex-none text-slate-500">Name</dt>
              <dd className="text-slate-700">{auth.user?.name}</dd>
            </div>
            <div className="flex gap-3">
              <dt className="w-20 flex-none text-slate-500">Email</dt>
              <dd className="text-slate-700">{auth.user?.email}</dd>
            </div>
            <div className="flex gap-3">
              <dt className="w-20 flex-none text-slate-500">School</dt>
              <dd className="text-slate-700">{auth.tenant?.name}</dd>
            </div>
          </dl>
        </Card>

        <Card
          title="Change your password"
          subtitle="Once you choose your own, your module leader can no longer see it."
        >
          {state.done && <Strip tone="info">Your password has been changed.</Strip>}
          {state.error && <Strip tone="danger">{state.error}</Strip>}
          <form onSubmit={submit} className="mt-3 space-y-4">
            <Field label="Current password">
              <input
                className={INPUT}
                type="password"
                autoComplete="current-password"
                required
                value={form.current_password}
                onChange={(e) => setForm({ ...form, current_password: e.target.value })}
              />
            </Field>
            <Field label="New password" hint="At least 10 characters.">
              <input
                className={INPUT}
                type="password"
                autoComplete="new-password"
                required
                minLength={10}
                value={form.new_password}
                onChange={(e) => setForm({ ...form, new_password: e.target.value })}
              />
            </Field>
            <button type="submit" className={BTN_PRIMARY} disabled={state.busy}>
              {state.busy ? 'Saving…' : 'Change password'}
            </button>
          </form>
        </Card>
      </div>
    </>
  )
}
