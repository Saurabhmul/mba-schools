/* A minimal hook harness.
 *
 * Deliberately hand-rolled rather than adding @testing-library/react: a new
 * dependency is a decision to put to Harsh, and React 19 exports everything
 * this needs.
 *
 * Uses createElement rather than JSX so the file does not depend on how the
 * JSX transform is configured for the test environment, which is the one thing
 * a test helper should never be fragile about.
 */
import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'

export function renderHook(useHook, initialProps) {
  const result = { current: null }
  let props = initialProps

  function Probe() {
    result.current = useHook(props)
    return null
  }

  const host = document.createElement('div')
  const root = createRoot(host)
  const draw = () => act(() => root.render(createElement(Probe)))
  draw()

  return {
    result,
    // Re-renders the SAME element type, so the hook keeps its state. A fresh
    // key here would remount it and test nothing.
    rerender(next) {
      props = next
      draw()
    },
    unmount() {
      act(() => root.unmount())
    },
  }
}

/** The same, for a component rather than a hook.
 *
 * Returns the host node, so a test asserts on what is actually in the DOM.
 * ``act`` is exposed because an event handler that awaits (a clipboard write,
 * say) settles after the click returns, and the test has to flush it.
 */
export function renderComponent(element) {
  const host = document.createElement('div')
  document.body.appendChild(host)
  const root = createRoot(host)
  act(() => root.render(element))

  return {
    host,
    async flush(fn) {
      await act(async () => {
        if (fn) fn()
        await Promise.resolve()
      })
    },
    unmount() {
      act(() => root.unmount())
      host.remove()
    },
  }
}
