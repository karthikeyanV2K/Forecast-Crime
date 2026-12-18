import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    proxy: {
      '/api': 'http://127.0.0.1:8000',
      '/hourly': 'http://127.0.0.1:8000',
      '/world.svg': 'http://127.0.0.1:8000',
    },
  },
})
