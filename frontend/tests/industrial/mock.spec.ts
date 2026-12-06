import { expect, test, type Page } from "@playwright/test";
import { scenario } from "../../src/features/industrial/mock/scenario";

const base = "/industrial/";
for (const source of ["fatura", "ses"] as const) {
  test(`İki alternatifli alım fırsatından onaylı ${source} kaydına`, async ({ page }) => {
    await page.goto(base + "briefing");
    const card = page.locator(".ix-opportunity");
    await expect(card).toContainText("daha uygun alım koşulları olabilir");
    await expect(card).not.toContainText(/%|36,80|39,80|Rota|Arven/);
    await page.getByRole("button", { name: "İki alternatifi incele" }).click();
    const approval = page.getByRole("dialog");
    await expect(approval.getByRole("listitem")).toHaveText(["Arven Mekatronik", "Rota Hareket Sistemleri"]);
    await approval.getByRole("button", { name: "İki firmayla görüşmeyi başlat" }).click();
    await page.getByRole("button", { name: "Sonuca atla" }).click();
    await expect(page.locator(".conversation-row")).toHaveCount(2);
    await page.getByRole("link", { name: "Normal arama · 30 aday" }).click();
    await expect(page.locator("main")).toContainText("30 tedarikçiden stok");
    await page.getByRole("link", { name: "Alım fırsatı · 2 firma" }).click();
    await page.locator(".conversation-row").filter({ hasText: "Rota Hareket Sistemleri" }).click();
    const declined = page.getByRole("dialog");
    await expect(declined).toContainText("Bu oranı paylaşamıyoruz.");
    await expect(declined.locator(".ix-message.buyer")).toHaveCount(2);
    await expect(declined.locator(".ix-message.buyer").filter({ hasText: "teslimat oranınızı" })).toHaveCount(1);
    await declined.getByRole("button", { name: "Kapat" }).click();
    await page.locator(".conversation-row").filter({ hasText: "Arven Mekatronik" }).click();
    const review = page.getByRole("dialog");
    await expect(review).toContainText("NDA");
    await review.getByRole("button", { name: "Görüşmeyi bana devret" }).click();
    await review.getByRole("button", { name: "Kapat" }).click();
    await page.getByRole("link", { name: "Gelen teklifi incele" }).click();
    await expect(page.getByRole("button", { name: /eksik bilgiyi iste/ })).toHaveCount(0);
    await page.getByRole("button", { name: "Rota Hareket Sistemleri teklifini seç" }).click();
    await page.getByRole("button", { name: "Onayla ve gönder" }).click();
    await page.getByRole("dialog").getByRole("link", { name: "İlk alımı kaydet" }).click();
    await page.getByRole("button", { name: `Örnek ${source} ile kaydet` }).click();
    const capture = page.getByRole("dialog");
    await expect(capture.getByRole("button", { name: "Alımı onayla ve tasarrufu hesapla" })).toBeDisabled();
    await capture.getByRole("checkbox", { name: "Alım bilgilerini kontrol ettim" }).check();
    await capture.getByRole("button", { name: "Alımı onayla ve tasarrufu hesapla" }).click();
    await expect(page.getByRole("heading", { name: "580,00 TL gerçekleşen tasarruf" })).toBeVisible();
    await page.reload();
    await expect(page.getByRole("button", { name: `Örnek ${source} ile kaydet` })).toHaveCount(0);
    await page.goto(base + "briefing");
    await expect(page.getByRole("heading", { name: "580,00 TL gerçekleşen tasarruf" })).toBeVisible();
  });
}

