import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  // GitHub Pages project sites are served from /<repository>/.
  base: process.env.VITE_BASE_PATH || '/',
  plugins: [react(), tailwindcss()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/.well-known': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/a2a': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
})