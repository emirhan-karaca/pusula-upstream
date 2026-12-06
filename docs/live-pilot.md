# Canlı pilot kurulum rehberi

## Canlı sanayi pilotu

Canlı pilot ayrı bir PostgreSQL veritabanında çalışır. API yalnızca endüstriyel uçları açar. HTTPS ters vekil üzerinden aynı origin altında Next.js arayüzünü ve `/api/v2/industrial/*` API yolunu sunun. Frontend için `INDUSTRIAL_DATA_MODE=live` kullanın. Backend için `INDUSTRIAL_LIVE=true`, `INDUSTRIAL_DEMO_AUTH=false`, `INDUSTRIAL_SECURE_COOKIE=true`, gerçek HTTPS `CORS_ORIGINS` ve kısıtlı `pusula_app` DSN’ini yapılandırın.

### Yerel HTTPS sertifikası

`compose.live.yaml` yalnızca bu makinedeki `localhost` adresini yayınlar. Caddy yerel kurulum için bir sertifika otoritesi oluşturur. Aşağıdaki komut sadece güven kökünün açık sertifikasını dışarı alır.

```bash
docker compose -f compose.live.yaml cp gateway:/data/caddy/pki/authorities/local/root.crt ./pusula-local-ca.crt
```

Bu sertifikayı işletim sisteminin veya tarayıcının güvenilir köklerine ekleyin ve tarayıcıyı yeniden açın. Tüm kurulum yalnızca yereldeyse aynı sertifikayı kullanabilirsiniz. Sunucuda kendi alan adınız ve HTTPS ters vekilinizle çalıştırırken `CORS_ORIGINS` değerini gerçek origin ile eşleştirin.

### İlk şirket ve satın alma talebi

1. Operatör `INDUSTRIAL_MIGRATION_URL` ile Alembic göçlerini uygular. Kısıtlı PostgreSQL rolünü ayrı bir yönetici oturumunda oluşturun. Demo kurulum komutunu bu veritabanına çalıştırmayın.
2. Veri dosyasını Excel veya UTF-8 CSV olarak hazırlayın. Dosyanın ilk satırı sütun başlıklarıdır. Her satırın `type` ve `id` alanı vardır. Türler `supplier`, `material`, `stock`, `movement`, `purchase`, `open_order`, `arrival` ve `production`. Sütun listesi `/api/v2/industrial/data/columns` üzerinden, boş Excel şablonu ise Veri bağlantıları ekranından alınabilir.
3. Operatör manifestinde `slug`, `name`, `location`, `username`, `display_name` ve ilk `request` bulunur. Talep alanları `material_id`, `quantity`, `deadline` (ISO tarih), `destination`, `certificate` ve `supplier_ids` listesidir. `verified_supplier_emails` seçilen firmaların doğrulanmış adreslerini tedarikçi kimliklerine bağlar. İsteğe bağlı `opportunity` aynı talep biçiminde, tam iki doğrulanmış adaylı ve operatör tarafından uygunluğu teyit edilmiş bir fırsat açar. Başka işletmenin alım verileri manifestte veya bu ekranda yer almaz.
4. Yönetici DSN’ini yalnızca operatör oturumunda `PUSULA_PILOT_OWNER_DATABASE_URL` olarak sağlayın. Backend dizininde `python -m app.industrial.live_onboarding --manifest <işletme.json> --file <ilk-veri.xlsx>` çalıştırın. İlk kayıtları doğrudan ERP’den almak için `--file` yerine `--erp` kullanın, operatör oturumunda `INDUSTRIAL_ERP_URL` ve `INDUSTRIAL_ERP_TOKEN` ayarlarını tanımlayın ve kayıt sayıları gösterildiğinde aktarımı onaylayın. İlk ERP paketi talepteki malzeme, stok ve tedarikçileri içermelidir. Parola terminalde gizli girişle alınır.

Compose kurulumunda yönetici rolünü, uygulama rolünü ve veritabanı geçişlerini `migrate` hazırlar. `migrate onboard` komutu yönetici bağlantısını kendi servisinden alır. Hesap açılışı için aşağıdaki alanları kendi kayıtlarınızla doldurun. Talep tarihi ISO biçiminde olmalı ve stok verisinin tarihinden önce olmamalı.

Manifesti `pilot-data/pilot.json`, [Excel şablonundan](../frontend/public/pusula-veri-sablonu.xlsx) hazırladığınız veriyi `pilot-data/records.xlsx` olarak kaydedin.

```bash
docker compose -f compose.live.yaml run --rm --no-deps --user "$(id -u):$(id -g)" -v "${PWD}/pilot-data:/fixtures:ro" migrate onboard --manifest /fixtures/pilot.json --file /fixtures/records.xlsx
```

PowerShell’de aynı komutu `--user "$(id -u):$(id -g)"` kısmını çıkararak kullanın. Test işletmesi için `python scripts/create-delivery-fixture.py pilot-data` çalıştırabilir ve son argümanı `/fixtures/records.csv` yapabilirsiniz.

```json
{
  "slug": "isletme-kodu",
  "name": "İşletme adı",
  "location": "Bursa",
  "username": "planlamaci",
  "display_name": "Planlamacı adı",
  "request": {
    "material_id": "MALZEME-ID",
    "quantity": 150,
    "deadline": "YYYY-MM-DD",
    "destination": "Bursa",
    "certificate": "ISO 9001",
    "supplier_ids": ["TEDARIKCI-ID"]
  },
  "verified_supplier_emails": {}
}
```

