"""Muse Glimmer Tedarikçi/Teklif Uygunluk Sınıflandırıcısı birim testleri."""

from __future__ import annotations

import io
import json
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch
import urllib.error

from simulation.dynamic_sim import DynamicConfig, run_dynamic_simulation
from simulation.supplier_classifier import (
    ClassifierGirdisi,
    KobiMetadata,
    MuseClassifierConfig,
    MuseSupplierClassifier,
    TedarikciMetadata,
    TeklifSinifi,
    kaydet_sft_jsonl,
    kural_tabanli_kobi_agirliklari,
    kural_tabanli_siniflandir,
    load_muse_config,
    normalize_tercih_agirliklari,
    olasilik_dagilimi_hesapla,
    olasilikla_tekrarsiz_sec,
    sentetik_ornekler_uret,
    temizle_ve_parse_json,
)


def _ornek_girdi(**overrides: object) -> ClassifierGirdisi:
    base: dict[str, object] = {
        "kobi_id": "KOBI-001",
        "segment": "orta",
        "kobi_sehir": "Kocaeli",
        "kalan_butce_tl": 120_000.0,
        "urun": "URUN-01",
        "istenen_miktar": 60.0,
        "max_stok": 180.0,
        "mevcut_efektif_fiyat": 110.0,
        "tedarikci_id": "TED-03",
        "tedarikci_sehir": "Kocaeli",
        "mesafe_km": 22.5,
        "servis_yaricapi_km": 140.0,
        "fatura_fiyat": 95.0,
        "fatura_yasi_gun": 6,
        "vade_gun": 60,
        "teslimat_suresi_gun": 2,
        "gecikme_olasiligi": 0.08,
        "fire_orani": 0.01,
        "moq_birim": 0.0,
        "son_stok_yok_sayisi": 0,
        "oncelik_notu": "dengeli",
    }
    base.update(overrides)
    return ClassifierGirdisi(**base)  # type: ignore[arg-type]


class _FakeHTTPResponse:
    def __init__(self, body: dict[str, object]) -> None:
        self._raw = json.dumps(body, ensure_ascii=False).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self) -> _FakeHTTPResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


