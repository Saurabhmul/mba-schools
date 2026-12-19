/* The teacher's own account. One thing: change your password.
 *
 * The student surface has had this since Phase 1B
 * (`pages/student/SettingsPage.jsx`) and faculty never did, so a module leader
 * issued a password by an administrator had no way to replace it. Same
 * endpoint, same rules; a separate component because the two shells render
 * different chrome around it and sharing one screen across them would mean a
 * student page importing from the faculty tree.
 */
import { useState } from 'react'

import { BTN_PRIMARY, Card, Field, INPUT, PageHeader, Strip } from '../../components/ui.jsx'
import { useAuth } from '../../context/auth.js'
import { apiFetch } from '../../lib/api.js'

export default function AccountPage() {
  const auth = useAuth()
  const [form, setForm] = useState({ current_password: '', new_password: '', confirm: '' })
  const [state, setState] = useState({ error: null, done: false, busy: false })

  const ready =
    form.current_password.length > 0 && form.new_password.length > 0 && form.confirm.length > 0

  async function submit(e) {
    e.preventDefault()
    /* Checked here as well as by the browser, because `required` and
     * `minLength` are off the moment anyone opens the console. The server is
     * the real validator; this is only so the message is a sentence rather
     * than a 400. */
    if (form.new_password !== form.confirm) {
      return setState({ error: 'The two new passwords do not match.', done: false, busy: false })
    }
    setState({ error: null, done: false, busy: true })
    try {
      await apiFetch('/api/auth/change-password', {
        method: 'POST',
        body: { current_password: form.current_password, new_password: form.new_password },
      })
      setForm({ current_password: '', new_password: '', confirm: '' })
      setState({ error: null, done: true, busy: false })
    } catch (err) {
      setState({ error: err.message, done: false, busy: false })
    }
  }

  return (
    <>
      <PageHeader title="Change Password" lede="Manage your sign-in details." />

      {/* Two columns on a wide screen rather than a narrow strip down the
          left. A password form that stretches the whole width of a 27"
          monitor is no better than one squeezed into a third of it, so the
          fields keep a readable measure and the account details sit beside
          them instead of above. */}
      <div className="grid gap-6 lg:grid-cols-2 lg:items-start">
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

        <Card title="Change your password">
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
            <Field label="Confirm new password">
              <input
                className={INPUT}
                type="password"
                autoComplete="new-password"
                required
                minLength={10}
                value={form.confirm}
                onChange={(e) => setForm({ ...form, confirm: e.target.value })}
              />
            </Field>
            {/* Live only once all three boxes have something in them -- the
                same rule as the settings screen next door: a button that is
                always enabled says nothing about whether pressing it would do
                anything. */}
            <button type="submit" className={BTN_PRIMARY} disabled={state.busy || !ready}>
              {state.busy ? 'Saving…' : 'Update password'}
            </button>
          </form>
        </Card>
      </div>
    </>
  )
}
