/* The reading screen's progress model.
 *
 * This is the one place where a server-side stage name becomes a user-facing
 * promise, and the failure it guards is quiet: rename a stage in
 * server/cases/ingest.py and the checklist does not crash, it simply stops
 * moving while the parse runs perfectly well underneath. So the stage
 * vocabulary is written out here in full, and a replayed parse is walked
 * end to end.
 */
import { describe, expect, it } from 'vitest'

import { elapsedLabel, parseProgress } from './parseProgress.js'

const KEYS = ['opening', 'pages', 'structure', 'exhibits', 'questions']

function run(checkpoint, { status = 'processing', caseRow } = {}) {
  return parseProgress({ job: { status, checkpoint }, caseRow })
}

function stateOf(result, key) {
  return result.steps.find((s) => s.key === key).state
}

/** A parse of a nine-page text PDF with six exhibits, two of them pictures. */
const TEXT_PARSE = [
  { stage: 'opening' },
  { stage: 'extracted', pages: 9, from_scan: false },
  { stage: 'pages', done: 1, of: 9 },
  { stage: 'pages', done: 9, of: 9 },
  { stage: 'structuring' },
  { stage: 'structured', exhibits: 6, questions: 3 },
  { stage: 'vision', page: 4, done: 1, of: 2 },
  { stage: 'vision', page: 7, done: 2, of: 2 },
  { stage: 'saving', exhibits: 6, questions: 3, vision_pages: 2 },
]

describe('the five steps', () => {
  it('always shows all five, in order, whatever the stage', () => {
    for (const checkpoint of TEXT_PARSE) {
      expect(run(checkpoint).steps.map((s) => s.key)).toEqual(KEYS)
    }
  })

  it('walks done -> active -> waiting with no gaps', () => {
    for (const checkpoint of TEXT_PARSE) {
      const states = run(checkpoint).steps.map((s) => s.state)
      const order = { done: 0, active: 1, waiting: 2 }
      // Never a waiting row above a done one: that would read as work being
      // skipped and then un-skipped.
      for (let i = 1; i < states.length; i += 1) {
        expect(order[states[i]]).toBeGreaterThanOrEqual(order[states[i - 1]])
      }
    }
  })

  it('marks the exhibits step done even when no vision pass was needed', () => {
    const r = run({ stage: 'saving', exhibits: 4, questions: 2, vision_pages: 0 })
    expect(stateOf(r, 'exhibits')).toBe('done')
    expect(r.steps.find((s) => s.key === 'exhibits').detail).toBe(
      'All 4 exhibits read from the text.',
    )
  })

  it('says so when the page images had to be read', () => {
    const r = run({ stage: 'saving', exhibits: 6, questions: 3, vision_pages: 2 })
    expect(r.steps.find((s) => s.key === 'exhibits').detail).toBe(
      '6 exhibits ready, 2 pages read as images.',
    )
  })

  it('tells a teacher that no questions is normal rather than an error', () => {
    const r = run({ stage: 'saving', exhibits: 2, questions: 0, vision_pages: 0 })
    expect(r.steps.find((s) => s.key === 'questions').detail).toMatch(/normal for a licensed case/)
  })

  it('counts pages as they land', () => {
    const r = run({ stage: 'pages', done: 4, of: 9 })
    expect(r.steps.find((s) => s.key === 'pages').detail).toBe('Page 4 of 9.')
  })

  it('shows no detail for a step that has not started', () => {
    const r = run({ stage: 'opening' })
    expect(r.steps.find((s) => s.key === 'questions').detail).toBeNull()
  })
})

