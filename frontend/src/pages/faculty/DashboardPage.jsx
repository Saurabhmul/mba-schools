/* "Needs your attention".
 *
 * Two rows that say different kinds of thing: tiles state what is true, cards
 * are things with a person at the other end. **A card appears only when it has
 * something to say** -- a card reading zero is indistinguishable from a broken
 * one -- and no cards at all says so plainly.
 *
 * Every figure comes from one endpoint. Nothing here recomputes anything.
 *
 * Not in the design file. Built from its tokens on acharya-ai's pattern.
 */
import { useNavigate } from 'react-router-dom'

import { ActionCard, EmptyState, PageHeader, Spinner, StatTile, Strip } from '../../components/ui.jsx'
import { useAuth } from '../../context/auth.js'
import { useApi } from '../../lib/useApi.js'

export default function DashboardPage() {
  const auth = useAuth()
  const navigate = useNavigate()
  const { data, error, loading } = useApi('/api/dashboard/overview')

  const firstName = (auth.user?.name || '').split(' ').slice(-1)[0]

  return (
    <>
      <PageHeader
        title={`Good day, ${auth.user?.name || ''}`}
        lede={`What is waiting for you at ${auth.tenant?.name || 'your school'}.`}
      />
      {error && <Strip tone="danger">{error}</Strip>}
      {loading && <Spinner />}

      {data && (
        <>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            {data.tiles.map((t) => (
              <StatTile key={t.key} label={t.label} value={t.value} />
            ))}
          </div>

          <h2 className="mb-3 mt-8 text-lg font-semibold text-slate-800">Needs your attention</h2>
          {data.all_caught_up ? (
            <EmptyState title="You are all caught up">
              Nothing is waiting on you. When a lab’s window closes, its sessions appear here to
              be evaluated.
            </EmptyState>
          ) : (
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              {data.cards.map((c) => (
                <ActionCard
                  key={c.key}
                  headline={c.headline}
                  detail={c.detail}
                  actionLabel={c.action.label}
                  onAction={() => navigate(c.action.href)}
                />
              ))}
            </div>
          )}
          <p className="mt-6 text-xs text-slate-400">
            Signed in as {firstName}. Every figure on this screen comes from your school’s own
            data.
          </p>
        </>
      )}
    </>
  )
}
