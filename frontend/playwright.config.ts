import { defineConfig, devices } from "@playwright/test";

const ui = "http://127.0.0.1:3100";
const api = "http://127.0.0.1:8100";

export default defineConfig({
  testDir: "./tests",
  testMatch: "jury.spec.ts",
  timeout: 90_000,
  expect: { timeout: 20_000 },
  workers: 1,
  use: {
    ...devices["Desktop Chrome"],
    baseURL: ui,
    channel: process.env.PLAYWRIGHT_CHANNEL,
    trace: "retain-on-failure",
  },
  webServer: [
    {
      command: "uv run --offline --locked --no-sync uvicorn app.main:app --host 127.0.0.1 --port 8100",
      cwd: "../backend",
      url: api + "/health",
      env: {
        DATABASE_URL: "sqlite:///:memory:",
        MODEL_PROVIDER: "fake",
        OPENROUTER_API_KEY: "",
        FAKE_STEP_DELAY_MS: "150",
        CORS_ORIGINS: JSON.stringify([ui]),
      },
    },
    {
      command: "npm run dev -- --hostname 127.0.0.1 --port 3100",
      url: ui,
      stdout: "pipe",
      timeout: 120_000,
      env: {
        INDUSTRIAL_DATA_MODE: "api",
        NEXT_PUBLIC_USE_MOCK_API: "false",
        NEXT_PUBLIC_API_BASE_URL: api,
      },
    },
  ],
});
