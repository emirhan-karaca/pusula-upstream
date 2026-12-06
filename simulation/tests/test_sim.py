"""Çoklu ürün sepeti ve tedarikçi servis yarıçapı birim testleri."""

from __future__ import annotations

import unittest

from simulation.sim import (
    AlimKalemi,
    Kobi,
    Konum,
    Tedarikci,
    build_supplier_price_table,
    generate_market,
    run_simulation,
)

IST = Konum(41.0369, 28.9850, "İstanbul")
ANK = Konum(39.9334, 32.8597, "Ankara")  # İstanbul'dan ~350 km uzakta


def _suppliers(*names: str, radius: float = 200.0) -> dict[str, Tedarikci]:
    return {name: Tedarikci(name, IST, radius) for name in names}


class TestMultiProductWithRadiusSimulation(unittest.TestCase):
    def test_1_price_table_averages_per_supplier_and_product(self) -> None:
        kobiler = [
            Kobi("K1", IST, [AlimKalemi("URUN-01", "TED-A", 100.0, 10.0), AlimKalemi("URUN-02", "TED-A", 50.0, 10.0)]),
            Kobi("K2", IST, [AlimKalemi("URUN-01", "TED-A", 120.0, 20.0), AlimKalemi("URUN-02", "TED-B", 40.0, 10.0)]),
        ]
        tablo = build_supplier_price_table(kobiler)
        self.assertEqual(tablo[("TED-A", "URUN-01")].ortalama_alis_fiyati, 110.0)
        self.assertEqual(tablo[("TED-A", "URUN-01")].kobi_sayisi, 2)
        self.assertEqual(tablo[("TED-A", "URUN-02")].ortalama_alis_fiyati, 50.0)
        self.assertEqual(tablo[("TED-B", "URUN-02")].ortalama_alis_fiyati, 40.0)

    def test_2_only_non_current_strictly_cheaper_on_same_product(self) -> None:
        kobiler = [
            Kobi("K1", IST, [AlimKalemi("URUN-01", "TED-A", 100.0, 50.0)]),
            Kobi("K2", IST, [AlimKalemi("URUN-01", "TED-B", 90.0, 50.0)]),   # aynı ürün, daha ucuz
            Kobi("K3", IST, [AlimKalemi("URUN-01", "TED-C", 100.0, 50.0)]),  # eşit -> önerilmemeli
            Kobi("K4", IST, [AlimKalemi("URUN-02", "TED-D", 30.0, 50.0)]),   # farklı ürün -> karışmamalı
        ]
        tedarikciler = _suppliers("TED-A", "TED-B", "TED-C", "TED-D")
        sonuclar, _, _ = run_simulation(kobiler, tedarikciler, seed=42)
        k1 = sonuclar[0]
        kalem = k1.kalem_sonuclari[0]
        self.assertEqual(kalem.aday_tedarikciler, ["TED-B"])
        self.assertEqual(kalem.secilen_tedarikci, "TED-B")
        self.assertEqual(k1.mevcut_aylik_gider, 5000.0)
        self.assertEqual(k1.yeni_aylik_gider, 4500.0)
        self.assertEqual(k1.aylik_tasarruf_tl, 500.0)
        self.assertEqual(k1.gidere_gore_tasarruf_orani_pct, 10.0)

    def test_3_no_recommendation_when_no_supplier_cheaper_on_product(self) -> None:
        kobiler = [
            Kobi("K1", IST, [AlimKalemi("URUN-01", "TED-A", 80.0, 40.0)]),
            Kobi("K2", IST, [AlimKalemi("URUN-01", "TED-B", 95.0, 40.0)]),
            Kobi("K3", IST, [AlimKalemi("URUN-01", "TED-C", 105.0, 40.0)]),
        ]
        tedarikciler = _suppliers("TED-A", "TED-B", "TED-C")
        sonuclar, _, _ = run_simulation(kobiler, tedarikciler, seed=42)
        k1 = sonuclar[0]
        kalem = k1.kalem_sonuclari[0]
        self.assertEqual(kalem.aday_tedarikciler, [])
        self.assertIsNone(kalem.secilen_tedarikci)
        self.assertEqual(k1.aylik_tasarruf_tl, 0.0)
        self.assertEqual(k1.gidere_gore_tasarruf_orani_pct, 0.0)
        self.assertIn("öneri yok", kalem.bildirim.lower())

    def test_4_uniform_selection_across_three_cheaper_suppliers(self) -> None:
        kobiler = [
            Kobi("REF-1", IST, [AlimKalemi("URUN-01", "TED-1", 80.0, 100.0)]),
            Kobi("REF-2", IST, [AlimKalemi("URUN-01", "TED-2", 90.0, 100.0)]),
            Kobi("REF-3", IST, [AlimKalemi("URUN-01", "TED-3", 100.0, 100.0)]),
        ] + [
            Kobi(f"K-{i:03d}", IST, [AlimKalemi("URUN-01", "TED-4", 120.0, 100.0)])
            for i in range(1, 601)
        ]
        tedarikciler = _suppliers("TED-1", "TED-2", "TED-3", "TED-4")
        sonuclar, _, _ = run_simulation(kobiler, tedarikciler, seed=42)
        sayac = {"TED-1": 0, "TED-2": 0, "TED-3": 0}
        for s in sonuclar[3:]:
            kalem = s.kalem_sonuclari[0]
            self.assertEqual(set(kalem.aday_tedarikciler), {"TED-1", "TED-2", "TED-3"})
            self.assertIsNotNone(kalem.secilen_tedarikci)
            sayac[kalem.secilen_tedarikci] += 1  # type: ignore[index]

        self.assertEqual(sum(sayac.values()), 600)
        for ted, adet in sayac.items():
            self.assertGreaterEqual(adet, 150, f"{ted} beklenenden az seçildi: {adet}")
            self.assertLessEqual(adet, 250, f"{ted} beklenenden fazla seçildi: {adet}")

    def test_5_end_to_end_100_smes_with_service_radius(self) -> None:
        kobiler, tedarikciler = generate_market(
            kobi_sayisi=100,
            tedarikci_sayisi=18,
            urun_sayisi=20,
            min_urun=5,
            max_urun=15,
            min_radius_km=80.0,
            max_radius_km=260.0,
            seed=42,
        )
        sonuclar, ozet, _ = run_simulation(kobiler, tedarikciler, seed=42)

        self.assertEqual(ozet.kobi_sayisi, 100)
        self.assertEqual(ozet.tedarikci_sayisi, 18)
        self.assertGreaterEqual(ozet.min_kobi_urun_sayisi, 5)
        self.assertLessEqual(ozet.max_kobi_urun_sayisi, 15)
        self.assertGreater(ozet.menzil_nedeniyle_elenen_ucuz_eslesme_sayisi, 0)

        for k in kobiler:
            self.assertGreaterEqual(len(k.kalemler), 5)
            self.assertLessEqual(len(k.kalemler), 15)
            urun_adlari = [kalem.urun for kalem in k.kalemler]
            self.assertEqual(len(urun_adlari), len(set(urun_adlari)))

        for k_sonuc in sonuclar:
            for kalem in k_sonuc.kalem_sonuclari:
                if kalem.secilen_tedarikci is not None:
                    self.assertIsNotNone(kalem.secilen_mesafe_km)
                    self.assertLessEqual(
                        kalem.secilen_mesafe_km,  # type: ignore[arg-type]
                        tedarikciler[kalem.secilen_tedarikci].service_radius_km,
                    )

        beklenen_mevcut = round(sum(k.mevcut_aylik_gider for k in sonuclar), 2)
        beklenen_tasarruf = round(sum(k.aylik_tasarruf_tl for k in sonuclar), 2)
        self.assertEqual(ozet.toplam_mevcut_aylik_gider_tl, beklenen_mevcut)
        self.assertEqual(ozet.toplam_aylik_tasarruf_tl, beklenen_tasarruf)
        self.assertEqual(
            ozet.ortalama_aylik_tasarruf_tum_kobiler_tl,
            round(beklenen_tasarruf / 100, 2),
        )
        self.assertEqual(
            ozet.ortalama_gidere_gore_tasarruf_orani_tum_kobiler_pct,
            round(sum(k.gidere_gore_tasarruf_orani_pct for k in sonuclar) / 100, 2),
        )
        alanlar = [k for k in sonuclar if k.oneri_alan_urun_sayisi > 0]
        self.assertEqual(
            ozet.ortalama_gidere_gore_tasarruf_orani_tasarruf_edenler_pct,
            round(sum(k.gidere_gore_tasarruf_orani_pct for k in alanlar) / len(alanlar), 2),
        )

    def test_6_service_radius_excludes_out_of_range_cheaper_supplier(self) -> None:
        # K1 İstanbul'da. TED-UZAK Ankara'da (yarıçap 100 km -> elenmeli), TED-YAKIN İstanbul'da (yarıçap 50 km -> seçilmeli)
        tedarikciler = {
            "TED-MEVCUT": Tedarikci("TED-MEVCUT", IST, 50.0),
            "TED-YAKIN": Tedarikci("TED-YAKIN", IST, 50.0),
            "TED-UZAK": Tedarikci("TED-UZAK", ANK, 100.0),
        }
        kobiler = [
            Kobi("K1", IST, [AlimKalemi("URUN-01", "TED-MEVCUT", 100.0, 100.0)]),
            Kobi("K2", IST, [AlimKalemi("URUN-01", "TED-YAKIN", 90.0, 100.0)]),
            Kobi("K3", ANK, [AlimKalemi("URUN-01", "TED-UZAK", 50.0, 100.0)]),
        ]
        sonuclar, _, _ = run_simulation(kobiler, tedarikciler, seed=42)
        k1_kalem = sonuclar[0].kalem_sonuclari[0]
        self.assertEqual(k1_kalem.aday_tedarikciler, ["TED-YAKIN"])
        self.assertEqual(k1_kalem.secilen_tedarikci, "TED-YAKIN")
        self.assertEqual(k1_kalem.menzil_disi_ucuz_aday_sayisi, 1)

        # Sadece menzil dışı ucuz tedarikçi varsa öneri yapılmamalı
        kobiler_tek_uzak = [
            Kobi("K1", IST, [AlimKalemi("URUN-01", "TED-MEVCUT", 100.0, 100.0)]),
            Kobi("K3", ANK, [AlimKalemi("URUN-01", "TED-UZAK", 50.0, 100.0)]),
        ]
        sonuclar_2, _, _ = run_simulation(kobiler_tek_uzak, tedarikciler, seed=42)
        k1_kalem_2 = sonuclar_2[0].kalem_sonuclari[0]
        self.assertIsNone(k1_kalem_2.secilen_tedarikci)
        self.assertEqual(k1_kalem_2.aylik_tasarruf_tl, 0.0)
        self.assertEqual(k1_kalem_2.menzil_disi_ucuz_aday_sayisi, 1)


if __name__ == "__main__":
    unittest.main()
