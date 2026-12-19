import { useCallback, useEffect, useRef, useState } from 'react'

import { apiFetch } from './api.js'
import { KIND_FOCUS_LOSS, awayReason, readSignals } from './integrity.js'

/* Reports the student leaving the lab and coming back to it, and holds
 * whatever the server said about it. The rules live in `integrity.js`; the
 * counting, the clock and the decision live on the server. This hook is the
 * wire between them and owns none of the three.
 *
 * Ported from acharya-ai's `useIntegrityEvents.js`.
 *
 * Two things it deliberately does NOT do:
 *
 *   - it does not count. The strike total and the verdict are read back off
 *     every response, so a reload, a second tab, or a client that forgets its
 *     own state all resume against the same number — which is the whole of
 *     "enforced server-side";
 *   - it does not apply the two-second rule. The server measures the departure
 *     between the edges this hook reports, because a browser trusted with the
 *     threshold is a browser that reports every departure as 1.9 seconds long.
 *
 * A failed report is swallowed. This is record-keeping firing while a student
 * sits an assessed session: an error over a missed event would cost them more
 * than the event is worth, and the server's count is unaffected by a request
 * it never received.
 */
export function useIntegrityEvents({ sessionId, enabled, platform, onBeforeReport }) {
  const [verdict, setVerdict] = useState('none')
  const [strikes, setStrikes] = useState(0)
  const [submitted, setSubmitted] = useState(false)
  /* Which rule submitted the session, so the student is told the right one;
   * and the away-time budget, read back off every response the same way the
   * strike count is. */
  const [reason, setReason] = useState(null)
  const [awaySeconds, setAwaySeconds] = useState(0)
  /* The single away-state, as a ref rather than state: it is read and written
   * inside event listeners, where a stale closure over a state value would
   * report the same departure twice. */
  const away = useRef(false)
  const stopped = useRef(false)
  /* Kept in a ref so `report` has a stable identity while still calling the
   * latest callback — the same reason `useAutosave` holds its save this way,
   * and assigned in an effect for the same reason too: a ref write during
   * render is a side effect in the render phase, which React's lint rejects. */
  const beforeReport = useRef(onBeforeReport)
  useEffect(() => {
    beforeReport.current = onBeforeReport
  }, [onBeforeReport])

  const report = useCallback(async (state, kind) => {
    if (!enabled || stopped.current) return
    try {
      /* Anything unsaved goes first. The third strike is decided by the server
       * the moment this request arrives, so a debounced autosave still in
       * flight would land against a session that is already locked. A few
       * hundred milliseconds here is nothing against a threshold the server
       * measures in seconds. */
      if (state === 'away' && beforeReport.current) await beforeReport.current()
    } catch {
      /* A failed flush must not stop the departure being reported. */
    }
    try {
      const data = await apiFetch(`/api/student/sessions/${sessionId}/integrity`, {
        method: 'POST',
        body: { state, kind, platform },
      })
      setStrikes(data?.strikes ?? 0)
      setAwaySeconds(data?.away_seconds_used ?? 0)
      setReason(data?.reason || null)
      setVerdict(data?.verdict || 'none')
      if (data?.submitted) {
        setSubmitted(true)
        /* The session is in. Nothing more is worth reporting, and continuing
         * to fire would have the student's own tab arguing with a finished
         * session. */
        stopped.current = true
      }
    } catch {
      /* See the note above: a lost event costs less than an interruption. */
    }
  }, [sessionId, enabled, platform])

  /* Re-evaluate the whole away-state from every signal at once and report only
   * its EDGES. One listener per event each posting its own departure is how a
   * teacher ends up reading "left 12 times" about a student who left 6. */
  const evaluate = useCallback((fullscreenWanted) => {
    if (!enabled || stopped.current) return
    const reason = awayReason(readSignals(document, { fullscreenWanted }))
    const isAway = reason !== null
    if (isAway === away.current) return
    away.current = isAway
    report(isAway ? 'away' : 'back', isAway ? reason : KIND_FOCUS_LOSS)
  }, [enabled, report])

  /* There is deliberately no unload beacon. `sendBeacon` cannot carry the
   * `X-Requested-With` header this API's CSRF gate requires, so one would be
   * refused every time — and it is not needed: a departure that never ends is
   * closed at submission, which is what gives the closed-laptop case a
   * duration at all. The teacher's screen reports an unfinished departure as
   * such rather than inventing a length for it. */

  /* Dismissing a warning clears only the MESSAGE. The strike stands, and the
   * server is the one holding it. */
  const acknowledge = useCallback(() => setVerdict('none'), [])

  /* Where the server's count is authoritative and the client has none yet —
   * on a reload, the strikes already banked come down with the session. */
  const resume = useCallback((count, away) => {
    setStrikes(count ?? 0)
    setAwaySeconds(away ?? 0)
  }, [])

  return { verdict, reason, strikes, awaySeconds, submitted, evaluate, acknowledge, resume }
}
