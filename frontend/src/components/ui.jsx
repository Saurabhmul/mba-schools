/* The shared vocabulary.
 *
 * Class strings are written out in full, never interpolated: Tailwind compiles
 * from source at build time, so `bg-${tone}-100` renders unstyled. ESLint fails
 * the interpolated form. Where a value picks a style, it picks a complete
 * string out of a lookup object -- which is how acharya-ai's tone maps work.
 *
 * Every value here comes from the design file: 8px radius on controls, 12px on
 * cards and panes, #e2e8f0 as THE border colour, 14px as the default size.
 */
import { useRef, useState } from 'react'

import { Icon } from './Icons.jsx'

// ---------------------------------------------------------------- buttons

export const BTN_PRIMARY =
  'inline-flex items-center justify-center gap-2 rounded-lg bg-primary px-4 py-2 text-sm font-medium text-white transition hover:bg-primary-dark disabled:opacity-50 disabled:hover:bg-primary'
export const BTN_SECONDARY =
  'inline-flex items-center justify-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 transition hover:bg-slate-50 disabled:opacity-50'
export const BTN_QUIET =
  'inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-sm font-medium text-primary transition hover:text-primary-dark'
export const BTN_DASHED =
  'inline-flex items-center justify-center gap-2 rounded-lg border border-dashed border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 transition hover:bg-slate-50'

// ------------------------------------------------------------------ cards

export function Card({ title, subtitle, right, children, className = '' }) {
  return (
    <section className={`rounded-xl border border-slate-200 bg-white ${className}`}>
      {(title || right) && (
        <header className="flex items-start justify-between gap-4 border-b border-slate-100 px-5 py-4">
          <div>
            {title && <h2 className="text-lg font-semibold text-slate-800">{title}</h2>}
            {subtitle && <p className="mt-0.5 text-sm text-slate-500">{subtitle}</p>}
          </div>
          {right}
        </header>
      )}
      <div className="px-5 py-4">{children}</div>
    </section>
  )
}

/** A number that is simply true. The design puts these in a row of three. */
export function StatTile({ label, value, caption }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white px-5 py-4">
      <div className="text-xs font-semibold uppercase tracking-wider text-slate-400">{label}</div>
      <div className="tvx-nums mt-1 text-3xl font-bold text-slate-800">{value}</div>
      {/* Reserved height, so a row of tiles stays level whether or not each
          one has a caption. */}
      <div className="mt-0.5 min-h-[1.25rem] text-xs text-slate-500">{caption || ''}</div>
    </div>
  )
}

/** Something with a person at the other end, carrying the one button that
 *  deals with it. Appears only when it has something to say. */
export function ActionCard({ headline, detail, actionLabel, onAction }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white px-5 py-4">
      <h3 className="text-sm font-semibold text-slate-800">{headline}</h3>
      <p className="mt-1 text-sm text-slate-500">{detail}</p>
      <button type="button" className={`${BTN_SECONDARY} mt-3`} onClick={onAction}>
        {actionLabel}
      </button>
    </div>
  )
}

// ----------------------------------------------------------------- badges

/* Complete strings, by status. The pairs are the design file's. */
const BADGE_TONES = {
  neutral: 'bg-slate-100 text-slate-600',
  info: 'bg-blue-100 text-blue-700',
  warning: 'bg-amber-100 text-amber-700',
  success: 'bg-green-100 text-green-700',
  indigo: 'bg-indigo-100 text-indigo-700',
  danger: 'bg-red-100 text-red-700',
}

