/* Debounced autosave.
 *
 * The lab autosaves everything continuously, because a session has to survive
 * a disconnect with nothing lost. This waits for a pause in typing rather than
 * sending a request per keystroke, and reports the three states the header
 * shows: saved, saving, and failed.
 *
 * **A failed save is reported, never swallowed.** "All changes saved" when they
 * are not is the worst thing this component could say.
 */
import { useCallback, useEffect, useRef, useState } from 'react'

const DEBOUNCE_MS = 900

export function useAutosave(save) {
  const [state, setState] = useState('saved') // saved | saving | failed
  const timer = useRef(null)
  const pending = useRef(null)
  // Assigned in an effect, not during render: a ref write during render is a
  // side effect in the render phase, and React's lint rejects it. The ref
  // exists so `schedule` keeps a stable identity while still calling the
  // latest `save`.
  const saveRef = useRef(save)
  useEffect(() => {
    saveRef.current = save
  }, [save])

  const flush = useCallback(async () => {
    if (pending.current === null) return
    const payload = pending.current
    pending.current = null
    setState('saving')
    try {
      await saveRef.current(payload)
      setState('saved')
    } catch {
      setState('failed')
    }
  }, [])

  const schedule = useCallback(
    (payload) => {
      pending.current = payload
      setState('saving')
      clearTimeout(timer.current)
      timer.current = setTimeout(flush, DEBOUNCE_MS)
    },
    [flush],
  )

  // Anything still pending when the component goes away is sent immediately.
  //
  // Clearing the timer is not enough: a student who types and then navigates
  // away inside the debounce window would lose that edit silently, and the
  // whole point of autosaving continuously is that a session survives leaving
  // it. No setState here -- the component is going away, so there is nobody
  // left to tell, and writing to an unmounted component's state is a warning
  // for no benefit. The request is fired and left to land.
  useEffect(() => () => {
    clearTimeout(timer.current)
    if (pending.current === null) return
    const payload = pending.current
    pending.current = null
    try {
      Promise.resolve(saveRef.current(payload)).catch(() => {})
    } catch {
      // A save that throws synchronously on the way out cannot be reported.
    }
  }, [])

  return { state, schedule, flush }
}