class TestSupplierClassifier(unittest.TestCase):
    def test_1_think_tag_stripping_and_json_parsing(self) -> None:
        raw = (
            "<think>\nMevcut fiyat 110 TL, aday 95 TL + 60g vade.\n</think>\n"
            "```json\n"
            '{"label": "oncelikli", "confidence": 0.94, "skor": 91.5, "nedenler": ["%15 ucuz", "60g vade"]}\n'
            "```"
        )
        parsed = temizle_ve_parse_json(raw)
        self.assertEqual(parsed["label"], "oncelikli")
        self.assertEqual(parsed["confidence"], 0.94)
        self.assertEqual(parsed["skor"], 91.5)

        raw_unclosed = '<think>yarim kalan dusunce {"sahte": 1}\n</think> {"label": "uygun", "skor": 65}'
        parsed2 = temizle_ve_parse_json(raw_unclosed)
        self.assertEqual(parsed2["label"], "uygun")

    def test_2_rule_based_classification_covers_all_four_classes(self) -> None:
        g_oncelikli = _ornek_girdi(fatura_fiyat=90.0, vade_gun=60, teslimat_suresi_gun=2, fatura_yasi_gun=4)
        g_uygun = _ornek_girdi(fatura_fiyat=106.0, vade_gun=30, teslimat_suresi_gun=3, fatura_yasi_gun=20)
        g_riskli = _ornek_girdi(
            fatura_fiyat=105.0,
            fatura_yasi_gun=65,
            vade_gun=30,
            teslimat_suresi_gun=6,
            gecikme_olasiligi=0.12,
            fire_orani=0.02,
            son_stok_yok_sayisi=1,
            oncelik_notu="acil teslimat gerekli",
        )
        g_red_moq = _ornek_girdi(moq_birim=250.0, max_stok=100.0)
        g_red_radius = _ornek_girdi(mesafe_km=210.0, servis_yaricapi_km=140.0)

        r_onc = kural_tabanli_siniflandir(g_oncelikli)
        r_uyg = kural_tabanli_siniflandir(g_uygun)
        r_rsk = kural_tabanli_siniflandir(g_riskli)
        r_moq = kural_tabanli_siniflandir(g_red_moq)
        r_rad = kural_tabanli_siniflandir(g_red_radius)

        self.assertEqual(r_onc.label, TeklifSinifi.ONCELIKLI)
        self.assertEqual(r_uyg.label, TeklifSinifi.UYGUN)
        self.assertEqual(r_rsk.label, TeklifSinifi.RISKLI)
        self.assertEqual(r_moq.label, TeklifSinifi.RED)
        self.assertEqual(r_rad.label, TeklifSinifi.RED)

    def test_3_mocked_openai_compatible_api_call_and_ranking(self) -> None:
        cfg = MuseClassifierConfig(
            base_url="https://openrouter.ai/api/v1",
            api_key="test-key",
            model_id="meta/muse-glimmer-30b",
            reasoning_effort="low",
        )
        clf = MuseSupplierClassifier(cfg)
        captured_requests: list[tuple[str, dict[str, object], dict[str, str]]] = []

        responses = [
            {"choices": [{"message": {"content": '<think>riskli</think>{"label":"riskli","confidence":0.72,"skor":38,"nedenler":["Bayat fatura"]}'}}]},
            {"choices": [{"message": {"content": '{"label":"oncelikli","confidence":0.95,"skor":92,"nedenler":["Cok ucuz ve 60g vade"]}'}}]},
        ]

        def _fake_urlopen(req, timeout=20.0):  # type: ignore[no-untyped-def]
            body = json.loads(req.data.decode("utf-8"))
            hdrs = {k.lower(): v for k, v in req.header_items()}
            captured_requests.append((req.full_url, body, hdrs))
            return _FakeHTTPResponse(responses.pop(0))

        c_risk = _ornek_girdi(tedarikci_id="TED-RISK", fatura_yasi_gun=75)
        c_best = _ornek_girdi(tedarikci_id="TED-BEST", fatura_fiyat=85.0)

        with patch("simulation.supplier_classifier.urllib.request.urlopen", side_effect=_fake_urlopen):
            ranked = clf.siniflandir_liste([c_risk, c_best], fallback_aktif=False)

        self.assertEqual(len(captured_requests), 2)
        url, payload, hdrs = captured_requests[0]
        self.assertEqual(url, "https://openrouter.ai/api/v1/chat/completions")
        self.assertEqual(hdrs["authorization"], "Bearer test-key")
        self.assertEqual(payload["reasoning"], {"effort": "low"})
        self.assertEqual(ranked[0].tedarikci_id, "TED-BEST")
        self.assertEqual(ranked[0].label, TeklifSinifi.ONCELIKLI)
        self.assertEqual(ranked[0].kaynak, "muse_api")
        self.assertEqual(ranked[1].tedarikci_id, "TED-RISK")

    def test_4_api_error_graceful_fallback_and_key_masking(self) -> None:
        cfg = MuseClassifierConfig(api_key="mock-mask-1234", model_id="meta/muse-glimmer-30b")
        rep = repr(cfg)
        self.assertNotIn("mock-mask", rep)
        self.assertIn("***1234", rep)

        clf = MuseSupplierClassifier(cfg)
        http_err = urllib.error.HTTPError(
            url="https://openrouter.ai/api/v1/chat/completions",
            code=503,
            msg="Service Unavailable",
            hdrs=None,  # type: ignore[arg-type]
            fp=io.BytesIO(b"unavailable"),
        )
        with patch("simulation.supplier_classifier.urllib.request.urlopen", side_effect=http_err):
            res = clf.siniflandir(_ornek_girdi(), fallback_aktif=True)
        self.assertEqual(res.kaynak, "kural_yedek")
        self.assertIn(res.label, list(TeklifSinifi))

        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                "MUSE_API_BASE_URL=https://api.together.xyz/v1/\n"
                "MUSE_API_KEY=buraya_kendi_api_keyinizi_yazin\n"
                "MUSE_MODEL_ID=meta/muse-glimmer-30b\n",
                encoding="utf-8",
            )
            with patch.dict("os.environ", {}, clear=True):
                loaded = load_muse_config(env_file)
            self.assertEqual(loaded.base_url, "https://api.together.xyz/v1")
            self.assertEqual(loaded.api_key, "")

    def test_5_synthetic_examples_and_sft_jsonl_export(self) -> None:
        ornekler = sentetik_ornekler_uret(adet=10, seed=42)
        self.assertEqual(len(ornekler), 10)
        clf = MuseSupplierClassifier(MuseClassifierConfig(api_key=""))
        ciftler = [(g, clf.siniflandir(g, fallback_aktif=True)) for g in ornekler]

        with tempfile.TemporaryDirectory() as tmp:
            out = kaydet_sft_jsonl(ciftler, Path(tmp) / "train_sft.jsonl")
            lines = out.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 10)
            row = json.loads(lines[0])
            self.assertEqual(len(row["messages"]), 3)
            ans = json.loads(row["messages"][2]["content"])
            self.assertIn(ans["label"], {"oncelikli", "uygun", "riskli", "red"})

    def test_6_softmax_probability_distribution_and_price_dominance(self) -> None:
        norm = normalize_tercih_agirliklari(fiyat=0.25, vade=0.35, hiz=0.20, kalite=0.20, yuk_denge=0.05)
        self.assertGreaterEqual(norm.fiyat, 0.50)
        self.assertAlmostEqual(norm.fiyat + norm.vade + norm.hiz + norm.kalite + norm.yuk_denge, 1.0, places=4)

        kobi = KobiMetadata(
            kobi_id="KOBI-TEST",
            segment="orta",
            sehir="Kocaeli",
            urun="URUN-01",
            istenen_miktar=80.0,
            max_stok=180.0,
            kalan_butce_tl=90_000.0,
            mevcut_efektif_fiyat=110.0,
            oncelik_notu="en dusuk fiyat ve hiz",
        )
        agirlik = kural_tabanli_kobi_agirliklari(kobi)
        self.assertGreaterEqual(agirlik.fiyat, 0.50)

        tedarikciler = [
            TedarikciMetadata("TED-01", "Kocaeli", 15.0, 120.0, 88.0, fatura_yasi_gun=4, vade_gun=45, teslimat_suresi_gun=2, fire_orani=0.01),
            TedarikciMetadata("TED-02", "Kocaeli", 20.0, 120.0, 93.0, fatura_yasi_gun=5, vade_gun=60, teslimat_suresi_gun=2, fire_orani=0.008),
            TedarikciMetadata("TED-03", "Bursa", 45.0, 120.0, 96.0, fatura_yasi_gun=8, vade_gun=30, teslimat_suresi_gun=3, fire_orani=0.012),
            TedarikciMetadata("TED-04", "Istanbul", 35.0, 120.0, 99.0, fatura_yasi_gun=12, vade_gun=30, teslimat_suresi_gun=4, fire_orani=0.015),
            TedarikciMetadata("TED-05", "Sakarya", 40.0, 120.0, 102.0, fatura_yasi_gun=20, vade_gun=30, teslimat_suresi_gun=3, fire_orani=0.01),
            TedarikciMetadata("TED-06", "Kocaeli", 18.0, 120.0, 88.0, fatura_yasi_gun=4, vade_gun=45, teslimat_suresi_gun=2, fire_orani=0.01, son_7g_yonlendirme=18),
            TedarikciMetadata("TED-07", "Yalova", 50.0, 120.0, 107.0, fatura_yasi_gun=30, vade_gun=0, teslimat_suresi_gun=5, fire_orani=0.02),
        ]
        dagilim = olasilik_dagilimi_hesapla(kobi, tedarikciler, agirlik, sicaklik=0.18)
        self.assertEqual(len(dagilim), 7)
        self.assertAlmostEqual(sum(float(d["olasilik_yuzde"]) for d in dagilim), 100.0, places=2)
        self.assertEqual(dagilim[0]["tedarikci_id"], "TED-01")
        # Aynı fiyatta ama son 7 günde aşırı yüklenmiş TED-06 daha düşük olasılık alır
        olasilik_map = {str(d["tedarikci_id"]): float(d["olasilik"]) for d in dagilim}
        self.assertGreater(olasilik_map["TED-01"], olasilik_map["TED-06"])
        self.assertGreater(olasilik_map["TED-07"], 0.0)

        # Düşük sıcaklık daha keskin odaklanma üretir
        keskin = olasilik_dagilimi_hesapla(kobi, tedarikciler, agirlik, sicaklik=0.08)
        yaygin = olasilik_dagilimi_hesapla(kobi, tedarikciler, agirlik, sicaklik=0.35)
        self.assertGreater(float(keskin[0]["olasilik"]), float(yaygin[0]["olasilik"]))

        secilen5 = olasilikla_tekrarsiz_sec(
            [(str(d["tedarikci_id"]), float(d["olasilik"])) for d in dagilim], 5, random.Random(42)
        )
        self.assertEqual(len(secilen5), 5)
        self.assertEqual(len(set(secilen5)), 5)

    def test_7_muse_weight_extraction_and_sim_probability_mode(self) -> None:
        cfg = MuseClassifierConfig(api_key="test-key", model_id="meta/muse-glimmer-30b")
        clf = MuseSupplierClassifier(cfg)
        raw_api = {
            "choices": [
                {
                    "message": {
                        "content": "<think>kısa analiz</think>"
                        + json.dumps(
                            {"fiyat": 0.25, "vade": 0.35, "hiz": 0.20, "kalite": 0.20, "aciklama": "nakit baskılı"}
                        )
                    }
                }
            ]
        }

        class _MockResp:
            def __enter__(self) -> _MockResp:
                return self

            def __exit__(self, *args: object) -> None:
                return None

            def read(self) -> bytes:
                return json.dumps(raw_api).encode("utf-8")

        kobi = KobiMetadata("KOBI-9", "kucuk", "Bursa", "URUN-02", 50.0, 120.0, 20_000.0, 95.0, "vade ve fiyat")
        tedler = [
            TedarikciMetadata(f"TED-{i:02d}", "Bursa", 15.0 + i, 120.0, 82.0 + i * 2.5, fatura_yasi_gun=5)
            for i in range(1, 7)
        ]
        with patch("simulation.supplier_classifier.urllib.request.urlopen", return_value=_MockResp()):
            sonuc = clf.tedarikci_olasiliklari_uret(
                kobi, tedler, sicaklik=0.18, secim_adedi=5, kesif_havuzu=["TED-99"], rng=random.Random(7)
            )
        w_out = sonuc["tercih_agirliklari"]
        self.assertEqual(w_out["kaynak"], "muse_api")
        self.assertGreaterEqual(float(w_out["fiyat"]), 0.50)
        self.assertAlmostEqual(float(sonuc["olasilik_toplam_yuzde"]), 100.0, places=2)
        self.assertEqual(len(sonuc["nihai_liste"]), 6)
        self.assertEqual(sonuc["kesif_1"], "TED-99")

        sim_cfg = DynamicConfig(
            gun_sayisi=45,
            kobi_sayisi=40,
            tedarikci_sayisi=12,
            urun_sayisi=10,
            sistem_kobi_orani=0.45,
            olasiliksal_secim_aktif=True,
            olasilik_sicaklik_T=0.18,
            seed=42,
        )
        _, _, _, ozet_1 = run_dynamic_simulation(sim_cfg)
        _, _, _, ozet_2 = run_dynamic_simulation(sim_cfg)
        self.assertGreater(float(ozet_1.fatura_veritabani["son_gun_kapsama_pct"]), 0.0)
        self.assertTrue(bool(ozet_1.ikiz_piyasa["aktif"]))
        self.assertEqual(
            ozet_1.ikiz_piyasa["sistem_ici_net_tasarruf_tl"],
            ozet_2.ikiz_piyasa["sistem_ici_net_tasarruf_tl"],
        )


if __name__ == "__main__":
    unittest.main()
