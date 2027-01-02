import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    // The browser talks to one origin; Vite passes /api on to the Python API. That compares the
    // address the browser asked for with the page that asks, so Vite must not replace it.
    proxy: { '/api': { target: 'http://127.0.0.1:8000', changeOrigin: false } },
    // By default, pages from other ports of this computer may read what comes back.
    cors: false,
  },
  test: {
    environment: 'jsdom',
  },
})
