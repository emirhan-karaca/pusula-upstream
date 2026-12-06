"""Basit sentetik satın alma simülasyonu CLI arayüzü (5–15 ürün + servis yarıçapı)."""

from __future__ import annotations

import argparse
from dataclasses import replace
from pathlib import Path
import random
import sys

from simulation.dynamic_sim import (
    DynamicConfig,
    export_dynamic_outputs,
    load_dynamic_config,
    run_dynamic_simulation,
    validate_dynamic_config,
)
from simulation.sim import (
    SEHIRLER,
    AlimKalemi,
    build_supplier_price_table,
    export_outputs,
    generate_market,
    haversine_km,
    run_simulation,
    select_uniform,
)


def _configure_utf8_stdout() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass


def _prompt_float(prompt: str, default: float) -> float:
    while True:
        raw = input(f"{prompt} [varsayılan {default:g}]: ").strip().replace(",", ".")
        if not raw:
            return default
        try:
            val = float(raw)
            if val > 0:
                return val
        except ValueError:
            pass
        print("0'dan büyük geçerli bir sayı girin.")


def _prompt_int(prompt: str, default: int, min_val: int, max_val: int) -> int:
    while True:
        raw = input(f"{prompt} [varsayılan {default}]: ").strip()
        if not raw:
            return default
        try:
            val = int(raw)
            if min_val <= val <= max_val:
                return val
        except ValueError:
            pass
        print(f"{min_val} ile {max_val} arasında bir tam sayı girin.")


def run_batch_mode(
    smes_count: int,
    suppliers_count: int,
    products_count: int,
    min_products: int,
    max_products: int,
    min_radius_km: float,
    max_radius_km: float,
    seed: int,
    output_dir: Path,
) -> int:
    """Toplu simülasyonu çalıştırır ve özet metrikleri yazdırır."""
    kobiler, tedarikciler = generate_market(
        kobi_sayisi=smes_count,
        tedarikci_sayisi=suppliers_count,
        urun_sayisi=products_count,
        min_urun=min_products,
        max_urun=max_products,
        min_radius_km=min_radius_km,
        max_radius_km=max_radius_km,
        seed=seed,
    )
    sonuclar, ozet, fiyat_tablosu = run_simulation(
        kobiler=kobiler,
        tedarikciler=tedarikciler,
        seed=seed,
    )
    paths = export_outputs(
        output_dir=output_dir,
        sonuclar=sonuclar,
        ozet=ozet,
        fiyat_tablosu=fiyat_tablosu,
        tedarikciler=tedarikciler,
    )

    print("=" * 80)
    print(f"{ozet.etiket}")
    print("=" * 80)
    print(f"KOBİ / Tedarikçi / Ürün Havuzu : {ozet.kobi_sayisi} KOBİ / {ozet.tedarikci_sayisi} tedarikçi / {ozet.urun_havuzu_sayisi} ürün")
    print(
        f"KOBİ Başına Ürün Sayısı        : ort. {ozet.kobi_basi_ortalama_urun_sayisi:.2f} "
        f"(min {ozet.min_kobi_urun_sayisi} - max {ozet.max_kobi_urun_sayisi}, toplam {ozet.toplam_alim_kalemi} kalem)"
    )
    print(f"Öneri Alan / Almayan Kalem     : {ozet.oneri_alan_kalem_sayisi} / {ozet.oneri_almayan_kalem_sayisi}")
    print(f"Öneri Alan / Almayan KOBİ      : {ozet.oneri_alan_kobi_sayisi} / {ozet.oneri_almayan_kobi_sayisi}")
    print(f"Menzil Dışı Elenen Ucuz Eşleşme: {ozet.menzil_nedeniyle_elenen_ucuz_eslesme_sayisi} adet")
    if ozet.secilen_ortalama_mesafe_km is not None:
        print(
            f"Seçilen Tedarikçi Mesafesi     : ort. {ozet.secilen_ortalama_mesafe_km:.2f} km "
            f"(min {ozet.secilen_min_mesafe_km:.2f} km / max {ozet.secilen_max_mesafe_km:.2f} km)"
        )
    print("-" * 80)
    print(f"Toplam Mevcut Aylık Gider      : {ozet.toplam_mevcut_aylik_gider_tl:,.2f} TL")
    print(f"Toplam Yeni Aylık Gider        : {ozet.toplam_yeni_aylik_gider_tl:,.2f} TL")
    print(f"Toplam Aylık Tasarruf          : {ozet.toplam_aylik_tasarruf_tl:,.2f} TL")
    print(f"Toplam Yıllık Tasarruf         : {ozet.toplam_yillik_tasarruf_tl:,.2f} TL")
    print("-" * 80)
    print(f"Ort. Aylık Tasarruf (Tüm {ozet.kobi_sayisi} KOBİ)      : {ozet.ortalama_aylik_tasarruf_tum_kobiler_tl:,.2f} TL")
    print(f"Ort. Aylık Tasarruf (Tasarruf Edenler) : {ozet.ortalama_aylik_tasarruf_tasarruf_edenler_tl:,.2f} TL")
    print(f"Ort. Gidere Oranla Tasarruf (Tüm KOBİ) : %{ozet.ortalama_gidere_gore_tasarruf_orani_tum_kobiler_pct:.2f}")
    print(f"Ort. Gidere Oranla Tasarruf (Alanlar)  : %{ozet.ortalama_gidere_gore_tasarruf_orani_tasarruf_edenler_pct:.2f}")
    print(f"Toplam Ağırlıklı Tasarruf Oranı        : %{ozet.toplam_agirlikli_tasarruf_orani_pct:.2f}")
    print("-" * 80)
    print("Tedarikçi Servis Yarıçapı ve Seçim Dağılımı:")
    for ted, d in ozet.tedarikci_dagilimi.items():
        print(
            f"  * {ted} ({str(d['sehir']):<18}, R={float(d['service_radius_km']):>5.0f} km): "
            f"mevcut={int(d['mevcut_kalem_sayisi']):>3} | "
            f"aday={int(d['aday_gosterilme_sayisi']):>3} | "
            f"secilen={int(d['secilme_sayisi']):>3}"
        )
    print("-" * 80)
    print(
        f"Çıktılar: {paths['summary']}, {paths['kobi_results']}, "
        f"{paths['item_results']}, {paths['supplier_prices']}, {paths['suppliers']}"
    )
    print("=" * 80)
    return 0


