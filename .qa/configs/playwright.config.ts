// Playwright configuration for E2E and accessibility tests.
//
// Run from the repository root (or via the frontend npm scripts):
//   npm --prefix frontend run test:e2e
//   npm --prefix frontend run test:a11y
//
// The web server uses `vite preview` against the production build in
// frontend/dist, so tests run against the same static output that ships.
// Both suites mock the jobs API with `page.route`; no live backend is needed.
//
// Kept as a plain object so it loads from `.qa/configs/` without depending on
// module resolution from `frontend/node_modules`.

const REPO_ROOT = "../..";

export default {
  outputDir: "../reports/playwright",
  timeout: 30_000,
  expect: { timeout: 5_000 },
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  workers: process.env.CI ? 2 : undefined,
  reporter: process.env.CI
    ? [
        ["line"],
        ["html", { outputFolder: "../reports/playwright-html", open: "never" }],
      ]
    : [["list"], ["html", { outputFolder: "../reports/playwright-html", open: "never" }]],
  use: {
    baseURL: "http://127.0.0.1:4173",
    browserName: "chromium",
    headless: true,
    locale: "en-US",
    timezoneId: "UTC",
    viewport: { width: 1280, height: 900 },
    reducedMotion: "reduce",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "off",
  },
  webServer: {
    command: "npm --prefix frontend run preview -- --host 127.0.0.1 --port 4173 --strictPort",
    cwd: REPO_ROOT,
    url: "http://127.0.0.1:4173",
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
  },
  projects: [
    {
      name: "e2e",
      testDir: "../../frontend/client/src/test/e2e",
      testMatch: "**/*.e2e.ts",
    },
    {
      name: "a11y",
      testDir: "../../frontend/client/src/test/a11y",
      testMatch: "**/*.a11y.ts",
    },
  ],
};
