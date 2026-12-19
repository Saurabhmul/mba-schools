/* Exam conditions, browser side: what counts as "away", and what the student
 * is told. Pure — no React, no network, no DOM reads that are not passed in —
 * so the rules are testable and the hook beside it is only plumbing.
 *
 * Ported from acharya-ai's `frontend/src/pages/student/integrity.js`.
 *
 * The whole of this feature is deterrence plus evidence. Every control in it
 * is defeated by a second device, and none of the code here pretends
 * otherwise: it reports two edges to the server, which owns the clock, the
 * counting and the decision. Nothing below decides anything the teacher reads.
 */

import { formatDuration } from './format.js'

export const KIND_FULLSCREEN_EXIT = 'fullscreen_exit'
export const KIND_FOCUS_LOSS = 'focus_loss'

export const PLATFORM_DESKTOP = 'desktop'
export const PLATFORM_MOBILE = 'mobile'

/* Which device this is, for the rule that warnings and auto-submit are
 * desktop-only. A phone cannot hold fullscreen and an incoming call is not
 * cheating, so warning a student there would punish them for owning the
 * cheaper device.
 *
 * Coarse pointer AND no hover: a touchscreen laptop still has a mouse, so it
 * reports a fine pointer and is correctly read as a desktop; an iPad with a
 * keyboard reports neither and is correctly read as mobile. No user-agent
 * sniffing, no screen-size test — both are wrong about exactly the devices
 * students actually bring. */
export function detectPlatform(win = typeof window === 'undefined' ? undefined : window) {
  const coarse = win?.matchMedia?.('(pointer: coarse)')?.matches
  const noHover = win?.matchMedia?.('(hover: none)')?.matches
  return (coarse && noHover) ? PLATFORM_MOBILE : PLATFORM_DESKTOP
}

/* Whether the fullscreen demand applies to this device at all. Named
 * separately because the screen asks the question in this direction, and a
 * `=== 'desktop'` comparison scattered through a component is a rule nobody
 * can find later. */
export function isDesktop(win) {
  return detectPlatform(win) === PLATFORM_DESKTOP
}

/* THE rule. One boolean — "is this student looking at their lab" — derived
 * from every signal at once, rather than a listener per event each reporting
 * its own departure.
 *
 * That is what makes the teacher's count mean something: alt-tabbing fires
 * `fullscreenchange` and `visibilitychange` together, and one departure has to
 * stay one departure. Returns the kind that explains it, or null when they are
 * back. Fullscreen wins a tie because it is the deliberate signal, and the
 * message the student gets should name what they actually did. */
export function awayReason({ hidden, focused, fullscreenWanted, fullscreenActive }) {
  if (fullscreenWanted && !fullscreenActive) return KIND_FULLSCREEN_EXIT
  if (hidden || !focused) return KIND_FOCUS_LOSS
  return null
}

/* Read the signals off a live document. Split from `awayReason` so the rule
 * above can be tested without a DOM. */
export function readSignals(doc, { fullscreenWanted }) {
  return {
    hidden: !!doc?.hidden,
    focused: doc?.hasFocus ? doc.hasFocus() : true,
    fullscreenWanted,
    fullscreenActive: !!(doc?.fullscreenElement || doc?.webkitFullscreenElement),
  }
}

/* What the student reads, kept here as the one copy of it so the wording can
 * be revised without touching a component.
 *
 * A warning interrupts someone mid-argument, so each one says three things and
 * stops: what happened, that it is recorded, and what happens next. None of
 * them accuses — the teacher reads the record and decides. */

/* Shown when the lab SHOULD be fullscreen and is not yet — a student who
 * reloaded, or who has just pressed Begin. Its own copy rather than
 * RETURN_COPY's, because they have not left anything: telling somebody who
 * just reloaded that they "left the lab" is an accusation about something that
 * did not happen.
 *
 * It exists because a browser grants fullscreen only inside a user gesture, so
 * there is no way to restore it silently. The button IS the gesture. */
export const ENTER_COPY = {
  title: 'This lab runs in fullscreen',
  body: 'Your work is saved and your time is still running. Enter fullscreen to carry on.',
  cta: 'Enter fullscreen',
  tone: 'neutral',
}

export const RETURN_COPY = {
  title: 'You have left the lab',
  body: 'Your work is saved. Return to the lab to carry on — your time is still running.',
  cta: 'Return to the lab',
  tone: 'neutral',
}

/* The warning after a counted departure, and the screen after an automatic
 * submission. Every number in them is the one the server sent — the departure
 * limit, the time-away limit, the student's count and time — so the copy can
 * never promise a limit the server is not enforcing.
 *
 * The warning says the same thing every time, in the same place: what
 * happened, both counters, and the one rule that ends the case. Only the
 * headline and the bold line change as the student gets closer to a limit. */
export const WARNING_COPY = {
  headline: 'Warning',
  finalHeadline: 'Final warning',
  body: 'You left the lab. This is recorded and your faculty can see it.',
  leftLabel: 'Times you’ve left the lab',
  awayLabel: 'Total time away',
  ruleBoth: 'Your case is submitted automatically when either limit is reached.',
  ruleLeavesOnly: 'Your case is submitted automatically when this limit is reached.',
  timeAlmostUp: (maxLeaves) =>
    `Less than 1 minute of time away left. When it runs out, your case is submitted, even if you haven’t left ${maxLeaves} times.`,
  nextSubmits: 'If you leave the lab once more, your case will be submitted.',
  cta: 'Return to the lab',
}

