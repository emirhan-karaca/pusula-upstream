"""Muse Glimmer Teacher -> PyTorch Student Listwise Neural Classifier testleri."""

from __future__ import annotations

import json
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch

from simulation.dynamic_sim import DynamicConfig, run_dynamic_simulation
from simulation.neural_classifier import (
    FEATURE_NAMES,
    NeuralSupplierClassifier,
    distill_vakalari_uret,
    distill_veri_seti_olustur,
    egit_neural_classifier,
    extract_candidate_features,
    glimmer_ogretmen_etiketle,
)
from simulation.supplier_classifier import (
    KobiMetadata,
    MuseClassifierConfig,
    MuseSupplierClassifier,
    TedarikciMetadata,
)


def _ornek_kobi(not_metni: str = "en dusuk fiyat oncelikli") -> KobiMetadata:
    return KobiMetadata(
        kobi_id="KOBI-101",
        segment="orta",
        sehir="Kocaeli",
        urun="URUN-01",
        istenen_miktar=80.0,
        max_stok=180.0,
        kalan_butce_tl=85_000.0,
        mevcut_efektif_fiyat=110.0,
        oncelik_notu=not_metni,
    )


def _ornek_adaylar(sayisi: int = 6) -> list[TedarikciMetadata]:
    return [
        TedarikciMetadata(
            tedarikci_id=f"TED-{i:02d}",
            sehir="Kocaeli",
            mesafe_km=15.0 + i * 5.0,
            servis_yaricapi_km=140.0,
            efektif_fiyat=round(84.0 + i * 3.8, 2),
            fatura_yasi_gun=4 + i * 2,
            vade_gun=60 if i % 2 == 1 else 30,
            teslimat_suresi_gun=2 + (i % 4),
            gecikme_olasiligi=0.06 + (i * 0.015),
            fire_orani=0.008 + (i * 0.002),
            moq_birim=10.0,
            son_stok_yok_sayisi=0,
            son_7g_yonlendirme=i,
        )
        for i in range(1, sayisi + 1)
    ]


