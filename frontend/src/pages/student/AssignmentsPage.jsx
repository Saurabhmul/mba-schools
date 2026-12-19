/* My assignments. A plain list, and nothing more.
 *
 * The Build Brief is explicit: "Students get a plain list of their assignments.
 * No weakest-topics view, no progress cards." There is no student dashboard in
 * v1, and this screen is deliberately not the beginning of one.
 *
 * The list is grouped, because one flat list of cards answered the wrong
 * question. A student opening this screen is asking "what do I have to do
 * now", and the answer was buried under case titles and the full text of every
 * question. So: five sections in the order a student cares about -- to do,
 * upcoming, results awaited, results out, missed -- and each row carries a
 * title, its dates and one button. The question text lives in the lab, which
 * is where it is read.
 *
 * Not in the design file. Built from its tokens, and from acharya-ai's
 * My Online Tests screen, which groups the same way.
 */
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'

import { Icon } from '../../components/Icons.jsx'
import {
  BTN_PRIMARY,
  BTN_SECONDARY,
  Badge,
  EmptyState,
  PageHeader,
  Spinner,
  Strip,
} from '../../components/ui.jsx'
import { useAuth } from '../../context/auth.js'
import { apiFetch } from '../../lib/api.js'
import { detectPlatform } from '../../lib/integrity.js'
import { useApi } from '../../lib/useApi.js'

/* Complete class strings, never interpolated: Tailwind compiles from source. */
const TILE = {
  blue: 'bg-blue-50 text-blue-600',
  slate: 'bg-slate-100 text-slate-500',
  amber: 'bg-amber-50 text-amber-600',
  green: 'bg-green-50 text-green-600',
  red: 'bg-red-50 text-red-500',
}

function when(iso) {
  if (!iso) return null
  return new Date(iso).toLocaleString('en-GB', {
    day: '2-digit',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
  })
}

/** Milliseconds, for sorting. Missing dates sort last. */
function at(iso) {
  return iso ? new Date(iso).getTime() : 0
}

/** Which section a row belongs to.
 *
 *  Submitted outranks the window: a student who has handed in is waiting on a
 *  result, not looking at an open lab. "Missed" is the residue -- closed, and
 *  never submitted -- which includes a session that was started and left. */
function sectionOf(row) {
  const status = row.session?.status
  if (status === 'published') return 'results_out'
  if (status === 'submitted' || status === 'evaluated') return 'awaited'
  if (row.window_state === 'not_open') return 'upcoming'
  if (row.window_state === 'open') return 'todo'
  return 'missed'
}

const SECTIONS = [
  {
    key: 'todo',
    label: 'To do now',
    hint: 'Open, and waiting on you',
    icon: 'labs',
    tone: 'blue',
    sort: (a, b) => at(a.assignment.closes_at) - at(b.assignment.closes_at),
  },
  {
    key: 'upcoming',
    label: 'Upcoming',
    hint: 'Not open yet',
    icon: 'doc',
    tone: 'slate',
    sort: (a, b) => at(a.assignment.opens_at) - at(b.assignment.opens_at),
  },
  {
    key: 'awaited',
    label: 'Results awaited',
    hint: 'Submitted, not yet marked',
    icon: 'lock',
    tone: 'amber',
    sort: (a, b) => at(b.session?.submitted_at) - at(a.session?.submitted_at),
  },
  {
    key: 'results_out',
    label: 'Results out',
    hint: 'Your feedback is ready',
    icon: 'tick',
    tone: 'green',
    sort: (a, b) => at(b.session?.published_at) - at(a.session?.published_at),
  },
  {
    key: 'missed',
    label: 'Missed',
    hint: 'Closed without a submission from you',
    icon: 'cross',
    tone: 'red',
    sort: (a, b) => at(b.assignment.closes_at) - at(a.assignment.closes_at),
  },
]

function Section({ icon, tone, label, hint, count, children }) {
  return (
    <section>
      <header className="mb-3 flex flex-wrap items-center gap-2">
        <span className={`flex h-6 w-6 items-center justify-center rounded-md ${TILE[tone]}`}>
          <Icon name={icon} className="h-3.5 w-3.5" />
        </span>
        <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-600">{label}</h2>
        <span className="tvx-nums text-xs font-semibold text-slate-400">{count}</span>
        <span className="text-xs text-slate-400">{hint}</span>
      </header>
      <div className="space-y-3">{children}</div>
    </section>
  )
}

/** One assignment: a title, its dates, and the single thing you can do. */
function Row({ icon, tone, title, badge, meta, note, action }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-white px-5 py-4">
      <div className="flex min-w-0 flex-1 items-start gap-3">
        <span
          className={`mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-lg ${TILE[tone]}`}
        >
          <Icon name={icon} />
        </span>
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="font-semibold text-slate-800">{title}</h3>
            {badge}
          </div>
          <p className="tvx-nums mt-0.5 text-sm text-slate-500">{meta}</p>
        </div>
      </div>
      <div className="flex flex-wrap items-center justify-end gap-3">
        {note && <span className="max-w-[15rem] text-right text-xs text-slate-500">{note}</span>}
        {action}
      </div>
    </div>
  )
}

