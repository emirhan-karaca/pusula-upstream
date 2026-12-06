import { expect, test, type Page } from "@playwright/test";

async function syntheticInvoice(page: Page) {
  const content = await page.evaluate(() => {
    const canvas = document.createElement("canvas");
    canvas.width = 1000;
    canvas.height = 500;
    const context = canvas.getContext("2d")!;
    context.fillStyle = "white";
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.fillStyle = "black";
    context.font = "28px Arial";
    [
      "e-Arsiv Fatura",
      "Fatura No: ABC00001234",
      "VKN: 0101010101",
      "Meyve suyu    15    20,00 TL",
      "Ara toplam: 300,00 TL",
      "KDV: 54,00 TL",
      "Toplam: 354,00 TL",
    ].forEach((line, index) => context.fillText(line, 40, 55 + index * 53));
    return canvas.toDataURL("image/png").split(",")[1];
  });
  return { name: "sentetik-fatura.png", mimeType: "image/png", buffer: Buffer.from(content, "base64") };
}

test("live mode shows uploaded invoice draft, never the dairy demo", async ({ page }) => {
  const runtimeErrors: string[] = [];
  page.on("pageerror", (error) => runtimeErrors.push(error.message));
  page.on("console", (entry) => {
    if (entry.type() === "error" || entry.type() === "warning") {
      if (/Suspense|instant.shell|during prerendering|Base UI:/i.test(entry.text())) runtimeErrors.push(entry.text());
    }
  });
  await page.goto("/overview");
  await expect(page.getByRole("heading", { name: "İlk faturanızı ekleyin." })).toBeVisible();
  await page.getByRole("link", { name: "Faturayı yükle", exact: true }).click();
  await expect(page.getByText("Canlı bağlantı", { exact: false })).toBeVisible();
  await expect(page.getByRole("button", { name: "Örnek faturayı analiz et" })).toHaveCount(0);
  const response = page.waitForResponse((result) =>
    result.url().includes("/api/v1/invoices/analyze/stream") && result.request().method() === "POST",
  );
  const imagePath = process.env.MIHENK_INVOICE_IMAGE;
  await page.getByLabel("Fatura dosyası").setInputFiles(imagePath || await syntheticInvoice(page));
  const stream = await (await response).text();
  expect(stream).toContain("event: review.required");
  expect(stream).toContain("event: stream.completed");
  expect(stream).not.toMatch(/12’li koli|180,00 TL|UHT|tam yağlı|0101010101/);
  await expect(page.getByRole("heading", { name: /1 kalem okudum/ })).toBeVisible();
  await expect(page.getByLabel("Ürün adı", { exact: true })).toHaveValue("Meyve suyu");
  await expect(page.getByLabel("Miktar", { exact: true })).toHaveValue("15");
  await expect(page.getByLabel("Birim fiyat", { exact: true })).toHaveValue("20");
  await expect(page.getByLabel("Belgedeki genel toplam", { exact: true })).toHaveValue("354");
  const unit = page.getByRole("combobox", { name: "Satın alma birimi", exact: true });
  await expect(unit).toHaveValue("");
  await expect(page.getByText("Satın alma birimi okunamadı. Birim seçin.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Onayla ve kaydet" })).toBeDisabled();
  await expect(page.getByText("12’li süt", { exact: false })).toHaveCount(0);
  await expect(page.getByRole("complementary").getByText("1 satır bulundu", { exact: true })).toBeVisible();

  if (!imagePath) {
    await unit.selectOption("adet");
    await page.getByRole("button", { name: "Onayla ve kaydet" }).click();
    await expect(page.getByRole("heading", { name: "1 kalem kaydedildi." })).toBeVisible();
    await page.getByRole("link", { name: "Satın alma geçmişine git" }).click();
    await expect(page.getByText("Meyve suyu", { exact: true })).toBeVisible();
    await page.goto("/industrial/documents");
    await expect(page.getByRole("heading", { name: "Onaylı faturalar" })).toBeVisible();
    await expect(page.getByText("354,00 TRY", { exact: true })).toBeVisible();
    await expect(page.getByText("Bu iş akışı için backend bağlantısı henüz hazır değil.")).toBeVisible();
    const isolated = await page.context().browser()!.newContext();
    try {
      const other = await isolated.newPage();
      await other.goto(new URL("/industrial/documents", page.url()).href);
      await expect(other.getByText("Bu çalışma alanında onaylı fatura yok.")).toBeVisible();
      await expect(other.getByText("354,00 TRY", { exact: true })).toHaveCount(0);
    } finally {
      await isolated.close();
    }
    await page.goto("/privacy");
    await expect(page.getByRole("main").getByText("Fatura onayı", { exact: true })).toBeVisible();
    await expect(page.getByText("FIREWALL SİMÜLATÖRÜ")).toHaveCount(0);
    await page.goto("/capture?type=invoice");
    await page.getByLabel("Fatura dosyası").setInputFiles({
      name: "okunamayan.png", mimeType: "image/png", buffer: Buffer.from("not a PNG"),
    });
    await expect(page.getByRole("main").getByRole("alert")).toContainText("görsel türüyle eşleşmiyor");
    await expect(page.getByRole("complementary").getByText(/görsel türüyle eşleşmiyor/)).toBeVisible();
    await expect(page.getByText("Onayla ve kaydet")).toHaveCount(0);
  }
  expect(runtimeErrors).toEqual([]);
});