export const SUBMITTED_COPY = {
  title: 'Your case has been submitted',
  leaves: (maxLeaves) =>
    `You left the lab ${maxLeaves} times, so your case was submitted automatically with everything you’d written up to that point. Your faculty can see when each departure happened.`,
  time: (maxAway) =>
    `Your total time away from the lab passed ${maxAway}, so your case was submitted automatically with everything you’d written up to that point. Your faculty can see when each departure happened.`,
  cta: 'Back to my assignments',
}

export const REASON_AWAY_TIME = 'away_time'
export const REASON_STRIKES = 'strikes'

/* The time-away limit in minutes, for the teacher's labels only. The rule
 * itself is the server's (`server/lab/integrity.py` MAX_AWAY_SECONDS); the
 * student's screens use the number the server sends with the session. */
export const AWAY_LIMIT_MINUTES = 5

/* Under this much time away left, the time limit is the one about to end the
 * case, and the warning says so in bold. */
export const TIME_ALMOST_UP_SECONDS = 60

/* Which bold line, if any. In this order, because time running out ends the
 * case whatever the departure count says — a student on their second warning
 * with forty seconds left must be told about the forty seconds. */
export function warningEmphasis({ nextSubmits, timeAlmostUp, maxLeaves }) {
  if (timeAlmostUp) return WARNING_COPY.timeAlmostUp(maxLeaves)
  if (nextSubmits) return WARNING_COPY.nextSubmits
  return null
}

/* The warning, as data for the dialog to draw. */
export function warningFor({ verdict, strikes, strikeLimit, awayLimit, awaySeconds, maxAwaySeconds }) {
  const left = strikes ?? 0
  /* The next departure submits when one more reaches the limit. The server's
   * verdict says the same thing; it is the fallback if no limit was sent. */
  const nextSubmits = strikeLimit ? left + 1 >= strikeLimit : verdict === 'final_warn'
  const timeOn = !!(awayLimit && maxAwaySeconds)
  const timeAlmostUp = timeOn && maxAwaySeconds - (awaySeconds || 0) < TIME_ALMOST_UP_SECONDS

  const counters = [{
    label: WARNING_COPY.leftLabel,
    value: strikeLimit ? `${left} of ${strikeLimit}` : `${left}`,
  }]
  if (timeOn) {
    counters.push({
      label: WARNING_COPY.awayLabel,
      value: `${formatDuration(awaySeconds)} of ${formatDuration(maxAwaySeconds)}`,
      amber: timeAlmostUp,
    })
  }

  return {
    kind: 'warning',
    title: nextSubmits ? WARNING_COPY.finalHeadline : WARNING_COPY.headline,
    body: WARNING_COPY.body,
    counters,
    rule: timeOn ? WARNING_COPY.ruleBoth : WARNING_COPY.ruleLeavesOnly,
    emphasis: warningEmphasis({ nextSubmits, timeAlmostUp, maxLeaves: strikeLimit }),
    cta: WARNING_COPY.cta,
    tone: 'warning',
  }
}

/* The screen after an automatic submission, worded for the rule that fired.
 * The server names the rule with every submission; if it ever did not, the
 * student is told only what is certainly true rather than a reason that
 * might be the wrong one. */
export function submittedFor({ reason, strikeLimit, maxAwaySeconds }) {
  let body = null
  if (reason === REASON_AWAY_TIME && maxAwaySeconds) {
    body = SUBMITTED_COPY.time(formatDuration(maxAwaySeconds))
  } else if (reason === REASON_STRIKES && strikeLimit) {
    body = SUBMITTED_COPY.leaves(strikeLimit)
  }
  return {
    kind: 'submitted',
    title: SUBMITTED_COPY.title,
    body,
    cta: SUBMITTED_COPY.cta,
    tone: 'danger',
  }
}

/* Which dialog to draw, if any, in priority order.
 *
 * A live verdict outranks everything: it and the fullscreen prompt describe
 * the same departure, and the warning is the important half. `fullscreenLost`
 * (they had it and left) outranks `fullscreenMissing` (they never got it)
 * because "left" is the more specific fact. */
export function dialogFor({
  verdict,
  reason,
  strikes,
  strikeLimit,
  awayLimit,
  awaySeconds,
  maxAwaySeconds,
  fullscreenLost,
  fullscreenMissing,
}) {
  if (verdict === 'submitted') return submittedFor({ reason, strikeLimit, maxAwaySeconds })
  if (verdict === 'warn' || verdict === 'final_warn') {
    return warningFor({ verdict, strikes, strikeLimit, awayLimit, awaySeconds, maxAwaySeconds })
  }
  if (fullscreenLost) return RETURN_COPY
  if (fullscreenMissing) return ENTER_COPY
  return null
}

/* What a student is told when the lab blocks something they tried.
 *
 * **Spoken, not silent.** Silence reads as the page being broken — a student
 * whose right-click does nothing tries it again, and again, instead of getting
 * on with the case. Naming the rule once ends it.
 *
 * **Only these two, which is narrower than acharya-ai.** There the exam also
 * blocks copy and cut, which costs nothing when every answer is a number or a
 * letter. This lab is three text boxes a student writes in, where copy and cut
 * are ordinary editing, and the case itself is rendered to a canvas with no
 * text layer — so there is nothing on that pane to copy anyway. Blocking them
 * would take something real from the student and gain nothing.
 *
 * Paste is the one that matters: it is the only defence the authorship record
 * has against an answer that arrived from somewhere else. */
export const BLOCKED_COPY = {
  contextmenu: 'Right click is turned off during this lab.',
  paste: 'Pasting is turned off during this lab. Type in your own words — that is what is being assessed.',
}
