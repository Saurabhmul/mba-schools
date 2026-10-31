/** Tailwind is the implementation; `design-tokens/tokens.css` is the
 * description. THE TWO MUST AGREE -- `npm run check:tokens` fails the build if
 * a colour here is not in the token file.
 *
 * Two things here are easy to get wrong:
 *
 * 1. **Class names must be written out in full.** Tailwind compiles at build
 *    time from source, so a class assembled at runtime (`bg-${colour}-100`)
 *    renders unstyled. ESLint fails the interpolated form.
 * 2. **The type scale is responsive at the token level.** `text-2xl` is 24px on
 *    a laptop and 20px on a phone with no edit, because each size maps onto a
 *    CSS variable that `index.css` redefines below 640px. A new `sm:text-*`
 *    class is therefore usually a mistake.
 */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      colors: {
        // The only semantically-named colours. Everything else is slate or a
        // status triple -- "slate, never gray".
        primary: '#3b82f6',
        'primary-dark': '#2563eb',
        sidebar: '#0f172a',
        'sidebar-hover': '#1e293b',
        'sidebar-active': '#3b82f6',
      },
      fontFamily: {
        sans: ['Inter', 'ui-sans-serif', 'system-ui', '-apple-system', 'Segoe UI', 'sans-serif'],
      },
      fontSize: {
        xs: ['var(--fs-xs)', { lineHeight: 'var(--lh-xs)' }],
        sm: ['var(--fs-sm)', { lineHeight: 'var(--lh-sm)' }],
        base: ['var(--fs-base)', { lineHeight: 'var(--lh-base)' }],
        lg: ['var(--fs-lg)', { lineHeight: 'var(--lh-lg)' }],
        '2xl': ['var(--fs-2xl)', { lineHeight: 'var(--lh-2xl)' }],
        '3xl': ['var(--fs-3xl)', { lineHeight: 'var(--lh-3xl)' }],
      },
      borderRadius: { md: '0.375rem', lg: '0.5rem', xl: '0.75rem', '2xl': '1rem' },
      spacing: { sidebar: '16rem' },
      transitionDuration: { DEFAULT: '150ms' },
    },
  },
  plugins: [],
}
