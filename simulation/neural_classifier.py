"""Muse Glimmer (Öğretmen) -> PyTorch Listwise Softmax Sinir Ağı (Öğrenci) Tedarikçi Sınıflandırıcısı.

Akış:
1. `distill_vakalari_uret` + `distill_veri_seti_olustur`:
   Simülasyondan (KOBİ JSON metadata, Aday Tedarikçi JSON metadata listesi) vakaları üretir ve
   Muse Glimmer API (veya çevrimdışı/test için formül Softmax yedeği) üzerinden her aday
   tedarikçi için toplamı %100.0 olan hedef olasılık dağılımlarını JSONL olarak kaydeder.
2. `SupplierProbabilityNet` + `egit_neural_classifier`:
   Değişken sayıda (`N`) adayı skorlayan paylaşımlı-ağırlıklı listwise MLP + Softmax ağını
   KL-Divergence kaybıyla eğitir ve `.pt` checkpoint kaydeder.
3. `NeuralSupplierClassifier`:
   Canlıda veya simülasyonda sıfır API maliyetiyle milisaniye altında tüm tedarikçilere `%`
   seçilme olasılığı basar ve yerine koymadan ağırlıklı `5 (+1)` seçim yapar.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import math
from pathlib import Path
import random
import threading
import time
import urllib.error

import torch
import torch.nn as nn
import torch.nn.functional as F

from simulation.dynamic_sim import (
    DynamicConfig,
    generate_dynamic_market,
    hesapla_efektif_fiyat,
)
from simulation.sim import haversine_km
from simulation.supplier_classifier import (
    KobiMetadata,
    MuseClassifierConfig,
    MuseSupplierClassifier,
    TedarikciMetadata,
    kural_tabanli_kobi_agirliklari,
    load_muse_config,
    olasilik_dagilimi_hesapla,
    olasilikla_tekrarsiz_sec,
    temizle_ve_parse_json,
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

_TEACHER_DISTILL_PROMPT = (
    "Sen B2B tedarik olasılık dağıtım öğretmenisin. Sadece geçerli tek JSON döndür; ek metin yazma.\n"
    "Verilen KOBİ JSON metadata'sına ve aday tedarikçi listesine göre DB'deki TÜM aday tedarikçilere "
    "toplamı tam 100.0 olacak şekilde seçilme yüzdesi dağıt:\n"
    '{"olasiliklar": {"TED-01": 38.5, "TED-02": 29.0, ...}}\n'
    "Kurallar:\n"
    "1. Efektif fiyatın düşüklüğü ana belirleyicidir (>= %50 ağırlık); daha ucuz ve kaliteli aday en yüksek yüzdeyi almalıdır.\n"
    "2. Vade (uzun olması iyi), teslimat süresi (kısa iyi), gecikme ve fire oranı (düşük iyi) KOBİ öncelik notu/segmentiyle dengelenmelidir.\n"
    "3. son_stok_yok_sayisi > 0 veya son_7g_yonlendirme yüksek olan aşırı yüklü tedarikçilerin yüzdesini düşür (tekelleşmeyi önle) ama hiçbir adayı tamamen 0 yapma (>= 0.5).\n"
    "4. Çıktıda her aday tedarikçinin ID'si eksiksiz yer almalıdır."
)


def _clamp(val: float, low: float, high: float) -> float:
    return max(low, min(high, val))


def extract_candidate_features(
    kobi: KobiMetadata, tedarikciler: list[TedarikciMetadata]
) -> list[list[float]]:
    """Tek bir KOBİ talebi ve N aday tedarikçi için (N, 20) özellik matrisi çıkarır."""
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


def distill_vakalari_uret(
    adet: int = 500,
    seed: int = 42,
    min_aday: int = 4,
    max_aday: int = 12,
) -> list[tuple[KobiMetadata, list[TedarikciMetadata]]]:
    """Öğretmen damıtması ve sinir ağı eğitimi için çeşitli KOBİ + Tedarikçi vakaları üretir."""
    cfg = DynamicConfig(
        gun_sayisi=30,
        kobi_sayisi=120,
        tedarikci_sayisi=36,
        urun_sayisi=24,
        min_radius_km=80.0,
        max_radius_km=240.0,
        seed=seed,
    )
    kobiler, tedarikciler = generate_dynamic_market(cfg)
    rng = random.Random(seed + 1337)
    ted_list = sorted(tedarikciler.values(), key=lambda t: t.tedarikci)
    not_havuzu = [
        "",
        "en dusuk fiyat oncelikli",
        "vade ve nakit oncelikli",
        "acil teslimat hiz oncelikli",
        "kalite ve dusuk fire oncelikli",
        "dengeli fiyat ve makul vade",
    ]

    havuz_ciftleri: list[tuple[object, str]] = []
    for k in kobiler:
        for u in sorted(k.kalemler.keys()):
            havuz_ciftleri.append((k, u))
    rng.shuffle(havuz_ciftleri)

    vakalar: list[tuple[KobiMetadata, list[TedarikciMetadata]]] = []
    tur = 0
    while len(vakalar) < adet:
        tur += 1
        for k, u in havuz_ciftleri:
            if len(vakalar) >= adet:
                break
            kalem = k.kalemler[u]
            mevcut_t = tedarikciler[kalem.mevcut_tedarikci]
            mevcut_ef = hesapla_efektif_fiyat(
                mevcut_t.urunler[u].guncel_fiyat,
                mevcut_t.vade_gun,
                cfg.yillik_enflasyon,
                mevcut_t.fire_orani,
                mevcut_t.gecikme_olasiligi,
            )
            menzil_adaylar = [
                t
                for t in ted_list
                if t.tedarikci != kalem.mevcut_tedarikci
                and u in t.urunler
                and haversine_km(k.konum, t.konum) <= t.service_radius_km
            ]
            if len(menzil_adaylar) < min_aday:
                ekstra = [
                    t
                    for t in ted_list
                    if t.tedarikci != kalem.mevcut_tedarikci and u in t.urunler and t not in menzil_adaylar
                ]
                menzil_adaylar.extend(ekstra)
            if len(menzil_adaylar) < min_aday:
                continue

            secim_sayisi = rng.randint(min_aday, min(max_aday, len(menzil_adaylar)))
            secilen_tler = rng.sample(menzil_adaylar, secim_sayisi)

            # Bütçe baskısı ve serbest öncelik notu çeşitliliği enjekte et
            idx_v = len(vakalar)
            butce = k.kalan_aylik_butce_tl
            istenen = round(max(10.0, kalem.max_stok - kalem.mevcut_stok), 1)
            if idx_v % 5 == 0:
                butce = round(istenen * mevcut_ef * rng.uniform(0.9, 1.7), 2)

            kobi_meta = KobiMetadata(
                kobi_id=k.kobi_id,
                segment=k.segment.value,
                sehir=k.konum.sehir,
                urun=u,
                istenen_miktar=istenen,
                max_stok=kalem.max_stok,
                kalan_butce_tl=butce,
                mevcut_efektif_fiyat=round(mevcut_ef, 2),
                oncelik_notu=not_havuzu[(idx_v + tur) % len(not_havuzu)],
                yillik_enflasyon=cfg.yillik_enflasyon,
            )

            aday_metalar: list[TedarikciMetadata] = []
            for t_obj in secilen_tler:
                dist = haversine_km(k.konum, t_obj.konum)
                ham_ef = hesapla_efektif_fiyat(
                    t_obj.urunler[u].guncel_fiyat,
                    t_obj.vade_gun,
                    cfg.yillik_enflasyon,
                    t_obj.fire_orani,
                    t_obj.gecikme_olasiligi,
                )
                # Dar ve geniş fiyat makaslarını öğretmek için kontrollü fiyat varyasyonu
                ef_varyant = round(mevcut_ef * rng.uniform(0.78, 1.04) if tur > 1 or rng.random() < 0.65 else ham_ef, 2)
                stok_yok = 0 if rng.random() < 0.80 else rng.randint(1, 2)
                yuk_7g = 0 if rng.random() < 0.35 else rng.randint(1, 15)
                aday_metalar.append(
                    TedarikciMetadata(
                        tedarikci_id=t_obj.tedarikci,
                        sehir=t_obj.konum.sehir,
                        mesafe_km=round(dist, 1),
                        servis_yaricapi_km=t_obj.service_radius_km,
                        efektif_fiyat=ef_varyant,
                        fatura_yasi_gun=rng.randint(1, 55),
                        vade_gun=t_obj.vade_gun,
                        teslimat_suresi_gun=t_obj.teslimat_suresi_gun,
                        gecikme_olasiligi=t_obj.gecikme_olasiligi,
                        fire_orani=t_obj.fire_orani,
                        moq_birim=t_obj.moq_birim,
                        son_stok_yok_sayisi=stok_yok,
                        son_7g_yonlendirme=yuk_7g,
                    )
                )
            vakalar.append((kobi_meta, aday_metalar))
    return vakalar


def _normalize_probs(raw_map: dict[str, float], aday_idler: list[str], floor: float = 1e-4) -> dict[str, float]:
    vals = [max(floor, float(raw_map.get(tid, floor))) for tid in aday_idler]
    tot = sum(vals)
    normed = [v / tot for v in vals]
    return {tid: round(p, 6) for tid, p in zip(aday_idler, normed)}


def _sentetik_ogretmen_etiketle(
    kobi: KobiMetadata, adaylar: list[TedarikciMetadata], sicaklik: float = 0.18
) -> dict[str, float]:
    agirlik = kural_tabanli_kobi_agirliklari(kobi)
    dagilim = olasilik_dagilimi_hesapla(kobi, adaylar, agirlik, sicaklik=sicaklik)
    raw = {str(d["tedarikci_id"]): float(d["olasilik"]) for d in dagilim}
    return _normalize_probs(raw, [t.tedarikci_id for t in adaylar])


def glimmer_ogretmen_etiketle(
    clf: MuseSupplierClassifier,
    kobi: KobiMetadata,
    adaylar: list[TedarikciMetadata],
    sicaklik: float = 0.18,
    fallback_aktif: bool = True,
) -> tuple[dict[str, float], str, dict[str, int]]:
    """Tek vakayı Muse Glimmer öğretmenine (veya yedeğe) etiketletir; toplam=1.0 olasılık döndürür."""
    aday_idler = [t.tedarikci_id for t in adaylar]
    bos_kullanim = {"prompt_tokens": 0, "completion_tokens": 0}
    if not clf.config.api_key:
        if fallback_aktif:
            return _sentetik_ogretmen_etiketle(kobi, adaylar, sicaklik=sicaklik), "sentetik_ogretmen", bos_kullanim
        raise ValueError("MUSE_API_KEY tanımlı değil.")

    kompakt_adaylar = [
        {
            "id": t.tedarikci_id,
            "ef_fiyat": round(t.efektif_fiyat, 2),
            "vade_g": t.vade_gun,
            "teslim_g": t.teslimat_suresi_gun,
            "gecikme": round(t.gecikme_olasiligi, 3),
            "fire": round(t.fire_orani, 4),
            "fatura_yas_g": t.fatura_yasi_gun,
            "stok_yok": t.son_stok_yok_sayisi,
            "yuk_7g": t.son_7g_yonlendirme,
        }
        for t in adaylar
    ]
    user_payload = {"kobi": kobi.to_dict(), "adaylar": kompakt_adaylar}
    messages = [
        {"role": "system", "content": _TEACHER_DISTILL_PROMPT},
        {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
    ]

    try:
        api_resp: dict[str, object] | None = None
        bekleme_sn = (1.5, 3.5)
        for deneme in range(3):
            try:
                try:
                    api_resp = clf._post_chat_completions(messages, include_extras=True)
                except urllib.error.HTTPError as err:
                    if err.code in (400, 422):
                        api_resp = clf._post_chat_completions(messages, include_extras=False)
                    else:
                        raise
                choices = api_resp.get("choices")
                if not isinstance(choices, list) or not choices:
                    raise ValueError("API yanıtında choices alanı boş.")
                msg = choices[0].get("message", {}) if isinstance(choices[0], dict) else {}
                parsed = temizle_ve_parse_json(str(msg.get("content", "")))
                raw_probs = parsed.get("olasiliklar", parsed)
                if not isinstance(raw_probs, dict):
                    raise ValueError("Olasılık haritası bulunamadı.")

                temiz_map: dict[str, float] = {}
                eslesen = 0
                for tid in aday_idler:
                    if tid in raw_probs:
                        val = max(0.0, float(raw_probs[tid]))
                        temiz_map[tid] = val
                        eslesen += 1
                if eslesen == 0:
                    raise ValueError("Hiçbir aday ID eşleşmedi.")

                toplam_ham = sum(temiz_map.values())
                if toplam_ham <= 0.0:
                    raise ValueError("Öğretmen tüm adaylara 0 olasılık verdi.")
                prob_dict = _normalize_probs(
                    {tid: (temiz_map[tid] / toplam_ham if tid in temiz_map else 1e-4) for tid in aday_idler},
                    aday_idler,
                )

                usage_raw = api_resp.get("usage", {})
                usage: dict[str, object] = {
                    "prompt_tokens": int(usage_raw.get("prompt_tokens", 0)) if isinstance(usage_raw, dict) else 0,
                    "completion_tokens": int(usage_raw.get("completion_tokens", 0)) if isinstance(usage_raw, dict) else 0,
                    "cost_usd": float(usage_raw.get("cost", 0.0)) if isinstance(usage_raw, dict) and usage_raw.get("cost") is not None else 0.0,
                }
                return prob_dict, "muse_api", usage  # type: ignore[return-value]
            except urllib.error.HTTPError as err:
                if err.code in (429, 500, 502, 503, 504) and deneme < 2:
                    time.sleep(bekleme_sn[deneme])
                    continue
                if not fallback_aktif:
                    try:
                        body = err.read().decode("utf-8", errors="replace")[:300]
                    except Exception:
                        body = str(err.reason)
                    raise RuntimeError(f"Muse API HTTP {err.code}: {body}") from err
                raise
            except (urllib.error.URLError, TimeoutError, ValueError):
                if deneme < 2:
                    time.sleep(bekleme_sn[deneme])
                    continue
                raise
        raise RuntimeError("Muse API yanıtı alınamadı.")
    except Exception:
        if fallback_aktif:
            return _sentetik_ogretmen_etiketle(kobi, adaylar, sicaklik=sicaklik), "sentetik_ogretmen", bos_kullanim
        raise


def distill_veri_seti_olustur(
    cikti_jsonl: Path | str,
    adet: int = 500,
    seed: int = 42,
    mod: str = "auto",
    env_file: str = ".env",
    sicaklik: float = 0.18,
    resume: bool = True,
    workers: int = 1,
) -> dict[str, object]:
    """500 vakalık öğretmen (Glimmer veya sentetik) olasılık veri setini checkpoint'li JSONL olarak üretir."""
    if mod not in ("auto", "sentetik", "muse"):
        raise ValueError("mod 'auto', 'sentetik' veya 'muse' olmalıdır.")
    if workers < 1:
        raise ValueError("workers en az 1 olmalıdır.")

    cfg = load_muse_config(env_file)
    if mod == "sentetik":
        cfg = MuseClassifierConfig(
            base_url=cfg.base_url,
            api_key="",
            model_id=cfg.model_id,
            temperature=0.0,
            max_tokens=500,
            reasoning_effort="low",
        )
    elif mod == "muse" and not cfg.api_key:
        raise ValueError("mod='muse' için .env veya ortam değişkeninde MUSE_API_KEY tanımlı olmalıdır.")
    else:
        cfg = MuseClassifierConfig(
            base_url=cfg.base_url,
            api_key=cfg.api_key,
            model_id=cfg.model_id,
            temperature=0.0,
            max_tokens=2200,
            reasoning_effort=cfg.reasoning_effort,
            timeout_sn=max(45.0, cfg.timeout_sn),
        )

    clf = MuseSupplierClassifier(cfg)
    hedef = Path(cikti_jsonl)
    hedef.parent.mkdir(parents=True, exist_ok=True)

    tamamlanan_idler: set[int] = set()
    if resume and hedef.exists():
        with hedef.open("r", encoding="utf-8") as f:
            for sira, line in enumerate(f):
                raw = line.strip()
                if not raw:
                    continue
                try:
                    obj = json.loads(raw)
                    tamamlanan_idler.add(int(obj.get("vaka_id", sira)))
                except Exception:
                    continue
    elif not resume and hedef.exists():
        hedef.unlink()

    if len(tamamlanan_idler) >= adet:
        return {
            "yol": str(hedef),
            "toplam_vaka": len(tamamlanan_idler),
            "yeni_uretilen": 0,
            "muse_api_sayisi": 0,
            "sentetik_sayisi": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "cost_usd": 0.0,
        }

    vakalar = distill_vakalari_uret(adet=adet, seed=seed)
    bekleyenler = [(idx, k, a) for idx, (k, a) in enumerate(vakalar) if idx not in tamamlanan_idler]
    muse_say = 0
    sentetik_say = 0
    prompt_tok = 0
    comp_tok = 0
    toplam_cost_usd = 0.0
    yeni_say = 0

    def _isle_tek_vaka(item: tuple[int, KobiMetadata, list[TedarikciMetadata]]) -> dict[str, object]:
        v_idx, kobi_obj, aday_list = item
        probs, kaynak, usage = glimmer_ogretmen_etiketle(
            clf,
            kobi_obj,
            aday_list,
            sicaklik=sicaklik,
            fallback_aktif=(mod != "muse"),
        )
        features = extract_candidate_features(kobi_obj, aday_list)
        return {
            "vaka_id": v_idx,
            "kobi": kobi_obj.to_dict(),
            "adaylar": [t.to_dict() for t in aday_list],
            "features": features,
            "target_probs": [probs[t.tedarikci_id] for t in aday_list],
            "kaynak": kaynak,
            "usage": usage,
        }

    file_mode = "a" if (resume and len(tamamlanan_idler) > 0) else "w"
    yazma_kilidi = threading.Lock()
    with hedef.open(file_mode, encoding="utf-8") as f:
        def _kaydet(kayit: dict[str, object]) -> None:
            nonlocal muse_say, sentetik_say, prompt_tok, comp_tok, toplam_cost_usd, yeni_say
            usage = kayit["usage"]
            kaynak = str(kayit["kaynak"])
            with yazma_kilidi:
                f.write(json.dumps(kayit, ensure_ascii=False) + "\n")
                f.flush()
                yeni_say += 1
                if kaynak == "muse_api":
                    muse_say += 1
                else:
                    sentetik_say += 1
                if isinstance(usage, dict):
                    prompt_tok += int(usage.get("prompt_tokens", 0))
                    comp_tok += int(usage.get("completion_tokens", 0))
                    toplam_cost_usd += float(usage.get("cost_usd", 0.0))
                toplam_tamam = len(tamamlanan_idler) + yeni_say
                if workers > 1 and mod != "sentetik" and (toplam_tamam % 25 == 0 or toplam_tamam == adet):
                    print(
                        f"[{toplam_tamam}/{adet}] muse={muse_say} prompt_tok={prompt_tok} "
                        f"comp_tok={comp_tok} cost=${toplam_cost_usd:.4f}",
                        flush=True,
                    )

        if workers > 1 and mod != "sentetik" and len(bekleyenler) > 1:
            pool = concurrent.futures.ThreadPoolExecutor(max_workers=workers)
            hatali_idler: list[int] = []
            ardisik_hata = 0
            try:
                it = iter(bekleyenler)
                aktif: dict[concurrent.futures.Future[dict[str, object]], int] = {}
                for _ in range(min(workers, len(bekleyenler))):
                    item = next(it, None)
                    if item is not None:
                        aktif[pool.submit(_isle_tek_vaka, item)] = item[0]
                while aktif:
                    done, _ = concurrent.futures.wait(
                        aktif.keys(), return_when=concurrent.futures.FIRST_COMPLETED
                    )
                    for fut in done:
                        v_id = aktif.pop(fut)
                        try:
                            kayit = fut.result()
                            _kaydet(kayit)
                            ardisik_hata = 0
                        except Exception as exc:
                            msg = str(exc)
                            print(f"[UYARI] vaka_id={v_id} hata: {msg[:200]}", flush=True)
                            if any(code in msg for code in ("HTTP 401", "HTTP 402", "HTTP 403", "HTTP 404")):
                                raise
                            hatali_idler.append(v_id)
                            ardisik_hata += 1
                            if ardisik_hata >= 8:
                                raise RuntimeError(
                                    f"Ardı ardına {ardisik_hata} hata oluştu, durduruldu. Son hata: {msg}"
                                ) from exc
                        nxt = next(it, None)
                        if nxt is not None:
                            aktif[pool.submit(_isle_tek_vaka, nxt)] = nxt[0]
            finally:
                pool.shutdown(wait=False, cancel_futures=True)
        else:
            for item in bekleyenler:
                _kaydet(_isle_tek_vaka(item))

    return {
        "yol": str(hedef),
        "toplam_vaka": len(tamamlanan_idler) + yeni_say,
        "yeni_uretilen": yeni_say,
        "muse_api_sayisi": muse_say,
        "sentetik_sayisi": sentetik_say,
        "prompt_tokens": prompt_tok,
        "completion_tokens": comp_tok,
        "cost_usd": round(toplam_cost_usd, 5),
    }


