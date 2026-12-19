/* The wait, made legible.
 *
 * A teacher uploading a case has one unavoidable wait, and until now it was a
 * single blue line for the whole of it — on a long case, a minute or two of a
 * screen indistinguishable from a stalled one.
 *
 * Every row here is work the parser really does, reported by its own
 * checkpoints. Nothing is animated to look busy: when a step says it is
 * reading page 7 of 9, page 7 of 9 is what the server last wrote down. The
 * arithmetic lives in lib/parseProgress.js; this file is the picture.
 *
 * The "you can leave" line is not decoration. The whole flow is resumable and
 * the Build Brief is explicit that nobody should have to watch this, so the
 * way out is on screen the entire time.
 */
import { useEffect, useState } from 'react'

import { Icon } from './Icons.jsx'
import { Card } from './ui.jsx'
import { elapsedLabel, parseProgress } from '../lib/parseProgress.js'

/* Complete class strings, never interpolated: a `text-${tone}-700` template
   is both un-purgeable by Tailwind and an ESLint error in this repo. */
const ROW = {
  done: { label: 'Done', labelClass: 'text-green-700', titleClass: 'text-slate-800' },
  active: { label: 'In progress', labelClass: 'text-primary', titleClass: 'text-slate-800' },
  waiting: { label: 'Waiting', labelClass: 'text-slate-400', titleClass: 'text-slate-400' },
}

function Marker({ state }) {
  if (state === 'done') {
    return (
      <span className="flex h-5 w-5 flex-none items-center justify-center rounded-full bg-green-100">
        <Icon name="tick" className="h-3 w-3 text-green-700" />
      </span>
    )
  }
  if (state === 'active') {
    // A ring with one coloured quarter, spun by Tailwind's own animation. No
    // new icon, and it reads as motion at any size.
    return (
      <span className="h-5 w-5 flex-none animate-spin rounded-full border-2 border-slate-200 border-t-primary" />
    )
  }
  return <span className="h-5 w-5 flex-none rounded-full border-2 border-slate-200" />
}

/** Seconds since the worker claimed the job, ticking once a second.
 *
 *  Measured from the server's `started_at` rather than from mount, so a
 *  teacher who leaves and comes back sees the parse's real age instead of a
 *  timer that restarts every time the page does. */
function useElapsed(startedAt) {
  const [now, setNow] = useState(() => Date.now())

  // One interval for the life of the card. The clock it drives is `now`; the
  // start time comes from the prop, so a poll that re-renders this costs
  // nothing and the timer never restarts.
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [])

  if (!startedAt) return null
  const start = Date.parse(startedAt)
  return Number.isNaN(start) ? null : elapsedLabel((now - start) / 1000)
}

export function ParseProgress({ job, caseRow, filename, onLeave }) {
  const { steps, percent, queued } = parseProgress({ job, caseRow })
  const elapsed = useElapsed(job?.started_at)

  const pages = caseRow?.page_count || 0
  const subtitle = [filename, pages ? `${pages} page${pages === 1 ? '' : 's'}` : null]
    .filter(Boolean)
    .join(' · ')

  return (
    <Card>
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <div className="min-w-0">
          <h2 className="text-lg font-semibold text-slate-800">Reading the document</h2>
          {subtitle && <p className="mt-0.5 truncate text-sm text-slate-500">{subtitle}</p>}
        </div>
        <div className="text-right">
          <div className="tvx-nums text-2xl font-bold text-slate-800">
            {queued ? 'Queued' : `${percent}%`}
          </div>
          {elapsed && <div className="tvx-nums text-xs text-slate-500">{elapsed} elapsed</div>}
        </div>
      </div>

      {/* Width as a style, not a class: see the note on ROW above. */}
      <div className="mt-3 h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
        <div
          className="h-full rounded-full bg-primary transition-all duration-500"
          style={{ width: `${percent}%` }}
        />
      </div>

      <ol className="mt-5 space-y-4">
        {steps.map((step) => {
          const tone = ROW[step.state]
          return (
            <li key={step.key} className="flex gap-3">
              <Marker state={step.state} />
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-baseline justify-between gap-x-3">
                  <span className={`text-sm font-semibold ${tone.titleClass}`}>{step.label}</span>
                  <span className={`text-xs font-medium ${tone.labelClass}`}>{tone.label}</span>
                </div>
                {step.detail && <p className="mt-0.5 text-sm text-slate-500">{step.detail}</p>}
              </div>
            </li>
          )
        })}
      </ol>

      <div className="mt-5 flex flex-wrap items-center justify-between gap-3 rounded-lg bg-slate-50 px-3.5 py-3">
        <p className="text-sm text-slate-600">
          You can leave this page. The reading carries on, and the case waits for you in My Cases
          exactly where you left it.
        </p>
        <button
          type="button"
          className="text-sm font-medium text-primary hover:text-primary-dark"
          onClick={onLeave}
        >
          Go to My Cases
        </button>
      </div>
    </Card>
  )
}
