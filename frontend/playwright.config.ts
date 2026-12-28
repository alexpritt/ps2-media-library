import { defineConfig } from '@playwright/test';
import { mkdtempSync, rmSync, rmdirSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const backendDir = path.resolve(__dirname, '..', 'backend');
const venvPython = process.platform === 'win32'
  ? path.resolve(__dirname, '..', '.venv', 'Scripts', 'python.exe')
  : path.resolve(__dirname, '..', '.venv', 'bin', 'python');
const testDir = mkdtempSync(path.join(os.tmpdir(), 'ps2-media-library-e2e-'));
const testDbPath = path.join(testDir, 'media.db');
const backendPort = 18765;
const frontendPort = 14765;

// Config is also loaded in workers; each process cleans up only its own directory.
process.on('exit', () => {
  for (const suffix of ['', '-journal', '-wal', '-shm']) {
    rmSync(`${testDbPath}${suffix}`, { force: true });
  }
  rmdirSync(testDir);
});

export default defineConfig({
  testDir: './e2e',
  outputDir: path.join(__dirname, 'test-results', path.basename(testDir)),
  timeout: 30_000,
  expect: { timeout: 10_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: 'list',
  projects: [
    { name: 'chromium', use: { browserName: 'chromium' } },
    { name: 'firefox', use: { browserName: 'firefox' } },
  ],
  use: {
    baseURL: `http://127.0.0.1:${frontendPort}`,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  webServer: [
    {
      command: `"${venvPython}" -m uvicorn main:app --host 127.0.0.1 --port ${backendPort}`,
      cwd: backendDir,
      port: backendPort,
      reuseExistingServer: false,
      timeout: 30_000,
      env: {
        DATABASE_PATH: testDbPath,
        ADMIN_PASSWORD: 'test-admin-password',
        ENABLE_PRICE_AUTO_REFRESH: 'false',
      },
    },
    {
      command: `npm run dev -- --host 127.0.0.1 --port ${frontendPort} --strictPort`,
      cwd: __dirname,
      port: frontendPort,
      reuseExistingServer: false,
      timeout: 30_000,
      env: {
        VITE_API_BASE_URL: '',
        VITE_API_PROXY_TARGET: `http://127.0.0.1:${backendPort}`,
      },
    },
  ],
});
