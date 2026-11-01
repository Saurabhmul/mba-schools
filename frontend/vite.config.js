import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// One SPA with two shells (faculty and student), selected by role at runtime.
//
// acharya-ai splits its student portal into a SECOND build from the same source
// tree, so a broken staff release cannot take student login down mid-exam. That
// is a real concern and the split is the right answer there -- but it is
// unearned for a faculty walkthrough, and it costs an entry point, a build
// target, a post-build step and an import-graph guard. Revisit it before real
// students sit a lab. See docs/engineering/port-ledger.md.
export default defineConfig({
  plugins: [react()],
  server: {
    // 5273, not 5173. acharya-ai's dev server uses 5173 and this product is
    // built with that one open as a reference, so the ports are offset the same
    // way Compose offsets Postgres (5436) and the API (5001).
    // strictPort, so a clash fails loudly instead of silently moving to the next
    // port -- which would put the app on an origin FRONTEND_URL does not allow,
    // and every API call would then fail CORS for no visible reason.
    port: 5273,
    strictPort: true,
    // The API is cross-origin in production (its own service) but proxied in
    // development, so the session cookie behaves the same in both.
    proxy: {
      '/api': { target: 'http://localhost:5001', changeOrigin: true },
    },
  },
  build: { outDir: 'dist', sourcemap: true },
  test: {
    environment: 'jsdom',
    include: ['src/**/*.test.{js,jsx}'],
    setupFiles: ['./src/lib/testSetup.js'],
  },
})
