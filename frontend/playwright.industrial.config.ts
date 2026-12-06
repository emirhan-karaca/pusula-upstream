import { defineConfig, devices } from "@playwright/test";

const targets = [
  { name: "mock", port: 3210 },
  { name: "api", port: 3211 },
] as const;
export default defineConfig({
  testDir: "./tests/industrial",
  timeout: 45_000,
  expect: { timeout: 10_000 },
  workers: 2,
  use: {
    ...devices["Desktop Chrome"],
    channel: process.env.PLAYWRIGHT_CHANNEL,
    viewport: { width: 1440, height: 960 },
    trace: "retain-on-failure",
  },
  projects: targets.map(({ name, port }) => ({
    name,
    testMatch: name + ".spec.ts",
    use: { baseURL: "http://127.0.0.1:" + port },
  })),
  webServer: targets.map(({ name, port }) => ({
    command: "npm run start -- --hostname 127.0.0.1 --port " + port,
    url: "http://127.0.0.1:" + port + "/industrial/briefing",
    env: { INDUSTRIAL_DATA_MODE: name },
    reuseExistingServer: false,
    timeout: 60_000,
  })),
});
