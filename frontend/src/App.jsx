import { useEffect, useState } from 'react'

import { apiFetch } from './lib/api.js'

/* Phase 1A is the foundation, not the product. This screen exists to prove the
 * frame works end to end -- the bundle builds, the tokens are applied, and the
 * SPA can reach the API through the dev proxy with the CSRF header attached.
 *
 * Phase 1B replaces it with the real shells: a faculty rail (Dashboard, Case
 * Labs, My Programme) and a student one (My Assignments, Settings), chosen by
 * role, behind a login. The design file is the reference for both.
 */
export default function App() {
  const [health, setHealth] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    apiFetch('/health')
      .then(setHealth)
      .catch((err) => setError(err.isNetworkError ? 'The API could not be reached.' : err.message))
  }, [])

  return (
    <div className="min-h-screen flex">
      <aside className="hidden md:flex w-sidebar flex-none bg-sidebar text-white flex-col p-4">
        <div className="flex items-center gap-3">
          <div className="h-8 w-8 rounded-lg bg-primary grid place-items-center font-bold">T</div>
          <div>
            <div className="text-lg font-bold leading-tight">Teevrix</div>
            <div className="text-xs text-slate-400">MBA Lab</div>
          </div>
        </div>
      </aside>

      <main className="flex-1 min-w-0 p-4 md:p-8">
        <h1 className="text-2xl font-bold text-slate-800">MBA Lab</h1>
        <p className="mt-1 text-sm text-slate-500">
          Phase 1A — the foundation. No product screens yet.
        </p>

        <div className="mt-6 max-w-lg rounded-xl border border-slate-200 bg-white">
          <div className="border-b border-slate-100 px-5 py-4">
            <h2 className="text-lg font-semibold text-slate-800">API</h2>
          </div>
          <div className="px-5 py-4 text-sm">
            {error && (
              <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-red-700">
                {error}
              </div>
            )}
            {!error && !health && <span className="text-slate-400">Checking…</span>}
            {health && (
              <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2">
                <dt className="text-slate-500">Status</dt>
                <dd className="font-medium text-green-700">{health.status}</dd>
                <dt className="text-slate-500">Case key</dt>
                <dd className="tvx-nums text-slate-700">{health.case_key_fingerprint}</dd>
                <dt className="text-slate-500">Data region</dt>
                <dd className="text-slate-700">{health.data_region}</dd>
                <dt className="text-slate-500">Storage</dt>
                <dd className="text-slate-700">
                  {health.storage_configured ? 'configured' : 'not configured'}
                </dd>
              </dl>
            )}
          </div>
        </div>
      </main>
    </div>
  )
}
