import { defineConfig, devices } from "@playwright/test"

/**
 * Browser end-to-end tests: the built SPA, the API, the Temporal worker and
 * the compose services (Keycloak, Postgres, Temporal) working together.
 *
 * `just test-e2e` starts the services, migrates and builds first. An API or
 * web server that is already running (`just dev`) is reused outside CI.
 */
const reuseExistingServer = !process.env.CI

export default defineConfig({
  testDir: "./e2e",
  outputDir: "./test-results",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: 0,
  // A refused one-time code waits up to 30 s for the next one.
  timeout: 90_000,
  expect: { timeout: 15_000 },
  reporter: process.env.CI
    ? [["github"], ["html", { open: "never" }]]
    : [["list"]],
  use: {
    baseURL: "http://127.0.0.1:5173",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [
    { name: "sign-in", testMatch: /auth\.setup\.ts/ },
    {
      name: "chromium",
      testMatch: /.*\.spec\.ts/,
      use: { ...devices["Desktop Chrome"] },
      dependencies: ["sign-in"],
    },
  ],
  webServer: [
    {
      name: "api",
      command: "uv run python -m osint_poi",
      cwd: "../backend",
      // Ready, not just alive: every backing service answers.
      url: "http://127.0.0.1:8000/health/ready",
      reuseExistingServer,
      timeout: 60_000,
    },
    {
      // No port to probe, so this always starts one; a second worker beside
      // `just dev` shares the task queue and takes turns on the audit relay.
      name: "worker",
      command: "uv run python -m osint_poi.orchestration",
      cwd: "../backend",
      wait: { stderr: /worker polling task queue/ },
      timeout: 60_000,
    },
    {
      name: "web",
      command:
        "pnpm exec vite preview --host 127.0.0.1 --port 5173 --strictPort",
      url: "http://127.0.0.1:5173/config.json",
      reuseExistingServer,
      timeout: 60_000,
    },
  ],
})
