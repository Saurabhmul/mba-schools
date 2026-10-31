import js from '@eslint/js'
import reactHooks from 'eslint-plugin-react-hooks'
import reactRefresh from 'eslint-plugin-react-refresh'
import globals from 'globals'

/* The one custom rule worth having from day one.
 *
 * Tailwind compiles at BUILD time by scanning source for literal class names.
 * A class assembled at runtime -- `bg-${tone}-100` -- is never seen by the
 * compiler, so the class is absent from the CSS and the element renders
 * unstyled. It is not a crash, which is what makes it survive review: the page
 * just looks slightly wrong on one branch of one condition.
 *
 * The fix is always a complete-string lookup object:
 *   const TONES = { ok: 'bg-green-100 text-green-700', warn: 'bg-amber-100 text-amber-700' }
 *
 * acharya-ai also carries `local/no-clipped-table` (a table framed by
 * overflow-hidden loses its last columns on a phone). It is not here yet
 * because nothing renders a table until Phase 1B; add it with the first one.
 */
const noInterpolatedTailwind = {
  meta: {
    type: 'problem',
    docs: { description: 'Tailwind class names must be complete literals' },
    messages: {
      interpolated:
        'Tailwind class names are compiled from source at build time, so an interpolated class renders unstyled. Use a complete-string lookup object instead.',
    },
  },
  create(context) {
    const CLASS_PREFIX = /\b(bg|text|border|ring|fill|stroke|from|to|via|shadow|rounded|grid-cols|col-span|w|h|p|m|px|py|mx|my|gap)-$/
    return {
      TemplateLiteral(node) {
        const attr = context.sourceCode.getAncestors(node).reverse()
          .find((a) => a.type === 'JSXAttribute')
        if (!attr || attr.name?.name !== 'className') return
        // Flag only an expression that continues a utility prefix, e.g. `bg-${x}`.
        const risky = node.quasis.some((q, i) => i < node.expressions.length && CLASS_PREFIX.test(q.value.raw))
        if (risky) context.report({ node, messageId: 'interpolated' })
      },
    }
  },
}

export default [
  { ignores: ['dist/**', 'node_modules/**'] },
  js.configs.recommended,
  {
    // The guard scripts are Node, not browser, and are .mjs -- which the JSX
    // block below does not match, so without this they have no globals.
    files: ['scripts/**/*.mjs', '*.config.js'],
    languageOptions: { ecmaVersion: 2023, sourceType: 'module', globals: globals.node },
  },
  {
    files: ['**/*.{js,jsx}'],
    languageOptions: {
      ecmaVersion: 2023,
      globals: { ...globals.browser, ...globals.node },
      parserOptions: { ecmaFeatures: { jsx: true }, sourceType: 'module' },
    },
    plugins: {
      'react-hooks': reactHooks,
      'react-refresh': reactRefresh,
      local: { rules: { 'no-interpolated-tailwind': noInterpolatedTailwind } },
    },
    rules: {
      ...reactHooks.configs.recommended.rules,
      'react-refresh/only-export-components': ['warn', { allowConstantExport: true }],
      'local/no-interpolated-tailwind': 'error',
      'no-unused-vars': ['error', { varsIgnorePattern: '^[A-Z_]' }],
    },
  },
]
