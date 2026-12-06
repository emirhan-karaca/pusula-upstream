import { readFileSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { join } from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { supplierDisplayName } from "../../src/features/industrial/supplier-display";

test("Tek kaynağa bağlı model gözlemi ve inceleme durumu", async ({ page }) => {
  await page.route("**/campaigns/*/outreach", route => route.fulfill({ json: [{
    id: "test-conversation", supplier_id: "A", name: "Sentetik kaynak testi", revision: 2,
    status: "human_review_required", round: 1, quotes: [], review: null,
    messages: [{ id: "source-1", sender: "supplier", body: 'Sentetik teklifimiz. {"code":"MK-1042","offered":"6365","stock":"6365","unitPrice":"163.65","currency":"TRY","delivery":"2026-12-09","paymentDays":"30","technical":"unconfirmed"}', created_at: "2026-12-01T10:00:00Z",
      delivery_status: "acknowledged", mime: "audio/wav", transcript: "Vade altmış gün.",
      model_analysis: { origin: "offline_test", status: "review", model: "meta/muse-voice-transcribe-1.0",
        action: "request_missing_information", missingField: "quantity",
        fields: { paymentDays: 60 }, missing: ["quantity"], finance: "incomplete" } }],
  }] }));
  await page.goto("/industrial/offers");
  await signIn(page, "atlas", "PUSULA_DEMO_B_PASSWORD");
  await page.locator("summary").filter({ hasText: "Sentetik kaynak testi" }).click();
  const observation = page.locator("#msg-source-1");
  await expect(observation).toContainText("6.365 adet hazır · 163,65 TL/adet · teslim 9 Aralık 2026 · 30 gün vade");
  await expect(observation).not.toContainText("Sentetik teklifimiz");
  await expect(observation).not.toContainText('"unitPrice"');
  await expect(observation.getByText(/Teklif ayrıntıları/)).toBeVisible();
  await expect(observation).toContainText("Çevrimdışı model testi");
  await expect(observation).toContainText("Model transkripti · Vade altmış gün.");
  await expect(observation).toContainText("Ödeme vadesi (gün) · 60");
  await expect(observation).toContainText("Bilinmiyor · Miktar");
  await expect(observation).toContainText("Miktar bilgisini teyit eder misiniz?");
  await expect(observation.locator("audio")).toHaveAttribute("src", /media\/source-1$/);
});

const env = readFileSync("../backend/.env.industrial", "utf8");
function password(key: string) {
  const value = env
    .split(/\r?\n/)
    .find((line) => line.startsWith(key + "="))
    ?.split("=")
    .slice(1)
    .join("=");
  if (!value) throw new Error("Missing local synthetic credential");
  return value;
}

async function signIn(page: Page, username: string, key: string) {
  const form = page.getByRole("form", { name: "Endüstriyel oturum" });
  await expect(form).toBeVisible();
  await form.getByLabel("Kullanıcı adı").fill(username);
  await form.getByLabel("Parola").fill(password(key));
  await form.getByRole("button", { name: "Oturum aç", exact: true }).click();
  await expect(form).not.toBeVisible();
}

async function captureFidelity(page: Page, name: string) {
  const dir = process.env.PUSULA_FIDELITY_SCREENSHOTS;
  if (!dir) return;
  for (const [width, height] of [[1440, 900], [1920, 1080]]) {
    await page.setViewportSize({ width, height });
    await page.evaluate(() => document.fonts.ready);
    await page.screenshot({ path: join(dir, name + "-" + width + ".png"), animations: "disabled" });
  }
}

test("PostgreSQL brifingi, tahmin grafiği ve işletme değişimi", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("/industrial/briefing");
  await signIn(page, "demirtas", "PUSULA_DEMO_A_PASSWORD");
  await expect(
    page
      .getByText("Satın alma sürecini bugün başlatın ve daha kısa termin arayın.", { exact: false })
      .first(),
  ).toBeVisible();
  await expect(page.getByText("API MODU", { exact: true })).toBeVisible();
  await expect(page.getByText("DEMO · SENTETİK", { exact: true })).toHaveCount(0);
  await page.getByRole("link", { name: "Analizi gör", exact: true }).click();
  const stock = page.locator(".ix-detail dl");
  for (const value of [
    "840 adet",
    "140 adet",
    "11 Ara · 6 gün",
    "700 adet · ~1 gün",
    "1.820 adet",
    "4.100 adet",
  ])
    await expect(stock).toContainText(value);
  await expect(
    page
      .getByRole("img", { name: /beklenen stok ve belirsizlik/ })
      .locator(".recharts-bar-rectangle")
      .first(),
  ).toBeVisible();
  await page.getByRole("link", { name: "Örnek kampanyayı incele" }).click();
  await expect(page.locator(".ix-content")).toContainText("4.200 adet");
  await expect(page.locator(".ix-content")).toContainText("30 adaylı örnek kampanya");
  await expect(page.locator(".ix-content")).toContainText("Stok hesabı 4.100 adet öneriyor");
  await expect(page.getByRole("button", { name: "Görüşmeleri onayla" })).toHaveCount(0);
  await page.getByRole("button", { name: "Çıkış", exact: true }).click();
  await signIn(page, "atlas", "PUSULA_DEMO_B_PASSWORD");
  await page
    .getByRole("navigation", { name: "Ana menü" })
    .getByRole("link", { name: "Belgeler" })
    .click();
  await expect(page.locator(".ix-content")).toContainText("atlas-receipt");
  await expect(page.getByText("Demirtaş Makina San. A.Ş.", { exact: true })).toHaveCount(0);
  await expect(page.getByText(/FTR-2026-2291/)).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("ERP senkronizasyonu gerçek durumu ve Excel/CSV doğrulama sonucunu gösterir", async ({ page }) => {
  await page.goto("/industrial/erp");
  await signIn(page, "demirtas", "PUSULA_DEMO_A_PASSWORD");
  const refresh = page.waitForResponse((response) => response.url().endsWith("/api/v2/industrial/commands"));
  await page.getByRole("button", { name: "Senkronizasyonu yenile" }).click();
  expect((await refresh).status()).toBe(200);
  await expect(page.locator("main")).toContainText("0 değişen kayıt");
  await page.getByLabel("ERP veri dosyası").setInputFiles({
    name: "gecersiz.csv",
    mimeType: "text/csv",
    buffer: Buffer.from("type,id,as_of,on_hand\nstock,rul,2026-12-05,-1\n"),
  });
  await page.getByRole("button", { name: "Dosyayı içe aktar" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "ERP verisi doğrulanamadı" })).toBeVisible();
  await expect(page.getByText(/Satır 2 · on_hand/)).toBeVisible();
  await page.getByLabel("ERP veri dosyası").setInputFiles({
    name: "stok.csv",
    mimeType: "text/csv",
    buffer: Buffer.from("type,id,as_of,on_hand\nstock,rul,2026-12-05,840\n"),
  });
  await page.getByRole("button", { name: "Dosyayı içe aktar" }).click();
  await expect(page.locator(".ix-panel").filter({ hasText: "VERİ KAYNAKLARI" })).toContainText(
    "0 değişen kayıt",
  );
  await expect(page.getByText(/Satır 2 · on_hand/)).toHaveCount(0);
});

test("Sentetik kampanya onayı, duraklatma ve kalıcı faaliyet akışı", async ({ page }) => {
  await page.goto("/industrial/sourcing");
  await signIn(page, "demirtas", "PUSULA_DEMO_A_PASSWORD");
  await page.getByRole("button", { name: "Sentetik incelemeyi onayla" }).click();
  await page.getByRole("button", { name: "Görevi başlat" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Başlat", exact: true }).click();
  await page.getByRole("button", { name: "Duraklat", exact: true }).click();
  await expect(page.getByRole("button", { name: "Devam ettir" })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("button", { name: "Devam ettir" })).toBeVisible();
  await page.getByRole("button", { name: "Kampanyayı iptal et" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Onayla", exact: true }).click();
  await expect(page.locator(".ix-content")).toContainText("İptal edildi");
  await page.getByRole("complementary", { name: "Pusula asistan" }).getByRole("link", { name: /Pusula asistan/ }).click();
  await expect(page.locator(".ix-content")).toContainText("Kampanya iptal edildi.");
});

test("Onaylı sentetik iletişim, kalıcı teklif kanıtı ve insan devri", async ({ page, context }) => {
  test.setTimeout(90_000);
  function operator(stage: "discovery"|"outreach"){
    execFileSync("uv",["run","--offline","--locked","--no-sync","python","-m","tests.outreach_browser_operator",stage],
      {cwd:"../backend",stdio:"ignore",timeout:22_000});
  }
  await page.goto("/industrial/sourcing");
  await signIn(page,"atlas","PUSULA_DEMO_B_PASSWORD");
  const main = page.locator("main");
  await main.getByRole("button",{name:"Alternatif tedarikçileri belirle"}).click();
  await expect(page.getByRole("dialog")).toContainText("Görüşmeler için keşif tamamlandıktan sonra ayrı onay istenir.");
  await captureFidelity(page, "yetkilendirme");
  await page.getByRole("dialog").getByRole("button",{name:"Keşfi onayla ve başlat"}).click();
  await expect(main).toContainText("Tedarikçi keşfi sürüyor");
  operator("discovery");
  await expect(main.getByRole("button",{name:"Görüşme kapsamını onayla"})).toBeVisible();
  await main.getByRole("button",{name:"Görüşme kapsamını onayla"}).click();
  await page.getByRole("dialog").getByRole("button", { name: "Seçimi temizle" }).click();
  const candidates=await (await page.request.get("http://127.0.0.1:8212/api/v2/industrial/campaigns/ATLAS-RFQ-01/discovery")).json() as
    {supplier_id:string;evidence:{name:string}}[];
  const name=(id:string)=>supplierDisplayName(candidates.find(c=>c.supplier_id===id)!.evidence.name);
  for(const id of ["A","s12"])await page.getByRole("checkbox",{name:name(id),exact:true}).check();
  await page.getByRole("dialog").getByRole("button",{name:"İletişimi onayla ve başlat"}).click();
  await expect(page.locator("main")).toContainText("İlk mesaj bekliyor");
  await captureFidelity(page, "gorusmeler-basladi");
  await page.close();
  operator("outreach");
  const reopened=await context.newPage();
  await reopened.goto("/industrial/sourcing");
  await expect(reopened.locator("main").getByRole("heading",{name:"2 / 2 tedarikçiden yanıt"})).toBeVisible();
  await expect(reopened.getByLabel("Kampanya aşamaları")).toContainText("Stok teyit edildi");
  await captureFidelity(reopened, "gorusmeler-tamamlandi");
  await reopened.getByRole("button",{name:/Kararınız gerekli ·/}).click();
  await expect(reopened.locator("main").getByRole("button",{name:new RegExp(name("s12"))})).toBeVisible();
  await reopened.goto("/industrial/offers");
  const offer=reopened.locator("details").filter({has:reopened.locator("summary").filter({hasText:name("A")})}).first();
  await offer.locator("summary").first().click();
  await offer.getByText(/Teklif sürümü 1/).click();
  await expect(offer).toContainText("KDV dahil toplam");
  const image=await reopened.request.get((await offer.getByRole("link",{name:"Teklif görseli",exact:true}).first().getAttribute("href"))!);
  expect(image.headers()["content-type"]).toBe("image/png");
  await reopened.goto("/industrial/briefing");
  await expect(reopened.locator(".ix-content")).toContainText("2 yanıt veren tedarikçi");
  await reopened.goto("/industrial/suppliers");
  await reopened.getByRole("button",{name:name("A"),exact:true}).click();
  await expect(reopened.locator(".ix-content")).toContainText("Teklif hazır");
  await reopened.goto("/industrial/expert");
  await reopened.locator("main .ix-inbox").filter({hasText:name("s12")}).getByRole("link",{name:"İncele"}).click();
  const review = reopened.getByRole("dialog");
  await expect(review).toContainText("Gizlilik sözleşmesi");
  await review.getByRole("button",{name:"Görüşmeyi bana devret"}).click();
  await expect(review).toContainText("Size devredildi");
  await review.getByRole("button",{name:"Kapat"}).click();
  await reopened.goto("/industrial/documents");
  await reopened.getByRole("button",{name:/Görsel fiyat teklifi/}).first().click();
  await expect(reopened.getByRole("dialog").getByRole("link",{name:"Görsel teklif belgesini aç"})).toBeVisible();
  await reopened.goto("/industrial/offers");
  await reopened.getByRole("button",{name:"Maliyet odaklı"}).click();
  await expect(reopened.getByRole("table",{name:"Kesin gereksinimler matrisi"})).toBeVisible();
  await captureFidelity(reopened, "karar");
  await reopened.getByRole("button",{name:"Önerinin dayanağını aç"}).click();
  await expect(reopened.getByRole("dialog")).toContainText("KDV matrahı");
  await reopened.getByRole("dialog").getByRole("button",{name:"Kapat"}).click();
  await reopened.getByRole("button",{name:"Satın alma taslağını incele"}).click();
  await expect(reopened.getByRole("dialog")).toContainText("şirket içinde bir satın alma taslağı");
  await reopened.getByRole("button",{name:"Onayla ve taslak oluştur"}).click();
  await expect(reopened.getByRole("button",{name:"Kaydedilen taslağı incele"})).toBeVisible();
});
