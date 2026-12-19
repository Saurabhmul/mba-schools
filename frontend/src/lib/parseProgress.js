/* What the parser is doing, in words a teacher can read.
 *
 * The server writes one `checkpoint` per unit of work (see
 * server/cases/ingest.py) and `GET /api/cases/:id` hands over the latest one.
 * This turns that into five rows and a percentage.
 *
 * **Five rows, nine stages.** The pipeline's stages and the teacher's steps
 * are not the same list, on purpose: storing pages and re-reading a scan are
 * one thing to a person ("reading the pages") and two things to the parser,
 * and nobody needs a row that appears only for scanned documents.
 *
 * **A step is never hidden, only skipped.** Most cases need no vision pass at
 * all. That row still appears and still ticks — a row that vanishes between
 * two polls reads as a bug, and "all six read from the text" is a true and
 * useful thing to say.
 *
 * Pure on purpose: the component above it renders what this returns, and this
 * is what the tests exercise.
 */

/** The pipeline's stages, in the order they are reached. The index of a stage
 *  is the only ordering anything here relies on. */
const ORDER = [
  'queued',
  'opening',
  'extracted',
  'pages',
  'scan_read',
  'structuring',
  'structured',
  'vision',
  'saving',
  'ready',
]

/** How much of the wait each stage is, roughly, before renormalising. These
 *  are honest guesses from the shape of the work rather than measurements:
 *  the two model calls dominate, and page storage scales with the document. */
const WEIGHTS = {
  opening: 8,
  pages: 32,
  scan_read: 15,
  structuring: 25,
  vision: 12,
  saving: 8,
}

/** Which rows exist, and which stages each one covers. */
const STEPS = [
  { key: 'opening', label: 'Opening the document', stages: ['opening', 'extracted'] },
  { key: 'pages', label: 'Reading the pages', stages: ['pages', 'scan_read'] },
  {
    key: 'structure',
    label: 'Working out what the case is about',
    stages: ['structuring', 'structured'],
  },
  { key: 'exhibits', label: 'Reading the exhibits', stages: ['vision'] },
  { key: 'questions', label: 'Finding the assignment questions', stages: ['saving'] },
]

function at(stage) {
  const i = ORDER.indexOf(stage)
  return i === -1 ? 0 : i
}

function plural(n, one) {
  return `${n} ${n === 1 ? one : `${one}s`}`
}

/** Where the parse has got to, as a stage name plus whatever the checkpoint
 *  said about it. A finished job is `ready` whatever its last checkpoint was,
 *  because the checkpoint is only ever the last thing *started*. */
function position(job) {
  if (!job) return { stage: 'queued', data: {} }
  // The last checkpoint rides along: it carries the counts the finished rows
  // report, and `ready` itself says nothing about what was found.
  if (job.status === 'ready') return { stage: 'ready', data: job.checkpoint || {} }
  const data = job.checkpoint || {}
  // `pending` means the row exists but no worker has claimed it. `processing`
  // with no checkpoint yet means a worker has it and is in the first seconds
  // of the download, which is a different thing to say.
  if (!data.stage) return { stage: job.status === 'processing' ? 'opening' : 'queued', data: {} }
  return { stage: data.stage, data }
}

/** The percentage, interpolated inside whichever stage is running.
 *
 *  Capped at 99 until the job actually reports `ready`: a bar that sits at
 *  100% while the screen still says "in progress" is the single most common
 *  way a progress bar loses a person's trust. */
function percentFor(stage, data, { fromScan }) {
  if (stage === 'ready') return 100
  if (stage === 'queued') return 0

  const running = Object.keys(WEIGHTS).filter((s) => s !== 'scan_read' || fromScan)
  const total = running.reduce((sum, s) => sum + WEIGHTS[s], 0)

  // `extracted` and `structured` are the tails of `opening` and `structuring`
  // and carry no weight of their own, so sitting on one credits the stage
  // before it in full -- which this loop already does.
  let done = 0
  for (const s of running) {
    if (at(s) < at(stage)) done += WEIGHTS[s]
  }

  const weight = WEIGHTS[stage]
  if (weight && data.of > 0) {
    done += weight * Math.min(data.done / data.of, 1)
  } else if (weight) {
    // A stage with nothing to count -- one model call over the whole case --
    // still gets part of its weight for being underway. Structuring is the
    // longest step in the parse by far, and leaving it at zero until it
    // returns froze the bar for a minute and a half on a 23-page document,
    // which is the exact "looks stalled" problem this screen exists to fix.
    // A third is a convention, not a measurement; the step's own spinner and
    // the elapsed clock are what carry the liveness.
    done += weight / 3
  }

  return Math.min(Math.round((done / total) * 100), 99)
}

