import { defineConfig } from '@playwright/test';
import path from 'node:path';

const python = process.env.RESEARCH_PYTHON || (process.platform === 'win32' ? path.join(process.env.LOCALAPPDATA!, 'venvs/research-gap-discovery/Scripts/python.exe') : 'python');
export default defineConfig({
  testDir: './e2e', workers: 1, timeout: 45000,
  globalTeardown: './e2e/teardown.ts',
  use: { baseURL: 'http://127.0.0.1:8766', channel: 'chrome', headless: true, viewport: { width: 1440, height: 1000 }, trace: 'retain-on-failure' },
  webServer: { command: `"${python}" tests/dashboard_browser_server.py`, cwd: '..', url: 'http://127.0.0.1:8766/api/session', timeout: 20000, reuseExistingServer: false },
});
