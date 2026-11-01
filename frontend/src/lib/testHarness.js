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
