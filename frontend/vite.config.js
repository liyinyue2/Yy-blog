import vue from '@vitejs/plugin-vue'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  // React 只用于 Bubble UI 岛（src/components/soap-bubble + react/），
  // Vue 仍是主框架；plugin-react 默认只处理 .jsx/.tsx。
  plugins: [vue(), react()],
  server: {
    // 本机 Windows 把 TCP 5141–5240 列为排除端口段，5173 绑定必然 EACCES，改用 8080
    port: 8080,
    proxy: {
      '/api': { target: 'http://127.0.0.1:3002', changeOrigin: true },
    },
  },
  build: {
    outDir: 'dist',
    assetsDir: 'assets',
  },
})
