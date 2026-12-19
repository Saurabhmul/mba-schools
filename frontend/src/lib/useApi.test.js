/* The read hook every screen is built on.
 *
 * The behaviour under test is the one that is easy to get wrong and invisible
 * in a static screenshot: what is on screen *between* a refetch being asked
 * for and the answer arriving. The parse-progress card polls every two
 * seconds, so a hook that blanks its data on reload turns a steady checklist
 * into a card that disappears twice a second — which is what it used to do.
 *
 * The opposite mistake is just as real: holding the previous body after the
 * path changes shows one case's parse under another case's heading.
 */
import { act } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { renderHook } from './testHarness.js'
import { useApi } from './useApi.js'

let resolvers = []

vi.mock('./api.js', () => ({
  apiFetch: (path) =>
    new Promise((resolve, reject) => {
      resolvers.push({ path, resolve, reject })
    }),
}))

beforeEach(() => {
  resolvers = []
})
afterEach(() => {
  vi.restoreAllMocks()
})

/** Answer the oldest request still outstanding. */
async function settle(body) {
  const pending = resolvers.shift()
  await act(async () => {
    pending.resolve(body)
    await Promise.resolve()
  })
  return pending.path
}

async function reject(err) {
  const pending = resolvers.shift()
  await act(async () => {
    pending.reject(err)
    await Promise.resolve()
  })
}

describe('useApi', () => {
  it('is loading until the first answer lands', async () => {
    const { result } = renderHook((p) => useApi(p.path), { path: '/api/cases/1' })
    expect(result.current.loading).toBe(true)
    expect(result.current.data).toBeNull()

    await settle({ case: { id: 1 } })
    expect(result.current.loading).toBe(false)
    expect(result.current.data).toEqual({ case: { id: 1 } })
  })

  it('keeps the body on screen across a reload', async () => {
    const { result } = renderHook((p) => useApi(p.path), { path: '/api/cases/1' })
    await settle({ pages: 3 })

    act(() => result.current.reload())
    // The poll is in flight. A card rendered from this must not blink out.
    expect(result.current.loading).toBe(false)
    expect(result.current.data).toEqual({ pages: 3 })

    await settle({ pages: 7 })
    expect(result.current.data).toEqual({ pages: 7 })
  })

  it('drops the body the moment the path changes', async () => {
    const view = renderHook((p) => useApi(p.path), { path: '/api/cases/1' })
    await settle({ case: { id: 1 } })

    view.rerender({ path: '/api/cases/2' })
    expect(view.result.current.data).toBeNull()
    expect(view.result.current.loading).toBe(true)

    await settle({ case: { id: 2 } })
    expect(view.result.current.data).toEqual({ case: { id: 2 } })
  })

  it('surfaces a refusal instead of the body it replaced', async () => {
    const { result } = renderHook((p) => useApi(p.path), { path: '/api/cases/1' })
    await settle({ pages: 3 })

    act(() => result.current.reload())
    await reject(new Error('That case does not exist.'))
    expect(result.current.error).toBe('That case does not exist.')
    expect(result.current.data).toBeNull()
  })

  it('says a dropped request differently from a refusal', async () => {
    const { result } = renderHook((p) => useApi(p.path), { path: '/api/cases/1' })
    const err = new Error('fetch failed')
    err.isNetworkError = true
    await reject(err)
    expect(result.current.error).toBe('The server could not be reached.')
  })

  it('keeps what is on screen when a poll is dropped', async () => {
    /* The lab polls, and blanking it unmounts the shell -- which, in an armed
     * session, leaves fullscreen and is reported as the student walking away.
     * A flaky connection must not cost somebody a warning. */
    const { result } = renderHook((p) => useApi(p.path), { path: '/api/cases/1' })
    await settle({ pages: 3 })

    act(() => result.current.reload())
    const err = new Error('fetch failed')
    err.isNetworkError = true
    await reject(err)

    expect(result.current.data).toEqual({ pages: 3 })
    expect(result.current.error).toBe('The server could not be reached.')
  })

  it('does not let a stale answer repaint a newer request', async () => {
    const view = renderHook((p) => useApi(p.path), { path: '/api/cases/1' })
    await settle({ case: { id: 1 } })

    view.rerender({ path: '/api/cases/2' })
    await settle({ case: { id: 2 } })
    expect(view.result.current.data).toEqual({ case: { id: 2 } })

    // The first request finally answers, long after its screen went away.
    if (resolvers.length) await settle({ case: { id: 1 } })
    expect(view.result.current.data).toEqual({ case: { id: 2 } })
  })
})
