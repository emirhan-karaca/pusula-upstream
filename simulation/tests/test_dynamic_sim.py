"""Eşik değerli dinamik arz-talep simülasyonu birim testleri."""

from __future__ import annotations

import copy
from dataclasses import replace
import math
from pathlib import Path
import random
import tempfile
import unittest

from simulation.dynamic_sim import (
    DynamicConfig,
    DynamicKobi,
    DynamicTedarikci,
    FaturaKaydi,
    KobiSegment,
    KobiUrunStoku,
    TedarikciUrunDurumu,
    _run_dynamic_core,
    generate_dynamic_market,
    hesapla_efektif_fiyat,
    hesapla_kademeli_fiyat,
    hesapla_tasarruf_dagilimi,
    load_dynamic_config,
    ornekle_karsilastirma_sayisi,
    run_dynamic_simulation,
    save_dynamic_config,
    validate_dynamic_config,
)
from simulation.sim import SEHIRLER, haversine_km


def _single_supplier_market(
    maliyet: float = 100.0,
    marj: float = 0.25,
    kapasite: float = 100.0,
    baslangic_stok: float = 500.0,
    max_stok: float = 2500.0,
    periyot: int = 30,
    esik: float = 0.08,
) -> dict[str, DynamicTedarikci]:
    fiyat = round(maliyet * (1.0 + marj), 2)
    return {
        "TED-01": DynamicTedarikci(
            tedarikci="TED-01",
            konum=SEHIRLER[0],
            service_radius_km=200.0,
            urunler={
                "URUN-01": TedarikciUrunDurumu(
                    tedarikci="TED-01",
                    urun="URUN-01",
                    birim_maliyet=maliyet,
                    baslangic_fiyat=fiyat,
                    hedef_kar_marji=marj,
                    guncel_fiyat=fiyat,
                    son_guncelleme_fiyati=fiyat,
                    gunluk_kapasite=kapasite,
                    mevcut_stok=baslangic_stok,
                    max_stok=max_stok,
                    sozlesme_periyodu=periyot,
                    maliyet_esigi=esik,
                )
            },
        )
    }


