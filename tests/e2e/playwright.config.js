import { defineConfig, devices } from '@playwright/test';

export default defineConfig({
  testDir: '.',
  timeout: 60_000,
  globalTimeout: 120_000,
  retries: 1,
  reporter: 'list',
  expect: { timeout: 10_000 },
  use: {
    baseURL: process.env.BASE_URL || 'http://localhost:8080',
    actionTimeout: 10_000,
    screenshot: 'only-on-failure',
    // No traces: they would upload the test user's token as a public artifact.
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
});
