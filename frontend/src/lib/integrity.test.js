/* The browser half of exam conditions.
 *
 * The rule worth testing hardest is `awayReason`. Alt-tabbing fires
 * `fullscreenchange` and `visibilitychange` together, and the whole reason
 * "am I away" is derived from every signal at once — rather than a listener
 * per event each reporting its own departure — is that a teacher must not read
 * "left 12 times" about a student who left 6.
 */
import { describe, expect, it } from 'vitest'

import {
  AWAY_LIMIT_MINUTES,
  BLOCKED_COPY,
  REASON_AWAY_TIME,
  REASON_STRIKES,
  KIND_FOCUS_LOSS,
  KIND_FULLSCREEN_EXIT,
  PLATFORM_DESKTOP,
  PLATFORM_MOBILE,
  awayReason,
  detectPlatform,
  dialogFor,
  isDesktop,
  readSignals,
  warningEmphasis,
} from './integrity.js'

const here = { hidden: false, focused: true, fullscreenWanted: true, fullscreenActive: true }

describe('awayReason', () => {
  it('says nothing when the student is looking at the lab', () => {
    expect(awayReason(here)).toBeNull()
  })

  it('reports a hidden page', () => {
    expect(awayReason({ ...here, hidden: true })).toBe(KIND_FOCUS_LOSS)
  })

  it('reports a window that lost focus', () => {
    expect(awayReason({ ...here, focused: false })).toBe(KIND_FOCUS_LOSS)
  })

  it('reports leaving fullscreen', () => {
    expect(awayReason({ ...here, fullscreenActive: false })).toBe(KIND_FULLSCREEN_EXIT)
  })

  it('names fullscreen when both fire at once', () => {
    /* One departure, and the student should be told what they actually did. */
    expect(awayReason({ hidden: true, focused: false, fullscreenWanted: true, fullscreenActive: false }))
      .toBe(KIND_FULLSCREEN_EXIT)
  })

  it('does not call a windowed lab a departure when fullscreen was never wanted', () => {
    /* A browser that refused fullscreen, or a phone. Recording carries on
     * through focus; demanding something unavailable would report a student as
     * permanently away. */
    expect(awayReason({ ...here, fullscreenWanted: false, fullscreenActive: false })).toBeNull()
  })
})

describe('readSignals', () => {
  it('reads a document that is present and focused', () => {
    const doc = { hidden: false, hasFocus: () => true, fullscreenElement: {} }
    expect(readSignals(doc, { fullscreenWanted: true })).toEqual({
      hidden: false, focused: true, fullscreenWanted: true, fullscreenActive: true,
    })
  })

  it('accepts the webkit spelling of fullscreen', () => {
    const doc = { hidden: false, hasFocus: () => true, webkitFullscreenElement: {} }
    expect(readSignals(doc, { fullscreenWanted: true }).fullscreenActive).toBe(true)
  })

  it('assumes focus when the browser will not say', () => {
    /* Assuming "away" would open a departure nobody made. */
    expect(readSignals({}, { fullscreenWanted: false }).focused).toBe(true)
  })

  it('survives being handed nothing at all', () => {
    expect(readSignals(undefined, { fullscreenWanted: false }).hidden).toBe(false)
  })
})

describe('detectPlatform', () => {
  const win = (coarse, hover) => ({
    matchMedia: (q) => ({ matches: q === '(pointer: coarse)' ? coarse : hover }),
  })

  it('reads a phone as mobile', () => {
    expect(detectPlatform(win(true, true))).toBe(PLATFORM_MOBILE)
    expect(isDesktop(win(true, true))).toBe(false)
  })

  it('reads a touchscreen laptop as desktop', () => {
    /* It has a mouse, so it reports a fine pointer. User-agent sniffing gets
     * this one wrong, which is why it is not used. */
    expect(detectPlatform(win(false, false))).toBe(PLATFORM_DESKTOP)
  })

  it('reads a plain laptop as desktop', () => {
    expect(isDesktop(win(false, false))).toBe(true)
  })

  it('falls back to desktop when the browser cannot be asked', () => {
    expect(detectPlatform({})).toBe(PLATFORM_DESKTOP)
  })
})

