import path from 'node:path'
import process from 'node:process'
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { browserPolicy } from './browserPolicy.js'

const frontendRoot = path.dirname(fileURLToPath(import.meta.url))

// https://vite.dev/config/
// SECURITY WARNING: Never expose API keys via import.meta.env.VITE_*
// API calls should be made from a backend server, not the frontend
//
// Proxy target is overridable via VITE_BACKEND_PROXY_TARGET because "localhost"
// means something different inside a Docker container (the container itself,
// not the sibling backend container) than it does when both processes run
// directly on the host. docker-compose.yml sets this to http://backend:8000.
const backendProxyTarget = process.env.DEV_API_PROXY_TARGET || process.env.VITE_BACKEND_PROXY_TARGET || 'http://localhost:8000'

export default defineConfig({
  plugins: [react(), browserPolicy()],
  resolve: {
    alias: {
      '@': path.resolve(frontendRoot, './src'),
      '@adstudio/contracts': path.resolve(frontendRoot, './packages/contracts/src/index.ts'),
      '@adstudio/ui': path.resolve(frontendRoot, './packages/ui/src/index.ts'),
    },
  },
  preview: {
    // Railway's generated domains plus any custom domains listed in
    // PREVIEW_ALLOWED_HOSTS (comma-separated, e.g. ".example.com,app.example.com").
    allowedHosts: [
      '.up.railway.app',
      'healthcheck.railway.app',
      ...(process.env.PREVIEW_ALLOWED_HOSTS || '').split(',').map(h => h.trim()).filter(Boolean),
    ],
  },
  server: {
    proxy: {
      '/api': {
        target: backendProxyTarget,
        changeOrigin: false,
        secure: false,
      },
      '/uploads': {
        target: backendProxyTarget,
        changeOrigin: false,
        secure: false,
      }
    }
  }
})
