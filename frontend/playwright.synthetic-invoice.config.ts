import { defineConfig } from "@playwright/test";

import invoiceConfig from "./playwright.invoice.config";

const [backend, frontend] = Array.isArray(invoiceConfig.webServer) ? invoiceConfig.webServer : [];

export default defineConfig({
  ...invoiceConfig,
  testMatch: "synthetic-invoice.spec.ts",
  webServer: [
    {
      ...backend!,
      command: "uv run --offline --locked --no-sync python -m uvicorn --app-dir tests local_invoice_app:create_synthetic_invoice_test_app --factory --host 127.0.0.1 --port 8100",
    },
    frontend!,
  ],
});
