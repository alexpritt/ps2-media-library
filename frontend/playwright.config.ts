import { defineConfig } from '@playwright/test';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const backendDir = path.resolve(__dirname, '../backend');
const venvPython = path.resolve(__dirname, '../.venv/Scripts/python.exe');
const testDbPath = path.resolve(__dirname, '.playwright-test-media.db');

export default defineConfig({
  testDir: './e2e',
  timeout: 30_000,
  expect: { timeout: 10_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: 'list',
  use: {
    baseURL: 'http://127.0.0.1:4173',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  webServer: [
    {
      // Isolated backend instance against a throwaway SQLite file, with the
      // live pricing auto-refresh scheduler disabled so tests stay deterministic.
      command: `"${venvPython}" -m uvicorn main:app --host 127.0.0.1 --port 8000`,
      cwd: backendDir,
      port: 8000,
      reuseExistingServer: !process.env.CI,
      timeout: 30_000,
      env: {
        DATABASE_PATH: testDbPath,
        ADMIN_PASSWORD: 'test-admin-password',
        ENABLE_PRICE_AUTO_REFRESH: 'false',
      },
    },
    {
      // Frontend dev server pointed explicitly at the isolated test backend
      // above (NOT the production Fly API, which is the default proxy target).
      command: 'npm run dev -- --host 127.0.0.1 --port 4173',
      cwd: __dirname,
      port: 4173,
      reuseExistingServer: !process.env.CI,
      timeout: 30_000,
      env: {
        VITE_API_PROXY_TARGET: 'http://127.0.0.1:8000',
      },
    },
  ],
});