`material_id` ve `supplier_ids` içe aktarım dosyasındaki kimlikleri kullanır. İlk alım isteği için doğrulanmış posta adresi isteğe bağlıdır. Gönderim öncesinde ilgili adresin operatör tarafından doğrulanmış olması gerekir.

### Model bağlantısı

Compose, `OPENROUTER_API_KEY` anahtarını yalnızca API konteynerine çalışma zamanı sırrı olarak bağlar. Anahtarsız kurulum gerçek PostgreSQL ile çalışmaya devam eder. Compose dışında model incelemesini açmak için backend’de `INDUSTRIAL_MODEL_REVIEW=true` ve `OPENROUTER_API_KEY` kullanın. Sağlayıcı hesabına uygun harcama sınırı tanımlayın.

Planlamacı görüşmede tedarikçi mesajının ilk 1.600 karakterini, PNG ekini veya en fazla 60 saniyelik 16 bit mono PCM WAV ekini seçip OpenRouter’a gönderimi onaylar. Ses için otomatik algılama, Türkçe ve İngilizce dil seçenekleri vardır. Muse Voice ham dökümü üretir. Muse Glimmer dökümden her alan için bir değer ve kaynak alıntısı önerir. Pusula alıntıyı ve değeri bağımsız kurallarla karşılaştırır. Glimmer bir alanı atladığında veya sonuç dönmediğinde kaynaktan açıkça doğrulanan alanlar “Kuralla doğrulandı” etiketiyle gösterilir. Aralıklar, çelişkiler ve kaynaksız değerler insan incelemesine kalır.

`INDUSTRIAL_MODEL_DAILY_USD` varsayılan olarak 0,25 USD’dir. Yeni metin veya görsel incelemesi için 0,01 USD, iki aşamalı ses incelemesi için toplam 0,008 USD ayrılır. Başarısız veya belirsiz istek de bütçeden düşülür. Aynı akışta daha önce incelenmiş kaynak yeniden ücretlendirilmez. Sağlayıcı herhangi bir aşama için ayrılan tutarı aşarsa o gün yeni çağrılar durur. Sağlayıcı hesabında ayrı bir anahtar ve anahtar düzeyinde kredi sınırı kullanın.

### ERP ve posta çalıştırma

Compose kurulumunda API’ye özel ERP ve posta ayarlarını `backend/.env.live` içinde tanımlayabilirsiniz. Bu dosya Git ve Docker derleme bağlamı dışında tutulur. Değişikliklerden sonra yalnızca API servisini yeniden oluşturmak için `docker compose -f compose.live.yaml up -d api` çalıştırın.

- Dosya içe aktarımı önce önizleme oluşturur. Onaylanan veriler aynı kuruluş, kullanıcı ve kaynak sürümüne bağlanır. Başka kaynaktan gelen aynı içerik değişiklik sayılmaz. Farklı içerik çakışma olarak reddedilir. Alım kayıtları aynı dış kimlikle değiştirilemez. Düzeltme kaynağında yapılıp tekrar önizlenmelidir.
- Salt okunur ERP köprüsü için `INDUSTRIAL_ERP_TENANT`, `INDUSTRIAL_ERP_URL` ve `INDUSTRIAL_ERP_TOKEN` kullanılır. HTTPS uç noktası ilk çağrıda `GET ?mode=full`, sonrakilerde `GET ?mode=incremental&cursor=...` alır ve `{"batch": {...}, "next_cursor": "..."}` döndürür. Tamamlanmış bir sayfanın konumu yalnızca veriler kaydedilince ilerler. Logo, Mikro, Netsis, SAP ve Odoo gibi sistemlerde erişim ve alan dönüşümü bu sağlayıcı köprüsünde yapılır.
- Posta varsayılanı `disabled`. Ayrı bir kurumsal posta kutusu, ilgili canlı kuruluş kimliği, SMTP ve IMAP sunucuları ile OAuth2 yenileme bilgilerini sunucunun gizli ayarlarına tanımlayın. `test` modunda yalnızca `INDUSTRIAL_MAIL_ALLOWLIST` içindeki tam adresler kullanılır. Bağlantı testi e-posta göndermez. Teklif talepleri, planlamacının seçtiği doğrulanmış adresler için sıraya girer. Kesin geçici hata sınırlı sayıda tekrar denenir. Belirsiz teslimat incelemeye düşer. Yanıtsız tedarikçiye hatırlatma gönderilmez.
- Zamanlanmış iş için işletim sistemi zamanlayıcısında `python -m app.industrial.live_runner --mail` veya `python -m app.industrial.live_runner --erp` çalıştırın. Runner yalnızca açıkça verilen HTTPS origin’e bağlanır. `PUSULA_RUNNER_ORIGIN`, `PUSULA_RUNNER_LOGIN` ve `PUSULA_RUNNER_PASSWORD` değerlerini iş servisinin gizli ayarlarından sağlayın. ERP koşusu veri çakıştığında kaydetmez. Posta koşusu yalnızca daha önce yetkilendirilen sırayı işler.
- Canlı teklif ekranı kaynak mesajları, doğrulanabilir etiketli koşulları ve ekleri gösterir. TXT/CSV eklerinde etiketli alanlar okunur. PNG ve WAV için kullanıcı onaylı model incelemesi, PDF için planlamacı incelemesi vardır. Yeni alım kaydı girildikten sonra Belgeler ekranında önceki faturayla eşleştirilerek gerçekleşen fark onaylanabilir.
