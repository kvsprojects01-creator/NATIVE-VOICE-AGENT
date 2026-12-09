import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig(({ mode }) => {
  // Dev proxy target; VITE_API_TARGET=http://api:8000 when the API runs in another container.
  const target = loadEnv(mode, '.', 'VITE_').VITE_API_TARGET || 'http://localhost:8000'
  return {
    plugins: [react(), tailwindcss()],
    server: {
      port: 5173,
      proxy: {
        '/v1': { target, changeOrigin: true, ws: true },
        '/lead-intake': { target, changeOrigin: true },
      },
    },
  }
})