export function Badge({ children, tone = 'neutral' }) {
  return (
    <span
      className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ${
        BADGE_TONES[tone] || BADGE_TONES.neutral
      }`}
    >
      {children}
    </span>
  )
}

// ------------------------------------------------------------------ table

export const TH =
  'border-b border-slate-200 bg-slate-100 px-3 py-2.5 text-left text-xs font-semibold text-slate-600'
export const TD = 'border-b border-slate-100 px-3 py-2.5 text-sm text-slate-700 align-middle'

/** The frame scrolls; it is never `overflow-hidden`.
 *
 *  A table framed by overflow-hidden loses its last columns on a phone with no
 *  indication that anything is missing. acharya-ai has an ESLint rule for this
 *  (`local/no-clipped-table`); ours arrives with the first complex table. */
export function TableShell({ children }) {
  return (
    <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
      <table className="w-full border-separate border-spacing-0">{children}</table>
    </div>
  )
}

// ----------------------------------------------------------------- inputs

export const INPUT =
  'w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 text-sm text-slate-700 placeholder:text-slate-400 focus:border-blue-300 focus:outline-none'

export function Field({ label, hint, children, error }) {
  return (
    <label className="block">
      <span className="mb-1.5 block text-sm font-medium text-slate-700">{label}</span>
      {children}
      {hint && !error && <span className="mt-1 block text-xs text-slate-500">{hint}</span>}
      {error && <span className="mt-1 block text-xs text-red-600">{error}</span>}
    </label>
  )
}

/** 44x24 track, 18px knob, exactly as the design specifies. */
export function Toggle({ checked, onChange, disabled, label }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange?.(!checked)}
      className={`relative h-6 w-11 flex-none rounded-full transition disabled:opacity-50 ${
        checked ? 'bg-primary' : 'bg-slate-300'
      }`}
    >
      <span
        className={`absolute top-[3px] h-[18px] w-[18px] rounded-full bg-white shadow-sm transition-[left] ${
          checked ? 'left-[23px]' : 'left-[3px]'
        }`}
      />
    </button>
  )
}

/** A toggle with its description, where the description changes with the value
 *  -- the pattern from acharya-ai's OnlineControlsEditor. */
export function ControlRow({ label, description, checked, onChange, disabled, locked }) {
  return (
    <div className="flex items-start gap-4 border-b border-slate-100 py-4 last:border-0">
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2">
          {locked && <Icon name="lock" className="h-3.5 w-3.5 text-slate-400" />}
          <span className="text-sm font-semibold text-slate-800">{label}</span>
          {locked && <Badge tone="neutral">Locked</Badge>}
        </div>
        <p className="mt-1 text-sm text-slate-500">{description}</p>
      </div>
      {!locked && (
        <div className="flex items-center gap-2 pt-0.5">
          <Toggle checked={checked} onChange={onChange} disabled={disabled} label={label} />
          <span
            className={`w-7 text-right text-xs font-semibold tracking-wide ${
              checked ? 'text-green-700' : 'text-slate-400'
            }`}
          >
            {checked ? 'ON' : 'OFF'}
          </span>
        </div>
      )}
    </div>
  )
}

/** Two or three ways into the same panel, one at a time.
 *
 *  A segmented control rather than a list with a rule through it: the case
 *  library is nine rows on a screen whose first job is "upload this PDF", and
 *  a teacher uploading for the first time should not have to scroll past
 *  somebody else's cases to find the drop zone.
 */
export function Tabs({ options, value, onChange }) {
  return (
    <div role="tablist" className="inline-flex gap-1 rounded-lg bg-slate-100 p-1">
      {options.map((o) => {
        const active = o.value === value
        return (
          <button
            key={o.value}
            type="button"
            role="tab"
            aria-selected={active}
            onClick={() => onChange?.(o.value)}
            className={`rounded-md px-3 py-1.5 text-sm font-medium transition ${
              active
                ? 'bg-white text-slate-800 shadow-sm'
                : 'text-slate-500 hover:text-slate-700'
            }`}
          >
            {o.label}
          </button>
        )
      })}
    </div>
  )
}

/** Card-style radio, for challenge strength and drafting mode. */
export function ChoiceCards({ options, value, onChange, columns = 3 }) {
  const grid = { 2: 'sm:grid-cols-2', 3: 'sm:grid-cols-3', 4: 'sm:grid-cols-4' }
  return (
    <div className={`grid grid-cols-1 gap-2 ${grid[columns] || grid[3]}`}>
      {options.map((o) => {
        const active = o.value === value
        return (
          <button
            key={o.value}
            type="button"
            onClick={() => onChange?.(o.value)}
            className={`rounded-lg border px-3 py-2.5 text-left transition ${
              active
                ? 'border-blue-200 bg-blue-50 text-blue-700'
                : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
            }`}
          >
            <span className="block text-sm font-semibold">{o.label}</span>
            {o.detail && <span className="mt-0.5 block text-xs text-slate-500">{o.detail}</span>}
          </button>
        )
      })}
    </div>
  )
}

// ------------------------------------------------------- states and strips

const STRIP_TONES = {
  info: 'border-blue-200 bg-blue-50 text-blue-700',
  caution: 'border-amber-200 bg-amber-50 text-amber-700',
  quiet: 'border-slate-200 bg-slate-50 text-slate-700',
  danger: 'border-red-200 bg-red-50 text-red-700',
}

export function Strip({ tone = 'info', children }) {
  return (
    <div className={`rounded-lg border px-3.5 py-2.5 text-sm ${STRIP_TONES[tone]}`}>{children}</div>
  )
}

/** An empty state that says what is missing and why, never a blank panel. */
export function EmptyState({ title, children }) {
  return (
    <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 px-6 py-10 text-center">
      <p className="text-sm font-semibold text-slate-700">{title}</p>
      {children && <div className="mx-auto mt-1 max-w-xl text-sm text-slate-500">{children}</div>}
    </div>
  )
}

/** A value and a button that copies exactly it.
 *
 * For anything that is read off one screen and typed into another -- today a
 * student's issued password, which is the only thing here whose handover has
 * to be character-perfect. A hand-dragged selection over a twelve-character
 * code picks up a trailing space often enough that the sign-in path has to
 * tolerate one (``_submitted_password`` in ``server/auth/routes.py``); this is
 * the other half of that fix, and the half that stops the mistake being made.
 *
 * **A failed copy selects the value instead of doing nothing.** The clipboard
 * refuses outside a secure context and when the document is not focused, and a
 * button that silently does nothing is worse than no button -- the faculty
 * member hands over a password they believe they copied. The fallback leaves
 * the value selected so Cmd/Ctrl+C finishes the job, and says so.
 */
export function CopyValue({ value, label = 'Copy' }) {
  const [state, setState] = useState('idle')
  const valueRef = useRef(null)

  function selectValue() {
    const node = valueRef.current
    const selection = window.getSelection?.()
    if (!node || !selection) return
    const range = document.createRange()
    range.selectNodeContents(node)
    selection.removeAllRanges()
    selection.addRange(range)
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(value)
      setState('copied')
      setTimeout(() => setState('idle'), 2000)
    } catch {
      selectValue()
      setState('select')
    }
  }

  return (
    <span className="inline-flex items-center gap-2">
      <code
        ref={valueRef}
        className="tvx-nums rounded bg-slate-100 px-1.5 py-0.5 text-sm font-semibold text-slate-800"
      >
        {value}
      </code>
      <button type="button" className={BTN_QUIET} onClick={copy}>
        <Icon name={state === 'copied' ? 'tick' : 'copy'} />
        {state === 'copied' ? 'Copied' : state === 'select' ? 'Press Cmd+C' : label}
      </button>
    </span>
  )
}

export function Spinner({ label = 'Loading…' }) {
  return <p className="py-8 text-center text-sm text-slate-400">{label}</p>
}

export function PageHeader({ title, lede, right }) {
  return (
    <header className="mb-6 flex flex-wrap items-start justify-between gap-4">
      <div className="min-w-0">
        <h1 className="text-2xl font-bold text-slate-800">{title}</h1>
        {lede && <p className="mt-1 max-w-3xl text-sm text-slate-500">{lede}</p>}
      </div>
      {right && <div className="flex flex-wrap items-center gap-2">{right}</div>}
    </header>
  )
}
