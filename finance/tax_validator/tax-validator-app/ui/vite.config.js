import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// "npm run dev" forwards the same paths as nginx.conf does in the container
const api = process.env.API_URL || 'http://localhost:8000'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': { target: api, changeOrigin: true, rewrite: path => path.replace(/^\/api/, '') },
      '/mcp': { target: api, changeOrigin: true },
    },
  },
})
