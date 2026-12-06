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
3. **Teklifi incele.** Görüşmenin içinden bir tedarikçi mesajını, PNG veya WAV ekini seç. Pusula model bulgularını aynı görüşmede kaynağıyla gösterir. Ajan yanıtsız firmaya hatırlatma göndermez. Ticari karar planlamacıya aittir.
4. **Gerçekleşen farkı hesapla.** Kendi işletmenin önceki ve yeni alımını aynı miktar üzerinden, navlun dahil karşılaştır.

## Canlı sürümü kur

Gerekenler **Docker ve Compose v2.24+**, **OpenRouter anahtarı** ve ilk işletmenin stok ve tedarikçi verisi. [OpenRouter anahtarları](https://openrouter.ai/keys)

1. `.env.example` dosyasını `.env` adıyla kopyala. İki PostgreSQL parolasını ve `OPENROUTER_API_KEY` değerini gir.
2. Servisleri başlat.
```bash
docker compose -f compose.live.yaml up -d --build --wait
```
3. İlk işletmeyi içe aktar. Ardından [yerel Pusula’yı aç](https://localhost:8443). [Hesap açma, Excel şablonu ve HTTPS rehberi](docs/live-pilot.md)

**Teklif karşılaştır** ekranında görüşmeyi aç, kaynağı seç ve model incelemesini onayla. OpenRouter anahtarı yalnızca backend’e bağlanır. `INDUSTRIAL_MODEL_DAILY_USD` uygulamanın günlük rezervasyon tavanını belirler. SMTP varsayılan olarak kapalıdır.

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
    F -->|Kaynak ve kullanıcı onayı| M[OpenRouter · Muse Glimmer ve Muse Voice]
    F -->|Yetkilendirilmiş e-posta| T[SMTP / IMAP]
```

| Teknoloji | Katkı |
| --- | --- |
| Next.js, React, TypeScript | Brifing, tedarik, teklif ve belge ekranları; tarayıcı demosu |
| FastAPI, SQLAlchemy, Alembic, PostgreSQL | Oturum, işletme bazında yetki, tutarlı veri aktarımı ve kalıcı iş kayıtları |
| Meta Muse Glimmer | Onaylanan teklif mesajı veya PNG ekinden ürün kodu, fiyat ve ticari koşul adayları çıkarır. Backend çıktıyı doğrular. |
| Meta Muse Voice | Onaylanan Türkçe veya İngilizce WAV ekini yazıya döker. Muse Glimmer, ham dökümden alan ve kaynak alıntısı önerir. Pusula her öneriyi bağımsız olarak doğrular. |
| Docker Compose, Caddy, GitHub Actions, Playwright | Tekrarlanabilir HTTPS kurulumu, backend testleri ve canlı/demo geçiş kontrolü |

Uygulama kodu `frontend/` ve `backend/`, kurulum rehberi `docs/` altında. GitHub Actions, müşteri bilgisi ve ücretli model anahtarı kullanmadan tek kullanımlık bir işletmeyle iki modu doğrular.