def run_interactive_mode(
    smes_count: int,
    suppliers_count: int,
    products_count: int,
    min_products: int,
    max_products: int,
    min_radius_km: float,
    max_radius_km: float,
    seed: int,
) -> int:
    """Kullanıcının şehir ve ürün sepeti girip menzil içi adaylardan seçim yapması."""
    kobiler, tedarikciler = generate_market(
        kobi_sayisi=smes_count,
        tedarikci_sayisi=suppliers_count,
        urun_sayisi=products_count,
        min_urun=min_products,
        max_urun=max_products,
        min_radius_km=min_radius_km,
        max_radius_km=max_radius_km,
        seed=seed,
    )
    fiyat_tablosu = build_supplier_price_table(kobiler)
    urunler = sorted({u for (_, u) in fiyat_tablosu.keys()})
    ted_adlari = sorted(tedarikciler.keys())
    rng = random.Random()

    print("=" * 80)
    print("[SENTETİK VERİ / B+ DIŞI BASİT SİMÜLASYON + SERVİS YARIÇAPI] ETKİLEŞİMLİ MOD")
    print("=" * 80)
    print("KOBİ şehrinizi seçin:")
    for idx, sehir in enumerate(SEHIRLER, start=1):
        print(f"  {idx}. {sehir.sehir}")
    sehir_idx = _prompt_int("Şehir numarası", default=1, min_val=1, max_val=len(SEHIRLER))
    kobi_konum = SEHIRLER[sehir_idx - 1]

    print("Sistemdeki ürünler   :", ", ".join(urunler[:10]), "..." if len(urunler) > 10 else "")
    print("Sistemdeki tedarikçi :", ", ".join(ted_adlari[:10]), "..." if len(ted_adlari) > 10 else "")

    toplam_mevcut_gider = 0.0
    toplam_yeni_gider = 0.0
    kalem_ozetleri: list[tuple[AlimKalemi, str | None, float | None, float, float]] = []

    while True:
        print("\n" + "-" * 80)
        urun = input(f"Ürün kodu (örn. {urunler[0]}) [{urunler[0]}]: ").strip() or urunler[0]
        mevcut_ted = input(f"Mevcut tedarikçiniz (örn. {ted_adlari[0]}) [{ted_adlari[0]}]: ").strip() or ted_adlari[0]
        mevcut_fiyat = _prompt_float("Mevcut birim alış fiyatınız (TL)", default=120.0)
        aylik_miktar = _prompt_float("Aylık alım miktarınız", default=100.0)

        kalem = AlimKalemi(
            urun=urun,
            mevcut_tedarikci=mevcut_ted,
            mevcut_birim_fiyat=mevcut_fiyat,
            aylik_miktar=aylik_miktar,
        )
        mevcut_gider = kalem.mevcut_aylik_gider

        adaylar: list[tuple[str, float, float]] = []
        menzil_disi_ucuz = 0
        for (ted, u), kayit in fiyat_tablosu.items():
            if u != urun or ted == mevcut_ted or kayit.ortalama_alis_fiyati >= mevcut_fiyat:
                continue
            t_obj = tedarikciler[ted]
            dist = haversine_km(kobi_konum, t_obj.konum)
            if dist <= t_obj.service_radius_km:
                adaylar.append((ted, dist, t_obj.service_radius_km))
            else:
                menzil_disi_ucuz += 1

        rng.shuffle(adaylar)

        if not adaylar:
            print(
                f"SONUÇ ({urun}): Servis yarıçapı içinde daha düşük fiyatlı alternatif bulunamadı; "
                f"öneri yok (menzil dışı ucuz tedarikçi sayısı: {menzil_disi_ucuz})."
            )
            secilen = None
            yeni_fiyat = None
            yeni_gider = mevcut_gider
            tasarruf = 0.0
        else:
            print(
                f"{urun} için Menzil İçi Sırasız Uygun Adaylar ({len(adaylar)} adet — eşit 1/{len(adaylar)} şans | "
                f"menzil dışı ucuz: {menzil_disi_ucuz}):"
            )
            for idx, (ted, dist, rad) in enumerate(adaylar, start=1):
                print(
                    f"  [{idx}] {ted} ({tedarikciler[ted].konum.sehir}, {dist:.2f} km / R={rad:.0f} km, "
                    f"ort. fiyat: {fiyat_tablosu[(ted, urun)].ortalama_alis_fiyati:.2f} TL)"
                )
            secim_raw = input("Seçmek istediğiniz aday numarası (Enter = eşit olasılıkla rastgele seç): ").strip()
            aday_idleri = [t for t, _, _ in adaylar]
            if not secim_raw:
                secilen = select_uniform(aday_idleri, rng)
            else:
                try:
                    num = int(secim_raw)
                    secilen = aday_idleri[num - 1] if 1 <= num <= len(aday_idleri) else select_uniform(aday_idleri, rng)
                except ValueError:
                    secilen = select_uniform(aday_idleri, rng)

            yeni_fiyat = fiyat_tablosu[(secilen, urun)].ortalama_alis_fiyati
            yeni_gider = round(yeni_fiyat * aylik_miktar, 2)
            tasarruf = round(mevcut_gider - yeni_gider, 2)
            oran = round((tasarruf / mevcut_gider) * 100, 2) if mevcut_gider > 0 else 0.0
            dist_sec = haversine_km(kobi_konum, tedarikciler[secilen].konum)
            print(
                f"Seçilen: {secilen} ({dist_sec:.2f} km, {yeni_fiyat:.2f} TL) -> "
                f"Aylık Tasarruf: {tasarruf:,.2f} TL (%{oran:.2f})"
            )

        toplam_mevcut_gider = round(toplam_mevcut_gider + mevcut_gider, 2)
        toplam_yeni_gider = round(toplam_yeni_gider + yeni_gider, 2)
        kalem_ozetleri.append((kalem, secilen, yeni_fiyat, yeni_gider, tasarruf))

        devam = input("Başka ürün eklemek ister misiniz? (e/H) [H]: ").strip().lower()
        if devam not in ("e", "evet", "y", "yes"):
            break

    toplam_tasarruf = round(toplam_mevcut_gider - toplam_yeni_gider, 2)
    toplam_yillik = round(toplam_tasarruf * 12, 2)
    toplam_oran = round((toplam_tasarruf / toplam_mevcut_gider) * 100, 2) if toplam_mevcut_gider > 0 else 0.0

    print("\n" + "=" * 80)
    print(f"SEPET ÖZETİ ({kobi_konum.sehir}, {len(kalem_ozetleri)} ürün)")
    print(f"Toplam Mevcut Aylık Gider : {toplam_mevcut_gider:,.2f} TL")
    print(f"Toplam Yeni Aylık Gider   : {toplam_yeni_gider:,.2f} TL")
    print(f"Toplam Aylık Tasarruf     : {toplam_tasarruf:,.2f} TL (%{toplam_oran:.2f})")
    print(f"Toplam Yıllık Tasarruf    : {toplam_yillik:,.2f} TL")
    print("=" * 80)
    return 0


