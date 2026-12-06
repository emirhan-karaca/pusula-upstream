"""Saf-Python (PyTorch bağımlılığı olmadan) Listwise Softmax sinir ağı çıkarımı ve ağırlık dışa aktarımı."""

from __future__ import annotations

import json
import math
from pathlib import Path
import random

from simulation.supplier_classifier import (
    KobiMetadata,
    TedarikciMetadata,
    olasilikla_tekrarsiz_sec,
)

FEATURE_NAMES: tuple[str, ...] = (
    "rel_price_gain",
    "gap_to_best_price",
    "price_z_rel",
    "vade_norm",
    "teslimat_norm",
    "gecikme_norm",
    "fire_norm",
    "fatura_yasi_norm",
    "mesafe_ratio",
    "moq_ratio",
    "stok_yok_norm",
    "yuk_7g_log",
    "seg_kucuk",
    "seg_orta",
    "seg_buyuk",
    "butce_baskisi",
    "not_fiyat",
    "not_vade",
    "not_hiz",
    "not_kalite",
)

_INV_SQRT2 = 1.0 / math.sqrt(2.0)


def _clamp(val: float, low: float, high: float) -> float:
    return max(low, min(high, val))


def extract_candidate_features_lite(
    kobi: KobiMetadata, tedarikciler: list[TedarikciMetadata]
) -> list[list[float]]:
    """Saf-Python 20 özellik çıkarımı (`neural_classifier.extract_candidate_features` ile birebir)."""
    if not tedarikciler:
        return []

    ef_list = [max(1e-6, float(t.efektif_fiyat)) for t in tedarikciler]
    mean_ef = sum(ef_list) / len(ef_list)
    min_ef = min(ef_list)
    ref_ef = float(kobi.mevcut_efektif_fiyat) if kobi.mevcut_efektif_fiyat > 0.0 else mean_ef

    seg = kobi.segment.strip().lower()
    seg_kucuk = 1.0 if seg == "kucuk" else 0.0
    seg_orta = 1.0 if seg == "orta" else 0.0
    seg_buyuk = 1.0 if seg == "buyuk" else 0.0

    tahmini_tutar = max(0.0, float(kobi.istenen_miktar)) * max(0.0, ref_ef)
    butce_baskisi = 1.0 if (tahmini_tutar > 0.0 and kobi.kalan_butce_tl < tahmini_tutar * 2.0) else 0.0

    not_kucuk = kobi.oncelik_notu.lower()
    not_fiyat = 1.0 if any(k in not_kucuk for k in ("ucuz", "fiyat", "tasarruf")) else 0.0
    not_vade = 1.0 if any(k in not_kucuk for k in ("vade", "nakit")) else 0.0
    not_hiz = 1.0 if any(k in not_kucuk for k in ("acil", "hız", "hiz")) else 0.0
    not_kalite = 1.0 if any(k in not_kucuk for k in ("kalite", "fire")) else 0.0

    rows: list[list[float]] = []
    max_stok = max(1.0, float(kobi.max_stok))
    for t in tedarikciler:
        ef = max(1e-6, float(t.efektif_fiyat))
        fatura_yas = 30 if t.fatura_yasi_gun is None else max(0, min(90, int(t.fatura_yasi_gun)))
        rows.append(
            [
                _clamp((ref_ef - ef) / max(1e-6, ref_ef), -0.5, 0.5),
                _clamp((ef - min_ef) / max(1e-6, min_ef), 0.0, 0.5),
                _clamp((mean_ef - ef) / max(1e-6, mean_ef), -0.5, 0.5),
                _clamp(float(t.vade_gun) / 90.0, 0.0, 1.0),
                max(0.0, 1.0 - max(0, t.teslimat_suresi_gun - 1) / 8.0),
                max(0.0, 1.0 - float(t.gecikme_olasiligi) / 0.35),
                max(0.0, 1.0 - float(t.fire_orani) / 0.06),
                max(0.0, 1.0 - fatura_yas / 90.0),
                _clamp(float(t.mesafe_km) / max(1.0, float(t.servis_yaricapi_km)), 0.0, 1.5),
                _clamp(float(t.moq_birim) / max_stok, 0.0, 1.5),
                _clamp(max(0, t.son_stok_yok_sayisi) / 3.0, 0.0, 1.0),
                math.log1p(max(0, t.son_7g_yonlendirme)) / 3.0,
                seg_kucuk,
                seg_orta,
                seg_buyuk,
                butce_baskisi,
                not_fiyat,
                not_vade,
                not_hiz,
                not_kalite,
            ]
        )
    return rows


def _linear(x: list[float], weight: list[list[float]], bias: list[float]) -> list[float]:
    return [
        sum(xi * wi for xi, wi in zip(x, row_w)) + bi
        for row_w, bi in zip(weight, bias)
    ]


