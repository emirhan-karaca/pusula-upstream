# Pusula

**KOBİ’ler için yapay zekâ destekli satın alma asistanı**

Meta Hackathon projesi

Bir üretim hattında rulman stoğu tükenmek üzere. Mevcut tedarikçinin teslim tarihi geç kalabilir. Pusula stok riskini erkenden gösterir, alım ihtiyacını çıkarır ve ekibin yetkilendirdiği tedarikçilerden teklif toplar. Ekip fiyatı, termini, stok durumunu ve ödeme koşullarını birlikte değerlendirir. Karar yetkisi satın alma ekibinde kalır.

## Pusula ile neler yapılabilir?

- **Tedarik ara.** Tek bir ihtiyaç için 30’a kadar tedarikçi adayını değerlendir. Yetkilendirilen firmalarla teklif sürecini başlat, konuşmaları ve teklifin dayandığı mesajları izle.
- **Mevcut alımını iyileştir.** Uygun bir fırsat varsa iki alternatifle görüşme başlat. Fırsat kartı başka işletmelerin kimliğini, ödediği fiyatı veya ticari şartlarını göstermez.
- **Görüşmeyi devral.** Ajan, yanıt geldikten sonra eksik bir bilgiyi sorabilir. Yanıtsız firmaya hatırlatma göndermez, olumsuz yanıtın ardından aynı soruyu tekrarlamaz. Ticari karar gerektiren durumlar insan incelemesine gider.
- **Gerçekleşen farkı gör.** Alım kaydedildikten sonra eski ve yeni maliyeti aynı miktar üzerinden, nakliye dahil karşılaştır.

## Jüri demosunu aç

[Node.js 20.9+](https://nodejs.org/) yeterli. Bu mod, örnek verilerle tarayıcıda çalışır ve gerçek tedarikçilere ulaşmaz.

```bash
cd frontend
npm ci
cp .env.example .env.local
npm run dev -- --hostname 127.0.0.1 --port 3200
```

Mevcut bir `.env.local` dosyan varsa kopyalama adımını atla ve `INDUSTRIAL_DATA_MODE=mock` ayarını kontrol et. Ardından [Pusula’yı aç](http://127.0.0.1:3200/industrial/briefing).

1. **Sabah Brifingi** ekranında stok riskini incele ve tedarik görevini başlat.
2. **Tedarik Arama** ekranında adayların elenmesini ve ajan görüşmelerini izle. Bu sırada brifingdeki iki firmalı alım fırsatını ayrı bir senaryo olarak deneyebilirsin.
3. **Teklifler** ekranında fiyatla birlikte teslim, stok ve vadeyi karşılaştır. Karar gerektiren görüşmeyi devral.
4. **Belgeler** ekranında örnek alımı incele. Yeniden başlamak için **Jüri senaryosu** menüsündeki **Demoyu başa al** seçeneğini kullan.

## Demo ve canlı pilot

| | Jüri demosu | Canlı pilot |
| --- | --- | --- |
| Veri | Tarayıcıdaki örnek senaryo | Önizleme ve onaylı Excel/CSV aktarımı veya salt okunur ERP bağlantısı |
| İletişim | Simülasyon | Yetkili tedarikçilere OAuth2 ve TLS üzerinden SMTP/IMAP. Gönderim varsayılan olarak kapalı. |
| Fırsat | Hazır örnek senaryo | Operatör tarafından doğrulanan iki aday. İşletmeler arası otomatik fırsat üretimi pilot kapsamı dışında. |

Canlı pilot için ayrı PostgreSQL veritabanı, HTTPS, işletme verileri ve yetkili kurumsal posta kutusu gerekir. Kurulum adımları [canlı pilot rehberinde](docs/live-pilot.md).

## Teknik yapı

- **Next.js ve TypeScript** ile brifing, tedarik, teklif ve belge ekranları.
- **FastAPI ve PostgreSQL** ile işletme bazında veri izolasyonu, denetim kayıtları ve yeniden çalıştırılabilir veri aktarımı.
- **Meta Muse Glimmer ve Muse Voice** bağlantılarıyla belge ve ses işleme denemeleri. Jüri demosu API anahtarı istemez. Canlı e-postadaki PDF, görsel ve ses ekleri insan incelemesine kalır.

Arayüz `frontend/`, API ve testler `backend/`, veritabanı geçişleri `backend/migrations/` altında.
