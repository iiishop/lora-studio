import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv } from 'vite'

export default defineConfig(({ mode }) => {
  const { VITE_API_TARGET } = loadEnv(mode, process.cwd(), 'VITE_')
  return {
    plugins: [react()],
    server: {
      host: '127.0.0.1',
      proxy: { '/api': VITE_API_TARGET || 'http://127.0.0.1:8000' },
    },
  }
})
