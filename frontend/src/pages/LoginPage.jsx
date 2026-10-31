/* Sign in.
 *
 * One of the eight screens the design file does not cover, built from its
 * tokens. Flagged as mine rather than designed -- see MBA_LAB_PROGRESS.md.
 *
 * One login page for everybody, as acharya-ai has: a student and a module
 * leader both sign in with their university email, and which shell they get is
 * decided by their role afterwards. No role picker, no "are you a student?"
 * step.
 */
import { useState } from 'react'

import { BTN_PRIMARY, Field, INPUT, Strip } from '../components/ui.jsx'
import { apiFetch } from '../lib/api.js'

export default function LoginPage({ onSignedIn }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  async function submit(e) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const payload = await apiFetch('/api/auth/login', {
        method: 'POST',
        body: { email, password },
      })
      onSignedIn(payload)
    } catch (err) {
      // A dropped request is not a refusal, and must not read like one.
      setError(err.isNetworkError ? 'The server could not be reached. Try again.' : err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="grid min-h-screen place-items-center bg-slate-50 px-4">
      <div className="w-full max-w-sm">
        <div className="mb-6 flex items-center gap-3">
          <div className="grid h-9 w-9 place-items-center rounded-lg bg-primary font-bold text-white">
            T
          </div>
          <div>
            <div className="text-lg font-bold leading-tight text-slate-800">Teevrix</div>
            <div className="text-xs text-slate-500">Critical Thinking Lab</div>
          </div>
        </div>

        <form
          onSubmit={submit}
          className="space-y-4 rounded-xl border border-slate-200 bg-white px-5 py-5"
        >
          <h1 className="text-lg font-semibold text-slate-800">Sign in</h1>
          {error && <Strip tone="danger">{error}</Strip>}

          <Field label="University email">
            <input
              className={INPUT}
              type="email"
              autoComplete="username"
              autoFocus
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="you@university.ac.uk"
            />
          </Field>
          <Field
            label="Password"
            hint="Students: your module leader gives you this."
          >
            <input
              className={INPUT}
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </Field>

          <button type="submit" className={`${BTN_PRIMARY} w-full`} disabled={busy}>
            {busy ? 'Signing in…' : 'Sign in'}
          </button>
        </form>
      </div>
    </main>
  )
}