def _layernorm_gelu(x: list[float], gamma: list[float], beta: list[float], eps: float = 1e-5) -> list[float]:
    n = len(x)
    mean = sum(x) / n
    var = sum((xi - mean) * (xi - mean) for xi in x) / n
    inv_std = 1.0 / math.sqrt(var + eps)
    out: list[float] = []
    for xi, g, b in zip(x, gamma, beta):
        h = ((xi - mean) * inv_std) * g + b
        out.append(0.5 * h * (1.0 + math.erf(h * _INV_SQRT2)))
    return out


class PureNeuralSupplierClassifier:
    """PyTorch kurulmamış Docker imajlarında çalışan sıfır-bağımlılıklı sinir ağı çıkarımı."""

    def __init__(self, weights_payload: dict[str, object]) -> None:
        self.feature_names: list[str] = [str(x) for x in weights_payload["feature_names"]]  # type: ignore[index]
        self.feat_mean: list[float] = [float(x) for x in weights_payload["feat_mean"]]  # type: ignore[index]
        self.feat_std: list[float] = [float(x) for x in weights_payload["feat_std"]]  # type: ignore[index]
        self.metrics: dict[str, object] = dict(weights_payload.get("metrics", {}))  # type: ignore[arg-type]
        layers = weights_payload["layers"]  # type: ignore[index]
        self.w0: list[list[float]] = layers["l0_weight"]  # type: ignore[index]
        self.b0: list[float] = layers["l0_bias"]  # type: ignore[index]
        self.ln1_w: list[float] = layers["ln1_weight"]  # type: ignore[index]
        self.ln1_b: list[float] = layers["ln1_bias"]  # type: ignore[index]
        self.w4: list[list[float]] = layers["l4_weight"]  # type: ignore[index]
        self.b4: list[float] = layers["l4_bias"]  # type: ignore[index]
        self.ln5_w: list[float] = layers["ln5_weight"]  # type: ignore[index]
        self.ln5_b: list[float] = layers["ln5_bias"]  # type: ignore[index]
        self.w7: list[list[float]] = layers["l7_weight"]  # type: ignore[index]
        self.b7: list[float] = layers["l7_bias"]  # type: ignore[index]

    @classmethod
    def yukle(cls, json_yolu: Path | str) -> PureNeuralSupplierClassifier:
        payload = json.loads(Path(json_yolu).read_text(encoding="utf-8"))
        return cls(payload)

    def _skorla(
        self, kobi: KobiMetadata, tedarikciler: list[TedarikciMetadata], sicaklik: float = 1.0
    ) -> tuple[list[float], list[float]]:
        if sicaklik <= 0.0:
            raise ValueError("sicaklik (T) 0'dan büyük olmalıdır.")
        feats = extract_candidate_features_lite(kobi, tedarikciler)
        logits: list[float] = []
        w0, b0 = self.w0, self.b0
        ln1_w, ln1_b = self.ln1_w, self.ln1_b
        w4, b4 = self.w4, self.b4
        ln5_w, ln5_b = self.ln5_w, self.ln5_b
        w7_row, b7_val = self.w7[0], self.b7[0]
        f_mean, f_std = self.feat_mean, self.feat_std

        for row in feats:
            x = [(v - m) / s for v, m, s in zip(row, f_mean, f_std)]
            h1 = _layernorm_gelu(_linear(x, w0, b0), ln1_w, ln1_b)
            h2 = _layernorm_gelu(_linear(h1, w4, b4), ln5_w, ln5_b)
            z = sum(hi * wi for hi, wi in zip(h2, w7_row)) + b7_val
            logits.append(z)

        z_max = max(logits)
        exps = [math.exp(max(-60.0, min(0.0, (z - z_max) / sicaklik))) for z in logits]
        tot = sum(exps)
        probs = [e / tot for e in exps]
        return logits, probs

    def olasilik_dagilimi_hesapla(
        self,
        kobi: KobiMetadata,
        tedarikciler: list[TedarikciMetadata],
        sicaklik: float = 1.0,
    ) -> list[dict[str, object]]:
        if not tedarikciler:
            return []
        ref_fiyat = (
            kobi.mevcut_efektif_fiyat
            if kobi.mevcut_efektif_fiyat > 0.0
            else sum(max(1e-6, t.efektif_fiyat) for t in tedarikciler) / len(tedarikciler)
        )
        logits, probs = self._skorla(kobi, tedarikciler, sicaklik=sicaklik)
        satirlar: list[dict[str, object]] = []
        for t, logit, prob in zip(tedarikciler, logits, probs):
            rel_gain = (ref_fiyat - t.efektif_fiyat) / max(1e-6, ref_fiyat)
            satirlar.append(
                {
                    "tedarikci_id": t.tedarikci_id,
                    "efektif_fiyat": round(t.efektif_fiyat, 2),
                    "tasarruf_orani_yuzde": round(rel_gain * 100.0, 2),
                    "vade_gun": t.vade_gun,
                    "teslimat_suresi_gun": t.teslimat_suresi_gun,
                    "fire_orani": round(t.fire_orani, 4),
                    "son_7g_yonlendirme": t.son_7g_yonlendirme,
                    "fayda_skoru": round(float(logit), 4),
                    "olasilik": round(float(prob), 6),
                    "olasilik_yuzde": round(float(prob) * 100.0, 2),
                }
            )
        satirlar.sort(
            key=lambda d: (-float(d["olasilik"]), -float(d["fayda_skoru"]), float(d["efektif_fiyat"]), str(d["tedarikci_id"]))
        )
        yuvarli_toplam = round(sum(float(d["olasilik_yuzde"]) for d in satirlar), 2)
        fark = round(100.0 - yuvarli_toplam, 2)
        if satirlar and abs(fark) > 0.0:
            satirlar[0]["olasilik_yuzde"] = round(float(satirlar[0]["olasilik_yuzde"]) + fark, 2)
        return satirlar

    def olasilikla_sec_hizli(
        self,
        kobi: KobiMetadata,
        tedarikciler: list[TedarikciMetadata],
        kota: int,
        rng: random.Random,
        sicaklik: float = 1.0,
    ) -> list[str]:
        if kota <= 0 or not tedarikciler:
            return []
        if len(tedarikciler) <= kota:
            return [t.tedarikci_id for t in tedarikciler]
        _, probs = self._skorla(kobi, tedarikciler, sicaklik=sicaklik)
        ciftler = [(t.tedarikci_id, float(p)) for t, p in zip(tedarikciler, probs)]
        return olasilikla_tekrarsiz_sec(ciftler, kota, rng)

    def tedarikci_olasiliklari_uret(
        self,
        kobi: KobiMetadata,
        tedarikciler: list[TedarikciMetadata],
        secim_adedi: int = 5,
        kesif_havuzu: list[str] | None = None,
        sicaklik: float = 1.0,
        rng: random.Random | None = None,
    ) -> dict[str, object]:
        dagilim = self.olasilik_dagilimi_hesapla(kobi, tedarikciler, sicaklik=sicaklik)
        aktif_rng = rng if rng is not None else random.Random(42)
        ciftler = [(str(d["tedarikci_id"]), float(d["olasilik"])) for d in dagilim]
        secilen_db = olasilikla_tekrarsiz_sec(ciftler, max(0, secim_adedi), aktif_rng)
        kesif_secim: str | None = None
        if kesif_havuzu:
            uygun_kesif = [tid for tid in kesif_havuzu if tid not in secilen_db]
            if uygun_kesif:
                kesif_secim = aktif_rng.choice(uygun_kesif)
        return {
            "kobi": kobi.to_dict(),
            "kaynak": "neural_lite",
            "model_metrikleri": self.metrics,
            "olasilik_toplam_yuzde": round(sum(float(d["olasilik_yuzde"]) for d in dagilim), 2),
            "olasilik_dagilimi": dagilim,
            "secilen_db_5": secilen_db,
            "kesif_1": kesif_secim,
            "nihai_liste": list(secilen_db) + ([kesif_secim] if kesif_secim else []),
        }


