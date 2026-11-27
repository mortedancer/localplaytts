import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.dirname(fileURLToPath(import.meta.url));

const devPort = Number(process.env.LOCALPLAYTTS_DEV_PORT || 4100);
const previewPort = Number(process.env.LOCALPLAYTTS_WEB_PORT || 4174);
const apiPort = Number(process.env.LOCALPLAYTTS_API_PORT || process.env.LOCALPLAYTTS_PORT || 4120);
const apiTarget = process.env.LOCALPLAYTTS_API_URL || process.env.VITE_API_URL || `http://127.0.0.1:${apiPort}`;

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: { '@': path.resolve(root, 'src') },
  },
  server: {
    port: devPort,
    strictPort: true,
    host: true,
    proxy: { '/api': { target: apiTarget, changeOrigin: true } },
  },
  preview: {
    port: previewPort,
    strictPort: true,
    host: true,
    proxy: { '/api': { target: apiTarget, changeOrigin: true } },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['src/test/setup.ts'],
    include: ['src/**/*.test.ts', 'src/**/*.test.tsx'],
  },
});
