// Browser acceptance suite (synthetic data only).
//
// Playwright starts a throwaway stack (backend/scripts/e2e_server.py):
// a fresh *_e2e PostgreSQL database, the synthetic seed, the fake AI
// provider and a file email sink, serving the built frontend.
//
//   npm run build && npm run e2e
//
// Environment: E2E_DATABASE_URL (required; name must end in _e2e),
// E2E_PYTHON (default "python"), E2E_PASSWORD (default below; synthetic).
import { defineConfig, devices } from "@playwright/test";
import path from "node:path";

const PORT = Number(process.env.E2E_PORT ?? 8765);
export const BASE_URL = `http://127.0.0.1:${PORT}`;
export const E2E_WORKDIR = path.resolve(import.meta.dirname, "e2e", ".run");
process.env.E2E_PASSWORD ??= "Synthetic-E2E-Pass-2026!";

export default defineConfig({
  testDir: "./e2e",
  outputDir: "./e2e/.results",
  fullyParallel: false,
  workers: 1,
  // No retries: the specs share one seeded database, and a retry would
  // hide a real failure (a flaky test must be fixed, not re-run).
  retries: 0,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  reporter: process.env.CI
    ? [["list"], ["junit", { outputFile: "reports/e2e.xml" }], ["html", { open: "never", outputFolder: "reports/e2e-html" }]]
    : [["list"]],
  use: {
    baseURL: BASE_URL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  // E2E_CONTROLS=1 runs e2e/controls instead, against a server with the
  // real-user controls switched on (npm run e2e:controls).
  // E2E_LIVE=1 as well runs e2e/live, in real-user mode. Build it with
  // VITE_DEMO_MODE=false, or the demonstration warning stays.
  projects: process.env.E2E_CONTROLS === "1" && process.env.E2E_LIVE === "1" ? [
    { name: "live", testDir: "./e2e/live", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } } },
  ] : process.env.E2E_CONTROLS === "1" ? [
    { name: "controls", testDir: "./e2e/controls", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } } },
  ] : [
    { name: "desktop", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } }, testIgnore: /responsive|controls|live/ },
    { name: "responsive", use: { ...devices["Desktop Chrome"] }, testMatch: /responsive/ },
  ],
  webServer: {
    command: `${process.env.E2E_PYTHON ?? "python"} ../backend/scripts/e2e_server.py`,
    url: `${BASE_URL}/health`,
    timeout: 300_000,
    reuseExistingServer: false,
    stdout: "pipe",
    stderr: "pipe",
    env: {
      E2E_PORT: String(PORT),
      E2E_WORKDIR,
      FRONTEND_DIST_DIR: path.resolve(import.meta.dirname, process.env.E2E_DIST ?? "dist"),
      E2E_PASSWORD: process.env.E2E_PASSWORD,
      E2E_DATABASE_URL: process.env.E2E_DATABASE_URL ?? "",
      E2E_CONTROLS: process.env.E2E_CONTROLS ?? "",
      E2E_LIVE: process.env.E2E_LIVE ?? "",
    },
  },
});
