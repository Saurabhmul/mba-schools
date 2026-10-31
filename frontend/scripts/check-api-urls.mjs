/* An href or src pointing at the API with a bare relative path.
 *
 * `<a href="/api/cases/1/file">` resolves against the STATIC SITE in
 * production, not the API. It does not error -- it serves index.html, the
 * router finds no match, and the user is silently bounced to the dashboard.
 * The fix is always `apiUrl()` from src/lib/api.js.
 *
 * Ported from acharya-ai, where this shipped once.
 */
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

// fileURLToPath, not .pathname: a repo path containing a space would be
// percent-encoded and fail to resolve.
const ROOT = fileURLToPath(new URL('../src', import.meta.url))
const BAD = /\b(href|src|action)\s*=\s*[{"']\s*[`"']?\/api\//g

function walk(dir) {
  return readdirSync(dir).flatMap((name) => {
    const p = join(dir, name)
    return statSync(p).isDirectory() ? walk(p) : p.match(/\.jsx?$/) ? [p] : []
  })
}

const problems = []
for (const file of walk(ROOT)) {
  const text = readFileSync(file, 'utf8')
  text.split('\n').forEach((line, i) => {
    if (line.match(BAD) && !line.includes('apiUrl(')) {
      problems.push(`${file}:${i + 1}  ${line.trim()}`)
    }
  })
}

if (problems.length) {
  console.error('An href/src/action points at the API without apiUrl():\n')
  problems.forEach((p) => console.error('  ' + p))
  console.error('\nWrap the path in apiUrl() from src/lib/api.js.')
  process.exit(1)
}
console.log('check:api-urls — ok')