async function campaign(page: Page) {
  await page.goto(base + "sourcing");
  await page.getByRole("button", { name: "Görüşmeleri onayla", exact: true }).click();
  await page.getByRole("button", { name: "Onayla ve görüşmeleri başlat" }).click();
  await page.getByRole("button", { name: "Sonuca atla" }).click();
  await expect(page.getByRole("link", { name: "3 teklifi karşılaştır" })).toBeVisible();
}
test.beforeEach(async ({ page }) => {
  await page.route("**/api/**", () => {
    throw new Error("Sentetik senaryoda API isteği gönderildi.");
  });
});
test("Brifing, stok hesabı, takvim ve mobil navigasyon", async ({ page }, info) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/");
  await expect(page).toHaveURL(/industrial\/briefing$/);
  await expect(page.getByRole("heading", { name: /6 gün içinde tükenebilir/ })).toBeVisible();
  await expect(page.getByText("DEMO · SENTETİK", { exact: true })).toBeVisible();
  await page.screenshot({ path: info.outputPath("brifing-masaustu.png") });
  await page.getByRole("link", { name: "Analizi gör" }).click();
  const dl = page.locator(".ix-detail dl");
  await expect(dl).toContainText("840 adet");
  await expect(dl).toContainText("140 adet");
  await expect(dl).toContainText("700 adet · ~1 gün");
  await expect(dl).toContainText("1.820 adet");
  await expect(dl).toContainText("4.200 adet");
  await expect(dl).toContainText("11 Ara · 6 gün");
  await expect(page.getByRole("img", { name: "Haftalık tüketim" })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("link", { name: "← Malzemeler" }).click();
  await page.getByRole("link", { name: /Pnömatik silindir/ }).click();
  await expect(page.locator(".ix-detail h2")).toContainText("Pnömatik");
  await page.getByRole("navigation", { name: "Mobil menü" }).getByRole("link", { name: "Bugün" }).click();
  await expect(page.getByRole("heading", { name: /Günaydın/ })).toBeVisible();
  await expect(page.locator(".ix-page:visible")).toHaveCSS("opacity", "1");
  await page.screenshot({ path: info.outputPath("brifing-mobil.png") });
  for (const title of [
    "Teklif karşılaştır",
    "Firma rehberi",
    "Belgeler",
    "Riskler",
    "Veri bağlantıları",
    "Pusula asistan",
  ]) {
    await page.getByRole("button", { name: "Daha", exact: true }).click();
    await page
      .getByRole("dialog")
      .getByRole("link", { name: new RegExp(title) })
      .click();
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
  }
  expect(errors).toEqual([]);
});
test("Yetki, 30 görüşme, insan devri ve kaynak teklif", async ({ page }) => {
  await page.goto(base + "sourcing");
  await page.getByRole("button", { name: "Görüşmeleri onayla", exact: true }).click();
  await page.getByRole("button", { name: "Vazgeç" }).click();
  await expect(page.getByText("Sonuca atla")).toHaveCount(0);
  await campaign(page);
  await expect(page.getByText("24 / 30 tedarikçiden yanıt", { exact: true })).toBeVisible();
  await expect(page.locator(".ix-funnel b")).toHaveText(["30", "30", "24", "15", "11", "7", "4", "3"]);
  await page.locator(".conversation-row").filter({ hasText: "Modül Makine" }).click();
  await expect(page.getByRole("dialog")).toContainText("Yanıt gelmedi. Ek mesaj gönderilmedi.");
  await expect(page.getByRole("dialog").locator(".ix-message.buyer")).toHaveCount(1);
  await page.getByRole("dialog").getByRole("button", { name: "Kapat", exact: true }).click();
  await page.getByRole("button", { name: "Kararınız gerekli · 2", exact: true }).click();
  await page.locator(".conversation-row").filter({ hasText: "Arven Mekatronik" }).click();
  await expect(page.getByRole("dialog")).toContainText("NDA");
  await page.getByRole("button", { name: "Görüşmeyi bana devret" }).click();
  await expect(page.getByRole("dialog")).toContainText("Size devredildi");
  await page.getByRole("button", { name: "Kapat", exact: true }).click();
  await page
    .locator(".ix-rail .ix-inbox")
    .filter({ hasText: "Mihver Rulman" })
    .getByRole("link", { name: "İncele" })
    .click();
  await expect(page.getByRole("dialog")).toContainText("taahhüdü");
  await page.getByRole("button", { name: "Kapat", exact: true }).click();
  await page.locator(".ix-evidence-cards button").filter({ hasText: "Eksenel Endüstri" }).click();
  await expect(page.getByRole("dialog")).toContainText("Teyit bekliyor");
  await page.getByRole("button", { name: "Kapat", exact: true }).click();
  await page.locator(".ix-evidence-cards button").filter({ hasText: "Eksen Rulman" }).click();
  await expect(page.getByRole("dialog")).toContainText("8 Ara 2026");
});
test("Seçilen alternatifin onayı, kuruş hesabı ve beklenen giriş", async ({ page }, info) => {
  await campaign(page);
  await page.getByRole("link", { name: "3 teklifi karşılaştır" }).click();
  await page.getByRole("button", { name: "Maliyet odaklı", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Tercih için ek bilgi gerekiyor" })).toBeVisible();
  await page.getByRole("button", { name: /eksik bilgiyi iste/ }).click();
  await expect(page.getByRole("button", { name: "Ek bilgi istendi" })).toBeDisabled();
  await page.getByRole("button", { name: "Rota Hareket Sistemleri teklifini seç" }).click();
  const dialog = page.getByRole("dialog");
  for (const expected of [
    "Rota Hareket Sistemleri",
    "38,90 TL",
    "163.380,00 TL",
    "3.200,00 TL",
    "33.316,00 TL",
    "199.896,00 TL",
    "9 Ara 2026",
    "30 gün",
  ])
    await expect(dialog).toContainText(expected);
  await page.screenshot({ path: info.outputPath("siparis-onayi.png") });
  await page.getByRole("button", { name: "Taslak olarak bırak" }).click();
  await page.goto(base + "inventory?material=" + scenario.rfq.materialId);
  await expect(page.locator(".ix-detail dl")).toContainText("Beklenen girişYok");
  await page.goto(base + "offers");
  await page.getByRole("button", { name: "Mevcut taslağı incele" }).click();
  await page.getByRole("button", { name: "Onayla ve gönder" }).click();
  await expect(dialog.getByRole("heading", { name: "Sipariş onaylandı" })).toBeVisible();
  await expect(dialog).toContainText("Teslimat bekleniyor");
  await page.getByRole("link", { name: "Güncel stok tahmini" }).click();
  await expect(page.locator(".ix-detail dl")).toContainText("Mevcut stok840 adet");
  await expect(page.locator(".ix-detail dl")).toContainText("Beklenen giriş9 Ara · 4.200 adet");
  await page.goto(base + "expert");
  await expect(page.locator("main")).toContainText("Rota Hareket Sistemleri siparişi onaylandı.");
});
test("Belge farkı, sesli talep, risk incelemesi, tedarikçi ve ERP", async ({ page }) => {
  await page.goto(base + "documents");
  await page.getByRole("button", { name: "Belgeyi incele", exact: true }).click();
  await expect(page.getByText("Toplam · 274.680,00 TL + KDV")).toBeVisible();
  await expect(page.getByRole("button", { name: "Onayla ve kaydet" })).toBeDisabled();
  await page.getByRole("spinbutton", { name: "Miktar (m)", exact: true }).fill("1000");
  await expect(page.getByText("Toplam · 183.680,00 TL + KDV")).toBeVisible();
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "Onayla ve kaydet" }).click();
  await expect(page.getByText("Kullanıcı onayıyla kaydedildi", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "← Belge türleri" }).click();
  await page.getByRole("button", { name: "Sesli talebi incele" }).click();
  await page.getByRole("button", { name: "Örnek sesi çözümle" }).click();
  await expect(page.locator("blockquote")).toContainText("M18");
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "Onayla ve kaydet" }).click();
  await expect(page.getByText("Kullanıcı onayıyla kaydedildi", { exact: true })).toBeVisible();
  await page.goto(base + "risk");
  await expect(page.locator("main")).toContainText("6.000,00 TL");
  await page.getByRole("button", { name: "Mükerrer değil" }).click();
  await expect(page.locator(".ix-panel").filter({ hasText: "Mükerrer değil" })).toContainText("İncelendi");
  await page.goto(base + "suppliers");
  await page.getByRole("button", { name: "Forte Çelik Servis" }).click();
  await expect(page.locator("main h2")).toHaveText("Forte Çelik Servis");
  await page.goto(base + "erp");
  await page.getByRole("button", { name: "Örnek dosyayı incele" }).click();
  await page.getByRole("button", { name: "Örnek aktarımı simüle et" }).click();
  await page.goto(base + "expert");
  await expect(page.locator("main")).toContainText("Yeni kayıt yok.");
});

test("Dar ekranlarda dolu kampanya, teklif tablosu ve jüri sıfırlaması", async ({ page }, info) => {
  await campaign(page);
  await page.screenshot({ path: info.outputPath("tedarik-merkezi.png") });
  await page.getByRole("link", { name: "3 teklifi karşılaştır" }).click();
  for (const width of [1024, 820, 390]) {
    await page.setViewportSize({ width, height: 844 });
    await expect(page.getByRole("heading", { name: "En düşük fiyat, en iyi karar değildir." })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
  }
  await page.getByRole("button", { name: "Trio Teknik Rulman teklifini seç" }).click();
  await expect(page.getByRole("dialog")).toContainText("202.608,00 TL");
  await page.getByRole("button", { name: "Taslak olarak bırak" }).click();
  await page.getByRole("button", { name: /Jüri senaryosu/ }).click();
  await page.getByRole("button", { name: "Demoyu başa al" }).click();
  await expect(page.getByRole("heading", { name: /6 gün içinde tükenebilir/ })).toBeVisible();
  await page.goto(base + "offers");
  await expect(page.getByRole("heading", { name: "Henüz karşılaştırılacak teklif yok" })).toBeVisible();
});
