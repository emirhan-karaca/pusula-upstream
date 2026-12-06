# Pusula

**Üretim KOBİ’leri için yapay zekâ destekli satın alma asistanı**

Meta & YTU Startup House Student Hackathon 2026 · **A4: Martech & AI Tools**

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
3. İlk işletmeyi içe aktar. Ardından [yerel Pusula’yı aç](https://localhost:8443) (`Muse 5+1 Öneri` ekranı: [https://localhost:8443/industrial/recommend](https://localhost:8443/industrial/recommend), pazar simülasyonu: [https://localhost:8443/sim/](https://localhost:8443/sim/)). [Hesap açma, Excel şablonu ve HTTPS rehberi](docs/live-pilot.md)

**Teklif karşılaştır** ekranında görüşmeyi aç, kaynağı seç ve model incelemesini onayla. OpenRouter anahtarı yalnızca backend’e bağlanır. `INDUSTRIAL_MODEL_DAILY_USD` uygulamanın günlük rezervasyon tavanını belirler. SMTP varsayılan olarak kapalıdır.

## Aynı uygulamada jüri demosu

Sağ üstteki **Demo sürüme geç** düğmesiyle tarayıcıdaki hazır senaryoyu aç. **Canlı sürüme geç** önceki canlı oturuma döner. Sunucuları yeniden başlatmak gerekmez. Demo verileri tarayıcının oturum alanında kalır. Demo sırasında FastAPI veri ve model uçları istekleri reddeder. Posta, model sağlayıcısı ve canlı veritabanına erişim gerçekleşmez.

Jüri senaryosunda önce stok riskine, sonra **Tedarik arama** ekranında otuz adayın elenmesine bak. Brifingdeki iki tedarikçili fırsatı ayrıca açabilir ve teklif sonrası tasarrufu **Belgeler** ekranında inceleyebilirsin. Jüri menüsündeki **Demoyu başa al** senaryoyu sıfırlar.

## Mimari

```mermaid
flowchart LR
    U[Satın alma ekibi] --> G[Caddy · HTTPS]
    G --> N[Next.js · TypeScript]
    G -->|"/sim/"| SIM["sim konteyneri · Pazar simülasyonu"]
    N -->|Demo| S[Tarayıcı · sentetik senaryo]
    N -->|"/industrial/recommend"| R["Muse 5+1 Öneri · SupplierProbabilityNet"]
    N -->|Canlı oturum| G
    G -->|Endüstriyel API| F[FastAPI · Python]
    F -->|"/api/v2/industrial/muse/*"| R
    F --> P[(PostgreSQL · işletme izolasyonu)]
    E[Excel · CSV · salt okunur ERP] --> F
    F -->|Kaynak ve kullanıcı onayı| M[OpenRouter · Muse Glimmer ve Muse Voice]
    F -->|Yetkilendirilmiş e-posta| T[SMTP / IMAP]
```

| Teknoloji | Katkı |
| --- | --- |
| Next.js, React, TypeScript | Brifing, tedarik, Muse 5+1 öneri, teklif ve belge ekranları; tarayıcı demosu |
| FastAPI, SQLAlchemy, Alembic, PostgreSQL | Oturum, işletme bazında yetki, tutarlı veri aktarımı, Muse 5+1 öneri API’si ve kalıcı iş kayıtları |
| Meta Muse Glimmer | Onaylanan teklif mesajı veya PNG ekinden ürün kodu, fiyat ve ticari koşul adayları çıkarır. Backend çıktıyı doğrular. |
| Meta Muse Voice | Onaylanan Türkçe veya İngilizce WAV ekini yazıya döker. Muse Glimmer, ham dökümden alan ve kaynak alıntısı önerir. Pusula her öneriyi bağımsız olarak doğrular. |
| Pazar simülasyonu (`sim` konteyneri) | 365 günlük ikiz-piyasa simülasyonu ve damıtılmış `SupplierProbabilityNet` görselleştirmesini `/sim/` altında sunar |
| Docker Compose, Caddy, GitHub Actions, Playwright | Tekrarlanabilir HTTPS kurulumu, backend testleri ve canlı/demo geçiş kontrolü |

## Model Kullanımı (Model Usage)

Pusula’nın çekirdek yapay zekâ akışı **Meta Muse Glimmer** ve **Meta Muse Voice** modelleri üzerine kuruludur. Tüm model çağrıları planlamacı onayıyla, OpenRouter üzerinden ve katı backend doğrulaması altında çalışır.

| Model | Sağlayıcı / Çalışma Yolu | Üründeki Rolü | Doğrulama ve Koruma |
| --- | --- | --- | --- |
| **Meta Muse Glimmer** (`meta/muse-glimmer-30b`) | OpenRouter (Together) | Onaylanan tedarikçi mesajlarından (ilk 1.600 karakter), PNG teklif eklerinden ve ses dökümlerinden zorunlu araç çağrısı (`record_supplier_quote`) ile ürün kodu, miktar, birim, birim fiyat, para birimi, iskonto, KDV, navlun, teslim süresi/tarihi, ödeme vadesi ve kaynak alıntısı adaylarını çıkarır. | JSON Schema (`allOf`) ve Pydantic doğrulaması, deterministik parasal mutabakat (`subtotal`/`total` kontrolü) ve kaynak alıntısı eşleştirmesi backend’de yapılır. Aralıklar, çelişkiler ve kaynaksız alanlar teyide bırakılır. |
| **Meta Muse Voice** (`meta/muse-voice-transcribe-1.0`) | OpenRouter | Tedarikçiden gelen en fazla 60 saniyelik 16-bit mono PCM WAV eklerini (otomatik algılama, Türkçe veya İngilizce) ham metin dökümüne çevirir. | Üretilen ham döküm saklanır ve ikinci aşamada `meta/muse-glimmer-30b` ile bağımsız Türkçe/İngilizce kural doğrulayıcısına aktarılır. |
| **RapidOCR** (`rapidocr-onnxruntime`) | Yerel (CPU) | Fatura gizlilik hattında (`backend/app/domain/invoice_privacy.py`) belge metnini yerel olarak okuyup hassas alanları maskeler. | Kişisel/hassas tanımlayıcılar model çağrısı öncesinde filtrelenir. |
| **Whisper Large v3** (`openai/whisper-large-v3`) | OpenRouter *(yalnızca dahili QA)* | Canlı teklif akışında varsayılan olarak kullanılmaz; yalnızca dahili manuel QA ses kıyaslama aracında (`backend/app/industrial/manual_qa.py`) isteğe bağlı ek STT seçeneği olarak tanımlıdır. | Ayrı onay ve kullanım kaydıyla izole edilir. |

- `OPENROUTER_API_KEY` yalnızca backend’e çalışma zamanı sırrı olarak bağlanır; tarayıcıya açılmaz.
- Günlük harcama `INDUSTRIAL_MODEL_DAILY_USD` tavanı ve çağrı öncesi bütçe rezervasyonuyla sınırlandırılır; aynı kaynak yeniden ücretlendirilmez.
- Model otomatik sipariş oluşturmaz veya e-posta göndermez; demo modunda hiçbir dış model çağrısı yapılmaz.

### Sesli teklif incelemesi

```mermaid
flowchart LR
    A[Tedarikçi WAV eki] --> B[Planlamacı onayı ve bütçe rezervasyonu]
    B --> V[Meta Muse Voice · ham döküm]
    V --> H[Ham döküm ve kaynak kayıt]
    H --> G[Meta Muse Glimmer · alan ve kaynak alıntısı önerisi]
    H --> D[Bağımsız Türkçe ve İngilizce doğrulama]
    G --> D
    D --> E[Kaynak alıntılı bulgu veya teyit bekleyen alan]
    E --> P[Planlamacı incelemesi]
```

Muse Voice ham dökümü saklar. Muse Glimmer miktar, fiyat, termin ve vade gibi alanlara aday değer ve kaynak alıntısı önerir. Pusula her alanı döküme karşı ayrı ayrı doğrular. Glimmer’ın atladığı açık ifadeler **Kuralla doğrulandı** etiketiyle gösterilir. “4–5 gün” gibi aralıklar, çelişkiler ve kaynağı eksik değerler teyide kalır. İnceleme sipariş oluşturmaz.

## Benchmark ve doğruluk sınırları

Dört sentetik konuşmacının Türkçe ve İngilizce tekliflerini 16 ve 24 kHz’de karşılaştırdık. Önceki 10 WAV dosyasını aynı baytlarla tekrar kullandık ve iki yeni aralık örneği ekledik. OpenRouter üzerinden **12 Muse Voice ve 12 Muse Glimmer çağrısı** tamamlandı. Sağlayıcının bildirdiği toplam maliyet **0,01550598 USD** oldu. Test bütçesi **0,10 USD** idi.

| Örnekler | Önceki akış | Gerçek sağlayıcı koşusu | Son doğrulayıcı |
| --- | ---: | ---: | ---: |
| Türkçe teklifler | 6/12 | 5/12 | **8/12** |
| İngilizce teklifler | 0/12 | 7/12 | **10/12** |
| Eski kısa ses kaydı | 0/2 | 0/2 | **0/2** |
| İki yeni aralık örneği | — | 7/8 | **8/8** |

Tablo beklenen ticari alanlardan doğru çıkarılanları sayar. **Son doğrulayıcı** sütunu, son kuralların kaydedilmiş gerçek sağlayıcı yanıtlarına ek API çağrısı olmadan yeniden uygulanmasıyla ölçüldü. İki yeni örnekte de 4–5 günlük aralık kaynak alıntısıyla teyide bırakıldı.

Eski 1,10 saniyelik kaydın vadesi hem 16 hem 24 kHz’de yanlış çözüldü. Bu iyileştirme ham ses tanıma hatasını gidermez. Dökümde fiyatın, miktarın veya vadenin dayanağı kaybolursa alan teyide kalır. Sonuçlar küçük, sentetik bir örnekleme ve OpenRouter yoluna dayanır. Gerçek telefon görüşmeleri, arka plan gürültüsü ve farklı aksanlar bu testin kapsamı dışındadır.

## Pazar simülasyonu ve Muse 5+1 dağıtım modeli

Tedarikçi yönlendirme stratejisini doğrulamak için **100 KOBİ, 18 tedarikçi ve 20 ürün** içeren **365 günlük** sentetik ikiz-piyasa simülasyonu çalıştırıldı (yıllık enflasyon, sözleşme şoku, 4 günlük stok-yok soğutması ve 7 günlük yönlendirme yük dengeleme). `Meta Muse Glimmer` (`meta/muse-glimmer-30b`) öğretmen çıktılarından (`500` vaka) damıtılan hafif sinir ağı (`SupplierProbabilityNet`), taze DB fiyatlarından **5 aday + 1 keşif** tedarikçisi seçer; ağırlıklar `main` dalında ürün içi öneri motoru (`/industrial/recommend`) ve Docker simülasyon servisi (`/sim/`) olarak yer alır.

| Metrik (365 gün · 500-Muse · ikiz piyasa) | Değer |
| --- | ---: |
| Gerçek net tasarruf | **3.679.660 TL (%1,80)** |
| Birim maliyet avantajı | **%1,79** |
| Talep karşılama oranı (Fill Rate) | **%97,58** |
| Fatura DB kapsaması | **%94,5** (`10.289` fatura) |

![365 günlük 500-Muse canlı KOBİ–tedarikçi ağ haritası](docs/screenshots/sim-network-map.png)

| Ürün bazlı fiyat & 7g satış yarışı (`URUN-01`) | `20 Ürün × 18 Tedarikçi` canlı fiyat ısı haritası |
| --- | --- |
| ![Ürün bazlı tedarikçi fiyat yarışı ve 7 günlük satış yarışı](docs/screenshots/sim-price-sales-race.png) | ![Ürün ve tedarikçi bazında canlı fiyat matrisi ısı haritası](docs/screenshots/sim-price-heatmap.png) |

## Doğrulama

`main` dalında 210 backend testi geçti. Paket, PostgreSQL yedekleme ve geri yüklemeyi de kapsar. GitHub Actions temiz Docker kurulumunu, HTTPS üzerinden canlı oturumu ve canlı/demo izolasyonunu doğrular. Lint, tip denetimi, bağımlılık taraması ve Git geçmişinde gizli anahtar taraması aynı koşuda çalışır. [Teslim doğrulamaları](https://github.com/erenayd58/pusula/actions/workflows/verify.yml)

Uygulama kodu `frontend/` ve `backend/`, pazar simülasyonu `simulation/`, kurulum rehberi `docs/` altında.

## Lisans

Bu proje [MIT Lisansı](LICENSE) altında açık kaynak olarak sunulmaktadır.
