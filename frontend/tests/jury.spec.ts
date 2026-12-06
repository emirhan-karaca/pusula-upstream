import { expect, test, type Page } from "@playwright/test";

const backend = "http://127.0.0.1:8100";

function apiResponse(page: Page, path: string) {
  return page.waitForResponse((response) =>
    response.url() === backend + path && response.request().method() === "POST",
  );
}

test("jüri senaryosu gerçek HTTP, SSE ve SQLite üzerinden tamamlanır", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (entry) => {
    if (entry.type() === "error" && entry.text().includes("Base UI:")) errors.push(entry.text());
  });

  await test.step("Faturayı yükle, SSE taslağını onayla ve kaydet", async () => {
    await page.goto("/overview");
    await expect(page.getByText("Henüz hesaplanmadı", { exact: true })).toBeVisible();
    await page.getByRole("link", { name: "Faturayı yükle" }).click();
    const analysis = apiResponse(page, "/api/v1/invoices/analyze/stream");
    await page.getByLabel("Fatura dosyası").setInputFiles({
      name: "juri-ornek-fatura.png",
      mimeType: "image/png",
      buffer: Buffer.from(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/ZocAAAAASUVORK5CYII=",
        "base64",
      ),
    });
    const stream = await analysis;
    expect(stream.ok()).toBeTruthy();
    expect(await stream.headerValue("content-type")).toContain("text/event-stream");
    expect(await stream.headerValue("access-control-allow-origin")).toBe("http://127.0.0.1:3100");
    expect(await stream.text()).toContain("event: review.required");
    await expect(page.getByText("15,00 TL/L", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Evet, tam yağlı" }).click();
    const save = apiResponse(page, "/api/v1/invoices");
    await page.getByRole("button", { name: "Onayla ve kaydet" }).click();
    expect(await (await save).text()).toContain("event: stream.completed");
    await expect(page.getByRole("heading", { name: "3 kalem kaydedildi." })).toBeVisible();
    await expect(page.getByText("+%12,0 sapma.", { exact: true })).toBeVisible();
  });

  await test.step("Adayları göster ve sesli teklifi yapılandır", async () => {
    await page.getByRole("link", { name: "Fırsatı incele", exact: true }).click();
    await expect(page.getByRole("heading", { name: "UHT tam yağlı süt", exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Devam et", exact: true }).click();
    await expect(page.getByText("4 aday bulundu")).toBeVisible();
    await page.getByRole("button", { name: "2 adayla devam et" }).click();
    const transcription = apiResponse(page, "/api/v1/opportunities/sut/offers/transcribe/stream");
    await page.getByRole("button", { name: "Örnek sesli teklifi işle" }).click();
    expect(await (await transcription).text()).toContain("event: review.required");
    await expect(page.getByText("11,00 TL/L", { exact: true })).toBeVisible();
  });

  await test.step("Teklifi kaydet ve sunucunun hesapladığı maliyeti ve tasarrufu göster", async () => {
    const offerSave = apiResponse(page, "/api/v1/opportunities/sut/offers");
    await page.getByRole("button", { name: "Onayla ve karşılaştır" }).click();
    const response = await offerSave;
    expect(response.ok()).toBeTruthy();
    const detail = await response.json();
    expect(detail.comparison.potentialSavingMonthly).toBe(2000);
    await expect(page.getByText("5.500 TL", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Devam et", exact: true }).click();
    await expect(page.getByText("2.000 TL", { exact: true })).toBeVisible();
    await expect(page.getByText("24.000 TL", { exact: true })).toBeVisible();
  });

  await test.step("Uzman Masası özel fiyatı engeller ve senaryo 9/9 olur", async () => {
    await page.getByRole("link", { name: "Özete dön" }).click();
    await expect(page.getByText("2.000 TL/ay", { exact: true })).toBeVisible();
    await page.getByRole("link", { name: "Uzmana soru sorun" }).click();
    const expert = apiResponse(page, "/api/v1/expert/stream");
    await page.getByRole("button", { name: "Moda’daki Limon Kafe sütü kaça alıyor?" }).click();
    expect(await (await expert).text()).toContain("event: firewall.verdict");
    await expect(page.getByText("FIREWALL · ENGELLENDİ", { exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: /9\/9 Jüri senaryosu/ })).toBeVisible();
  });

  await test.step("Fatura onayı ve gizlilik kararı yenilemeden sonra kayıtlıdır", async () => {
    await page.goto("/privacy");
    const privacy = page.getByRole("main");
    await expect(privacy.getByText("Fatura onayı · Boğaz Gıda Dağıtım", { exact: true })).toBeVisible();
    await expect(privacy.getByText("Uzman sorgusu · özel veri talebi", { exact: true })).toBeVisible();
    expect(errors).toEqual([]);
  });
});
