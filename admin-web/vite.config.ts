import { defineConfig, loadEnv } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig(({ mode }) => {
  const apiTarget = loadEnv(mode, '.', 'FIRE_').FIRE_DEV_API_ORIGIN
  if (apiTarget && !/^http:\/\/127\.0\.0\.1:[0-9]+$/.test(apiTarget)) throw new Error('FIRE_DEV_API_ORIGIN must be a loopback HTTP origin')
  return {
    base: '/admin/', plugins: [vue()], build: { sourcemap: false },
    server: apiTarget ? { host: '127.0.0.1', proxy: Object.fromEntries(
      ['/api/fire', '/auth', '/healthz', '/readyz'].map(prefix => [prefix, { target: apiTarget, changeOrigin: false }])
    ) } : undefined
  }
})