class SupplierProbabilityNet(nn.Module):
    """Değişken sayıda aday tedarikçi için paylaşımlı-ağırlıklı listwise skorlama ağı."""

    def __init__(self, in_features: int = len(FEATURE_NAMES), hidden_dim: int = 64, dropout: float = 0.10) -> None:
        super().__init__()
        half_dim = max(16, hidden_dim // 2)
        self.net = nn.Sequential(
            nn.Linear(in_features, hidden_dim),
            nn.LayerNorm(hidden_dim),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(hidden_dim, half_dim),
            nn.LayerNorm(half_dim),
            nn.GELU(),
            nn.Linear(half_dim, 1),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.net(x).squeeze(-1)


def _load_distill_records(
    dataset_jsonl: Path | str,
) -> tuple[list[tuple[torch.Tensor, torch.Tensor]], dict[str, int]]:
    ornekler: list[tuple[torch.Tensor, torch.Tensor]] = []
    kaynaklar: dict[str, int] = {}
    with Path(dataset_jsonl).open("r", encoding="utf-8") as f:
        for line in f:
            raw = line.strip()
            if not raw:
                continue
            row = json.loads(raw)
            feats = row.get("features")
            if feats is None:
                k_dict = row["kobi"]
                kobi_obj = KobiMetadata(**k_dict)
                aday_objs = [TedarikciMetadata(**t) for t in row["adaylar"]]
                feats = extract_candidate_features(kobi_obj, aday_objs)
            probs = [max(1e-6, float(p)) for p in row["target_probs"]]
            s_p = sum(probs)
            probs = [p / s_p for p in probs]
            x_t = torch.tensor(feats, dtype=torch.float32)
            p_t = torch.tensor(probs, dtype=torch.float32)
            if x_t.ndim != 2 or x_t.shape[0] != p_t.shape[0] or x_t.shape[1] != len(FEATURE_NAMES):
                continue
            ornekler.append((x_t, p_t))
            kay = str(row.get("kaynak", "bilinmiyor"))
            kaynaklar[kay] = kaynaklar.get(kay, 0) + 1
    return ornekler, kaynaklar


def _eval_split(
    model: SupplierProbabilityNet,
    cases: list[tuple[torch.Tensor, torch.Tensor]],
    feat_mean: torch.Tensor,
    feat_std: torch.Tensor,
) -> dict[str, float]:
    model.eval()
    kl_sum = 0.0
    mae_sum = 0.0
    top1_hits = 0
    top3_sum = 0.0
    n = len(cases)
    with torch.inference_mode():
        for x_t, p_t in cases:
            x_norm = (x_t - feat_mean) / feat_std
            logits = model(x_norm)
            log_q = F.log_softmax(logits, dim=0)
            q = torch.exp(log_q)
            kl_sum += float(F.kl_div(log_q, p_t, reduction="sum").item())
            mae_sum += float(torch.mean(torch.abs(q - p_t)).item()) * 100.0
            if int(torch.argmax(q).item()) == int(torch.argmax(p_t).item()):
                top1_hits += 1
            k = min(3, p_t.shape[0])
            top_q = set(torch.topk(q, k).indices.tolist())
            top_p = set(torch.topk(p_t, k).indices.tolist())
            top3_sum += len(top_q & top_p) / float(k)

    denom = max(1, n)
    return {
        "val_kl_loss": round(kl_sum / denom, 5),
        "val_mae_pct": round(mae_sum / denom, 3),
        "val_top1_uyum_pct": round((top1_hits / denom) * 100.0, 2),
        "val_top3_ortusme_pct": round((top3_sum / denom) * 100.0, 2),
    }


def egit_neural_classifier(
    dataset_jsonl: Path | str,
    model_cikti: Path | str,
    epochs: int = 80,
    lr: float = 3e-3,
    hidden_dim: int = 64,
    val_orani: float = 0.20,
    seed: int = 42,
    weight_decay: float = 1e-4,
) -> dict[str, object]:
    """JSONL öğretmen veri setinden PyTorch Listwise Softmax sinir ağını eğitir ve kaydeder."""
    t0 = time.perf_counter()
    ornekler, kaynak_dagilimi = _load_distill_records(dataset_jsonl)
    if len(ornekler) < 10:
        raise ValueError(f"Eğitim için en az 10 vaka gerekir, bulunan: {len(ornekler)}")

    torch.manual_seed(seed)
    rng = random.Random(seed)
    indeksler = list(range(len(ornekler)))
    rng.shuffle(indeksler)
    karisik = [ornekler[i] for i in indeksler]

    val_n = max(1, min(len(karisik) - 1, int(round(len(karisik) * val_orani))))
    train_cases = karisik[:-val_n]
    val_cases = karisik[-val_n:]

    all_train_x = torch.cat([x for x, _ in train_cases], dim=0)
    feat_mean = all_train_x.mean(dim=0)
    feat_std = torch.clamp(all_train_x.std(dim=0, unbiased=False), min=1e-6)

    model = SupplierProbabilityNet(in_features=len(FEATURE_NAMES), hidden_dim=hidden_dim, dropout=0.10)
    optimizer = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=weight_decay)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=max(1, epochs))

    best_kl = float("inf")
    best_epoch = 1
    best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
    best_metrics = _eval_split(model, val_cases, feat_mean, feat_std)

    train_idx = list(range(len(train_cases)))
    batch_size = 16

    for epoch in range(1, epochs + 1):
        model.train()
        rng.shuffle(train_idx)
        for start in range(0, len(train_idx), batch_size):
            batch_ids = train_idx[start : start + batch_size]
            optimizer.zero_grad()
            batch_loss = torch.tensor(0.0, dtype=torch.float32)
            for idx in batch_ids:
                x_t, p_t = train_cases[idx]
                x_norm = (x_t - feat_mean) / feat_std
                logits = model(x_norm)
                log_q = F.log_softmax(logits, dim=0)
                batch_loss = batch_loss + F.kl_div(log_q, p_t, reduction="sum")
            loss = batch_loss / float(len(batch_ids))
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 2.0)
            optimizer.step()
        scheduler.step()

        metrics = _eval_split(model, val_cases, feat_mean, feat_std)
        if metrics["val_kl_loss"] < best_kl:
            best_kl = metrics["val_kl_loss"]
            best_epoch = epoch
            best_metrics = metrics
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}

    model_path = Path(model_cikti)
    model_path.parent.mkdir(parents=True, exist_ok=True)
    checkpoint = {
        "state_dict": best_state,
        "feature_names": list(FEATURE_NAMES),
        "feat_mean": feat_mean.detach().cpu(),
        "feat_std": feat_std.detach().cpu(),
        "hidden_dim": int(hidden_dim),
        "dropout": 0.10,
        "metrics": best_metrics,
        "kaynak_dagilimi": kaynak_dagilimi,
    }
    torch.save(checkpoint, model_path)

    param_sayisi = sum(int(p.numel()) for p in model.parameters())
    return {
        "model_yolu": str(model_path),
        "train_vaka": len(train_cases),
        "val_vaka": len(val_cases),
        "parametre_sayisi": param_sayisi,
        "en_iyi_epoch": best_epoch,
        **best_metrics,
        "kaynak_dagilimi": kaynak_dagilimi,
        "egitim_suresi_sn": round(time.perf_counter() - t0, 2),
    }


