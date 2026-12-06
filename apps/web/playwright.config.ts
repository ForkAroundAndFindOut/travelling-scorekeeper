import { defineConfig, devices } from '@playwright/test';
import { fileURLToPath } from 'node:url';

const repo = fileURLToPath(new URL('../..', import.meta.url));
const local = process.env.SCOREKEEPER_TEST_BASE_URL || 'http://127.0.0.1:48173';
const backend = 'http://127.0.0.1:48100';

export default defineConfig({
  testDir: './tests/e2e',
  use: {
    baseURL: local,
    trace: process.env.SCOREKEEPER_M4_SESSION_FILE ? 'off' : 'retain-on-failure',
    screenshot: 'only-on-failure',
    channel: process.env.PLAYWRIGHT_CHANNEL || 'chrome',
  },
  projects: [
    { name: 'desktop', use: { viewport: { width: 1440, height: 900 } } },
    { name: 'mobile', use: { ...devices['Pixel 7'] } },
  ],
  webServer: process.env.SCOREKEEPER_TEST_BASE_URL ? undefined : [
    {
      command: `"${process.env.SCOREKEEPER_PYTHON || 'python'}" -m uvicorn backend.platform.app:app --host 127.0.0.1 --port 48100 --no-access-log`,
      cwd: repo,
      env: { SCOREKEEPER_MODE: 'fixture', SCOREKEEPER_TOKEN: '', DATABASE_URL: '' },
      url: `${backend}/readyz`,
      reuseExistingServer: false,
    },
    { command: 'npm run build && npm run preview -- --port 48173 --strictPort',
      env: { SCOREKEEPER_API_TARGET: backend }, url: local, reuseExistingServer: false },
  ],
});