def export_pt_to_json(pt_yolu: Path | str, json_yolu: Path | str) -> Path:
    """PyTorch `.pt` checkpoint'ini sıfır bağımlılıklı JSON ağırlık dosyasına dönüştürür."""
    import torch

    ckpt = torch.load(Path(pt_yolu), map_location="cpu", weights_only=True)
    sd = ckpt["state_dict"]
    payload = {
        "feature_names": list(ckpt["feature_names"]),
        "feat_mean": [round(float(v), 8) for v in ckpt["feat_mean"].tolist()],
        "feat_std": [round(float(v), 8) for v in ckpt["feat_std"].tolist()],
        "hidden_dim": int(ckpt["hidden_dim"]),
        "metrics": dict(ckpt.get("metrics", {})),
        "kaynak_dagilimi": dict(ckpt.get("kaynak_dagilimi", {})),
        "layers": {
            "l0_weight": sd["net.0.weight"].tolist(),
            "l0_bias": sd["net.0.bias"].tolist(),
            "ln1_weight": sd["net.1.weight"].tolist(),
            "ln1_bias": sd["net.1.bias"].tolist(),
            "l4_weight": sd["net.4.weight"].tolist(),
            "l4_bias": sd["net.4.bias"].tolist(),
            "ln5_weight": sd["net.5.weight"].tolist(),
            "ln5_bias": sd["net.5.bias"].tolist(),
            "l7_weight": sd["net.7.weight"].tolist(),
            "l7_bias": sd["net.7.bias"].tolist(),
        },
    }
    hedef = Path(json_yolu)
    hedef.parent.mkdir(parents=True, exist_ok=True)
    hedef.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return hedef
