import { expect, test } from "@playwright/test";
import { createMockProvider } from "../../src/features/industrial/mock/provider";

test("API brifingi ve haftalık tahmin eksik olduğunda tarayıcı sonuç üretmez", async ({ page }) => {
  const workspace = await createMockProvider().load();
  await page.route("**/api/v2/industrial/workspace", (route) =>
    route.fulfill({ json: { source: "api", workspace } }),
  );
  await page.goto("/industrial/briefing");
  await expect(page.getByRole("status").filter({ hasText: "stok brifingi sunmuyor" })).toBeVisible();
  await expect(page.getByRole("button", { name: /Alternatif tedarikçilerle/ })).toHaveCount(0);
  await page.goto("/industrial/inventory");
  const detail = page.locator(".ix-detail");
  await expect(detail).toContainText("Haftalık tüketim—");
  await expect(detail).toContainText("Günlük tüketim140 adet");
});

test("Mevcut fatura API verisi görünür, eksik veya yetkisiz sanayi API’sinde demo çalışmaz", async ({
  page,
}) => {
  const writes: string[] = [];
  await page.route("**/api/**", async (r) => {
    if (r.request().method() === "POST") writes.push(r.request().url());
    if (r.request().url().endsWith("/invoices"))
      return r.fulfill({
        json: [{ id: "actual-1", supplier: "Yetkili çalışma alanı", total: 12.65, currency: "TRY" }],
      });
    return r.fulfill({ status: 403, json: { detail: "forbidden" } });
  });
  await page.goto("/industrial/documents");
  await expect(page.getByText("Yetkili çalışma alanı", { exact: true })).toBeVisible();
  await expect(page.getByText("12,65 TRY")).toBeVisible();
  await expect(page.getByText("Bu çalışma alanına erişim yetkiniz yok.")).toBeVisible();
  await page.goto("/industrial/sourcing");
  await expect(page.getByText("API MODU", { exact: true })).toBeVisible();
  await expect(page.getByText("Demirtaş Makina", { exact: false })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Görüşmeleri onayla" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Jüri senaryosu/ })).toHaveCount(0);
  expect(writes).toEqual([]);
});
test("Başarısız yetki talebi faaliyet veya başarı üretmez, açık API sonucu gelir", async ({ page }) => {
  const fake = createMockProvider(),
    workspace = await fake.load();
  workspace.company.name = "Sözleşme test işletmesi";
  workspace.activity = [];
  let requests = 0,
    available = false;
  await page.route("**/api/v2/industrial/**", async (route) => {
    if (route.request().method() === "POST") {
      requests++;
      expect(route.request().postDataJSON()).toEqual({
        expectedRevision: workspace.revision,
        command: { type: "authorize", rfqId: workspace.rfq.id },
      });
      expect(route.request().headers()["idempotency-key"]).toBeTruthy();
      return route.fulfill({ status: 503, json: {} });
    }
    return route.fulfill({ json: { source: available ? "api" : "mock", workspace } });
  });
  await page.goto("/industrial/sourcing");
  await expect(page.getByText(/Backend yanıtı endüstriyel veri sözleşmesiyle/)).toBeVisible();
  available = true;
  await page.getByRole("button", { name: "Yenile", exact: true }).click();
  await expect(page.getByText("Sözleşme test işletmesi")).toBeVisible();
  await page.getByRole("button", { name: "Görüşmeleri onayla", exact: true }).click();
  await page.getByRole("button", { name: "Onayla ve görüşmeleri başlat" }).click();
  await expect(page.getByRole("alert")).toContainText("HTTP 503");
  await page.getByRole("button", { name: "Vazgeç" }).click();
  await expect(page.getByText("Henüz kaydedilmiş bir işlem yok.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Sonuca atla" })).toHaveCount(0);
  expect(requests).toBe(1);
});

test("API tarafından seçilen farklı tedarikçi, bağlantı hatası ve güncel faaliyet gösterilir", async ({
  page,
}) => {
  const fixture = createMockProvider();
  let w = await fixture.load();
  w = await fixture.execute({ type: "authorize", rfqId: w.rfq.id }, w.revision);
  w = await fixture.execute({ type: "demo-finish" }, w.revision);
  const alternative = w.quotes.find((q) => q.supplierId === "D")!;
  w.decision.recommendedId = alternative.id;
  w.erp.status = "error";
  w.erp.lastSync = null;
  w.reporting.priceFrom = "2026-01-01";
  w.reporting.priceTo = "2026-03-31";
  w.activity = [
    {
      id: "backend-event",
      time: "12:03",
      text: "Depo sayımı yetkili ekip tarafından tamamlandı.",
      kind: "done",
      screen: "inventory",
    },
  ];
  await page.route("**/api/v2/industrial/workspace", (route) =>
    route.fulfill({ json: { source: "api", workspace: w } }),
  );
  await page.goto("/industrial/offers");
  await expect(page.locator(".decision h2")).toHaveText("Trio Teknik Rulman");
  await expect(page.getByRole("complementary", { name: "Pusula asistan" })).toContainText(w.activity[0].text);
  await page
    .getByRole("navigation", { name: "Ana menü" })
    .getByRole("link", { name: "Veri bağlantıları" })
    .click();
  await expect(page.locator("main .ix-badge").filter({ hasText: "Bağlantı hatası" })).toBeVisible();
  await expect(page.locator("main")).toContainText("Son senkron bildirilmedi");
  await page.goto("/industrial/risk");
  await page.getByRole("button", { name: "Maliyet değişimleri" }).click();
  await expect(page.getByRole("columnheader", { name: "Ocak" })).toBeVisible();
  await expect(page.getByRole("columnheader", { name: "Mart" })).toBeVisible();
});