describe('dialogFor', () => {
  it('shows nothing when there is nothing to say', () => {
    expect(dialogFor({ verdict: 'none' })).toBeNull()
  })

  it('puts a live warning above the fullscreen prompt', () => {
    /* They describe the same departure, and the warning is the important
     * half. */
    const shown = dialogFor({ verdict: 'warn', strikes: 1, strikeLimit: 3, fullscreenLost: true, fullscreenMissing: true })
    expect(shown.kind).toBe('warning')
  })

  it('prefers "you left" over "please enter" when both are true', () => {
    expect(dialogFor({ verdict: 'none', fullscreenLost: true, fullscreenMissing: true }).title)
      .toBe('You have left the lab')
  })

  it('does not accuse a student who merely reloaded', () => {
    const shown = dialogFor({ verdict: 'none', fullscreenLost: false, fullscreenMissing: true })
    expect(shown.title).toBe('This lab runs in fullscreen')
    expect(shown.body).not.toContain('left')
  })

  it('ignores a verdict it does not recognise rather than drawing an empty box', () => {
    expect(dialogFor({ verdict: 'exploded' })).toBeNull()
  })
})

describe('the warning', () => {
  const limits = { strikeLimit: 3, awayLimit: true, maxAwaySeconds: 300 }
  const warn = (over) => dialogFor({ verdict: 'warn', strikes: 1, awaySeconds: 7, ...limits, ...over })

  it('explains, then shows both counters against the configured limits', () => {
    const shown = warn()
    expect(shown.body).toBe('You left the lab. This is recorded and your faculty can see it.')
    expect(shown.counters).toEqual([
      { label: 'Times you’ve left the lab', value: '1 of 3' },
      { label: 'Total time away', value: '7 sec of 5 min', amber: false },
    ])
    expect(shown.rule).toBe('Your case is submitted automatically when either limit is reached.')
    expect(shown.cta).toBe('Return to the lab')
  })

  it('uses whatever limits the server sent, never a built-in 3 or 5 minutes', () => {
    const shown = warn({ strikes: 2, strikeLimit: 6, maxAwaySeconds: 600, awaySeconds: 134 })
    expect(shown.counters[0].value).toBe('2 of 6')
    expect(shown.counters[1].value).toBe('2 min 14 sec of 10 min')
    expect(shown.title).toBe('Warning')
  })

  describe('headline', () => {
    it('is "Warning" while more than one departure is left', () => {
      expect(warn({ strikes: 1 }).title).toBe('Warning')
    })

    it('is "Final warning" when the next departure will submit', () => {
      expect(warn({ strikes: 2 }).title).toBe('Final warning')
      expect(warn({ strikes: 4, strikeLimit: 5 }).title).toBe('Final warning')
    })

    it('follows the server verdict if no limit was sent', () => {
      expect(dialogFor({ verdict: 'final_warn', strikes: 2 }).title).toBe('Final warning')
      expect(dialogFor({ verdict: 'warn', strikes: 1 }).title).toBe('Warning')
    })
  })

  describe('bold line', () => {
    it('is empty when neither limit is close', () => {
      expect(warn({ strikes: 1, awaySeconds: 30 }).emphasis).toBeNull()
    })

    it('warns that the next departure submits', () => {
      expect(warn({ strikes: 2, awaySeconds: 30 }).emphasis)
        .toBe('If you leave the lab once more, your case will be submitted.')
    })

    it('warns about time when under a minute is left, and turns the row amber', () => {
      const shown = warn({ strikes: 1, awaySeconds: 250 })
      expect(shown.emphasis).toBe(
        'Less than 1 minute of time away left. When it runs out, your case is submitted, even if you haven’t left 3 times.',
      )
      expect(shown.counters[1].amber).toBe(true)
    })

    it('puts time running out ahead of the final-warning line', () => {
      const shown = warn({ strikes: 2, awaySeconds: 250 })
      expect(shown.title).toBe('Final warning')
      expect(shown.emphasis).toMatch(/^Less than 1 minute of time away left/)
    })

    it('treats exactly one minute left as not yet under a minute', () => {
      expect(warn({ strikes: 1, awaySeconds: 240 }).emphasis).toBeNull()
      expect(warn({ strikes: 1, awaySeconds: 241 }).counters[1].amber).toBe(true)
    })
  })

  it('leaves out the time row and the time rule when the time limit is off', () => {
    const shown = warn({ awayLimit: false, awaySeconds: 290 })
    expect(shown.counters).toHaveLength(1)
    expect(shown.rule).toBe('Your case is submitted automatically when this limit is reached.')
    expect(shown.emphasis).toBeNull()
  })

  it('never says "tutor", "session" or a clipped "s" unit', () => {
    for (const shown of [warn(), warn({ strikes: 2, awaySeconds: 250 })]) {
      const text = JSON.stringify(shown)
      expect(text).not.toMatch(/tutor|session|\d s\b/)
    }
  })
})

