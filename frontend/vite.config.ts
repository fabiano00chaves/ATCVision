import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { execSync } from 'node:child_process'
import path from 'node:path'

function resolveBuildCommit(envCommit?: string): string {
  const trimmed = envCommit?.trim()
  if (trimmed) return trimmed
  try {
    const sha = execSync('git rev-parse --short HEAD', {
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'ignore'],
    }).trim()
    if (sha) return sha
  } catch {
    // Ignore when .git is unavailable (e.g. inside Docker build context)
  }
  return 'local'
}

function resolveBuildDate(envDate?: string): string {
  const trimmed = envDate?.trim()
  if (trimmed) return trimmed
  try {
    return `${new Intl.DateTimeFormat('sv-SE', {
      timeZone: 'America/Sao_Paulo',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
    }).format(new Date())} BRT`
  } catch {
    return new Date().toISOString()
  }
}

// https://vite.dev/config/
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const appVersion = env.VITE_APP_VERSION?.trim() || process.env.VITE_APP_VERSION?.trim() || '1.1.0'
  const buildCommit = resolveBuildCommit(env.VITE_BUILD_COMMIT || process.env.VITE_BUILD_COMMIT)
  const buildDate = resolveBuildDate(env.VITE_BUILD_DATE || process.env.VITE_BUILD_DATE)

  return {
    plugins: [react(), tailwindcss()],
    define: {
      __APP_VERSION__: JSON.stringify(appVersion),
      __BUILD_COMMIT__: JSON.stringify(buildCommit),
      __BUILD_DATE__: JSON.stringify(buildDate),
    },
    resolve: {
      alias: {
        '@': path.resolve(import.meta.dirname, './src'),
      },
    },
    server: {
      port: 5173,
      proxy: {
        '/api': {
          target: 'http://127.0.0.1:8000',
          changeOrigin: false,
          ws: true,
        },
      },
    },
    build: {
      target: 'es2022',
      chunkSizeWarningLimit: 2000,
      rollupOptions: {
        output: {
          manualChunks(id) {
            if (id.includes('node_modules')) {
              if (id.includes('pdfjs-dist') || id.includes('react-pdf')) {
                return 'vendor-pdf'
              }
              if (id.includes('recharts') || id.includes('d3-')) {
                return 'vendor-charts'
              }
              if (id.includes('lucide-react')) {
                return 'vendor-icons'
              }
              if (id.includes('@tanstack/react-query')) {
                return 'vendor-query'
              }
            }
          },
        },
      },
    },
  }
})
