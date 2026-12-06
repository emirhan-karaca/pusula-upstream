import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "./tests/delivery",
  timeout: 60_000,
  use: {
    ...devices["Desktop Chrome"],
    channel: process.env.PLAYWRIGHT_CHANNEL,
    baseURL: process.env.PUSULA_TEST_ORIGIN ?? "https://localhost:8443",
    ignoreHTTPSErrors: true,
    viewport: { width: 1440, height: 900 },
  },
});
