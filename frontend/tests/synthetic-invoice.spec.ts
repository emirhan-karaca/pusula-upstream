import { expect, test } from "@playwright/test";

test("synthetic visual analysis accepts the approved sample and waits for confirmation", async ({ page }) => {
  await page.goto("/overview");
  await page.getByRole("link", { name: "Sentetik faturayı aç" }).click();
  const analyze = page.getByRole("button", { name: "Sentetik faturayı analiz et" });
  await expect(analyze).toBeVisible();
  await expect(page.locator('input[type="file"]')).toHaveCount(0);

  const response = page.waitForResponse((result) =>
    result.url().endsWith("/api/v1/invoices/synthetic/analyze/stream") && result.request().method() === "POST",
  );
  await analyze.click();
  const request = await response;
  expect(request.request().postData()).toBeNull();
  const stream = await request.text();
  expect(stream).toContain("event: review.required");
  expect(stream).toContain("event: stream.completed");
  expect(stream).not.toMatch(/OCR|pre_authorize|maskelendi|12’li|UHT/);

  await expect(page.getByRole("heading", { name: "2 kalem okudum. Onayınıza hazır." })).toBeVisible();
  await expect(page.getByLabel("Ürün adı").nth(0)).toHaveValue("Cam bardak");
  await expect(page.getByLabel("Ürün adı").nth(1)).toHaveValue("Kahve");
  await expect(page.getByLabel("Vergi toplamı", { exact: true })).toHaveValue("81");
  await expect(page.getByLabel("Belgedeki genel toplam", { exact: true })).toHaveValue("486");

  const rail = page.getByRole("complementary");
  await expect(rail.getByText("Onaylı sentetik fatura görseli doğrulandı")).toBeVisible();
  await expect(rail.getByText("2 satır bulundu")).toBeVisible();
  await expect(rail.getByText("Kahve · g → 320,00 TL/kg")).toBeVisible();
  const beforeSave = await page.request.get("http://127.0.0.1:8100/api/v1/invoices");
  expect(await beforeSave.json()).toEqual([]);
  await page.getByRole("button", { name: "Onayla ve kaydet" }).click();
  await expect(page.getByRole("heading", { name: "2 kalem kaydedildi." })).toBeVisible();

  await page.getByRole("link", { name: "Uzman masasını aç" }).click();
  await expect(page.getByRole("heading", { name: "Fatura işlem günlüğü" })).toBeVisible();
  await expect(page.getByRole("main").getByText("2 satır bulundu")).toBeVisible();
  await expect(page.locator("textarea")).toHaveCount(0);
});