class TestDynamicSupplyDemandSimulation(unittest.TestCase):
    def test_1_zero_demand_protection_and_price_floor(self) -> None:
        tedarikciler = _single_supplier_market(maliyet=100.0, marj=0.25)
        # Hiç KOBİ siparişi ve dış talep yok, negatif/sıfır enflasyon ortamı
        cfg = DynamicConfig(
            gun_sayisi=45,
            kobi_sayisi=0,
            tedarikci_sayisi=1,
            urun_sayisi=1,
            yillik_enflasyon=-0.30,
            gunluk_maliyet_volatilitesi=0.0,
            min_kar_marji=0.05,
            seed=7,
        )
        gunluk, _, son_teds, _ = run_dynamic_simulation(cfg, kobiler=[], tedarikciler=tedarikciler)
        d = son_teds["TED-01"].urunler["URUN-01"]
        self.assertGreater(d.guncel_fiyat, 0.0)
        self.assertGreaterEqual(d.guncel_fiyat, round(d.birim_maliyet * (1.0 + cfg.min_kar_marji), 2))
        self.assertTrue(all(g.ortalama_fiyat_tl > 0.0 for g in gunluk))

    def test_2_dual_trigger_periodic_and_cost_threshold(self) -> None:
        # Düşük volatilite ve %0 enflasyonla ara günlerde fiyat değişmemeli, 30. günde periyodik güncellenmeli
        teds_periyodik = _single_supplier_market(periyot=30, esik=0.50)
        cfg_per = DynamicConfig(
            gun_sayisi=35,
            yillik_enflasyon=0.0,
            gunluk_maliyet_volatilitesi=0.0,
            seed=1,
        )
        gunluk_per, _, son_per, _ = run_dynamic_simulation(cfg_per, kobiler=[], tedarikciler=teds_periyodik)
        # 1..29. günlerde güncelleme 0, 30. günde 1
        self.assertEqual(sum(g.fiyat_guncelleme_sayisi for g in gunluk_per[:29]), 0)
        self.assertEqual(gunluk_per[29].periyodik_guncelleme, 1)
        self.assertEqual(son_per["TED-01"].urunler["URUN-01"].esik_guncelleme_sayisi, 0)

        # Yüksek enflasyonla sözleşme günü (999) gelmeden eşik tetikleyicisi devreye girmeli
        teds_esik = _single_supplier_market(periyot=999, esik=0.05)
        cfg_esik = DynamicConfig(
            gun_sayisi=30,
            yillik_enflasyon=2.50,
            gunluk_maliyet_volatilitesi=0.0,
            sozlesme_periyodu=999,
            maliyet_esigi=0.05,
            seed=1,
        )
        _, _, son_esik, _ = run_dynamic_simulation(cfg_esik, kobiler=[], tedarikciler=teds_esik)
        d_esik = son_esik["TED-01"].urunler["URUN-01"]
        self.assertGreater(d_esik.esik_guncelleme_sayisi, 0)
        self.assertEqual(d_esik.periyodik_guncelleme_sayisi, 0)

    def test_3_dynamic_production_throttling_and_competitor_pricing(self) -> None:
        # Stok 20 gün > üst eşik (16 gün) olan tedarikçi üretimi durdurmalı (stok artmamalı)
        # Stok 5 gün <= alt eşik (8 gün) olan tedarikçi tam kapasite üretmeli (+100/gün)
        teds = {
            "TED-DOLU": DynamicTedarikci(
                "TED-DOLU", SEHIRLER[0], 200.0,
                urunler={"URUN-01": TedarikciUrunDurumu("TED-DOLU", "URUN-01", 100.0, 140.0, 0.40, 140.0, 140.0, 100.0, 2000.0, 3000.0, 1, 0.01)},
            ),
            "TED-AZ": DynamicTedarikci(
                "TED-AZ", SEHIRLER[0], 200.0,
                urunler={"URUN-01": TedarikciUrunDurumu("TED-AZ", "URUN-01", 100.0, 110.0, 0.10, 110.0, 110.0, 100.0, 500.0, 3000.0, 1, 0.01)},
            ),
        }
        cfg = DynamicConfig(
            gun_sayisi=1, yillik_enflasyon=0.0, gunluk_maliyet_volatilitesi=0.0,
            sozlesme_periyodu=1, dinamik_uretim_alt_stok_gun=8.0, dinamik_uretim_ust_stok_gun=16.0,
            rekabet_uyum_hizi=0.30, seed=1,
        )
        _, _, son_t, _ = run_dynamic_simulation(cfg, kobiler=[], tedarikciler=teds)
        # TED-DOLU 20 günlük stokta üretim kısmalı (2000 kalır)
        self.assertEqual(son_t["TED-DOLU"].urunler["URUN-01"].mevcut_stok, 2000.0)
        # TED-AZ 5 günlük stokta tam kapasite üretmeli (500 -> 600)
        self.assertEqual(son_t["TED-AZ"].urunler["URUN-01"].mevcut_stok, 600.0)
        # Rakip uyumu ile pahalı TED-DOLU fiyatı piyasa ortalamasına (125 TL) doğru çekilmeli
        self.assertLess(son_t["TED-DOLU"].urunler["URUN-01"].guncel_fiyat, 140.0)

    def test_4_supplier_stockout_and_non_negative_stock(self) -> None:
        # TED-UCUZ stoğu düşük (5), TED-ORTA stoğu bol (500) -> KOBİ 50 birim istediğinde TED-ORTA'ya gitmeli
        tedarikciler = {
            "TED-PAHALI": DynamicTedarikci(
                "TED-PAHALI", SEHIRLER[0], 200.0,
                {"URUN-01": TedarikciUrunDurumu("TED-PAHALI", "URUN-01", 100.0, 150.0, 0.5, 150.0, 150.0, 10.0, 500.0, 1000.0, 30, 0.08)},
            ),
            "TED-UCUZ": DynamicTedarikci(
                "TED-UCUZ", SEHIRLER[0], 200.0,
                {"URUN-01": TedarikciUrunDurumu("TED-UCUZ", "URUN-01", 60.0, 75.0, 0.25, 75.0, 75.0, 0.0, 5.0, 100.0, 30, 0.08)},
            ),
            "TED-ORTA": DynamicTedarikci(
                "TED-ORTA", SEHIRLER[0], 200.0,
                {"URUN-01": TedarikciUrunDurumu("TED-ORTA", "URUN-01", 80.0, 100.0, 0.25, 100.0, 100.0, 50.0, 500.0, 1000.0, 30, 0.08)},
            ),
        }
        kobi = DynamicKobi(
            kobi_id="K1",
            segment=KobiSegment.ORTA,
            konum=SEHIRLER[0],
            aylik_butce_tl=500_000.0,
            kalan_aylik_butce_tl=500_000.0,
            kalemler={
                "URUN-01": KobiUrunStoku("URUN-01", "TED-PAHALI", gunluk_tuketim=20.0, mevcut_stok=10.0, max_stok=100.0, yeniden_siparis_esigi=15.0)
            },
        )
        cfg = DynamicConfig(
            gun_sayisi=1,
            yillik_enflasyon=0.0,
            gunluk_maliyet_volatilitesi=0.0,
            karsilastirma_dagilimi_aktif=False,
            seed=3,
        )
        db = {
            ("TED-UCUZ", "URUN-01"): FaturaKaydi("TED-UCUZ", "URUN-01", 75.0, 30, 1),
            ("TED-ORTA", "URUN-01"): FaturaKaydi("TED-ORTA", "URUN-01", 100.0, 30, 1),
        }
        _, son_k, son_t, _ = run_dynamic_simulation(cfg, kobiler=[kobi], tedarikciler=tedarikciler, baslangic_fatura_db=db)
        self.assertEqual(son_k[0].kalemler["URUN-01"].mevcut_tedarikci, "TED-ORTA")
        self.assertGreaterEqual(son_t["TED-UCUZ"].urunler["URUN-01"].mevcut_stok, 0.0)

    def test_5_sme_segment_budgets_and_monthly_cap(self) -> None:
        cfg = DynamicConfig(gun_sayisi=30, kobi_sayisi=60, seed=42)
        kobiler, tedarikciler = generate_dynamic_market(cfg)

        kucuk = [k for k in kobiler if k.segment == KobiSegment.KUCUK]
        orta = [k for k in kobiler if k.segment == KobiSegment.ORTA]
        buyuk = [k for k in kobiler if k.segment == KobiSegment.BUYUK]
        self.assertTrue(kucuk and orta and buyuk)

        avg_b_k = sum(k.aylik_butce_tl for k in kucuk) / len(kucuk)
        avg_b_o = sum(k.aylik_butce_tl for k in orta) / len(orta)
        avg_b_b = sum(k.aylik_butce_tl for k in buyuk) / len(buyuk)
        self.assertLess(avg_b_k, avg_b_o)
        self.assertLess(avg_b_o, avg_b_b)

        _, son_k, _, _ = run_dynamic_simulation(cfg, kobiler=kobiler, tedarikciler=tedarikciler)
        for k in son_k:
            # Tek 30 günlük dönemde gerçek harcama aylık bütçeyi aşamaz
            self.assertLessEqual(k.toplam_gercek_harcama_tl, k.aylik_butce_tl + 0.01)

    def test_6_end_to_end_180_day_dynamic_run(self) -> None:
        cfg = DynamicConfig(gun_sayisi=180, kobi_sayisi=100, tedarikci_sayisi=18, urun_sayisi=20, seed=42)
        gunluk, kobiler, tedarikciler, ozet = run_dynamic_simulation(cfg)

        self.assertEqual(len(gunluk), 180)
        self.assertEqual(ozet.kobi_sayisi, 100)
        self.assertEqual(ozet.tedarikci_sayisi, 18)
        self.assertGreater(ozet.bitis_ort_fiyat_tl, ozet.baslangic_ort_fiyat_tl)
        self.assertGreater(ozet.periyodik_guncelleme, 0)
        self.assertGreater(ozet.esik_guncelleme, 0)
        self.assertGreater(ozet.toplam_tasarruf_tl, 0.0)
        self.assertEqual(set(ozet.segment_ozeti.keys()), {"kucuk", "orta", "buyuk"})
        self.assertEqual(len(ozet.bolge_ozeti), len(SEHIRLER))

        for t_obj in tedarikciler.values():
            for d in t_obj.urunler.values():
                self.assertFalse(math.isnan(d.guncel_fiyat))
                self.assertGreater(d.guncel_fiyat, 0.0)
                self.assertGreaterEqual(d.mevcut_stok, 0.0)

    def test_7_in_system_vs_non_system_sme_behavior(self) -> None:
        # Tüm tedarikçiler ortak; sistem içi KOBİ en ucuz TED-UCUZ'u görür ve geçer, sistem dışı KOBİ öneri almaz
        tedarikciler = {
            "TED-PAHALI": DynamicTedarikci(
                "TED-PAHALI", SEHIRLER[0], 200.0,
                urunler={"URUN-01": TedarikciUrunDurumu("TED-PAHALI", "URUN-01", 100.0, 150.0, 0.5, 150.0, 150.0, 100.0, 500.0, 1000.0, 30, 0.08)},
            ),
            "TED-ORTA": DynamicTedarikci(
                "TED-ORTA", SEHIRLER[0], 200.0,
                urunler={"URUN-01": TedarikciUrunDurumu("TED-ORTA", "URUN-01", 90.0, 110.0, 0.22, 110.0, 110.0, 100.0, 500.0, 1000.0, 30, 0.08)},
            ),
            "TED-UCUZ": DynamicTedarikci(
                "TED-UCUZ", SEHIRLER[0], 200.0,
                urunler={"URUN-01": TedarikciUrunDurumu("TED-UCUZ", "URUN-01", 60.0, 70.0, 0.16, 70.0, 70.0, 100.0, 500.0, 1000.0, 30, 0.08)},
            ),
        }
        k_ici = DynamicKobi(
            "K-ICI", KobiSegment.ORTA, SEHIRLER[0], 500_000.0, 500_000.0, sistemde_mi=True,
            kalemler={"URUN-01": KobiUrunStoku("URUN-01", "TED-PAHALI", 20.0, 10.0, 100.0, 15.0)},
        )
        k_disi = DynamicKobi(
            "K-DISI", KobiSegment.ORTA, SEHIRLER[0], 500_000.0, 500_000.0, sistemde_mi=False,
            kalemler={"URUN-01": KobiUrunStoku("URUN-01", "TED-PAHALI", 20.0, 10.0, 100.0, 15.0)},
        )
        cfg = DynamicConfig(
            gun_sayisi=1, yillik_enflasyon=0.0, gunluk_maliyet_volatilitesi=0.0,
            min_gecis_tasarruf_orani=0.05, karsilastirma_dagilimi_aktif=False, seed=1,
        )
        db = {
            ("TED-ORTA", "URUN-01"): FaturaKaydi("TED-ORTA", "URUN-01", 110.0, 30, 1),
            ("TED-UCUZ", "URUN-01"): FaturaKaydi("TED-UCUZ", "URUN-01", 70.0, 30, 1),
        }
        _, son_k, _, _ = run_dynamic_simulation(cfg, kobiler=[k_ici, k_disi], tedarikciler=tedarikciler, baslangic_fatura_db=db)

        # Sistem içi KOBİ tüm ortak tedarikçileri görür ve en ucuz TED-UCUZ'a geçer
        self.assertEqual(son_k[0].kalemler["URUN-01"].mevcut_tedarikci, "TED-UCUZ")
        self.assertEqual(son_k[0].oneri_ile_gecis_sayisi, 1)
        # Sistem dışı KOBİ öneri almaz ve mevcut tedarikçide kalır
        self.assertEqual(son_k[1].kalemler["URUN-01"].mevcut_tedarikci, "TED-PAHALI")
        self.assertEqual(son_k[1].oneri_ile_gecis_sayisi, 0)
        self.assertEqual(son_k[1].toplam_tasarruf_tl, 0.0)

    def test_8_switching_threshold_and_loyalty_cooldown(self) -> None:
        # %2 ucuz aday (98 TL vs 100 TL) %5 geçiş eşiğini geçememeli -> geçiş yok
        teds_1 = {
            "TED-A": DynamicTedarikci(
                "TED-A", SEHIRLER[0], 200.0,
                urunler={"URUN-01": TedarikciUrunDurumu("TED-A", "URUN-01", 80.0, 100.0, 0.25, 100.0, 100.0, 100.0, 500.0, 1000.0, 999, 0.50)},
            ),
            "TED-B-YUZDE2": DynamicTedarikci(
                "TED-B-YUZDE2", SEHIRLER[0], 200.0,
                urunler={"URUN-01": TedarikciUrunDurumu("TED-B-YUZDE2", "URUN-01", 78.0, 98.0, 0.25, 98.0, 98.0, 100.0, 500.0, 1000.0, 999, 0.50)},
            ),
        }
        kobi_1 = DynamicKobi(
            "K1", KobiSegment.ORTA, SEHIRLER[0], 500_000.0, 500_000.0, sistemde_mi=True,
            kalemler={"URUN-01": KobiUrunStoku("URUN-01", "TED-A", 20.0, 10.0, 100.0, 15.0)},
        )
        cfg = DynamicConfig(
            gun_sayisi=1, yillik_enflasyon=0.0, gunluk_maliyet_volatilitesi=0.0,
            min_gecis_tasarruf_orani=0.05, tedarikci_sadakat_gun=14, seed=1,
        )
        db_1 = {("TED-B-YUZDE2", "URUN-01"): FaturaKaydi("TED-B-YUZDE2", "URUN-01", 98.0, 30, 1)}
        _, son_1, _, _ = run_dynamic_simulation(cfg, kobiler=[kobi_1], tedarikciler=teds_1, baslangic_fatura_db=db_1)
        self.assertEqual(son_1[0].kalemler["URUN-01"].mevcut_tedarikci, "TED-A")
        self.assertEqual(son_1[0].oneri_ile_gecis_sayisi, 0)

        # %10 ucuz aday geçişi tetikler; son_gecis_gunu=0 iken 1. günde sadakat süresi (14g) dolmadığı için tekrar geçiş olmamalı
        teds_2 = {
            "TED-A": DynamicTedarikci(
                "TED-A", SEHIRLER[0], 200.0,
                urunler={"URUN-01": TedarikciUrunDurumu("TED-A", "URUN-01", 80.0, 100.0, 0.25, 100.0, 100.0, 100.0, 500.0, 1000.0, 999, 0.50)},
            ),
            "TED-B-YUZDE10": DynamicTedarikci(
                "TED-B-YUZDE10", SEHIRLER[0], 200.0,
                urunler={"URUN-01": TedarikciUrunDurumu("TED-B-YUZDE10", "URUN-01", 72.0, 90.0, 0.25, 90.0, 90.0, 100.0, 500.0, 1000.0, 999, 0.50)},
            ),
            "TED-C-YUZDE30": DynamicTedarikci(
                "TED-C-YUZDE30", SEHIRLER[0], 200.0,
                urunler={"URUN-01": TedarikciUrunDurumu("TED-C-YUZDE30", "URUN-01", 56.0, 70.0, 0.25, 70.0, 70.0, 100.0, 500.0, 1000.0, 999, 0.50)},
            ),
        }
        kobi_2 = DynamicKobi(
            "K2", KobiSegment.ORTA, SEHIRLER[0], 500_000.0, 500_000.0, sistemde_mi=True,
            kalemler={"URUN-01": KobiUrunStoku("URUN-01", "TED-B-YUZDE10", 20.0, 10.0, 100.0, 15.0, son_gecis_gunu=0)},
        )
        db_2 = {("TED-C-YUZDE30", "URUN-01"): FaturaKaydi("TED-C-YUZDE30", "URUN-01", 70.0, 30, 1)}
        _, son_2, _, _ = run_dynamic_simulation(cfg, kobiler=[kobi_2], tedarikciler=teds_2, baslangic_fatura_db=db_2)
        self.assertEqual(son_2[0].kalemler["URUN-01"].mevcut_tedarikci, "TED-B-YUZDE10")
        self.assertEqual(son_2[0].oneri_ile_gecis_sayisi, 0)

    def test_9_volume_discount_moq_and_payment_term_effective_price(self) -> None:
        cfg = DynamicConfig()
        # Kademeli fiyat: 50 br -> 100 TL, 120 br -> %3 indirim (97 TL), 260 br -> %6 indirim (94 TL)
        self.assertEqual(hesapla_kademeli_fiyat(100.0, 50.0, cfg), 100.0)
        self.assertEqual(hesapla_kademeli_fiyat(100.0, 120.0, cfg), 97.0)
        self.assertEqual(hesapla_kademeli_fiyat(100.0, 260.0, cfg), 94.0)

        # %45 enflasyonda 60 gün vade efektif maliyeti peşine göre belirgin düşürmeli
        ef_pesin = hesapla_efektif_fiyat(100.0, vade_gun=0, yillik_enflasyon=0.45, fire_orani=0.01, gecikme_olasiligi=0.05)
        ef_60g = hesapla_efektif_fiyat(100.0, vade_gun=60, yillik_enflasyon=0.45, fire_orani=0.01, gecikme_olasiligi=0.05)
        self.assertLess(ef_60g, ef_pesin * 0.95)

        # MOQ=150 olan ucuz tedarikçi küçük KOBİ'ye (max_stok=40) elenmeli; 0-MOQ tedarikçi seçilmeli
        teds = {
            "TED-MEVCUT": DynamicTedarikci(
                "TED-MEVCUT", SEHIRLER[0], 200.0, vade_gun=0, teslimat_suresi_gun=0, moq_birim=0.0,
                urunler={"URUN-01": TedarikciUrunDurumu("TED-MEVCUT", "URUN-01", 80.0, 120.0, 0.5, 120.0, 120.0, 100.0, 500.0, 1000.0, 30, 0.08)},
            ),
            "TED-YUKSEK-MOQ": DynamicTedarikci(
                "TED-YUKSEK-MOQ", SEHIRLER[0], 200.0, vade_gun=60, teslimat_suresi_gun=0, moq_birim=150.0,
                urunler={"URUN-01": TedarikciUrunDurumu("TED-YUKSEK-MOQ", "URUN-01", 50.0, 60.0, 0.2, 60.0, 60.0, 100.0, 500.0, 1000.0, 30, 0.08)},
            ),
            "TED-ESNEK": DynamicTedarikci(
                "TED-ESNEK", SEHIRLER[0], 200.0, vade_gun=30, teslimat_suresi_gun=0, moq_birim=0.0,
                urunler={"URUN-01": TedarikciUrunDurumu("TED-ESNEK", "URUN-01", 70.0, 90.0, 0.28, 90.0, 90.0, 100.0, 500.0, 1000.0, 30, 0.08)},
            ),
        }
        k_kucuk = DynamicKobi(
            "K-KUCUK", KobiSegment.KUCUK, SEHIRLER[0], 200_000.0, 200_000.0, sistemde_mi=True,
            kalemler={"URUN-01": KobiUrunStoku("URUN-01", "TED-MEVCUT", 4.0, 5.0, max_stok=40.0, yeniden_siparis_esigi=10.0)},
        )
        db = {
            ("TED-YUKSEK-MOQ", "URUN-01"): FaturaKaydi("TED-YUKSEK-MOQ", "URUN-01", 60.0, 60, 1),
            ("TED-ESNEK", "URUN-01"): FaturaKaydi("TED-ESNEK", "URUN-01", 90.0, 30, 1),
        }
        cfg_moq = replace(
            cfg, gun_sayisi=1, yillik_enflasyon=0.45, gunluk_maliyet_volatilitesi=0.0,
            karsilastirma_dagilimi_aktif=False, seed=1,
        )
        _, son_k, _, _ = run_dynamic_simulation(cfg_moq, kobiler=[k_kucuk], tedarikciler=teds, baslangic_fatura_db=db)
        self.assertEqual(son_k[0].kalemler["URUN-01"].mevcut_tedarikci, "TED-ESNEK")

    def test_10_calibrated_180_day_fill_rate_and_system_comparison(self) -> None:
        cfg = DynamicConfig(gun_sayisi=180, kobi_sayisi=100, tedarikci_sayisi=18, urun_sayisi=20, seed=42)
        _, _, _, ozet = run_dynamic_simulation(cfg)

        self.assertEqual(ozet.sistem_kobi_sayisi, 40)
        self.assertEqual(ozet.sistem_disi_kobi_sayisi, 60)
        self.assertGreaterEqual(ozet.fill_rate_pct, 80.0)
        self.assertLess(ozet.esik_guncelleme, 5000)

        ic = ozet.sistem_kiyaslama["sistem_ici"]
        dis = ozet.sistem_kiyaslama["sistem_disi"]
        self.assertGreater(float(ic["toplam_tasarruf_tl"]), 0.0)
        self.assertGreater(int(ic["oneri_ile_gecis_sayisi"]), 0)
        self.assertEqual(int(dis["oneri_ile_gecis_sayisi"]), 0)
        self.assertGreater(int(dis["manuel_gecis_sayisi"]), 0)
        self.assertGreater(float(ic["tasarruf_orani_pct"]), float(dis["tasarruf_orani_pct"]))

    def test_11_non_system_manual_search_period_and_price_shock(self) -> None:
        teds = {
            "TED-PAHALI": DynamicTedarikci(
                "TED-PAHALI", SEHIRLER[0], 200.0,
                urunler={"URUN-01": TedarikciUrunDurumu("TED-PAHALI", "URUN-01", 100.0, 120.0, 0.2, 120.0, 120.0, 100.0, 500.0, 1000.0, 999, 0.50)},
            ),
            "TED-UCUZ": DynamicTedarikci(
                "TED-UCUZ", SEHIRLER[0], 200.0,
                urunler={"URUN-01": TedarikciUrunDurumu("TED-UCUZ", "URUN-01", 70.0, 90.0, 0.28, 90.0, 90.0, 100.0, 500.0, 1000.0, 999, 0.50)},
            ),
        }

        # Senaryo A: 1. günde periyot (60g) dolmadı ve fiyat şoku yok -> manuel arama yapmaz
        k_bekle = DynamicKobi(
            "K-BEKLE", KobiSegment.ORTA, SEHIRLER[0], 500_000.0, 500_000.0, sistemde_mi=False,
            kalemler={"URUN-01": KobiUrunStoku("URUN-01", "TED-PAHALI", 20.0, 10.0, 100.0, 15.0, son_manuel_arama_gunu=0, son_alis_fiyati=120.0)},
        )
        cfg = DynamicConfig(
            gun_sayisi=1, yillik_enflasyon=0.0, gunluk_maliyet_volatilitesi=0.0,
            dis_kobi_arama_periyodu_gun=60,
            dis_kobi_zam_tepkisi_orani=0.15, dis_kobi_manuel_teklif_sayisi=2,
            dis_kobi_gecis_esigi=0.08, seed=1,
        )
        _, son_a, _, _ = run_dynamic_simulation(cfg, kobiler=[k_bekle], tedarikciler={k: v for k, v in teds.items()})
        self.assertEqual(son_a[0].kalemler["URUN-01"].mevcut_tedarikci, "TED-PAHALI")
        self.assertEqual(son_a[0].manuel_gecis_sayisi, 0)
        self.assertEqual(son_a[0].oneri_ile_gecis_sayisi, 0)

        # Senaryo B: Önceki alış 100 TL iken mevcut tedarikçi 120 TL (+%20 >= %15 zam tepkisi) -> manuel arama ve geçiş
        teds_b = {
            "TED-PAHALI": DynamicTedarikci(
                "TED-PAHALI", SEHIRLER[0], 200.0,
                urunler={"URUN-01": TedarikciUrunDurumu("TED-PAHALI", "URUN-01", 100.0, 120.0, 0.2, 120.0, 120.0, 100.0, 500.0, 1000.0, 999, 0.50)},
            ),
            "TED-UCUZ": DynamicTedarikci(
                "TED-UCUZ", SEHIRLER[0], 200.0,
                urunler={"URUN-01": TedarikciUrunDurumu("TED-UCUZ", "URUN-01", 70.0, 90.0, 0.28, 90.0, 90.0, 100.0, 500.0, 1000.0, 999, 0.50)},
            ),
        }
        k_zam = DynamicKobi(
            "K-ZAM", KobiSegment.ORTA, SEHIRLER[0], 500_000.0, 500_000.0, sistemde_mi=False,
            kalemler={"URUN-01": KobiUrunStoku("URUN-01", "TED-PAHALI", 20.0, 10.0, 100.0, 15.0, son_manuel_arama_gunu=0, son_alis_fiyati=100.0)},
        )
        _, son_b, _, _ = run_dynamic_simulation(cfg, kobiler=[k_zam], tedarikciler=teds_b)
        self.assertEqual(son_b[0].kalemler["URUN-01"].mevcut_tedarikci, "TED-UCUZ")
        self.assertEqual(son_b[0].manuel_gecis_sayisi, 1)
        self.assertEqual(son_b[0].oneri_ile_gecis_sayisi, 0)

        # Senaryo C: 60 gün çalıştırıldığında periyodik manuel arama tetiklenir
        teds_c = {
            "TED-PAHALI": DynamicTedarikci(
                "TED-PAHALI", SEHIRLER[0], 200.0,
                urunler={"URUN-01": TedarikciUrunDurumu("TED-PAHALI", "URUN-01", 100.0, 120.0, 0.2, 120.0, 120.0, 100.0, 500.0, 1000.0, 999, 0.50)},
            ),
            "TED-UCUZ": DynamicTedarikci(
                "TED-UCUZ", SEHIRLER[0], 200.0,
                urunler={"URUN-01": TedarikciUrunDurumu("TED-UCUZ", "URUN-01", 70.0, 90.0, 0.28, 90.0, 90.0, 100.0, 500.0, 1000.0, 999, 0.50)},
            ),
        }
        k_per = DynamicKobi(
            "K-PER", KobiSegment.ORTA, SEHIRLER[0], 500_000.0, 500_000.0, sistemde_mi=False,
            kalemler={"URUN-01": KobiUrunStoku("URUN-01", "TED-PAHALI", 20.0, 10.0, 100.0, 15.0, son_manuel_arama_gunu=0, son_alis_fiyati=120.0)},
        )
        cfg_60 = DynamicConfig(
            gun_sayisi=65, yillik_enflasyon=0.0, gunluk_maliyet_volatilitesi=0.0,
            dis_kobi_arama_periyodu_gun=60,
            dis_kobi_zam_tepkisi_orani=0.15, dis_kobi_manuel_teklif_sayisi=2,
            dis_kobi_gecis_esigi=0.08, seed=1,
        )
        _, son_c, _, _ = run_dynamic_simulation(cfg_60, kobiler=[k_per], tedarikciler=teds_c)
        self.assertEqual(son_c[0].kalemler["URUN-01"].mevcut_tedarikci, "TED-UCUZ")
        self.assertEqual(son_c[0].manuel_gecis_sayisi, 1)
        self.assertEqual(son_c[0].oneri_ile_gecis_sayisi, 0)

    def test_12_config_file_load_override_and_validation(self) -> None:
        cfg_file = load_dynamic_config(Path("simulation/config.json"))
        self.assertEqual(cfg_file, DynamicConfig())

        with tempfile.TemporaryDirectory() as tmp:
            custom_path = Path(tmp) / "custom_config.json"
            custom = replace(
                cfg_file,
                gun_sayisi=30,
                yillik_enflasyon=0.10,
                segment_kucuk=replace(cfg_file.segment_kucuk, pay=0.60),
            )
            save_dynamic_config(custom, custom_path)
            loaded = load_dynamic_config(custom_path)
            self.assertEqual(loaded, custom)
            gunluk, _, _, ozet = run_dynamic_simulation(loaded)
            self.assertEqual(len(gunluk), 30)
            self.assertEqual(ozet.gun_sayisi, 30)

        with self.assertRaises(ValueError):
            validate_dynamic_config(replace(cfg_file, min_radius_km=300.0, max_radius_km=100.0))
        with self.assertRaises(ValueError):
            validate_dynamic_config(replace(cfg_file, sistem_kobi_orani=1.5))
        with self.assertRaises(ValueError):
            validate_dynamic_config(replace(cfg_file, gun_sayisi=0))

    def test_13_supplier_product_diversity_and_coverage(self) -> None:
        cfg = DynamicConfig(gun_sayisi=60, kobi_sayisi=60, tedarikci_sayisi=18, urun_sayisi=20, seed=42)
        kobiler, tedarikciler = generate_dynamic_market(cfg)

        urun_sayilari = [len(t.urunler) for t in tedarikciler.values()]
        min_u = max(1, round(cfg.urun_sayisi * cfg.tedarikci_min_urun_orani))
        self.assertTrue(all(u >= min_u for u in urun_sayilari))
        # Çoğu tedarikçi tüm 20 ürünü birden taşımamalı (gerçekçi çeşitlilik)
        self.assertTrue(any(u < cfg.urun_sayisi for u in urun_sayilari))

        # Her KOBİ'nin sepetindeki her ürünün başlangıç tedarikçisi o ürünü taşımalı
        for k in kobiler:
            for u, kalem in k.kalemler.items():
                self.assertIn(u, tedarikciler[kalem.mevcut_tedarikci].urunler)

        _, _, _, ozet = run_dynamic_simulation(cfg, kobiler=kobiler, tedarikciler=tedarikciler)
        self.assertGreaterEqual(ozet.fill_rate_pct, 85.0)
        for stats in ozet.tedarikci_ozeti.values():
            self.assertIn("urun_cesit_sayisi", stats)
            self.assertGreaterEqual(int(stats["urun_cesit_sayisi"]), min_u)

    def test_14_inflation_indexed_budget_and_bounded_5year_spread(self) -> None:
        cfg = DynamicConfig(gun_sayisi=1825, kobi_sayisi=100, tedarikci_sayisi=18, urun_sayisi=20, seed=42)
        gunluk, son_k, son_t, ozet = run_dynamic_simulation(cfg)

        self.assertEqual(len(gunluk), 1825)
        # Bütçe enflasyona endekslendiği için 5 yılda fill rate yüksek kalmalı ve son günler donmamalı
        self.assertGreaterEqual(ozet.fill_rate_pct, 85.0)
        self.assertGreater(sum(g.karsilanan_talep_miktari for g in gunluk[-30:]), 0.0)
        # 5. yılda bütçe sıkışması sabit bütçedeki 733 bin patlamasına kıyasla çok düşük olmalı
        self.assertLess(ozet.butce_sikismasi_sayisi, 200_000)
        # Bütçeler enflasyonla yukarı güncellenmiş olmalı
        self.assertGreater(sum(k.aylik_butce_tl for k in son_k) / len(son_k), 50_000.0)

        # Ortak makro şok + ortalamaya dönüş ile aynı üründeki max/min fiyat makası makul kalmalı
        u1_fiyatlar = [t.urunler["URUN-01"].guncel_fiyat for t in son_t.values() if "URUN-01" in t.urunler]
        self.assertGreaterEqual(len(u1_fiyatlar), 2)
        oran = max(u1_fiyatlar) / min(u1_fiyatlar)
        self.assertLess(oran, 1.85)

    def test_15_counterfactual_twin_market_net_savings(self) -> None:
        cfg = DynamicConfig(gun_sayisi=120, kobi_sayisi=60, tedarikci_sayisi=12, urun_sayisi=15, seed=42)
        _, _, _, ozet = run_dynamic_simulation(cfg)
        self.assertTrue(ozet.ikiz_piyasa["aktif"])
        self.assertGreater(float(ozet.ikiz_piyasa["sistem_ici_net_tasarruf_tl"]), 0.0)
        self.assertGreater(float(ozet.ikiz_piyasa["ikiz_birim_maliyet_avantaji_pct"]), 0.0)

        # Sistem içi KOBİ oranı %0 iken ikiz tasarruf 0.0 olmalı
        cfg_yok = replace(cfg, sistem_kobi_orani=0.0)
        _, _, _, ozet_yok = run_dynamic_simulation(cfg_yok)
        self.assertEqual(float(ozet_yok.ikiz_piyasa["sistem_ici_net_tasarruf_tl"]), 0.0)

    def test_16_in_system_top5_list_and_best_of_3_selection(self) -> None:
        # 5 aday içinden sistem liste_max=5 verir, KOBİ 3'ünü seçip en ucuzunu alır (karsilastirma=3 >= 3 aday)
        teds = {
            "TED-PAHALI": DynamicTedarikci(
                "TED-PAHALI", SEHIRLER[0], 200.0,
                urunler={"URUN-01": TedarikciUrunDurumu("TED-PAHALI", "URUN-01", 100.0, 120.0, 0.2, 120.0, 120.0, 100.0, 500.0, 1000.0, 30, 0.08)},
            ),
            "TED-U1": DynamicTedarikci(
                "TED-U1", SEHIRLER[0], 200.0,
                urunler={"URUN-01": TedarikciUrunDurumu("TED-U1", "URUN-01", 70.0, 80.0, 0.14, 80.0, 80.0, 100.0, 500.0, 1000.0, 30, 0.08)},
            ),
            "TED-U2": DynamicTedarikci(
                "TED-U2", SEHIRLER[0], 200.0,
                urunler={"URUN-01": TedarikciUrunDurumu("TED-U2", "URUN-01", 75.0, 95.0, 0.26, 95.0, 95.0, 100.0, 500.0, 1000.0, 30, 0.08)},
            ),
            "TED-U3": DynamicTedarikci(
                "TED-U3", SEHIRLER[0], 200.0,
                urunler={"URUN-01": TedarikciUrunDurumu("TED-U3", "URUN-01", 80.0, 105.0, 0.31, 105.0, 105.0, 100.0, 500.0, 1000.0, 30, 0.08)},
            ),
        }
        # liste_max=5, karsilastirma=3 iken 3 aday da seçilip fiyat karşılaştırılır -> mutlaka en ucuz TED-U1 seçilmeli
        kobi = DynamicKobi(
            "K1", KobiSegment.ORTA, SEHIRLER[0], 500_000.0, 500_000.0, sistemde_mi=True,
            kalemler={"URUN-01": KobiUrunStoku("URUN-01", "TED-PAHALI", 20.0, 10.0, 100.0, 15.0)},
        )
        cfg = DynamicConfig(
            gun_sayisi=1, yillik_enflasyon=0.0, gunluk_maliyet_volatilitesi=0.0,
            min_gecis_tasarruf_orani=0.05,
            sistem_liste_max_tedarikci=5, sistem_kobi_karsilastirma_sayisi=3,
            karsilastirma_dagilimi_aktif=False, seed=7,
        )
        db = {
            ("TED-U1", "URUN-01"): FaturaKaydi("TED-U1", "URUN-01", 80.0, 30, 1),
            ("TED-U2", "URUN-01"): FaturaKaydi("TED-U2", "URUN-01", 95.0, 30, 1),
            ("TED-U3", "URUN-01"): FaturaKaydi("TED-U3", "URUN-01", 105.0, 30, 1),
        }
        _, son_k, _, _ = run_dynamic_simulation(cfg, kobiler=[kobi], tedarikciler=teds, baslangic_fatura_db=db)
        self.assertEqual(son_k[0].kalemler["URUN-01"].mevcut_tedarikci, "TED-U1")
        self.assertEqual(son_k[0].oneri_ile_gecis_sayisi, 1)

    def test_17_no_monopoly_in_any_city(self) -> None:
        cfg = DynamicConfig(gun_sayisi=30, kobi_sayisi=100, tedarikci_sayisi=18, urun_sayisi=20, seed=42)
        _, tedarikciler = generate_dynamic_market(cfg)
        urunler = [f"URUN-{i:02d}" for i in range(1, cfg.urun_sayisi + 1)]

        for sehir in SEHIRLER:
            sehir_teds = [
                t for t in tedarikciler.values()
                if haversine_km(sehir, t.konum) <= t.service_radius_km
            ]
            self.assertGreaterEqual(len(sehir_teds), 2, f"{sehir.sehir} için yeterli tedarikçi yok")
            for u in urunler:
                count_u = sum(1 for t in sehir_teds if u in t.urunler)
                self.assertGreaterEqual(
                    count_u, 2,
                    f"{sehir.sehir} için {u} ürününde tekel oluştu (sayı={count_u})",
                )

    def test_18_empty_invoice_db_cold_start_and_network_effect(self) -> None:
        # 1. Gün tek sistem içi KOBİ için DB tamamen 0 iken keşif kapalıyken hiç öneriyle geçiş yapılamaz
        cfg_tek = DynamicConfig(
            gun_sayisi=1, kobi_sayisi=1, tedarikci_sayisi=6, urun_sayisi=10,
            sistem_kobi_orani=1.0, kesif_slot_aktif=False, seed=42,
        )
        _, _, _, ozet_tek = run_dynamic_simulation(cfg_tek)
        self.assertEqual(ozet_tek.oneri_ile_gecis_sayisi, 0)

        # Çoklu KOBİ ile 1. günde DB boş başlayıp ilk faturalarla yavaşça dolmaya başlamalı (%50 altında)
        cfg_1 = DynamicConfig(gun_sayisi=1, kobi_sayisi=40, tedarikci_sayisi=12, urun_sayisi=10, sistem_kobi_orani=0.40, seed=42)
        gunluk_1, _, _, ozet_1 = run_dynamic_simulation(cfg_1)
        self.assertGreaterEqual(int(ozet_1.fatura_veritabani["toplam_yuklenen_fatura"]), 0)
        self.assertLess(gunluk_1[0].db_kapsama_pct, 50.0)

        # Ağ etkisi: yüksek katılım (%60) kritik kütle altı düşük katılıma (%5) göre hem daha yüksek DB kapsaması,
        # hem KOBİ başına daha çok öneri geçişi hem de daha yüksek net tasarruf oranına ulaşmalı
        cfg_low = DynamicConfig(gun_sayisi=180, kobi_sayisi=80, tedarikci_sayisi=18, urun_sayisi=20, sistem_kobi_orani=0.05, seed=42)
        cfg_high = DynamicConfig(gun_sayisi=180, kobi_sayisi=80, tedarikci_sayisi=18, urun_sayisi=20, sistem_kobi_orani=0.60, seed=42)
        _, _, _, oz_low = run_dynamic_simulation(cfg_low)
        _, _, _, oz_high = run_dynamic_simulation(cfg_high)
        self.assertGreater(
            float(oz_high.fatura_veritabani["son_gun_kapsama_pct"]),
            float(oz_low.fatura_veritabani["son_gun_kapsama_pct"]),
        )
        self.assertGreater(
            oz_high.oneri_ile_gecis_sayisi / max(1, oz_high.sistem_kobi_sayisi),
            oz_low.oneri_ile_gecis_sayisi / max(1, oz_low.sistem_kobi_sayisi),
        )
        self.assertGreater(
            float(oz_high.ikiz_piyasa["sistem_ici_net_tasarruf_orani_pct"]),
            float(oz_low.ikiz_piyasa["sistem_ici_net_tasarruf_orani_pct"]),
        )

    def test_19_lead_time_in_transit_and_defect_rate(self) -> None:
        # 4 gün teslimat süresi, %0 gecikme, %10 fire ile Day 1 siparişi Day 5'te depoya girmeli ve arada çift sipariş açmamalı
        teds = {
            "TED-01": DynamicTedarikci(
                "TED-01", SEHIRLER[0], 200.0, vade_gun=0, teslimat_suresi_gun=4,
                gecikme_olasiligi=0.0, fire_orani=0.10, moq_birim=0.0,
                urunler={"URUN-01": TedarikciUrunDurumu("TED-01", "URUN-01", 80.0, 100.0, 0.25, 100.0, 100.0, 500.0, 2000.0, 5000.0, 30, 0.08)},
            )
        }
        kobi = DynamicKobi(
            "K-YOL", KobiSegment.ORTA, SEHIRLER[0], 500_000.0, 500_000.0, sistemde_mi=False,
            kalemler={"URUN-01": KobiUrunStoku("URUN-01", "TED-01", gunluk_tuketim=5.0, mevcut_stok=20.0, max_stok=100.0, yeniden_siparis_esigi=25.0)},
        )
        cfg_3 = DynamicConfig(
            gun_sayisi=3, yillik_enflasyon=0.0, gunluk_maliyet_volatilitesi=0.0,
            gunluk_tuketim_dalgalanma_min=1.0, gunluk_tuketim_dalgalanma_max=1.0, seed=1,
        )
        _, son_3, _, _ = run_dynamic_simulation(cfg_3, kobiler=[copy.deepcopy(kobi)], tedarikciler=copy.deepcopy(teds))
        # İlk gün sipariş verildi (1 siparis); 2. ve 3. gün yolda stok pozisyonu > eşik olduğu için çift sipariş açılmamalı
        self.assertEqual(son_3[0].siparis_sayisi, 1)
        self.assertEqual(len(son_3[0].kalemler["URUN-01"].yoldaki_siparisler), 1)
        # Day 3 stok: 20 - 15 = 5.0 (henüz teslim edilmedi)
        self.assertEqual(son_3[0].kalemler["URUN-01"].mevcut_stok, 5.0)

        cfg_5 = replace(cfg_3, gun_sayisi=5)
        _, son_5, _, _ = run_dynamic_simulation(cfg_5, kobiler=[copy.deepcopy(kobi)], tedarikciler=copy.deepcopy(teds))
        # Day 5 başında yoldaki 85 * (1 - 0.10) = 76.5 sağlam birim depoya girer, Day 5 tüketimi 5 çıkar
        self.assertEqual(len(son_5[0].kalemler["URUN-01"].yoldaki_siparisler), 0)
        self.assertGreater(son_5[0].kalemler["URUN-01"].mevcut_stok, 50.0)

    def test_20_staggered_randomized_manual_search_days(self) -> None:
        cfg = DynamicConfig(gun_sayisi=180, kobi_sayisi=100, tedarikci_sayisi=18, urun_sayisi=20, seed=42)
        kobiler, _ = generate_dynamic_market(cfg)
        dis_kobiler = [k for k in kobiler if not k.sistemde_mi]
        son_arama_gunleri = {kal.son_manuel_arama_gunu for k in dis_kobiler for kal in k.kalemler.values()}
        araliklar = {kal.manuel_arama_araligi_gun for k in dis_kobiler for kal in k.kalemler.values()}
        self.assertGreater(len(son_arama_gunleri), 10)
        self.assertGreater(len(araliklar), 10)

        _, _, _, _, tl = _run_dynamic_core(cfg, record_timeline=True)
        assert tl is not None
        days = tl["days"]
        man_per_day = [
            sum(1 for e in d["edge_updates"] if e[3] == "manual")
            for d in days
        ]
        total_man = sum(man_per_day)
        self.assertGreater(total_man, 0)
        # Dağıtılmış başlangıç fazı sayesinde ilk 59 günde de manuel geçişler gerçekleşmeli
        self.assertGreater(sum(man_per_day[:59]), 0)
        # Tek bir günde senkron yığılma toplam manuel geçişlerin %20'sini aşmamalı
        self.assertLessEqual(max(man_per_day), total_man * 0.20)

    def test_21_product_level_twin_comparison_and_in_system_manual_fallback(self) -> None:
        # 1) Boş fatura DB'de %20 zam gören sistem içi KOBİ manuel yedek aramayla geçip DB'ye fatura yüklemeli
        teds_fb = {
            "TED-PAHALI": DynamicTedarikci(
                "TED-PAHALI", SEHIRLER[0], 200.0, vade_gun=0, teslimat_suresi_gun=0, gecikme_olasiligi=0.0, fire_orani=0.0,
                urunler={"URUN-01": TedarikciUrunDurumu("TED-PAHALI", "URUN-01", 100.0, 120.0, 0.2, 120.0, 120.0, 100.0, 500.0, 1000.0, 999, 0.50)},
            ),
            "TED-UCUZ": DynamicTedarikci(
                "TED-UCUZ", SEHIRLER[0], 200.0, vade_gun=0, teslimat_suresi_gun=0, gecikme_olasiligi=0.0, fire_orani=0.0,
                urunler={"URUN-01": TedarikciUrunDurumu("TED-UCUZ", "URUN-01", 70.0, 90.0, 0.28, 90.0, 90.0, 100.0, 500.0, 1000.0, 999, 0.50)},
            ),
        }
        k_fb = DynamicKobi(
            "K-FB", KobiSegment.ORTA, SEHIRLER[0], 500_000.0, 500_000.0, sistemde_mi=True,
            kalemler={"URUN-01": KobiUrunStoku("URUN-01", "TED-PAHALI", 20.0, 10.0, 100.0, 15.0, son_alis_fiyati=100.0)},
        )
        cfg_fb = DynamicConfig(
            gun_sayisi=1, yillik_enflasyon=0.0, gunluk_maliyet_volatilitesi=0.0,
            kesif_slot_aktif=False,
            dis_kobi_zam_tepkisi_orani=0.15, dis_kobi_manuel_teklif_sayisi=2, dis_kobi_gecis_esigi=0.08, seed=1,
        )
        _, son_k_fb, _, oz_fb = run_dynamic_simulation(cfg_fb, kobiler=[k_fb], tedarikciler=teds_fb)
        self.assertEqual(son_k_fb[0].kalemler["URUN-01"].mevcut_tedarikci, "TED-UCUZ")
        self.assertEqual(son_k_fb[0].manuel_gecis_sayisi, 1)
        self.assertEqual(son_k_fb[0].oneri_ile_gecis_sayisi, 0)
        self.assertGreaterEqual(int(oz_fb.fatura_veritabani["toplam_yuklenen_fatura"]), 1)

        # 2) Ürün bazlı ikiz piyasa hesaplaması ucuz/pahalı ürün sepet kaymasından sahte fark üretmemeli
        teds_mix = {
            "TED-01": DynamicTedarikci(
                "TED-01", SEHIRLER[0], 200.0, vade_gun=0, teslimat_suresi_gun=1, gecikme_olasiligi=0.0, fire_orani=0.0,
                urunler={
                    "URUN-UCUZ": TedarikciUrunDurumu("TED-01", "URUN-UCUZ", 40.0, 50.0, 0.25, 50.0, 50.0, 500.0, 5000.0, 10000.0, 999, 0.50),
                    "URUN-PAHALI": TedarikciUrunDurumu("TED-01", "URUN-PAHALI", 200.0, 250.0, 0.25, 250.0, 250.0, 500.0, 5000.0, 10000.0, 999, 0.50),
                },
            )
        }
        k_mix = DynamicKobi(
            "K-MIX", KobiSegment.ORTA, SEHIRLER[0], 500_000.0, 500_000.0, sistemde_mi=True,
            kalemler={
                "URUN-UCUZ": KobiUrunStoku("URUN-UCUZ", "TED-01", 10.0, 5.0, 80.0, 20.0),
                "URUN-PAHALI": KobiUrunStoku("URUN-PAHALI", "TED-01", 10.0, 30.0, 120.0, 20.0),
            },
        )
        cfg_mix = DynamicConfig(gun_sayisi=10, yillik_enflasyon=0.0, gunluk_maliyet_volatilitesi=0.0, seed=1)
        _, _, _, oz_mix = run_dynamic_simulation(cfg_mix, kobiler=[k_mix], tedarikciler=teds_mix)
        self.assertEqual(float(oz_mix.ikiz_piyasa["sistem_ici_net_tasarruf_tl"]), 0.0)

    def test_22_savings_distribution_median_and_outliers(self) -> None:
        stats = hesapla_tasarruf_dagilimi([-5.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 12.0])
        self.assertEqual(stats["kobi_sayisi"], 8)
        self.assertEqual(stats["medyan_pct"], 1.75)
        self.assertEqual(stats["min_pct"], -5.0)
        self.assertEqual(stats["max_pct"], 12.0)
        self.assertEqual(stats["alt_uc_kobi_sayisi"], 1)
        self.assertEqual(stats["ust_uc_kobi_sayisi"], 1)
        self.assertEqual(stats["negatif_kobi_sayisi"], 1)
        band = stats["band_dagilimi"]
        assert isinstance(band, dict)
        self.assertEqual(sum(int(v) for v in band.values()), 8)

        _, _, _, ozet = run_dynamic_simulation(DynamicConfig(gun_sayisi=60, kobi_sayisi=60, seed=42))
        dag = ozet.ikiz_piyasa["kobi_dagilimi"]
        assert isinstance(dag, dict)
        self.assertEqual(dag["kobi_sayisi"], ozet.sistem_kobi_sayisi)
        self.assertLessEqual(float(dag["min_pct"]), float(dag["medyan_pct"]))
        self.assertLessEqual(float(dag["medyan_pct"]), float(dag["max_pct"]))
        dag_band = dag["band_dagilimi"]
        assert isinstance(dag_band, dict)
        self.assertEqual(sum(int(v) for v in dag_band.values()), ozet.sistem_kobi_sayisi)

    def test_23_canonical_5plus1_lever1_normal_defaults(self) -> None:
        cfg_def = DynamicConfig()
        self.assertEqual(cfg_def.sistem_liste_max_tedarikci, 6)
        self.assertTrue(cfg_def.kesif_slot_aktif)
        self.assertEqual(cfg_def.kesif_slot_sayisi, 1)
        self.assertTrue(cfg_def.teklif_geri_bildirimi_aktif)
        self.assertTrue(cfg_def.karsilastirma_dagilimi_aktif)
        self.assertEqual(cfg_def.karsilastirma_ort, 2.0)
        self.assertEqual(cfg_def.karsilastirma_std, 0.70)
        self.assertFalse(hasattr(cfg_def, "nowcasting_aktif"))
        self.assertFalse(hasattr(cfg_def, "capraz_sku_aktif"))
        self.assertEqual(load_dynamic_config(Path("simulation/config.json")), cfg_def)

        cfg_run = DynamicConfig(gun_sayisi=120, kobi_sayisi=80, tedarikci_sayisi=16, urun_sayisi=30, seed=42)
        _, _, _, oz = run_dynamic_simulation(cfg_run)
        self.assertGreater(float(oz.fatura_veritabani["son_gun_kapsama_pct"]), 50.0)
        self.assertGreater(int(oz.fatura_veritabani["teklif_geri_bildirimi_sayisi"]), 0)
        self.assertGreater(float(oz.ikiz_piyasa["sistem_ici_net_tasarruf_tl"]), 0.0)
        self.assertGreater(float(oz.ikiz_piyasa["sistem_ici_net_tasarruf_orani_pct"]), 0.0)

    def test_24_quote_feedback_and_normal_comparison_count(self) -> None:
        rng = random.Random(42)
        draws = [ornekle_karsilastirma_sayisi(rng, 3, ort=2.0, std=0.70) for _ in range(2000)]
        self.assertTrue(all(d in (1, 2, 3) for d in draws))
        c1, c2, c3 = draws.count(1), draws.count(2), draws.count(3)
        self.assertGreater(c2, len(draws) * 0.45)
        self.assertGreater(c1, len(draws) * 0.15)
        self.assertGreater(c3, len(draws) * 0.15)

        cfg = DynamicConfig(
            gun_sayisi=120,
            kobi_sayisi=80,
            tedarikci_sayisi=24,
            urun_sayisi=15,
            min_radius_km=150.0,
            max_radius_km=260.0,
            teklif_geri_bildirimi_aktif=True,
            kesif_slot_aktif=True,
            karsilastirma_dagilimi_aktif=True,
            seed=42,
        )
        _, _, _, oz = run_dynamic_simulation(cfg)
        fv = oz.fatura_veritabani
        self.assertGreater(int(fv["teklif_geri_bildirimi_sayisi"]), 0)
        dag_k = fv["karsilastirma_dagilimi"]
        assert isinstance(dag_k, dict)
        self.assertGreater(int(dag_k.get(1, 0)), 0)
        self.assertGreater(int(dag_k.get(2, 0)), int(dag_k.get(3, 0)))
        self.assertGreater(float(fv["son_gun_kapsama_pct"]), 0.0)
        self.assertGreater(float(oz.ikiz_piyasa["sistem_ici_net_tasarruf_tl"]), 0.0)

        # Yeterli aday olduğunda (4+ uygun tedarikçi), motorda mod=2 normal dağılımı baskın olmalı
        teds_bol = {
            "TED-PAHALI": DynamicTedarikci(
                "TED-PAHALI", SEHIRLER[0], 200.0, vade_gun=0, teslimat_suresi_gun=0, gecikme_olasiligi=0.0, fire_orani=0.0,
                urunler={"URUN-01": TedarikciUrunDurumu("TED-PAHALI", "URUN-01", 100.0, 150.0, 0.5, 150.0, 150.0, 500.0, 5000.0, 10000.0, 999, 0.5)},
            ),
            **{
                f"TED-U{i}": DynamicTedarikci(
                    f"TED-U{i}", SEHIRLER[0], 200.0, vade_gun=0, teslimat_suresi_gun=0, gecikme_olasiligi=0.0, fire_orani=0.0,
                    urunler={"URUN-01": TedarikciUrunDurumu(f"TED-U{i}", "URUN-01", 60.0, 90.0, 0.5, 90.0, 90.0, 500.0, 5000.0, 10000.0, 999, 0.5)},
                )
                for i in range(1, 5)
            },
        }
        db_bol = {
            (f"TED-U{i}", "URUN-01"): FaturaKaydi(f"TED-U{i}", "URUN-01", 90.0, 0, 1)
            for i in range(1, 5)
        }
        kobiler_bol = [
            DynamicKobi(
                f"K-{j}", KobiSegment.ORTA, SEHIRLER[0], 500_000.0, 500_000.0, sistemde_mi=True,
                kalemler={"URUN-01": KobiUrunStoku("URUN-01", "TED-PAHALI", 20.0, 10.0, 100.0, 15.0)},
            )
            for j in range(120)
        ]
        cfg_bol = DynamicConfig(
            gun_sayisi=1, yillik_enflasyon=0.0, gunluk_maliyet_volatilitesi=0.0,
            karsilastirma_dagilimi_aktif=True, seed=42,
        )
        _, _, _, oz_bol = run_dynamic_simulation(
            cfg_bol, kobiler=kobiler_bol, tedarikciler=teds_bol, baslangic_fatura_db=db_bol
        )
        dag_bol = oz_bol.fatura_veritabani["karsilastirma_dagilimi"]
        assert isinstance(dag_bol, dict)
        self.assertGreater(int(dag_bol.get(2, 0)), int(dag_bol.get(1, 0)))
        self.assertGreater(int(dag_bol.get(2, 0)), int(dag_bol.get(3, 0)))


if __name__ == "__main__":
    unittest.main()
