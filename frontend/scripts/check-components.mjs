/* A JSX component that does not exist.
 *
 * `<StatTile />` where nothing named StatTile is in scope BUILDS FINE and
 * crashes at runtime, on the one screen nobody opened before shipping. Vite
 * does not catch it and neither does Tailwind. This does.
 *
 * Ported from acharya-ai, where this shipped once.
 */
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

// fileURLToPath, not .pathname: a repo path containing a space would be
// percent-encoded and fail to resolve.
const ROOT = fileURLToPath(new URL('../src', import.meta.url))
const USED = /<([A-Z][A-Za-z0-9_]*)[\s/>]/g

// Capitalised JSX names that are not components in scope.
const BUILTIN = new Set(['Fragment', 'StrictMode', 'Suspense', 'Profiler'])

function walk(dir) {
  return readdirSync(dir).flatMap((name) => {
    const p = join(dir, name)
    return statSync(p).isDirectory() ? walk(p) : p.match(/\.jsx?$/) ? [p] : []
  })
}

const problems = []
for (const file of walk(ROOT)) {
  const text = readFileSync(file, 'utf8')
  const declared = new Set(BUILTIN)

  // Imported, in any shape: default, named, namespace, aliased.
  for (const m of text.matchAll(/import\s+([^;]+?)\s+from\s+['"][^'"]+['"]/g)) {
    for (const name of m[1].matchAll(/[A-Z][A-Za-z0-9_]*/g)) declared.add(name[0])
  }
  // Defined in this file.
  for (const m of text.matchAll(/(?:function|class)\s+([A-Z][A-Za-z0-9_]*)/g)) declared.add(m[1])
  for (const m of text.matchAll(/(?:const|let|var)\s+([A-Z][A-Za-z0-9_]*)\s*=/g)) declared.add(m[1])

  for (const m of text.matchAll(USED)) {
    const name = m[1]
    // A member expression like <Foo.Bar /> is resolved via Foo.
    if (name.includes('.')) continue
    if (!declared.has(name)) problems.push(`${file}  <${name}> is used but nothing of that name is in scope`)
  }
}

if (problems.length) {
  console.error('A JSX component is used but does not exist (this builds and crashes at runtime):\n')
  ;[...new Set(problems)].forEach((p) => console.error('  ' + p))
  process.exit(1)
}
console.log('check:components — ok')