describe('the auto-submit screen', () => {
  const limits = { strikeLimit: 3, maxAwaySeconds: 300 }

  it('names the departure limit when that is what fired', () => {
    const shown = dialogFor({ verdict: 'submitted', reason: REASON_STRIKES, ...limits })
    expect(shown.title).toBe('Your case has been submitted')
    expect(shown.body).toBe(
      'You left the lab 3 times, so your case was submitted automatically with everything you’d written up to that point. Your faculty can see when each departure happened.',
    )
    expect(shown.tone).toBe('danger')
    expect(shown.cta).toBe('Back to my assignments')
  })

  it('names the time limit when that is what fired', () => {
    const shown = dialogFor({ verdict: 'submitted', reason: REASON_AWAY_TIME, ...limits })
    expect(shown.title).toBe('Your case has been submitted')
    expect(shown.body).toBe(
      'Your total time away from the lab passed 5 min, so your case was submitted automatically with everything you’d written up to that point. Your faculty can see when each departure happened.',
    )
  })

  it('uses the configured limits in both messages', () => {
    expect(dialogFor({ verdict: 'submitted', reason: REASON_STRIKES, strikeLimit: 4 }).body)
      .toMatch(/^You left the lab 4 times/)
    expect(dialogFor({ verdict: 'submitted', reason: REASON_AWAY_TIME, maxAwaySeconds: 450 }).body)
      .toContain('passed 7 min 30 sec')
  })

  it('does not guess a reason the server did not give', () => {
    const shown = dialogFor({ verdict: 'submitted', ...limits })
    expect(shown.title).toBe('Your case has been submitted')
    expect(shown.body).toBeNull()
  })
})

describe('warningEmphasis', () => {
  it('ranks time running out above the final warning', () => {
    expect(warningEmphasis({ nextSubmits: true, timeAlmostUp: true, maxLeaves: 3 }))
      .toMatch(/^Less than 1 minute/)
    expect(warningEmphasis({ nextSubmits: true, timeAlmostUp: false, maxLeaves: 3 }))
      .toBe('If you leave the lab once more, your case will be submitted.')
    expect(warningEmphasis({ nextSubmits: false, timeAlmostUp: false, maxLeaves: 3 })).toBeNull()
  })
})

describe('what is blocked', () => {
  it('blocks pasting and right click, and nothing else', () => {
    /* Narrower than the exam product this came from, which also blocks copy
     * and cut. Those are ordinary editing in the boxes this lab asks a student
     * to write in. */
    expect(Object.keys(BLOCKED_COPY).sort()).toEqual(['contextmenu', 'paste'])
  })

  it('says why, rather than failing silently', () => {
    /* A student whose right-click does nothing tries it again and again
     * instead of getting on with the case. */
    for (const message of Object.values(BLOCKED_COPY)) {
      expect(message.length).toBeGreaterThan(10)
      expect(message).toMatch(/lab/)
    }
  })
})

describe('the teacher label', () => {
  it('names the same five minutes as the server', () => {
    expect(AWAY_LIMIT_MINUTES * 60).toBe(300)
  })
})