class NeuralSupplierClassifier:
    """Eğitilmiş PyTorch SupplierProbabilityNet ile canlı/simülasyon olasılık üretici."""

    def __init__(
        self,
        model: SupplierProbabilityNet,
        feat_mean: torch.Tensor,
        feat_std: torch.Tensor,
        metrics: dict[str, object] | None = None,
    ) -> None:
        self.model = model
        self.model.eval()
        self.feat_mean = feat_mean
        self.feat_std = feat_std
        self.metrics = metrics or {}

    @classmethod
    def yukle(cls, model_yolu: Path | str) -> NeuralSupplierClassifier:
        ckpt = torch.load(Path(model_yolu), map_location="cpu", weights_only=True)
        hidden_dim = int(ckpt["hidden_dim"])
        dropout = float(ckpt.get("dropout", 0.10))
        feature_names = ckpt["feature_names"]
        model = SupplierProbabilityNet(in_features=len(feature_names), hidden_dim=hidden_dim, dropout=dropout)
        model.load_state_dict(ckpt["state_dict"])
        model.eval()
        return cls(
            model=model,
            feat_mean=ckpt["feat_mean"].to(dtype=torch.float32),
            feat_std=ckpt["feat_std"].to(dtype=torch.float32),
            metrics=dict(ckpt.get("metrics", {})),
        )

    def _skorla_tensor(
        self, kobi: KobiMetadata, tedarikciler: list[TedarikciMetadata], sicaklik: float = 1.0
    ) -> tuple[list[float], list[float]]:
        if sicaklik <= 0.0:
            raise ValueError("sicaklik (T) 0'dan büyük olmalıdır.")
        feats = extract_candidate_features(kobi, tedarikciler)
        with torch.inference_mode():
            x_t = torch.tensor(feats, dtype=torch.float32)
            x_norm = (x_t - self.feat_mean) / self.feat_std
            logits = self.model(x_norm)
            probs = F.softmax(logits / float(sicaklik), dim=0)
            return logits.tolist(), probs.tolist()

    def olasilik_dagilimi_hesapla(
        self,
        kobi: KobiMetadata,
        tedarikciler: list[TedarikciMetadata],
        sicaklik: float = 1.0,
    ) -> list[dict[str, object]]:
        """Tüm aday tedarikçilere sinir ağı Softmax seçilme olasılığı (% toplamı = 100.0) döndürür."""
        if not tedarikciler:
            return []

        ref_fiyat = (
            kobi.mevcut_efektif_fiyat
            if kobi.mevcut_efektif_fiyat > 0.0
            else sum(max(1e-6, t.efektif_fiyat) for t in tedarikciler) / len(tedarikciler)
        )
        logits, probs = self._skorla_tensor(kobi, tedarikciler, sicaklik=sicaklik)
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
        """Simülasyon iç döngüsü için sözlük sıralaması kurmadan doğrudan olasılıkla `kota` aday seçer."""
        if kota <= 0 or not tedarikciler:
            return []
        if len(tedarikciler) <= kota:
            return [t.tedarikci_id for t in tedarikciler]
        _, probs = self._skorla_tensor(kobi, tedarikciler, sicaklik=sicaklik)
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
        """Sinir ağı olasılık dağılımı ve ağırlıklı 5 (+1) tedarikçi listesi döndürür."""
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
            "kaynak": "neural_student",
            "model_metrikleri": self.metrics,
            "olasilik_toplam_yuzde": round(sum(float(d["olasilik_yuzde"]) for d in dagilim), 2),
            "olasilik_dagilimi": dagilim,
            "secilen_db_5": secilen_db,
            "kesif_1": kesif_secim,
            "nihai_liste": list(secilen_db) + ([kesif_secim] if kesif_secim else []),
        }