def run_dynamic_mode(args: argparse.Namespace) -> int:
    """Eşik değerli dinamik arz-talep simülasyonunu (config + CLI override) çalıştırır ve raporlar."""
    base_cfg = load_dynamic_config(args.config) if args.config else DynamicConfig()
    overrides: dict[str, object] = {}

    field_map = {
        "days": "gun_sayisi",
        "smes": "kobi_sayisi",
        "suppliers": "tedarikci_sayisi",
        "products": "urun_sayisi",
        "min_radius": "min_radius_km",
        "max_radius": "max_radius_km",
        "system_sme_ratio": "sistem_kobi_orani",
        "annual_inflation": "yillik_enflasyon",
        "contract_period": "sozlesme_periyodu",
        "cost_threshold": "maliyet_esigi",
        "demand_window": "talep_penceresi_gun",
        "switch_threshold": "min_gecis_tasarruf_orani",
        "loyalty_days": "tedarikci_sadakat_gun",
        "manual_search_days": "dis_kobi_arama_periyodu_gun",
        "manual_quotes": "dis_kobi_manuel_teklif_sayisi",
        "seed": "seed",
    }
    for arg_name, cfg_field in field_map.items():
        val = getattr(args, arg_name, None)
        if val is not None:
            overrides[cfg_field] = val

    config = replace(base_cfg, **overrides)
    validate_dynamic_config(config)

    gunluk, kobiler, tedarikciler, ozet = run_dynamic_simulation(config)
    paths = export_dynamic_outputs(
        output_dir=args.output_dir,
        gunluk=gunluk,
        kobiler=kobiler,
        tedarikciler=tedarikciler,
        ozet=ozet,
    )

    ic = ozet.sistem_kiyaslama["sistem_ici"]
    dis = ozet.sistem_kiyaslama["sistem_disi"]
    fark = ozet.sistem_kiyaslama["ozet_fark"]

    print("=" * 86)
    print(f"{ozet.etiket}")
    print("=" * 86)
    print(f"Config Kaynağı             : {args.config if args.config else 'Varsayılan DynamicConfig'}")
    print(
        f"Süre / KOBİ (İçi-Dışı)     : {ozet.gun_sayisi} gün | "
        f"{ozet.kobi_sayisi} KOBİ ({ozet.sistem_kobi_sayisi} sistem içi, {ozet.sistem_disi_kobi_sayisi} sistem dışı)"
    )
    print(f"Tedarikçi / Ürün Havuzu    : {ozet.tedarikci_sayisi} tedarikçi / {ozet.urun_havuzu_sayisi} ürün")
    print(
        f"Politika / Davranış        : enflasyon=%{ozet.yillik_enflasyon_pct:.1f} | "
        f"talep_ort={ozet.talep_penceresi_gun}g | geçiş_eşik=%{ozet.min_gecis_tasarruf_orani_pct:.1f} | "
        f"sadakat={ozet.tedarikci_sadakat_gun}g"
    )
    print("-" * 86)
    print(f"Mevcut Tedarikçide Kalsa   : {ozet.mevcut_tedarikcide_kalsa_gider_tl:,.2f} TL")
    print(f"Toplam Gerçek Harcama      : {ozet.toplam_harcama_tl:,.2f} TL")
    print(f"Toplam Göreli Tasarruf     : {ozet.toplam_tasarruf_tl:,.2f} TL")
    print(f"Ort. Sistem İçi KOBİ Tasar.: {ozet.ortalama_kobi_tasarruf_tl:,.2f} TL")
    print(
        f"Sistem İçi Tasarruf Oranı  : %{ozet.ortalama_gidere_gore_tasarruf_orani_pct:.2f} "
        f"(Ağırlıklı: %{ozet.agirlikli_tasarruf_orani_pct:.2f})"
    )
    print("-" * 86)
    print("Sistem İçi vs. Sistem Dışı KOBİ Kıyaslaması:")
    print(
        f"  * Sistem İçi  ({int(ic['kobi_sayisi']):>2} KOBİ): "
        f"ort_birim={float(ic['ort_birim_maliyet_tl']):.2f} TL | "
        f"tasarruf={float(ic['toplam_tasarruf_tl']):>11,.2f} TL (%{float(ic['tasarruf_orani_pct']):.2f}) | "
        f"öneri_geçiş={int(ic['oneri_ile_gecis_sayisi'])} | manuel_geçiş={int(ic['manuel_gecis_sayisi'])}"
    )
    print(
        f"  * Sistem Dışı ({int(dis['kobi_sayisi']):>2} KOBİ): "
        f"ort_birim={float(dis['ort_birim_maliyet_tl']):.2f} TL | "
        f"tasarruf={float(dis['toplam_tasarruf_tl']):>11,.2f} TL (%{float(dis['tasarruf_orani_pct']):.2f}) | "
        f"öneri_geçiş={int(dis['oneri_ile_gecis_sayisi'])} | manuel_geçiş={int(dis['manuel_gecis_sayisi'])}"
    )
    print(f"  * Birim Maliyet Avantajı (Sistem İçi vs Dışı): %{float(fark['birim_maliyet_avantaji_pct']):.2f}")
    if ozet.ikiz_piyasa.get("aktif"):
        ikiz = ozet.ikiz_piyasa
        print("-" * 86)
        print("Karşı-Olgusal İkiz Piyasa (Sistem Var vs. Sistem Yok — Aynı Şok & Talep):")
        print(
            f"  * Sistem İçi Gerçek Harcama : {float(ikiz['sistem_ici_gercek_harcama_tl']):>14,.2f} TL | "
            f"Sistemsiz İkiz Eşdeğeri: {float(ikiz['sistem_ici_ikiz_esdeger_gider_tl']):>14,.2f} TL"
        )
        print(
            f"  * Gerçek Net Tasarruf (İçi) : {float(ikiz['sistem_ici_net_tasarruf_tl']):>14,.2f} TL "
            f"(%{float(ikiz['sistem_ici_net_tasarruf_orani_pct']):.2f}) | "
            f"Tüm Piyasa Net: {float(ikiz['tum_piyasa_net_tasarruf_tl']):,.2f} TL"
        )
        print(
            f"  * İkiz Birim Maliyet Farkı  : Sistemle={float(ikiz['sistem_ici_birim_maliyet_tl']):.2f} TL vs "
            f"Sistemsiz İkiz={float(ikiz['ikiz_sistem_yok_birim_maliyet_tl']):.2f} TL "
            f"(Avantaj: %{float(ikiz['ikiz_birim_maliyet_avantaji_pct']):.2f})"
        )
        dag = ikiz.get("kobi_dagilimi")
        if isinstance(dag, dict) and int(dag.get("kobi_sayisi", 0)) > 0:
            print(
                f"  * KOBİ Dağılımı (n={int(dag['kobi_sayisi'])})  : medyan=%{float(dag['medyan_pct']):+.2f} | "
                f"min..max=%{float(dag['min_pct']):+.2f}..%{float(dag['max_pct']):+.2f} | "
                f"negatif={int(dag['negatif_kobi_sayisi'])}"
            )
    ort_urun_cesidi = (
        sum(int(st.get("urun_cesit_sayisi", ozet.urun_havuzu_sayisi)) for st in ozet.tedarikci_ozeti.values())
        / max(1, len(ozet.tedarikci_ozeti))
    )
    print(f"Tedarikçi Ort. Ürün Çeşidi : {ort_urun_cesidi:.1f} / {ozet.urun_havuzu_sayisi} ürün")
    print("-" * 86)
    print(
        f"Fiyat Hareketi             : {ozet.baslangic_ort_fiyat_tl:.2f} TL -> "
        f"{ozet.bitis_ort_fiyat_tl:.2f} TL (+%{ozet.fiyat_artis_orani_pct:.2f})"
    )
    print(
        f"Fiyat Güncellemeleri       : toplam {ozet.toplam_fiyat_guncelleme} "
        f"(periyodik: {ozet.periyodik_guncelleme}, eşik: {ozet.esik_guncelleme})"
    )
    if ozet.fatura_veritabani:
        fdb = ozet.fatura_veritabani
        print(
            f"Fatura DB & Lojistik       : yüklenen={int(fdb['toplam_yuklenen_fatura'])} | "
            f"teklif_gb={int(fdb.get('teklif_geri_bildirimi_sayisi', 0))} | "
            f"stokyok_eng={int(fdb.get('stok_yok_engelleme_sayisi', 0))} | "
            f"kapsama=%{float(fdb['son_gun_kapsama_pct']):.1f} ({int(fdb['son_gun_taze_kayit'])}/{int(fdb['toplam_tedarikci_urun_cifti'])}) | "
            f"bayat_sürpriz={int(fdb['bayat_veri_surpriz_sayisi'])} | "
            f"ort_teslim={float(fdb['ortalama_teslimat_gun']):.1f}g (geciken={int(fdb['geciken_teslimat_sayisi'])})"
        )
    dist_str = f"{ozet.secilen_ortalama_mesafe_km:.2f} km" if ozet.secilen_ortalama_mesafe_km is not None else "-"
    print(
        f"Stok & Karşılama           : fill_rate=%{ozet.fill_rate_pct:.2f} | "
        f"Stockout={ozet.stockout_olay_sayisi} | Bütçe Sıkışma={ozet.butce_sikismasi_sayisi} | "
        f"Seçilen Ort. Mesafe={dist_str}"
    )
    print("-" * 86)
    print("KOBİ Segment Kırılımı (Küçük / Orta / Büyük Bütçe):")
    for seg, st in ozet.segment_ozeti.items():
        print(
            f"  * {seg:<8} ({int(st['kobi_sayisi']):>2} KOBİ, {int(st['sistem_kobi_sayisi']):>2} içi): "
            f"harcama={float(st['toplam_harcama_tl']):>13,.2f} TL | "
            f"tasarruf={float(st['toplam_tasarruf_tl']):>11,.2f} TL (%{float(st['tasarruf_orani_pct']):.2f}) | "
            f"bütçe_sıkışma={int(st['butce_sikismasi_sayisi'])}"
        )
    print("-" * 86)
    print("Bölge / Şehir Kırılımı:")
    for sehir, st in ozet.bolge_ozeti.items():
        print(
            f"  * {sehir:<18} ({int(st['kobi_sayisi']):>2} KOBİ, {int(st['sistem_kobi_sayisi']):>2} içi): "
            f"harcama={float(st['toplam_harcama_tl']):>13,.2f} TL | "
            f"tasarruf={float(st['toplam_tasarruf_tl']):>11,.2f} TL (%{float(st['tasarruf_orani_pct']):.2f}) | "
            f"stockout_etkisi={int(st['stockout_etkilenme_sayisi'])}"
        )
    print("-" * 86)
    print(
        f"Çıktılar: {paths['summary']}, {paths['daily_metrics']}, "
        f"{paths['kobi_results']}, {paths['supplier_results']}"
    )
    print("=" * 86)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Basit sentetik satın alma simülasyonu (5–15 ürün + servis yarıçapı)")
    parser.add_argument("--config", type=Path, default=None, help="JSON konfigürasyon dosyası yolu (örn. simulation/config.json)")
    parser.add_argument("--smes", type=int, default=None, help="KOBİ sayısı (varsayılan: 100)")
    parser.add_argument("--suppliers", type=int, default=None, help="Tedarikçi sayısı (varsayılan: 18)")
    parser.add_argument("--products", type=int, default=None, help="Toplam ürün havuzu (varsayılan: 20)")
    parser.add_argument("--min-products", type=int, default=5, help="KOBİ başına min ürün (varsayılan: 5)")
    parser.add_argument("--max-products", type=int, default=15, help="KOBİ başına max ürün (varsayılan: 15)")
    parser.add_argument("--min-radius", type=float, default=None, help="Tedarikçi min servis yarıçapı km (varsayılan: 80)")
    parser.add_argument("--max-radius", type=float, default=None, help="Tedarikçi max servis yarıçapı km (varsayılan: 260)")
    parser.add_argument("--seed", type=int, default=None, help="Rastgelelik tohumu (varsayılan: 42)")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("simulation/outputs"),
        help="Çıktı klasörü",
    )
    parser.add_argument(
        "--interactive",
        action="store_true",
        help="Etkileşimli sepet simülasyonu başlatır",
    )
    parser.add_argument(
        "--dynamic",
        action="store_true",
        help="Eşik değerli dinamik arz-talep simülasyonunu başlatır",
    )
    parser.add_argument("--days", type=int, default=None, help="Dinamik simülasyon gün sayısı (varsayılan: 180)")
    parser.add_argument("--system-sme-ratio", type=float, default=None, help="Sisteme dahil KOBİ oranı (varsayılan: 0.40)")
    parser.add_argument("--annual-inflation", type=float, default=None, help="Yıllık maliyet enflasyonu (varsayılan: 0.45)")
    parser.add_argument("--contract-period", type=int, default=None, help="Sözleşme yenileme periyodu gün (varsayılan: 30)")
    parser.add_argument("--cost-threshold", type=float, default=None, help="Ara zam maliyet eşiği (varsayılan: 0.08)")
    parser.add_argument("--demand-window", type=int, default=None, help="Hareketli ortalama talep penceresi gün (varsayılan: 7)")
    parser.add_argument("--switch-threshold", type=float, default=None, help="Tedarikçi geçiş min tasarruf eşiği (varsayılan: 0.05)")
    parser.add_argument("--loyalty-days", type=int, default=None, help="Geçiş sonrası tedarikçi sadakat süresi gün (varsayılan: 14)")
    parser.add_argument("--manual-search-days", type=int, default=None, help="Sistem dışı KOBİ manuel arama periyodu gün (varsayılan: 60)")
    parser.add_argument("--manual-quotes", type=int, default=None, help="Sistem dışı KOBİ manuel aramada sorduğu teklif sayısı (varsayılan: 2)")
    return parser


def main(argv: list[str] | None = None) -> int:
    _configure_utf8_stdout()
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.dynamic:
        return run_dynamic_mode(args)

    smes_count = args.smes if args.smes is not None else 100
    suppliers_count = args.suppliers if args.suppliers is not None else 18
    products_count = args.products if args.products is not None else 20
    min_radius_km = args.min_radius if args.min_radius is not None else 80.0
    max_radius_km = args.max_radius if args.max_radius is not None else 260.0
    seed = args.seed if args.seed is not None else 42

    if args.interactive:
        return run_interactive_mode(
            smes_count=smes_count,
            suppliers_count=suppliers_count,
            products_count=products_count,
            min_products=args.min_products,
            max_products=args.max_products,
            min_radius_km=min_radius_km,
            max_radius_km=max_radius_km,
            seed=seed,
        )
    return run_batch_mode(
        smes_count=smes_count,
        suppliers_count=suppliers_count,
        products_count=products_count,
        min_products=args.min_products,
        max_products=args.max_products,
        min_radius_km=min_radius_km,
        max_radius_km=max_radius_km,
        seed=seed,
        output_dir=args.output_dir,
    )


if __name__ == "__main__":
    raise SystemExit(main())
