/// <reference types="vitest/config" />
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  test: {
    // Unit tests run in Node with fakes (no DOM library is installed).
    environment: 'node',
    include: ['src/**/*.test.ts'],
  },
})
