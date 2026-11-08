import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

const backendTarget = process.env.VITE_BACKEND_ORIGIN || 'http://127.0.0.1:8080';

export default defineConfig({
  plugins: [react()],
  server: {
    host: '0.0.0.0',
    port: 5173,
    proxy: {
      // Proxy authenticated management & upload APIs to aiohttp backend
      '/api': {
        target: backendTarget,
        changeOrigin: true,
        secure: false,
      },
      // Proxy public no-login bearer download URLs (/d/:message_id/:token/:filename)
      // so copied download links work directly against the Vite dev server port as well
      '/d': {
        target: backendTarget,
        changeOrigin: true,
        secure: false,
      },
    },
  },
  build: {
    outDir: 'dist',
    sourcemap: false,
  },
});
