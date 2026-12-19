/* Handing over a password without retyping it.
 *
 * The bug this component exists for: a module leader reveals a student's
 * credential, drags a selection over it, and the paste carries a trailing
 * space. The server now strips that, but the copy button is what stops the
 * stray character being produced at all -- so the two things worth pinning are
 * that it copies the value *exactly*, and that a refused clipboard is visible
 * rather than a button that does nothing.
 */
import { createElement } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { renderComponent } from '../lib/testHarness.js'
import { CopyValue } from './ui.jsx'

const PASSWORD = '5angDzmqj5Qq'

let view
afterEach(() => {
  view?.unmount()
  view = null
})

function render(value = PASSWORD) {
  view = renderComponent(createElement(CopyValue, { value }))
  return view
}

describe('CopyValue', () => {
  it('copies the value with nothing around it', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    vi.stubGlobal('navigator', { clipboard: { writeText } })

    const { host, flush } = render()
    await flush(() => host.querySelector('button').click())

    expect(writeText).toHaveBeenCalledWith(PASSWORD)
    expect(writeText.mock.calls[0][0]).toBe(PASSWORD)
    expect(host.querySelector('button').textContent).toContain('Copied')
    vi.unstubAllGlobals()
  })

  it('shows the displayed value exactly, with no padding of its own', () => {
    const { host } = render()
    expect(host.querySelector('code').textContent).toBe(PASSWORD)
  })

  it('selects the value and says so when the clipboard refuses', async () => {
    vi.stubGlobal('navigator', {
      clipboard: { writeText: vi.fn().mockRejectedValue(new Error('NotAllowedError')) },
    })

    const { host, flush } = render()
    await flush(() => host.querySelector('button').click())

    expect(host.querySelector('button').textContent).toContain('Cmd+C')
    expect(window.getSelection().toString()).toBe(PASSWORD)
    vi.unstubAllGlobals()
  })
})
