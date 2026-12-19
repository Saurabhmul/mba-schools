import { useCallback, useEffect, useState } from 'react'

import {
  BLOCKED_COPY,
  detectPlatform,
  dialogFor,
  isDesktop,
} from '../../lib/integrity.js'
import { useIntegrityEvents } from '../../lib/useIntegrityEvents.js'

/* The DOM half of exam conditions: fullscreen, the listeners, the block list.
 *
 * acharya-ai leaves this inline in its 900-line sitting page. It is a hook
 * here because the lab page is already 900 lines of its own, and because
 * everything below is about the browser rather than about the lab — it reads
 * no case, no transcript and no document.
 *
 * The split is: `integrity.js` holds the rules and the words,
 * `useIntegrityEvents` holds the wire to the server, and this holds the DOM.
 * The server holds everything that counts.
 */
export function useLabProctoring({
  shellRef,
  armed,
  sessionId,
  resumeStrikes,
  resumeAwaySeconds,
  strikeLimit,
  awayLimit,
  maxAwaySeconds,
  onBeforeReport,
  onSubmitted,
}) {
  /* Four separate facts, not one. They are genuinely independent, and the
   * dialog needs to tell them apart:
   *   supported — the browser will do fullscreen at all, and this is a device
   *               we ask it of
   *   wanted    — we currently demand it (false once refused, so the prompt
   *               never asks for something that cannot be given)
   *   lost      — we had it and the student left it
   *   busy      — a request is in flight, so the prompt does not flash */
  const [fullscreenSupported, setFullscreenSupported] = useState(() => isDesktop())
  const [fullscreenWanted, setFullscreenWanted] = useState(false)
  const [fullscreenLost, setFullscreenLost] = useState(false)
  const [fullscreenBusy, setFullscreenBusy] = useState(false)
  const [blocked, setBlocked] = useState(null)
  /* Whether the student has pressed Begin on this mount.
   *
   * Nothing is watched before they do. The gate is where the rules are stated,
   * and recording somebody as "away" while they are still reading what is
   * about to be recorded would be indefensible. It also keeps the fullscreen
   * prompt off the screen until it can mean something — otherwise it draws
   * itself over the gate, demanding a grant the student has not been asked
   * for yet.
   *
   * Resets on reload, which is correct: fullscreen needs a fresh gesture, so
   * the student has to pass the gate again either way. */
  const [begun, setBegun] = useState(false)
  /* Asked once. The answer cannot change for a mounted lab, and a lazy
   * initialiser keeps it out of every render. */
  const [platform] = useState(detectPlatform)

  /* The session says proctoring applies; `watching` says it has started. */
  const watching = armed && begun

  const { verdict, reason, strikes, awaySeconds, submitted, evaluate, acknowledge, resume } =
    useIntegrityEvents({
    sessionId, enabled: watching, platform, onBeforeReport,
  })

  /* The server's count comes down with the session, so a reload resumes at the
   * rung it left off rather than at zero. */
  useEffect(() => {
    if (typeof resumeStrikes === 'number') resume(resumeStrikes, resumeAwaySeconds)
  }, [resumeStrikes, resumeAwaySeconds, resume])

  useEffect(() => {
    if (submitted && onSubmitted) onSubmitted()
  }, [submitted, onSubmitted])

  /* Every signal at once, reported as edges. One handler for all of them
   * because "am I away" is ONE fact — a listener per event would tell a
   * teacher a student left twice for every alt-tab. */
  useEffect(() => {
    if (!watching) return undefined
    const react = () => {
      setFullscreenLost(fullscreenWanted && !document.fullscreenElement)
      evaluate(fullscreenWanted)
    }
    const events = ['visibilitychange', 'fullscreenchange', 'webkitfullscreenchange']
    events.forEach((name) => document.addEventListener(name, react))
    window.addEventListener('blur', react)
    window.addEventListener('focus', react)
    /* Re-derive once on attach, and therefore again whenever `fullscreenWanted`
     * changes. That is what closes the departure of a student whose browser
     * REFUSED fullscreen: the request failing drops the demand, which must end
     * the absence it created rather than leaving it open until some unrelated
     * tab switch happens to close it. */
    evaluate(fullscreenWanted)
    return () => {
      events.forEach((name) => document.removeEventListener(name, react))
      window.removeEventListener('blur', react)
      window.removeEventListener('focus', react)
    }
  }, [watching, fullscreenWanted, evaluate])

  /* Right-click and paste, off — and SAID, not silent. Silence reads as the
   * page being broken: a student whose right-click does nothing tries it
   * again and again instead of getting on with the case.
   *
   * Narrower than acharya-ai, which also blocks copy and cut. Those are
   * ordinary editing in the three boxes this lab asks a student to write in,
   * and the case is a canvas with no text layer, so there is nothing on that
   * pane to copy anyway.
   *
   * Paste is blocked everywhere INCLUDING the student's own boxes, which is
   * the opposite of how an exemption would normally read — those boxes are
   * precisely where an answer from somewhere else would land. */
  useEffect(() => {
    if (!watching) return undefined
    const block = (event) => {
      if (!BLOCKED_COPY[event.type]) return
      event.preventDefault()
      setBlocked(event.type)
    }
    const events = Object.keys(BLOCKED_COPY)
    events.forEach((name) => document.addEventListener(name, block))
    return () => events.forEach((name) => document.removeEventListener(name, block))
  }, [watching])

  /* Ask for fullscreen. A refusal is final and silent for this session:
   * `fullscreenWanted` stays false, the prompt never demands something the
   * browser will not give, and the departure log carries on without it —
   * recording has never depended on fullscreen. */
  const enterFullscreen = useCallback(async () => {
    /* Set BEFORE the first await, so it batches with whatever state change
     * prompted the call and no render happens in between. */
    setFullscreenBusy(true)
    setBegun(true)
    const node = shellRef.current
    if (!node) {
      /* Nothing rendered to ask about yet. Transient, and NOT the same thing
       * as a browser without fullscreen — giving up here is what made the
       * first Begin press disable the feature for a whole sitting in the
       * product this came from. Leave `fullscreenSupported` alone so the
       * prompt asks again. */
      setFullscreenBusy(false)
      return false
    }
    if (!node.requestFullscreen) {
      setFullscreenSupported(false)
      setFullscreenWanted(false)
      setFullscreenBusy(false)
      return false
    }
    try {
      await node.requestFullscreen()
      setFullscreenWanted(true)
      setFullscreenLost(false)
      return true
    } catch {
      /* Refused. Give up for this session rather than asking again: the prompt
       * is blocking, and one that can never be satisfied would trap them. */
      setFullscreenSupported(false)
      setFullscreenWanted(false)
      setFullscreenLost(false)
      return false
    } finally {
      setFullscreenBusy(false)
    }
  }, [shellRef])

  /* The resume case, and why this is a prompt at all: a browser grants
   * fullscreen only inside a user gesture, so a student who reloaded cannot be
   * put back into it silently. The button is the gesture. */
  const fullscreenMissing = watching && fullscreenSupported && !fullscreenWanted && !fullscreenBusy

  const dialog = dialogFor({
    verdict,
    reason,
    strikes,
    strikeLimit,
    awayLimit,
    awaySeconds,
    maxAwaySeconds,
    fullscreenLost: fullscreenLost && !submitted,
    fullscreenMissing: fullscreenMissing && !submitted,
  })

  const dismiss = useCallback(async () => {
    acknowledge()
    if (fullscreenSupported && !submitted) await enterFullscreen()
  }, [acknowledge, enterFullscreen, fullscreenSupported, submitted])

  return {
    armed: !!armed,
    /* The gate is up until they begin. On a device without fullscreen there
     * is still a gate — it is where the rules are said. */
    begun,
    platform,
    dialog,
    blocked: blocked ? BLOCKED_COPY[blocked] : null,
    clearBlocked: useCallback(() => setBlocked(null), []),
    strikes,
    submitted,
    enterFullscreen,
    dismiss,
    /* True once the student has begun, so the page can stop showing the gate.
     * Not tied to fullscreen being granted: a browser that refuses it must not
     * leave the student staring at a gate they can never pass. */
    running: begun,
  }
}
