import { expect, test } from "@playwright/test";

const api = "/api/v2/industrial";

test("Canlı oturum ve demo, aynı kurulumda birbirinden ayrılır", async ({ page, baseURL }) => {
  const password = process.env.PUSULA_TEST_PASSWORD;
  if (!password || !baseURL) throw new Error("PUSULA_TEST_PASSWORD and base URL are required");

  await page.goto("/");
  await expect(page.getByRole("button", { name: "Demo sürüme geç" })).toBeVisible();
  await page.getByLabel("Kullanıcı adı").fill("delivery-planner");
  await page.getByLabel("Parola").fill(password);
  await page.getByRole("button", { name: "Oturum aç" }).click();
  await expect(page.getByText("Pusula Test Atölyesi", { exact: true })).toBeVisible();
  const before = await page.request.get(api + "/workspace");
  expect(before.ok()).toBeTruthy();
  const snapshot = await before.json();

  const unexpected: string[] = [];
  page.on("request", (request) => {
    const { origin, pathname } = new URL(request.url());
    if (origin !== baseURL || pathname.startsWith("/api/")) unexpected.push(request.url());
  });
  await page.getByRole("button", { name: "Demo sürüme geç" }).click();
  await expect(page.getByRole("button", { name: "Canlı sürüme geç" })).toBeVisible();
  await expect(page.getByText("Pusula Test Atölyesi", { exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: /Jüri senaryosu/ }).click();
  await page.getByRole("button", { name: "Demoyu başa al" }).click();
  await page.getByRole("button", { name: "İki alternatifi incele" }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  expect(unexpected).toEqual([]);

  expect((await page.request.get(api + "/workspace")).status()).toBe(403);
  for (const path of ["/mail/poll", "/model-review", "/commands"]) {
    const forbidden = await page.request.post(api + path, { headers: { Origin: baseURL }, data: {} });
    expect(forbidden.status()).toBe(403);
  }

  await page.getByRole("button", { name: "Kapat", exact: true }).last().click();
  await page.getByRole("button", { name: "Canlı sürüme geç" }).click();
  await expect(page.getByText("Pusula Test Atölyesi", { exact: true })).toBeVisible();
  const after = await page.request.get(api + "/workspace");
  expect(after.ok()).toBeTruthy();
  const restored = await after.json();
  expect(restored.workspace.foundation).toEqual(snapshot.workspace.foundation);
  expect(restored.workspace.rfq).toEqual(snapshot.workspace.rfq);
  expect(restored.workspace.purchases).toEqual(snapshot.workspace.purchases);
});
