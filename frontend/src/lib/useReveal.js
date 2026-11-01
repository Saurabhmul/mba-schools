/* Progressive reveal — the client half of validate-then-reveal.
 *
 * **Nothing unvalidated ever reaches the student.** The server generates the
 * whole reply, runs the output validator over it, regenerates if it broke a
 * rule, and only then sends it. This reveals that already-validated text word
 * by word so it reads as live.
 *
 * The modules document weighs this explicitly: "you cannot validate text you
 * have already shown". True streaming would mean showing unvalidated words and
 * retracting them, and "a student watching the AI take back something it just
 * said is a worse demo than a two-second wait".
 *
 * Reveals by word, not character: a character crawl on a 110-word reply is
 * slow enough to irritate, and word-by-word still reads as typing.
 *
 * **The whole reply reveals in a fixed time, whatever its length.** A constant
 * words-per-tick makes a long reply crawl, which has exactly the problem the
 * brief warns about — "a guarded copilot that takes ten silent seconds reads
 * as broken" — and a reveal that takes ten seconds reads the same way. The
 * step is computed from the length instead, so a 40-word reply and a 200-word
 * one both finish in about a second.
 *
 * **Progress is derived, not set in an effect.** The effect only starts an
 * interval; every state write happens in its callback. The obvious version
 * resets `shown` at the top of the effect, which is a synchronous write during
 * an effect and cascades a render — React's own lint rejects it.
 */
import { useCallback, useEffect, useMemo, useState } from 'react'

// About a second for any reply, with a floor so a very short one still
// animates rather than appearing instantly.
const TOTAL_MS = 1100
const TICK_MS = 40
const MIN_PARTS_PER_TICK = 4

export function useReveal(fullText, { enabled = true } = {}) {
  // Split on whitespace but KEEP it, so paragraph breaks survive the reveal.
  const parts = useMemo(() => (fullText ? fullText.split(/(\s+)/) : []), [fullText])
  const [progress, setProgress] = useState({ key: null, count: 0 })

  useEffect(() => {
    if (!enabled || !fullText) return undefined
    const ticks = Math.max(TOTAL_MS / TICK_MS, 1)
    const step = Math.max(Math.ceil(parts.length / ticks), MIN_PARTS_PER_TICK)
    const id = setInterval(() => {
      setProgress((p) => (p.key === fullText
        ? { key: fullText, count: p.count + step }
        : { key: fullText, count: step }))
    }, TICK_MS)
    return () => clearInterval(id)
  }, [fullText, enabled, parts.length])

  const count = progress.key === fullText ? progress.count : 0
  const shown = !enabled || !fullText ? fullText || '' : parts.slice(0, count).join('')
  const done = shown === (fullText || '')

  // Clicking through the animation: a student rereading should not have to wait.
  const finish = useCallback(() => {
    setProgress({ key: fullText, count: parts.length })
  }, [fullText, parts.length])

  return { shown, done, finish }
}
