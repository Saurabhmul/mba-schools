/* tailwind.config.js and design-tokens/tokens.css must agree.
 *
 * The token file is the description and Tailwind is the implementation. When
 * they drift, a generated design or a new screen invents a second blue, and
 * nobody notices until two shades of primary are on one page.
 */
import { readFileSync } from 'node:fs'

const config = readFileSync(new URL('../tailwind.config.js', import.meta.url), 'utf8')
const tokens = readFileSync(new URL('../../design-tokens/tokens.css', import.meta.url), 'utf8')

const inTokens = new Set([...tokens.matchAll(/#[0-9a-fA-F]{6}/g)].map((m) => m[0].toLowerCase()))
const inConfig = [...config.matchAll(/#[0-9a-fA-F]{6}/g)].map((m) => m[0].toLowerCase())

const orphans = [...new Set(inConfig.filter((c) => !inTokens.has(c)))]
if (orphans.length) {
  console.error('tailwind.config.js uses colours that are not in design-tokens/tokens.css:\n')
  orphans.forEach((c) => console.error('  ' + c))
  console.error('\nAdd them to the token file, or use a token that already exists.')
  process.exit(1)
}
console.log(`check:tokens — ok (${inConfig.length} colours, all from the token file)`)
