/* Debounced autosave.
 *
 * The lab autosaves continuously because "a session survives a
 * mid-conversation disconnect with nothing lost" is a Phase 3 done-when. Two
 * things are therefore load-bearing: a failed save is never reported as
 * saved, and nothing pending is dropped when the student leaves.
 */
import { act } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { renderHook } from './testHarness.js'
import { useAutosave } from './useAutosave.js'

const DEBOUNCE_MS = 900

beforeEach(() => vi.useFakeTimers())
afterEach(() => vi.useRealTimers())

function advance(ms) {
  act(() => vi.advanceTimersByTime(ms))
}

// The hook awaits the save, so the microtask queue has to drain too.
async function settle() {
  await act(async () => { await Promise.resolve() })
}

function harness(save) {
  return renderHook((p) => useAutosave(p.save), { save })
}

describe('useAutosave', () => {
  it('starts out saved, so a fresh lab does not claim to be saving', () => {
    const { result } = harness(vi.fn())
    expect(result.current.state).toBe('saved')
  })

  it('does not send a request per keystroke', () => {
    const save = vi.fn().mockResolvedValue(undefined)
    const { result } = harness(save)
    act(() => {
      result.current.schedule('a')
      result.current.schedule('ab')
      result.current.schedule('abc')
    })
    advance(DEBOUNCE_MS - 1)
    expect(save).not.toHaveBeenCalled()
  })

  it('sends only the latest payload once typing pauses', async () => {
    const save = vi.fn().mockResolvedValue(undefined)
    const { result } = harness(save)
    act(() => {
      result.current.schedule('a')
      result.current.schedule('abc')
    })
    advance(DEBOUNCE_MS)
    await settle()
    expect(save).toHaveBeenCalledTimes(1)
    expect(save).toHaveBeenCalledWith('abc')
    expect(result.current.state).toBe('saved')
  })

  it('says saving while there are unsent changes', () => {
    const save = vi.fn().mockResolvedValue(undefined)
    const { result } = harness(save)
    act(() => result.current.schedule('a'))
    expect(result.current.state).toBe('saving')
  })

  it('reports a failed save instead of claiming everything is saved', async () => {
    // "All changes saved" when they are not is the worst thing the header
    // could say.
    const save = vi.fn().mockRejectedValue(new Error('offline'))
    const { result } = harness(save)
    act(() => result.current.schedule('a'))
    advance(DEBOUNCE_MS)
    await settle()
    expect(result.current.state).toBe('failed')
  })

  it('recovers to saved once a later save succeeds', async () => {
    const save = vi.fn()
      .mockRejectedValueOnce(new Error('offline'))
      .mockResolvedValueOnce(undefined)
    const { result } = harness(save)
    act(() => result.current.schedule('a'))
    advance(DEBOUNCE_MS)
    await settle()
    expect(result.current.state).toBe('failed')

    act(() => result.current.schedule('ab'))
    advance(DEBOUNCE_MS)
    await settle()
    expect(result.current.state).toBe('saved')
  })

  it('flush() sends immediately without waiting for the debounce', async () => {
    const save = vi.fn().mockResolvedValue(undefined)
    const { result } = harness(save)
    act(() => result.current.schedule('a'))
    await act(async () => { await result.current.flush() })
    expect(save).toHaveBeenCalledWith('a')
  })

  it('flush() with nothing pending sends nothing', async () => {
    const save = vi.fn().mockResolvedValue(undefined)
    const { result } = harness(save)
    await act(async () => { await result.current.flush() })
    expect(save).not.toHaveBeenCalled()
  })

  it('sends a pending change when the student leaves inside the debounce window', () => {
    // The bug this pins: the cleanup cleared the timer and dropped the
    // payload, so typing and then navigating away within 900ms lost the edit
    // silently -- while the comment above it claimed the opposite.
    const save = vi.fn().mockResolvedValue(undefined)
    const { result, unmount } = harness(save)
    act(() => result.current.schedule('typed and left'))
    unmount()
    expect(save).toHaveBeenCalledWith('typed and left')
  })

  it('sends nothing on unmount when everything was already saved', async () => {
    const save = vi.fn().mockResolvedValue(undefined)
    const { result, unmount } = harness(save)
    act(() => result.current.schedule('a'))
    advance(DEBOUNCE_MS)
    await settle()
    expect(save).toHaveBeenCalledTimes(1)

    unmount()
    expect(save).toHaveBeenCalledTimes(1)
  })

  it('does not save twice when the debounce has already fired', async () => {
    const save = vi.fn().mockResolvedValue(undefined)
    const { result, unmount } = harness(save)
    act(() => result.current.schedule('a'))
    advance(DEBOUNCE_MS)
    await settle()
    unmount()
    expect(save).toHaveBeenCalledTimes(1)
  })

  it('calls the latest save, not the one captured on the first render', async () => {
    const first = vi.fn().mockResolvedValue(undefined)
    const second = vi.fn().mockResolvedValue(undefined)
    const { result, rerender } = harness(first)
    rerender({ save: second })
    act(() => result.current.schedule('a'))
    advance(DEBOUNCE_MS)
    await settle()
    expect(first).not.toHaveBeenCalled()
    expect(second).toHaveBeenCalledWith('a')
  })
})