export default function AssignmentsPage() {
  const auth = useAuth()
  const navigate = useNavigate()
  const { data, error, loading, reload } = useApi('/api/student/assignments')
  const [busyId, setBusyId] = useState(null)
  const [startError, setStartError] = useState(null)

  /** Opening a session that has started is navigation. Starting one is a write,
   *  and only ever from an open window -- the server refuses otherwise.
   *
   *  A session still at `not_started` is navigated INTO at your peril: it has no
   *  clock and no frozen exam conditions, so the lab would open unarmed. The
   *  POST is idempotent and returns the existing row, so posting again is what
   *  starts it -- which also means an interrupted start heals itself rather
   *  than stranding the student in a lab that can never arm. */
  async function open(row) {
    if (row.session && row.session.status !== 'not_started') {
      return navigate(`/lab/${row.session.id}`)
    }
    setBusyId(row.assignment.id)
    setStartError(null)
    try {
      const res = await apiFetch(`/api/student/assignments/${row.assignment.id}/session`, {
        method: 'POST',
        /* Declared here rather than asked for later: warnings and auto-submit
         * are desktop-only, and the server has to know which device this is
         * before it can decide anything. Self-declared and spoofable, which
         * costs nothing — claiming a phone only exempts you from warnings, and
         * every departure is recorded either way. */
        body: { platform: detectPlatform() },
      })
      reload()
      navigate(`/lab/${res.session.id}`)
    } catch (err) {
      setStartError(err.message)
    } finally {
      setBusyId(null)
    }
  }

  function rowFor(key, row) {
    const a = row.assignment
    const busy = busyId === a.id
    const limit = a.time_limit_minutes ? `${a.time_limit_minutes} minute limit` : 'no time limit'

    if (key === 'todo') {
      const started = row.session?.status === 'in_progress'
      return {
        icon: 'labs',
        tone: 'blue',
        badge: started ? <Badge tone="warning">In progress</Badge> : null,
        meta: `Closes ${when(a.closes_at) || '--'} · ${limit}`,
        action: (
          <button type="button" className={BTN_PRIMARY} disabled={busy} onClick={() => open(row)}>
            {busy ? 'Opening…' : started ? 'Continue' : 'Begin'}
          </button>
        ),
      }
    }

    if (key === 'upcoming') {
      return {
        icon: 'doc',
        tone: 'slate',
        meta: `Opens ${when(a.opens_at) || '--'} · closes ${when(a.closes_at) || '--'}`,
        action: (
          /* Greyed out, and it says why rather than just refusing. */
          <button type="button" className={BTN_SECONDARY} disabled>
            Opens {when(a.opens_at) || 'later'}
          </button>
        ),
      }
    }

    if (key === 'awaited') {
      return {
        icon: 'lock',
        tone: 'amber',
        meta: `Submitted ${when(row.session?.submitted_at) || '--'}`,
        // There is no release date to show: publishing is a decision your
        // module leader makes, not a scheduled job. Say that, rather than
        // imply a date exists.
        note: 'Released when your module leader publishes them.',
        action: (
          <button type="button" className={BTN_SECONDARY} onClick={() => open(row)}>
            View your work
          </button>
        ),
      }
    }

    if (key === 'results_out') {
      return {
        icon: 'tick',
        tone: 'green',
        meta: `Results out ${when(row.session?.published_at) || '--'}`,
        action: (
          <button type="button" className={BTN_PRIMARY} onClick={() => open(row)}>
            Review your work
          </button>
        ),
      }
    }

    const started = Boolean(row.session)
    return {
      icon: 'cross',
      tone: 'red',
      meta: `Closed ${when(a.closes_at) || '--'}`,
      note: started ? 'Closed before you submitted.' : 'You did not sit this one.',
      action: started ? (
        <button type="button" className={BTN_SECONDARY} onClick={() => open(row)}>
          View your work
        </button>
      ) : (
        <button type="button" className={BTN_SECONDARY} disabled>
          Closed
        </button>
      ),
    }
  }

  const grouped = {}
  for (const row of data?.assignments || []) {
    const key = sectionOf(row)
    ;(grouped[key] = grouped[key] || []).push(row)
  }

  return (
    <>
      <PageHeader
        title="My assignments"
        lede={`Your case labs at ${auth.tenant?.name || 'your school'}.`}
      />
      {error && <Strip tone="danger">{error}</Strip>}
      {startError && <Strip tone="caution">{startError}</Strip>}
      {loading && <Spinner />}

      {data &&
        (data.assignments.length === 0 ? (
          <EmptyState title="Nothing set yet">
            When your module leader opens a case lab for your batch, it appears here.
          </EmptyState>
        ) : (
          <div className="space-y-8">
            {SECTIONS.map((section) => {
              const rows = grouped[section.key]
              if (!rows?.length) return null
              return (
                <Section
                  key={section.key}
                  icon={section.icon}
                  tone={section.tone}
                  label={section.label}
                  hint={section.hint}
                  count={rows.length}
                >
                  {[...rows].sort(section.sort).map((row) => (
                    <Row
                      key={row.assignment.id}
                      title={row.assignment.title}
                      {...rowFor(section.key, row)}
                    />
                  ))}
                </Section>
              )
            })}
          </div>
        ))}
    </>
  )
}
