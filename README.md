# Pusula

**Üretim KOBİ’leri için yapay zekâ destekli satın alma asistanı**

Meta Hackathon projesi

Üretim hattı için kritik bir rulman tükenmeden önce Pusula stok riskini gösterir. Ekip alım ihtiyacını tanımlar, yetkili tedarikçilerden teklif toplar ve fiyatı, stoğu, termini ve vadeyi birlikte değerlendirir. Ajan bilgi toplar. Ticari karar ekibin elinde kalır.

| Canlı çalışma alanı | Jüri demosu |
| --- | --- |
| ![PostgreSQL’e bağlı canlı Pusula brifingi](docs/screenshots/live-briefing.jpg) | ![Tarayıcıda çalışan Pusula tedarik senaryosu](docs/screenshots/demo-sourcing.jpg) |
| Test işletmesiyle alınmış ürün ekranı | Otuz adaylı sentetik görüşme senaryosu |

## Ürün akışı

1. **Stok riskini gör.** Excel, CSV veya salt okunur ERP’den gelen stok, tüketim ve satın alma kayıtlarını incele.
2. **Tedarik aramasını veya iki adaylı alım fırsatını başlat.** Fırsat kartı başka işletmelerin kimliğini, alış fiyatını veya sözleşme koşullarını göstermez. Canlı pilotta iki aday operatör tarafından doğrulanır.
3. **Teklifi incele.** Görüşmeyi, kaynak mesajları ve ekleri takip et. Ajan yanıtsız firmaya hatırlatma göndermez. Eksik bilgi, olumsuz yanıt veya bağlayıcı koşullarda görüşme planlamacıya geçebilir.
4. **Gerçekleşen farkı hesapla.** Kendi işletmenin önceki ve yeni alımını aynı miktar üzerinden, navlun dahil karşılaştır.

## Canlı sürümü kur

Gerekenler **Docker Engine ve Docker Compose v2.24+**, bir [OpenRouter API anahtarı](https://openrouter.ai/keys) ve ilk işletmenin stok ve tedarikçi verisi. Docker kurulumu Next.js, FastAPI ve ayrı PostgreSQL’i ayağa kaldırır. Yerel HTTPS erişimini Caddy sağlar.

```bash
cp .env.example .env
```

`.env` içinde iki farklı, güçlü PostgreSQL parolası ve `OPENROUTER_API_KEY` tanımla. Model anahtarı çalışma anında yalnızca FastAPI’ye bağlanır. Model sonucu üretmek için hesabın **Meta Muse Glimmer 30B** erişimi olmalıdır.

```bash
docker compose -f compose.live.yaml up -d --build --wait
```

İşletme manifestini `pilot.json`, ilk veriyi `records.xlsx` adıyla `pilot-data/` klasörüne koy. [Boş Excel şablonunu](frontend/public/pusula-veri-sablonu.xlsx) ve [ilk hesap örneğini](docs/live-pilot.md) kullanabilirsin.

macOS ve Linux

```bash
docker compose -f compose.live.yaml run --rm --no-deps --user "$(id -u):$(id -g)" -v "${PWD}/pilot-data:/fixtures:ro" migrate \
  onboard --manifest /fixtures/pilot.json --file /fixtures/records.xlsx
```

Windows PowerShell

```powershell
docker compose -f compose.live.yaml run --rm --no-deps -v "${PWD}/pilot-data:/fixtures:ro" migrate onboard --manifest /fixtures/pilot.json --file /fixtures/records.xlsx
```

[https://localhost:8443](https://localhost:8443) adresini aç. Tarayıcı yerel HTTPS sertifikasına güvenmiyorsa [yerel sertifika adımını](docs/live-pilot.md#yerel-https-sertifikası) uygula. Kurulum komutunda tanımladığın planlamacı hesabıyla oturum aç. **Teklif karşılaştır** ekranında, paylaşılmasına izin verilen kısa bir teklif metnini onaylayıp Muse Glimmer ile incele. Numune metin üretim veya tedarikçi bilgisi içermeyebilir.

Canlı posta, kurumsal OAuth2 ayarları ve doğrulanmış alıcılar tanımlanana kadar kapalıdır. ERP köprüsü, veri aktarımı ve posta ayarları [canlı pilot rehberinde](docs/live-pilot.md).

Jüri, canlı kurulumu müşteri verisi kullanmadan doğrulamak isterse `python scripts/create-delivery-fixture.py pilot-data` komutuyla geçici kayıtlar oluşturabilir. Hesap açılışında dosya adı olarak `/fixtures/records.csv` kullanılır.

## Aynı uygulamada jüri demosu

Sağ üstteki **Demo sürüme geç** düğmesiyle tarayıcıdaki hazır senaryoyu aç. **Canlı sürüme geç** önceki canlı oturuma döner. Sunucuları yeniden başlatmak gerekmez. Demo verileri tarayıcının oturum alanında kalır. Demo sırasında FastAPI veri ve model uçları istekleri reddeder. Posta, model sağlayıcısı ve canlı veritabanına erişim gerçekleşmez.

Jüri senaryosunda önce stok riskine, sonra **Tedarik arama** ekranında otuz adayın elenmesine bak. Brifingdeki iki tedarikçili fırsatı ayrıca açabilir ve teklif sonrası tasarrufu **Belgeler** ekranında inceleyebilirsin. Jüri menüsündeki **Demoyu başa al** senaryoyu sıfırlar.

## Mimari

```mermaid
flowchart LR
    U[Satın alma ekibi] --> G[Caddy · HTTPS]
    G --> N[Next.js · TypeScript]
    N -->|Demo| S[Tarayıcı · sentetik senaryo]
    N -->|Canlı oturum| G
    G -->|Endüstriyel API| F[FastAPI · Python]
    F --> P[(PostgreSQL · işletme izolasyonu)]
    E[Excel · CSV · salt okunur ERP] --> F
    F -->|Kullanıcı onayı| M[OpenRouter · Meta Muse Glimmer]
    F -->|Yetkilendirilmiş e-posta| T[SMTP / IMAP]
```

| Teknoloji | Katkı |
| --- | --- |
| Next.js, React, TypeScript | Brifing, tedarik, teklif ve belge ekranları; tarayıcı demosu |
| FastAPI, SQLAlchemy, Alembic, PostgreSQL | Oturum, işletme bazında yetki, tutarlı veri aktarımı ve kalıcı iş kayıtları |
| Meta Muse Glimmer | Onaylanan kısa teklif metninden ürün kodu, fiyat ve ticari koşul adayları çıkarır. Backend çıktıyı doğrular. |
| Meta Muse Voice | Ayrı model doğrulama akışında sesin metne dökülmesi. Canlı posta akışında ses ve PDF ekleri planlamacıya yönlendirilir. |
| Docker Compose, Caddy, GitHub Actions, Playwright | Tekrarlanabilir HTTPS kurulumu, backend testleri ve canlı/demo geçiş kontrolü |

Uygulama kodu `frontend/` ve `backend/`, kurulum rehberi `docs/` altında. GitHub Actions, müşteri bilgisi ve ücretli model anahtarı kullanmadan tek kullanımlık bir işletmeyle iki modu doğrular.