class TestNeuralSupplierClassifier(unittest.TestCase):
    def test_1_feature_extraction_and_dataset_generation_with_resume(self) -> None:
        kobi = _ornek_kobi()
        adaylar = _ornek_adaylar(6)
        feats = extract_candidate_features(kobi, adaylar)
        self.assertEqual(len(feats), 6)
        self.assertEqual(len(feats[0]), len(FEATURE_NAMES))
        self.assertEqual(len(FEATURE_NAMES), 20)

        with tempfile.TemporaryDirectory() as tmp:
            yol = Path(tmp) / "distill.jsonl"
            ozet1 = distill_veri_seti_olustur(yol, adet=12, seed=42, mod="sentetik", resume=True)
            self.assertEqual(ozet1["toplam_vaka"], 12)
            self.assertEqual(ozet1["yeni_uretilen"], 12)
            self.assertEqual(ozet1["sentetik_sayisi"], 12)

            ozet2 = distill_veri_seti_olustur(yol, adet=20, seed=42, mod="sentetik", resume=True)
            self.assertEqual(ozet2["toplam_vaka"], 20)
            self.assertEqual(ozet2["yeni_uretilen"], 8)
            satirlar = yol.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(satirlar), 20)
            ilk = json.loads(satirlar[0])
            self.assertAlmostEqual(sum(ilk["target_probs"]), 1.0, places=4)

    def test_2_mocked_muse_glimmer_teacher_distillation_and_usage_tracking(self) -> None:
        kobi = _ornek_kobi()
        adaylar = _ornek_adaylar(4)
        sahte_resp = {
            "choices": [
                {
                    "message": {
                        "content": "<think>fiyatı inceledim</think>\n"
                        + json.dumps(
                            {
                                "olasiliklar": {
                                    "TED-01": 45.0,
                                    "TED-02": 30.0,
                                    "TED-03": 15.0,
                                    "TED-04": 10.0,
                                }
                            }
                        )
                    }
                }
            ],
            "usage": {"prompt_tokens": 810, "completion_tokens": 240},
        }

        class _MockResp:
            def __enter__(self) -> _MockResp:
                return self

            def __exit__(self, *args: object) -> None:
                return None

            def read(self) -> bytes:
                return json.dumps(sahte_resp).encode("utf-8")

        def _mock_urlopen(req: object, timeout: float | None = None) -> _MockResp:
            raw_body = json.loads(req.data.decode("utf-8"))  # type: ignore[attr-defined]
            user_json = json.loads(raw_body["messages"][1]["content"])
            aday_idler = [str(a["id"]) for a in user_json["adaylar"]]
            olasilik_map = {tid: max(5.0, 50.0 - idx * 8.0) for idx, tid in enumerate(aday_idler)}
            payload = {
                "choices": [
                    {
                        "message": {
                            "content": "<think>fiyatı inceledim</think>\n"
                            + json.dumps({"olasiliklar": olasilik_map})
                        }
                    }
                ],
                "usage": {"prompt_tokens": 810, "completion_tokens": 240},
            }

            class _DynResp:
                def __enter__(self) -> _DynResp:
                    return self

                def __exit__(self, *args: object) -> None:
                    return None

                def read(self) -> bytes:
                    return json.dumps(payload).encode("utf-8")

            return _DynResp()  # type: ignore[return-value]

        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                "MUSE_API_BASE_URL=https://openrouter.ai/api/v1\n"
                "MUSE_API_KEY=test-key\n"
                "MUSE_MODEL_ID=meta/muse-glimmer-30b\n",
                encoding="utf-8",
            )
            yol = Path(tmp) / "muse_distill.jsonl"
            with patch("simulation.supplier_classifier.urllib.request.urlopen", side_effect=_mock_urlopen):
                ozet = distill_veri_seti_olustur(
                    yol, adet=4, seed=42, mod="muse", env_file=str(env_file), resume=False
                )
            self.assertEqual(ozet["muse_api_sayisi"], 4)
            self.assertEqual(ozet["prompt_tokens"], 810 * 4)
            self.assertEqual(ozet["completion_tokens"], 240 * 4)

            # Tekil etiketleme doğrulaması
            clf = MuseSupplierClassifier(MuseClassifierConfig(api_key="test-key"))
            with patch("simulation.supplier_classifier.urllib.request.urlopen", side_effect=_mock_urlopen):
                probs, kaynak, usage = glimmer_ogretmen_etiketle(clf, kobi, adaylar, fallback_aktif=False)
            self.assertEqual(kaynak, "muse_api")
            self.assertEqual(usage["prompt_tokens"], 810)
            self.assertAlmostEqual(sum(probs.values()), 1.0, places=4)
            self.assertGreater(probs["TED-01"], probs["TED-04"])

    def test_3_pytorch_student_training_convergence_and_checkpoint_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_yol = Path(tmp) / "train_150.jsonl"
            model_yol = Path(tmp) / "student.pt"
            distill_veri_seti_olustur(data_yol, adet=150, seed=42, mod="sentetik", resume=False)
            ozet = egit_neural_classifier(data_yol, model_yol, epochs=80, hidden_dim=64, seed=42)
            self.assertLess(float(ozet["val_kl_loss"]), 0.05)
            self.assertGreaterEqual(float(ozet["val_top1_uyum_pct"]), 75.0)
            self.assertTrue(model_yol.exists())

            yuklu = NeuralSupplierClassifier.yukle(model_yol)
            vaka_k, vaka_aday = distill_vakalari_uret(adet=2, seed=99, min_aday=6, max_aday=8)[0]
            dag = yuklu.olasilik_dagilimi_hesapla(vaka_k, vaka_aday)
            self.assertAlmostEqual(sum(float(d["olasilik_yuzde"]) for d in dag), 100.0, places=2)
            paket = yuklu.tedarikci_olasiliklari_uret(
                vaka_k, vaka_aday, secim_adedi=5, kesif_havuzu=["TED-EX"], rng=random.Random(42)
            )
            self.assertEqual(len(paket["secilen_db_5"]), 5)
            self.assertEqual(paket["kesif_1"], "TED-EX")
            self.assertEqual(len(paket["nihai_liste"]), 6)

    def test_4_variable_candidate_count_and_load_sensitivity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_yol = Path(tmp) / "train_80.jsonl"
            model_yol = Path(tmp) / "student.pt"
            distill_veri_seti_olustur(data_yol, adet=80, seed=42, mod="sentetik", resume=False)
            egit_neural_classifier(data_yol, model_yol, epochs=60, hidden_dim=48, seed=42)
            yuklu = NeuralSupplierClassifier.yukle(model_yol)

            kobi = _ornek_kobi()
            for n in (3, 7, 15):
                aday_n = _ornek_adaylar(n)
                dag_n = yuklu.olasilik_dagilimi_hesapla(kobi, aday_n)
                self.assertEqual(len(dag_n), n)
                self.assertAlmostEqual(sum(float(d["olasilik_yuzde"]) for d in dag_n), 100.0, places=2)

            # Aynı fiyatlı iki adaydan 7 günlük yönlendirme yükü az olan daha yüksek olasılık almalı
            iki_aday = [
                TedarikciMetadata("TED-SERIN", "Kocaeli", 20.0, 120.0, 88.0, fatura_yasi_gun=5, son_7g_yonlendirme=0),
                TedarikciMetadata("TED-YUKLU", "Kocaeli", 20.0, 120.0, 88.0, fatura_yasi_gun=5, son_7g_yonlendirme=15),
                TedarikciMetadata("TED-PAHALI", "Kocaeli", 25.0, 120.0, 102.0, fatura_yasi_gun=15, son_7g_yonlendirme=1),
            ]
            dag2 = yuklu.olasilik_dagilimi_hesapla(kobi, iki_aday)
            p_map = {str(d["tedarikci_id"]): float(d["olasilik"]) for d in dag2}
            self.assertGreater(p_map["TED-SERIN"], p_map["TED-YUKLU"])
            self.assertGreater(p_map["TED-SERIN"], p_map["TED-PAHALI"])

    def test_5_dynamic_sim_neural_mode_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_yol = Path(tmp) / "train_60.jsonl"
            model_yol = Path(tmp) / "student.pt"
            distill_veri_seti_olustur(data_yol, adet=60, seed=42, mod="sentetik", resume=False)
            egit_neural_classifier(data_yol, model_yol, epochs=45, hidden_dim=48, seed=42)

            cfg = DynamicConfig(
                gun_sayisi=45,
                kobi_sayisi=36,
                tedarikci_sayisi=12,
                urun_sayisi=10,
                sistem_kobi_orani=0.45,
                olasiliksal_secim_aktif=True,
                neural_model_yolu=str(model_yol),
                seed=42,
            )
            _, _, _, ozet1 = run_dynamic_simulation(cfg)
            _, _, _, ozet2 = run_dynamic_simulation(cfg)
            self.assertGreater(float(ozet1.fatura_veritabani["son_gun_kapsama_pct"]), 0.0)
            self.assertTrue(bool(ozet1.ikiz_piyasa["aktif"]))
            self.assertEqual(
                ozet1.ikiz_piyasa["sistem_ici_net_tasarruf_tl"],
                ozet2.ikiz_piyasa["sistem_ici_net_tasarruf_tl"],
            )

    def test_6_pure_neural_json_parity_with_pytorch(self) -> None:
        from simulation.neural_lite import PureNeuralSupplierClassifier, export_pt_to_json

        with tempfile.TemporaryDirectory() as tmp:
            data_yol = Path(tmp) / "train_60.jsonl"
            pt_yol = Path(tmp) / "student.pt"
            json_yol = Path(tmp) / "student.json"
            distill_veri_seti_olustur(data_yol, adet=60, seed=42, mod="sentetik", resume=False)
            egit_neural_classifier(data_yol, pt_yol, epochs=30, hidden_dim=32, seed=42)
            export_pt_to_json(pt_yol, json_yol)

            pt_clf = NeuralSupplierClassifier.yukle(pt_yol)
            lite_clf = PureNeuralSupplierClassifier.yukle(json_yol)

            kobi = _ornek_kobi("acil teslimat ve fiyat")
            adaylar = _ornek_adaylar(6)
            d_pt = {r["tedarikci_id"]: float(r["olasilik"]) for r in pt_clf.olasilik_dagilimi_hesapla(kobi, adaylar)}
            d_lite = {r["tedarikci_id"]: float(r["olasilik"]) for r in lite_clf.olasilik_dagilimi_hesapla(kobi, adaylar)}
            for tid in d_pt:
                self.assertLess(abs(d_pt[tid] - d_lite[tid]), 1e-4)


if __name__ == "__main__":
    unittest.main()
