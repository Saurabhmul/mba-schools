/* A custom request header missing from the server's CORS allowlist.
 *
 * The browser drops such a header BEFORE the request is sent. There is no
 * server log, no network error and nothing to debug -- the request simply
 * arrives without it, and the CSRF gate refuses it. This compares what the
 * frontend sets against server/cors_config.py's ALLOWED_REQUEST_HEADERS.
 *
 * Ported from acharya-ai, where this shipped once.
 */
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

// fileURLToPath, not .pathname: a repo path containing a space would be
// percent-encoded and fail to resolve.
const SRC = fileURLToPath(new URL('../src', import.meta.url))
const CORS_PY = fileURLToPath(new URL('../../server/cors_config.py', import.meta.url))

const allowed = new Set(
  [...readFileSync(CORS_PY, 'utf8').matchAll(/"([A-Za-z0-9-]+)"/g)].map((m) => m[1].toLowerCase()),
)

function walk(dir) {
  return readdirSync(dir).flatMap((name) => {
    const p = join(dir, name)
    return statSync(p).isDirectory() ? walk(p) : p.match(/\.jsx?$/) ? [p] : []
  })
}

// setRequestHeader('X-Foo', …) and object literals like 'X-Foo': …
const PATTERNS = [/setRequestHeader\(\s*['"]([A-Za-z0-9-]+)['"]/g, /['"]((?:X|x)-[A-Za-z0-9-]+)['"]\s*:/g]

const missing = []
for (const file of walk(SRC)) {
  const text = readFileSync(file, 'utf8')
  for (const re of PATTERNS) {
    for (const m of text.matchAll(re)) {
      if (!allowed.has(m[1].toLowerCase())) missing.push(`${file}  sends ${m[1]}`)
    }
  }
}

if (missing.length) {
  console.error('A request header is sent but is not on the server CORS allowlist:\n')
  ;[...new Set(missing)].forEach((p) => console.error('  ' + p))
  console.error('\nAdd it to ALLOWED_REQUEST_HEADERS in server/cors_config.py.')
  process.exit(1)
}
console.log('check:cors-headers — ok')
