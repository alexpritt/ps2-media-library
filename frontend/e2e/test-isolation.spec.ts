import { test, expect } from '@playwright/test';
import { spawn } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

test('browser tests refuse to reuse an active backend', async ({}, testInfo) => {
  const frontendDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
  const cli = path.join(frontendDir, 'node_modules', 'playwright', 'cli.js');
  const child = spawn(process.execPath, [
    cli,
    'test',
    '--grep', '^boot remains usable when the backend is unavailable$',
    '--output', testInfo.outputPath('nested-results'),
  ], { cwd: frontendDir, stdio: ['ignore', 'pipe', 'pipe'] });

  let output = '';
  child.stdout.on('data', chunk => { output += chunk.toString(); });
  child.stderr.on('data', chunk => { output += chunk.toString(); });
  const exitCode = await new Promise<number | null>((resolve, reject) => {
    child.on('error', reject);
    child.on('close', resolve);
  });

  expect(exitCode).not.toBe(0);
  expect(output).toContain('18765');
  expect(output).toContain('is already used');
});
