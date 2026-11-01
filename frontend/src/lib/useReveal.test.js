/* The client half of validate-then-reveal.
 *
 * What matters here is the timing promise: the brief warns that "a guarded
 * copilot that takes ten silent seconds reads as broken", and a reveal that
 * crawls for ten seconds reads exactly the same way. A constant
 * words-per-tick has that bug on a long reply, so the step is derived from the
 * length -- which is the kind of arithmetic that silently regresses.
 */
import { act } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { renderHook } from './testHarness.js'
import { useReveal } from './useReveal.js'

const SHORT = 'A short reply of only a few words.'
const LONG = Array.from({ length: 220 }, (_, i) => `word${i}`).join(' ')

beforeEach(() => vi.useFakeTimers())
afterEach(() => vi.useRealTimers())

function advance(ms) {
  act(() => vi.advanceTimersByTime(ms))
}

describe('useReveal', () => {
  it('reveals nothing before the first tick', () => {
    const { result } = renderHook((p) => useReveal(p.text), { text: SHORT })
    expect(result.current.shown).toBe('')
    expect(result.current.done).toBe(false)
  })

  it('reveals progressively rather than all at once', () => {
    const { result } = renderHook((p) => useReveal(p.text), { text: LONG })
    advance(200)
    const partial = result.current.shown
    expect(partial.length).toBeGreaterThan(0)
    expect(partial.length).toBeLessThan(LONG.length)
    // And it is a prefix: the reveal never reorders or skips.
    expect(LONG.startsWith(partial)).toBe(true)
  })

  it.each([
    ['a short reply', SHORT],
    ['a long reply', LONG],
  ])('finishes %s within about a second', (_label, text) => {
    const { result } = renderHook((p) => useReveal(p.text), { text })
    advance(1400)
    expect(result.current.shown).toBe(text)
    expect(result.current.done).toBe(true)
  })

  it('does not take longer for a reply five times the length', () => {
    // The defect this pins: a constant words-per-tick makes the long reply
    // take five times as long, and a 200-word reply crawl for ten seconds.
    const short = renderHook((p) => useReveal(p.text), { text: SHORT })
    const long = renderHook((p) => useReveal(p.text), { text: LONG })
    advance(1200)
    expect(short.result.current.done).toBe(true)
    expect(long.result.current.done).toBe(true)
  })

  it('reveals instantly when disabled, so a resumed transcript is not re-animated', () => {
    const { result } = renderHook((p) => useReveal(p.text, { enabled: false }), { text: LONG })
    expect(result.current.shown).toBe(LONG)
    expect(result.current.done).toBe(true)
  })

  it('finish() skips the animation for a student rereading', () => {
    const { result } = renderHook((p) => useReveal(p.text), { text: LONG })
    advance(80)
    expect(result.current.done).toBe(false)
    act(() => result.current.finish())
    expect(result.current.shown).toBe(LONG)
    expect(result.current.done).toBe(true)
  })

  it('keeps whitespace, so paragraph breaks survive the reveal', () => {
    const text = 'First paragraph.\n\nSecond paragraph.'
    const { result } = renderHook((p) => useReveal(p.text), { text })
    advance(1400)
    expect(result.current.shown).toBe(text)
  })

  it('restarts from the beginning for a new reply rather than continuing the old count', () => {
    const { result, rerender } = renderHook((p) => useReveal(p.text), { text: LONG })
    advance(1400)
    expect(result.current.done).toBe(true)

    rerender({ text: SHORT })
    // The previous count must not carry over and show the new reply complete.
    expect(result.current.shown).toBe('')
    advance(1400)
    expect(result.current.shown).toBe(SHORT)
  })

  it('treats an empty reply as already done', () => {
    const { result } = renderHook((p) => useReveal(p.text), { text: '' })
    expect(result.current.shown).toBe('')
    expect(result.current.done).toBe(true)
  })
})
