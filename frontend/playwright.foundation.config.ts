import { defineConfig, devices } from "@playwright/test";

const database = process.env.PUSULA_PLAYWRIGHT_DATABASE;
if (!database || !/^pusula_test_[a-f0-9]{16}$/.test(database))
  throw new Error("Run npm run test:foundation to use a disposable test database.");
const frontend = "http://127.0.0.1:3212";
const api = "http://127.0.0.1:8212";

export default defineConfig({
  testDir: "./tests/foundation",
  timeout: 45_000,
  workers: 1,
  use: {
    ...devices["Desktop Chrome"],
    channel: process.env.PLAYWRIGHT_CHANNEL,
    baseURL: frontend,
    trace: "off",
  },
  webServer: [
    {
      command:
        "uv run --offline --locked --no-sync python -m app.industrial.local serve --port 8212 --database " +
        database,
      cwd: "../backend",
      url: api + "/health",
      reuseExistingServer: false,
    },
    {
      command: "npm run start -- --hostname 127.0.0.1 --port 3212",
      env: { INDUSTRIAL_DATA_MODE: "api", INDUSTRIAL_API_BASE_URL: api },
      url: frontend + "/industrial/briefing",
      reuseExistingServer: false,
    },
  ],
});