def _cli_main() -> None:
    parser = argparse.ArgumentParser(description="Muse Glimmer Teacher -> PyTorch Student Sınıflandırıcı [SENTETİK]")
    parser.add_argument("--generate", action="store_true", help="Öğretmen JSONL veri seti üret")
    parser.add_argument("--train", action="store_true", help="PyTorch SupplierProbabilityNet modelini eğit")
    parser.add_argument("--demo", action="store_true", help="Eğitilmiş modelle örnek olasılık dağılımı üret")
    parser.add_argument("--count", type=int, default=500, help="Üretilecek vaka sayısı")
    parser.add_argument("--mod", type=str, default="auto", choices=("auto", "sentetik", "muse"), help="Öğretmen modu")
    parser.add_argument("--out", type=str, default="simulation/data/distill_500.jsonl", help="Çıktı JSONL yolu")
    parser.add_argument("--data", type=str, default="simulation/data/distill_500.jsonl", help="Eğitim JSONL yolu")
    parser.add_argument("--model", type=str, default="simulation/models/supplier_net.pt", help="Model .pt yolu")
    parser.add_argument("--epochs", type=int, default=80, help="Eğitim epoch sayısı")
    parser.add_argument("--hidden-dim", type=int, default=64, help="Gizli katman boyutu")
    parser.add_argument("--seed", type=int, default=42, help="Rastgelelik tohumu")
    parser.add_argument("--env-file", type=str, default=".env", help=".env dosya yolu")
    parser.add_argument("--workers", type=int, default=1, help="Eşzamanlı API iş parçacığı sayısı")
    parser.add_argument("--no-resume", action="store_true", help="Mevcut JSONL üstüne sıfırdan yaz")
    args = parser.parse_args()

    if not (args.generate or args.train or args.demo):
        parser.print_help()
        return

    if args.generate:
        ozet_gen = distill_veri_seti_olustur(
            cikti_jsonl=args.out,
            adet=args.count,
            seed=args.seed,
            mod=args.mod,
            env_file=args.env_file,
            resume=not args.no_resume,
            workers=args.workers,
        )
        print("[SENTETİK VERİ] Öğretmen Veri Seti Özeti:")
        print(json.dumps(ozet_gen, ensure_ascii=False, indent=2))

    if args.train:
        ozet_tr = egit_neural_classifier(
            dataset_jsonl=args.data,
            model_cikti=args.model,
            epochs=args.epochs,
            hidden_dim=args.hidden_dim,
            seed=args.seed,
        )
        print("[SENTETİK VERİ] PyTorch Öğrenci Eğitim Özeti:")
        print(json.dumps(ozet_tr, ensure_ascii=False, indent=2))

    if args.demo:
        neural = NeuralSupplierClassifier.yukle(args.model)
        vaka_list = distill_vakalari_uret(adet=3, seed=args.seed + 7, min_aday=7, max_aday=8)
        kobi, adaylar = vaka_list[0]
        res = neural.tedarikci_olasiliklari_uret(
            kobi,
            adaylar,
            secim_adedi=5,
            kesif_havuzu=["TED-KESIF-99"],
            rng=random.Random(args.seed),
        )
        print("[SENTETİK VERİ] PyTorch Neural Classifier --demo Çıktısı:")
        print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    _cli_main()
