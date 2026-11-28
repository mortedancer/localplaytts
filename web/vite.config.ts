import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { execSync } from 'node:child_process';

const root = path.dirname(fileURLToPath(import.meta.url));

// pc-run-fixes-8: the build id the API reports in /health (git HEAD, short) — a mismatch shows
// «Приложение обновилось — перезагрузите страницу» in an open tab.
function buildId(): string {
  if (process.env.VITE_APP_BUILD) return process.env.VITE_APP_BUILD;
  try {
    return execSync('git rev-parse --short HEAD', { cwd: root, stdio: ['ignore', 'pipe', 'ignore'] }).toString().trim() || 'unknown';
  } catch {
    return 'unknown';
  }
}

const devPort = Number(process.env.LOCALPLAYTTS_DEV_PORT || 4100);
const previewPort = Number(process.env.LOCALPLAYTTS_WEB_PORT || 4174);
const apiPort = Number(process.env.LOCALPLAYTTS_API_PORT || process.env.LOCALPLAYTTS_PORT || 4120);
const apiTarget = process.env.LOCALPLAYTTS_API_URL || process.env.VITE_API_URL || `http://127.0.0.1:${apiPort}`;

export default defineConfig({
  plugins: [react()],
  define: { __APP_BUILD__: JSON.stringify(buildId()) },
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