/** The sentence under each row. Written in the past tense once a step is
 *  done, because by then it is a finding rather than a status. */
function detailFor(step, { stage, data, fromScan, pageCount, counts }) {
  const reached = at(stage)
  const starts = at(step.stages[0])
  const finished = reached > at(step.stages[step.stages.length - 1])

  if (reached < starts) return null

  if (step.key === 'opening') {
    if (!pageCount) return 'Finding out what is in the file.'
    return fromScan
      ? `${plural(pageCount, 'page')}. No usable text layer, so every page is read as an image.`
      : `${plural(pageCount, 'page')}. Text throughout, so nothing had to be guessed from a scan.`
  }

  if (step.key === 'pages') {
    if (stage === 'scan_read' && data.of) return `Reading page ${data.done} of ${data.of} as an image.`
    if (stage === 'pages' && data.of) return `Page ${data.done} of ${data.of}.`
    if (finished && pageCount) return `${plural(pageCount, 'page')} stored.`
    return 'Storing each page and a picture of it.'
  }

  if (step.key === 'structure') {
    if (stage === 'structuring') {
      return 'Reading it end to end: what it covers, its exhibits, and any questions it sets.'
    }
    if (counts.exhibits == null) return 'Read end to end.'
    return `${plural(counts.exhibits, 'exhibit')} and ${plural(counts.questions, 'question')} spotted.`
  }

  if (step.key === 'exhibits') {
    if (stage === 'vision' && data.of) return `${data.done} of ${data.of} read from the page images.`
    if (counts.exhibits === 0) return 'No exhibits in this one.'
    if (counts.exhibits == null) return 'Checking what the text pass could not read.'
    // The vision checkpoints are overwritten by now, so `saving` carries the
    // count: zero pages means the text pass read every exhibit on its own.
    return counts.visionPages
      ? `${plural(counts.exhibits, 'exhibit')} ready, ${plural(counts.visionPages, 'page')} read as images.`
      : `All ${plural(counts.exhibits, 'exhibit')} read from the text.`
  }

  if (counts.questions == null) return 'Looking for what the case asks.'
  if (!counts.questions) {
    return 'None found in the document — normal for a licensed case. You can write your own.'
  }
  return `${plural(counts.questions, 'question')} found. You confirm which of them this case sets.`
}

/**
 * The reading screen's whole state, from the `job` and `case` of
 * `GET /api/cases/:id`.
 *
 * Says nothing about failure: a document the parser could not read leaves the
 * job `ready` and the CASE `failed` (server/cases/ingest.py:_fail), so the
 * page branches on `case.status` well before it gets here.
 *
 * @returns {{steps: Array, percent: number, queued: boolean}}
 */
export function parseProgress({ job, caseRow } = {}) {
  const { stage, data } = position(job)
  const reached = at(stage)

  // from_scan reaches us two ways: on the `extracted` checkpoint immediately,
  // and on the case row once that commit lands. Either will do.
  const fromScan = Boolean(data.from_scan ?? caseRow?.from_scan)
  const pageCount = data.pages || caseRow?.page_count || 0
  const counts = {
    exhibits: data.exhibits ?? null,
    questions: data.questions ?? null,
    visionPages: data.vision_pages ?? null,
  }

  const steps = STEPS.map((step) => {
    const starts = at(step.stages[0])
    const ends = at(step.stages[step.stages.length - 1])
    const state = reached > ends ? 'done' : reached >= starts ? 'active' : 'waiting'
    return {
      key: step.key,
      label: step.label,
      state,
      detail: detailFor(step, { stage, data, fromScan, pageCount, counts }),
    }
  })

  return {
    steps,
    percent: percentFor(stage, data, { fromScan }),
    queued: stage === 'queued',
  }
}

/** "24s" / "3m 04s". Short enough to sit beside a percentage. */
export function elapsedLabel(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) return null
  if (seconds < 60) return `${Math.floor(seconds)}s`
  const m = Math.floor(seconds / 60)
  const s = Math.floor(seconds % 60)
  return `${m}m ${String(s).padStart(2, '0')}s`
}
