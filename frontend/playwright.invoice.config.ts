import { defineConfig } from "@playwright/test";

import demoConfig from "./playwright.config";

const [, frontend] = Array.isArray(demoConfig.webServer) ? demoConfig.webServer : [];

export default defineConfig({
  ...demoConfig,
  testMatch: "live-invoice.spec.ts",
  use: { ...demoConfig.use, trace: "off", viewport: { width: 1500, height: 900 } },
  webServer: [
    {
      command: "uv run --offline --locked --no-sync python -m uvicorn --app-dir tests local_invoice_app:create_invoice_test_app --factory --host 127.0.0.1 --port 8100",
      cwd: "../backend",
      url: "http://127.0.0.1:8100/health",
      env: {
        MODEL_PROVIDER: "fake",
        OPENROUTER_API_KEY: "",
      },
    },
    frontend!,
  ],
});
