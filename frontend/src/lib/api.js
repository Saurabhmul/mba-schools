/* The one place a request is made.
 *
 * Ported from acharya-ai's `src/lib/api.js`. Four properties are load-bearing,
 * and each one cost that product a bug before it was written down.
 *
 * 1. `apiUrl()` IS MANDATORY ON EVERY href AND src THAT POINTS AT THE API.
 *    A bare `/api/...` in an href resolves against the static site, not the
 *    API, and in production it silently bounces the user to the dashboard with
 *    no error. `npm run check:api-urls` fails the build if one slips through.
 *
 * 2. Every request carries `X-Requested-With`. It is the server's CSRF gate
 *    (a cross-site form cannot set a custom header), and it must also appear in
 *    `server/cors_config.py`'s allowlist -- a header the browser is not told it
 *    may send is dropped BEFORE the request leaves, so there is no server log
 *    and nothing to debug. `npm run check:cors-headers` keeps the two in step.
 *
 * 3. `credentials: 'include'`, because auth is a session cookie and not a
 *    token. Nothing is ever read from localStorage. The cookie is `SameSite=Lax`,
 *    so the SPA and the API must stay on one registrable domain.
 *
 * 4. A NETWORK FAILURE IS NOT A REFUSAL. A dropped request sets
 *    `err.isNetworkError`, and callers must never treat that as "signed out" --
 *    otherwise a flaky connection logs a student out mid-session.
 */

const BASE = (import.meta.env?.VITE_API_BASE_URL || '').replace(/\/$/, '')

/** The absolute URL for an API path. Required for any href, src or download. */
export function apiUrl(path) {
  const p = path.startsWith('/') ? path : `/${path}`
  return `${BASE}${p}`
}

export class ApiError extends Error {
  constructor(message, { status, code, details, payload, isNetworkError, isAbort } = {}) {
    super(message)
    this.name = 'ApiError'
    this.status = status ?? 0
    this.code = code ?? null
    this.details = details ?? null
    // The whole parsed body. A 422 carries a per-row report the caller renders
    // itself, so the raw payload has to survive.
    this.payload = payload ?? null
    this.isNetworkError = Boolean(isNetworkError)
    // The caller abandoned the request on purpose. NOT a failure, and never a
    // reachability signal -- a student pressing Stop must not raise the
    // "server could not be reached" banner.
    this.isAbort = Boolean(isAbort)
  }
}

/* A caller's abort reaches us as the same rejected fetch as a dead network, so
 * it has to be told apart before anything concludes the server is gone. */
function abortError(signal, err) {
  if (!(signal?.aborted || err?.name === 'AbortError')) return null
  return new ApiError('Stopped.', { code: 'aborted', isAbort: true })
}

/* Reachability, as a subscription rather than a thrown error. One dropped
 * request should show a banner, not unmount the screen. */
const reachabilityListeners = new Set()
export function onReachability(fn) {
  reachabilityListeners.add(fn)
  return () => reachabilityListeners.delete(fn)
}
function announceReachability(reachable) {
  reachabilityListeners.forEach((fn) => {
    try { fn(reachable) } catch { /* a listener must not break a request */ }
  })
}

function headersFor(extra) {
  return { 'X-Requested-With': 'XMLHttpRequest', ...(extra || {}) }
}

async function parse(response) {
  const text = await response.text()
  if (!text) return null
  try { return JSON.parse(text) } catch { return { raw: text } }
}

/** A JSON request. Throws ApiError on a refusal or a network failure. */
export async function apiFetch(path, { method = 'GET', body, headers, signal } = {}) {
  const init = { method, credentials: 'include', signal, headers: headersFor(headers) }
  if (body !== undefined) {
    init.headers['Content-Type'] = 'application/json'
    init.body = JSON.stringify(body)
  }

  let response
  try {
    response = await fetch(apiUrl(path), init)
  } catch (err) {
    const stopped = abortError(signal, err)
    if (stopped) throw stopped
    // Distinguished from a refusal on purpose -- see note 4 above. The
    // underlying error is deliberately not surfaced: fetch's message for a
    // network failure is browser-specific and means nothing to a user.
    announceReachability(false)
    throw new ApiError('The server could not be reached.', { isNetworkError: true })
  }
  announceReachability(true)

  const payload = await parse(response)
  if (!response.ok) {
    throw new ApiError(payload?.message || `Request failed (${response.status})`, {
      status: response.status,
      code: payload?.error || payload?.code || null,
      details: payload?.details || null,
      payload,
    })
  }
  return payload
}

/** A file download. Returns a Blob, streamed through the API after a session
 * check -- nothing that names a person is ever served from a public URL. */
export async function apiFetchBlob(path, { headers, signal } = {}) {
  let response
  try {
    response = await fetch(apiUrl(path), { credentials: 'include', signal, headers: headersFor(headers) })
  } catch (err) {
    const stopped = abortError(signal, err)
    if (stopped) throw stopped
    announceReachability(false)
    throw new ApiError('The server could not be reached.', { isNetworkError: true })
  }
  announceReachability(true)
  if (!response.ok) {
    const payload = await parse(response)
    throw new ApiError(payload?.message || `Download failed (${response.status})`, {
      status: response.status, payload,
    })
  }
  return response.blob()
}

/** A file upload with progress. XHR rather than fetch, because fetch still
 * cannot report upload progress -- and a teacher uploading a 40 MB case needs
 * to see that something is happening. */
export function apiUpload(path, formData, { onProgress, signal } = {}) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', apiUrl(path), true)
    xhr.withCredentials = true
    xhr.setRequestHeader('X-Requested-With', 'XMLHttpRequest')

    if (onProgress) {
      xhr.upload.onprogress = (e) => {
        if (e.lengthComputable) onProgress({ loaded: e.loaded, total: e.total, sent: e.loaded / e.total })
      }
    }
    if (signal) {
      signal.addEventListener('abort', () => xhr.abort(), { once: true })
    }

    xhr.onload = () => {
      let payload = null
      try { payload = xhr.responseText ? JSON.parse(xhr.responseText) : null } catch { /* non-JSON */ }
      if (xhr.status >= 200 && xhr.status < 300) return resolve(payload)
      reject(new ApiError(payload?.message || `Upload failed (${xhr.status})`, {
        status: xhr.status, code: payload?.error || null, payload,
      }))
    }
    xhr.onerror = () => reject(new ApiError('The server could not be reached.', { isNetworkError: true }))
    xhr.onabort = () => reject(new ApiError('Upload cancelled.', { status: 0, code: 'aborted', isAbort: true }))
    xhr.send(formData)
  })
}
