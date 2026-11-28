import { defineConfig } from "@playwright/test";

// Runs against a live `orb serve` (real cocoon VMs). ORB_URL defaults to the local server;
// the token comes from $ORB_TOKEN or ~/.config/orb/token (see tests/fixtures.ts).
export default defineConfig({
  testDir: "./tests",
  fullyParallel: false,
  workers: 1,
  timeout: 180_000,
  expect: { timeout: 30_000 },
  retries: 0,
  reporter: [["list"]],
  use: {
    baseURL: process.env.ORB_URL ?? "http://127.0.0.1:8740",
    viewport: { width: 1440, height: 900 },
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
});