describe('a scanned document', () => {
  const checkpoint = { stage: 'extracted', pages: 12, from_scan: true }

  it('warns on the first step that the text layer was unusable', () => {
    const detail = run(checkpoint).steps[0].detail
    expect(detail).toBe('12 pages. No usable text layer, so every page is read as an image.')
  })

  it('keeps the image re-read inside the pages step rather than adding a row', () => {
    const r = run({ stage: 'scan_read', done: 5, of: 12 })
    expect(r.steps.map((s) => s.key)).toEqual(KEYS)
    expect(stateOf(r, 'pages')).toBe('active')
    expect(r.steps.find((s) => s.key === 'pages').detail).toBe('Reading page 5 of 12 as an image.')
  })

  it('takes from_scan off the case row once the checkpoint has moved on', () => {
    const r = run({ stage: 'pages', done: 1, of: 12 }, { caseRow: { from_scan: true, page_count: 12 } })
    expect(r.steps[0].detail).toMatch(/every page is read as an image/)
  })
})

describe('the percentage', () => {
  it('only ever increases across a real parse', () => {
    let last = -1
    for (const checkpoint of TEXT_PARSE) {
      const { percent } = run(checkpoint)
      expect(percent).toBeGreaterThanOrEqual(last)
      last = percent
    }
  })

  it('never reaches 100 until the job says it is ready', () => {
    for (const checkpoint of TEXT_PARSE) {
      expect(run(checkpoint).percent).toBeLessThanOrEqual(99)
    }
    expect(run({ stage: 'saving' }, { status: 'ready' }).percent).toBe(100)
  })

  it('moves when a long uncountable stage starts, not only when it ends', () => {
    // Structuring is one model call and can run well over a minute. A bar
    // that stays on the previous step's total throughout is the stalled
    // screen this whole card replaced.
    const before = run({ stage: 'pages', done: 9, of: 9 }).percent
    const during = run({ stage: 'structuring' }).percent
    const after = run({ stage: 'structured', exhibits: 6, questions: 3 }).percent
    expect(during).toBeGreaterThan(before)
    expect(after).toBeGreaterThan(during)
  })

  it('interpolates inside a stage that reports a count', () => {
    const early = run({ stage: 'pages', done: 1, of: 9 }).percent
    const late = run({ stage: 'pages', done: 8, of: 9 }).percent
    expect(late).toBeGreaterThan(early)
  })

  it('does not reserve room for a scan pass that will never run', () => {
    const done = { stage: 'pages', done: 9, of: 9 }
    const text = run(done, { caseRow: { from_scan: false } }).percent
    const scan = run(done, { caseRow: { from_scan: true } }).percent
    // Same work behind them, but the scanned case still has the image re-read
    // ahead of it. If the text case scored the same, the bar would be holding
    // back a slice of itself for a stage that is never going to run.
    expect(text).toBeGreaterThan(scan)
  })
})

describe('before a worker has picked it up', () => {
  it('is queued when the job is pending with no checkpoint', () => {
    const r = parseProgress({ job: { status: 'pending', checkpoint: null } })
    expect(r.queued).toBe(true)
    expect(r.percent).toBe(0)
    expect(stateOf(r, 'opening')).toBe('waiting')
  })

  it('is already opening when a worker holds it but has not checkpointed', () => {
    const r = parseProgress({ job: { status: 'processing', checkpoint: null } })
    expect(r.queued).toBe(false)
    expect(stateOf(r, 'opening')).toBe('active')
  })

  it('survives a missing job entirely', () => {
    const r = parseProgress({})
    expect(r.queued).toBe(true)
    expect(r.steps).toHaveLength(5)
  })

  it('ignores a stage name it has never heard of rather than throwing', () => {
    const r = run({ stage: 'something_new_someone_added' })
    expect(r.steps).toHaveLength(5)
    expect(r.percent).toBeGreaterThanOrEqual(0)
  })
})

describe('elapsedLabel', () => {
  it('reads in seconds under a minute', () => {
    expect(elapsedLabel(0)).toBe('0s')
    expect(elapsedLabel(24.6)).toBe('24s')
  })

  it('pads the seconds once it is minutes', () => {
    expect(elapsedLabel(64)).toBe('1m 04s')
    expect(elapsedLabel(185)).toBe('3m 05s')
  })

  it('gives nothing rather than nonsense for an unknown start time', () => {
    expect(elapsedLabel(NaN)).toBeNull()
    expect(elapsedLabel(-3)).toBeNull()
  })
})
