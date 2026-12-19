/* One hook for "fetch this and tell me the three states".
 *
 * Every screen in this phase is a read. Without this they would each repeat the
 * same loading/error/cancellation dance, and the cancellation is the part that
 * gets forgotten: a stale response must never repaint a list it no longer
 * describes.
 *
 * **`loading` is derived, not stored.** The obvious version calls
 * `setLoading(true)` at the top of the effect, which is a synchronous state
 * write during an effect and causes a cascading render -- React's own lint
 * rejects it. Instead the result carries the key it was fetched for, and
 * loading is simply "the result I hold is not for the request I want". One
 * state write per request, all of it in a promise callback.
 *
 * **A reload keeps what is already on screen.** `reload()` refetches the same
 * path, and a screen that polls -- the parse progress asks every two seconds --
 * must not blank itself between request and response. So `data` survives a
 * reload and is dropped only when the `path` itself changes, which is the one
 * case where the old answer describes something else. `loading` therefore
 * means "nothing to show yet", not "a request is in flight".
 *
 * `path` is the cache key; `reload()` bumps a nonce to refetch the same path.
 */
import { useCallback, useEffect, useMemo, useState } from 'react'

import { apiFetch } from './api.js'

export function useApi(path) {
  const [nonce, setNonce] = useState(0)
  const [result, setResult] = useState({ path: null, key: null, data: null, error: null })

  const key = useMemo(() => `${path}#${nonce}`, [path, nonce])
  const reload = useCallback(() => setNonce((n) => n + 1), [])

  useEffect(() => {
    let ignore = false
    apiFetch(path)
      .then((data) => {
        if (!ignore) setResult({ path, key, data, error: null })
      })
      .catch((err) => {
        if (ignore) return
        setResult((prev) => ({
          path,
          key,
          // A DROPPED request keeps what is on screen; a REFUSAL replaces it.
          // The difference is what the error says about the body we are
          // holding: an unreachable server says nothing about it, while a 404
          // or a 403 says it is gone or was never ours, and showing it on
          // would be a lie.
          //
          // The dropped case matters most in the lab, which polls: blanking
          // unmounts the shell, and unmounting the fullscreen element leaves
          // fullscreen, which the proctoring layer reports as the student
          // walking away. A flaky connection must not cost somebody a warning.
          data: prev.path === path && err.isNetworkError ? prev.data : null,
          // A dropped request reads differently from a refusal, and must.
          error: err.isNetworkError ? 'The server could not be reached.' : err.message,
        }))
      })
    return () => {
      ignore = true
    }
  }, [path, key])

  const settled = result.key === key
  // Held across a reload, dropped the moment the path changes: a stale body
  // for the case you were looking at a second ago is worse than a spinner.
  const current = result.path === path
  return {
    data: current ? result.data : null,
    error: current ? result.error : null,
    loading: !settled && !(current && result.data),
    reload,
  }
}
