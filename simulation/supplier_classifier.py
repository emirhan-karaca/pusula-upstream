"""Muse Glimmer (OpenAI-uyumlu 3. parti API) Tedarikçi / Teklif Uygunluk Sınıflandırıcısı.

Kullanım amacı:
- KOBİ profili, sipariş detayı, kural/ticari koşullar ve DB fatura bilgisini okuyarak
  aday tedarikçi teklifini 4 sınıftan birine ayırmak: `oncelikli`, `uygun`, `riskli`, `red`.
- Gerçek zamanlı düşük gecikme için `reasoning: {"effort": "low"}` ve `<think>` temizliği uygular.
- API anahtarı yoksa veya ağ/kota hatası oluşursa kural tabanlı deterministik yedeğe düşer.
- Öğretmen->Öğrenci damıtma / QLoRA SFT için JSONL veri kaydı üretir.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from enum import Enum
import json
import math
import os
from pathlib import Path
import random
import re
import time
import urllib.error
import urllib.request

from simulation.dynamic_sim import (
    DynamicConfig,
    generate_dynamic_market,
    hesapla_efektif_fiyat,
)
from simulation.sim import haversine_km


class TeklifSinifi(str, Enum):
    """Aday tedarikçi teklif uygunluk sınıfı."""

    ONCELIKLI = "oncelikli"
    UYGUN = "uygun"
    RISKLI = "riskli"
    RED = "red"


_SINIF_ONCELIK: dict[TeklifSinifi, int] = {
    TeklifSinifi.ONCELIKLI: 0,
    TeklifSinifi.UYGUN: 1,
    TeklifSinifi.RISKLI: 2,
    TeklifSinifi.RED: 3,
}

_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", flags=re.DOTALL | re.IGNORECASE)
_THINK_UNCLOSED_RE = re.compile(r"<think>.*$", flags=re.DOTALL | re.IGNORECASE)
_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", flags=re.DOTALL | re.IGNORECASE)

_SYSTEM_PROMPT = (
    "Sen B2B satın alma ağı için çalışan bir Tedarikçi ve Teklif Uygunluk Sınıflandırıcısısın.\n"
    "KOBİ'nin profili, sipariş detayı ve aday tedarikçi verilerine göre TEK bir JSON nesnesi döndür.\n"
    "Sınıflar:\n"
    '- "oncelikli": Net maliyet/vade avantajlı, teslimatı ve firesi iyi, stok/MOQ/bütçe uyumlu güçlü aday.\n'
    '- "uygun": Geçerli ve makul alternatif veya güvenli keşif adayı.\n'
    '- "riskli": Bayat fatura, yüksek gecikme/fire riski, sık stok-yok veya KOBİ önceliğiyle çelişen aday.\n'
    '- "red": Servis yarıçapı dışı, MOQ > depo kapasitesi veya bütçeyi aşan elenmesi gereken aday.\n'
    "Kurallar:\n"
    "- Düşünme metni veya açıklama yazma, SADECE geçerli JSON döndür.\n"
    '- Şema: {"label": "oncelikli|uygun|riskli|red", "confidence": 0.0-1.0, "skor": 0-100, "nedenler": ["kısa Türkçe gerekçe"]}'
)


@dataclass(frozen=True)
class ClassifierGirdisi:
    """Sınıflandırıcıya gönderilen KOBİ + sipariş + aday tedarikçi özeti."""

    kobi_id: str
    segment: str
    kobi_sehir: str
    kalan_butce_tl: float
    urun: str
    istenen_miktar: float
    max_stok: float
    mevcut_efektif_fiyat: float
    tedarikci_id: str
    tedarikci_sehir: str
    mesafe_km: float
    servis_yaricapi_km: float
    fatura_fiyat: float | None
    fatura_yasi_gun: int | None
    vade_gun: int
    teslimat_suresi_gun: int
    gecikme_olasiligi: float
    fire_orani: float
    moq_birim: float
    son_stok_yok_sayisi: int = 0
    oncelik_notu: str = ""
    yillik_enflasyon: float = 0.45

    def to_prompt_payload(self) -> dict[str, object]:
        """Prompt içine gömülecek sadeleştirilmiş JSON uyumlu sözlük döndürür."""
        return {
            "kobi": {
                "id": self.kobi_id,
                "segment": self.segment,
                "sehir": self.kobi_sehir,
                "kalan_butce_tl": round(self.kalan_butce_tl, 2),
                "oncelik_notu": self.oncelik_notu or "dengeli",
            },
            "siparis": {
                "urun": self.urun,
                "istenen_miktar": round(self.istenen_miktar, 1),
                "max_stok": round(self.max_stok, 1),
                "mevcut_efektif_birim_tl": round(self.mevcut_efektif_fiyat, 2),
            },
            "aday_tedarikci": {
                "id": self.tedarikci_id,
                "sehir": self.tedarikci_sehir,
                "mesafe_km": round(self.mesafe_km, 1),
                "servis_yaricapi_km": round(self.servis_yaricapi_km, 1),
                "db_fatura_birim_tl": round(self.fatura_fiyat, 2) if self.fatura_fiyat is not None else None,
                "fatura_yasi_gun": self.fatura_yasi_gun,
                "vade_gun": self.vade_gun,
                "teslimat_suresi_gun": self.teslimat_suresi_gun,
                "gecikme_olasiligi": round(self.gecikme_olasiligi, 3),
                "fire_orani": round(self.fire_orani, 4),
                "moq_birim": round(self.moq_birim, 1),
                "son_stok_yok_sayisi": self.son_stok_yok_sayisi,
            },
        }


@dataclass(frozen=True)
class ClassifierSonucu:
    """Sınıflandırıcı tahmini, güven skoru ve Türkçe gerekçeler."""

    tedarikci_id: str
    urun: str
    label: TeklifSinifi
    confidence: float
    skor: float
    nedenler: tuple[str, ...]
    kaynak: str
    gecikme_ms: float

    def to_json_dict(self) -> dict[str, object]:
        return {
            "label": self.label.value,
            "confidence": round(self.confidence, 4),
            "skor": round(self.skor, 2),
            "nedenler": list(self.nedenler),
        }


@dataclass(frozen=True)
class MuseClassifierConfig:
    """Muse Glimmer API bağlantı ayarları (anahtarı __repr__ içinde maskeler)."""

    base_url: str = "https://openrouter.ai/api/v1"
    api_key: str = ""
    model_id: str = "meta/muse-glimmer-30b"
    reasoning_effort: str = "low"
    timeout_sn: float = 20.0
    temperature: float = 0.0
    max_tokens: int = 256

    def __repr__(self) -> str:
        masked = "***" + self.api_key[-4:] if len(self.api_key) >= 4 else ("***" if self.api_key else "<bos>")
        return (
            f"MuseClassifierConfig(base_url={self.base_url!r}, api_key={masked!r}, "
            f"model_id={self.model_id!r}, reasoning_effort={self.reasoning_effort!r}, "
            f"timeout_sn={self.timeout_sn})"
        )


def _read_dotenv_file(env_path: Path) -> dict[str, str]:
    """Basit KEY=VALUE .env okuyucusu; harici paket gerektirmez."""
    parsed: dict[str, str] = {}
    if not env_path.is_file():
        return parsed
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key:
            parsed[key] = val
    return parsed


def load_muse_config(env_path: Path | str | None = None) -> MuseClassifierConfig:
    """Ortam değişkenleri ve opsiyonel .env dosyasından Muse API ayarlarını yükler."""
    target_env = Path(env_path) if env_path is not None else Path(".env")
    file_vars = _read_dotenv_file(target_env)

    def _get(name: str, default: str) -> str:
        env_val = os.environ.get(name)
        if env_val is not None and env_val.strip() != "":
            return env_val.strip()
        file_val = file_vars.get(name, "").strip()
        if file_val and not file_val.startswith("buraya_"):
            return file_val
        return default

    try:
        timeout_sn = max(1.0, float(_get("MUSE_TIMEOUT_SN", "20")))
    except ValueError:
        timeout_sn = 20.0

    effort = _get("MUSE_REASONING_EFFORT", "low").lower()
    if effort not in ("none", "low", "medium", "high"):
        effort = "low"

    return MuseClassifierConfig(
        base_url=_get("MUSE_API_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/"),
        api_key=_get("MUSE_API_KEY", ""),
        model_id=_get("MUSE_MODEL_ID", "meta/muse-glimmer-30b"),
        reasoning_effort=effort,
        timeout_sn=timeout_sn,
    )


def temizle_ve_parse_json(ham_metin: str) -> dict[str, object]:
    """Model çıktısındaki `<think>` bloklarını ve kod çitlerini temizleyip JSON nesnesini çözer."""
    temiz = _THINK_BLOCK_RE.sub("", ham_metin)
    temiz = _THINK_UNCLOSED_RE.sub("", temiz).strip()
    fence_match = _FENCE_RE.search(temiz)
    if fence_match:
        temiz = fence_match.group(1).strip()

    try:
        obj = json.loads(temiz)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass

    start = temiz.find("{")
    end = temiz.rfind("}")
    if start != -1 and end != -1 and end > start:
        obj = json.loads(temiz[start : end + 1])
        if isinstance(obj, dict):
            return obj
    raise ValueError("Model çıktısından geçerli JSON nesnesi çözümlenemedi.")


def kural_tabanli_siniflandir(girdi: ClassifierGirdisi) -> ClassifierSonucu:
    """Çevrimdışı veya yedek mod için deterministik, şeffaf tedarikçi uygunluk sınıflandırıcısı."""
    t0 = time.perf_counter()
    nedenler: list[str] = []

    if girdi.mesafe_km > girdi.servis_yaricapi_km:
        return ClassifierSonucu(
            tedarikci_id=girdi.tedarikci_id,
            urun=girdi.urun,
            label=TeklifSinifi.RED,
            confidence=0.99,
            skor=0.0,
            nedenler=(f"Servis yarıçapı dışı ({girdi.mesafe_km:.0f} > {girdi.servis_yaricapi_km:.0f} km)",),
            kaynak="kural_yedek",
            gecikme_ms=round((time.perf_counter() - t0) * 1000.0, 3),
        )

    if girdi.moq_birim > girdi.max_stok:
        return ClassifierSonucu(
            tedarikci_id=girdi.tedarikci_id,
            urun=girdi.urun,
            label=TeklifSinifi.RED,
            confidence=0.99,
            skor=0.0,
            nedenler=(f"MOQ ({girdi.moq_birim:.0f}) KOBİ depo limitini ({girdi.max_stok:.0f}) aşıyor",),
            kaynak="kural_yedek",
            gecikme_ms=round((time.perf_counter() - t0) * 1000.0, 3),
        )

    hedef_miktar = min(girdi.max_stok, max(girdi.istenen_miktar, girdi.moq_birim))
    if girdi.fatura_fiyat is not None and girdi.kalan_butce_tl > 0.0:
        tahmini_tutar = hedef_miktar * girdi.fatura_fiyat
        if tahmini_tutar > girdi.kalan_butce_tl * 1.15:
            return ClassifierSonucu(
                tedarikci_id=girdi.tedarikci_id,
                urun=girdi.urun,
                label=TeklifSinifi.RED,
                confidence=0.92,
                skor=10.0,
                nedenler=(f"Sipariş tutarı ({tahmini_tutar:,.0f} TL) kalan bütçeyi ({girdi.kalan_butce_tl:,.0f} TL) aşıyor",),
                kaynak="kural_yedek",
                gecikme_ms=round((time.perf_counter() - t0) * 1000.0, 3),
            )

    skor = 60.0
    not_kucuk = girdi.oncelik_notu.lower()

    if girdi.fatura_fiyat is None or girdi.fatura_yasi_gun is None:
        skor -= 5.0
        nedenler.append("DB'de kayıt yok (keşif adayı)")
    else:
        efektif = hesapla_efektif_fiyat(
            girdi.fatura_fiyat,
            girdi.vade_gun,
            girdi.yillik_enflasyon,
            girdi.fire_orani,
            girdi.gecikme_olasiligi,
        )
        fark_orani = (
            (girdi.mevcut_efektif_fiyat - efektif) / girdi.mevcut_efektif_fiyat
            if girdi.mevcut_efektif_fiyat > 0.0
            else 0.0
        )
        if fark_orani >= 0.08:
            skor += 24.0
            nedenler.append(f"Güçlü fiyat avantajı (%{fark_orani * 100:.1f} ucuz)")
        elif fark_orani >= 0.04:
            skor += 12.0
            nedenler.append(f"Makul tasarruf (%{fark_orani * 100:.1f} ucuz)")
        elif fark_orani >= 0.0:
            skor -= 2.0
            nedenler.append(f"Sınırlı fiyat farkı (%{fark_orani * 100:.1f})")
        else:
            skor -= 22.0
            nedenler.append(f"Mevcuttan pahalı (%{abs(fark_orani) * 100:.1f})")

        if girdi.fatura_yasi_gun > 45:
            skor -= 16.0
            nedenler.append(f"Bayat fatura ({girdi.fatura_yasi_gun} gün)")
        elif girdi.fatura_yasi_gun <= 10:
            skor += 6.0
            nedenler.append("Çok taze fatura")

    if girdi.vade_gun >= 60:
        skor += 10.0 if ("vade" in not_kucuk or "nakit" in not_kucuk or girdi.segment == "kucuk") else 5.0
        nedenler.append("60 gün vade")
    elif girdi.vade_gun == 0 and ("vade" in not_kucuk or "nakit" in not_kucuk):
        skor -= 10.0
        nedenler.append("Peşin ödeme KOBİ nakit önceliğine ters")

    if ("acil" in not_kucuk or "hız" in not_kucuk or "hiz" in not_kucuk) and girdi.teslimat_suresi_gun >= 5:
        skor -= 16.0
        nedenler.append(f"Acil siparişte uzun teslimat ({girdi.teslimat_suresi_gun}g)")
    elif girdi.teslimat_suresi_gun <= 2:
        skor += 6.0

    if girdi.gecikme_olasiligi >= 0.20:
        skor -= 10.0
        nedenler.append(f"Yüksek gecikme riski (%{girdi.gecikme_olasiligi * 100:.0f})")

    if girdi.fire_orani >= 0.03 or ("kalite" in not_kucuk and girdi.fire_orani >= 0.025):
        skor -= 10.0
        nedenler.append(f"Yüksek fire oranı (%{girdi.fire_orani * 100:.1f})")

    if girdi.son_stok_yok_sayisi >= 2:
        skor -= 18.0
        nedenler.append(f"Son günlerde sık stok-yok ({girdi.son_stok_yok_sayisi} kez)")

    skor = round(max(0.0, min(100.0, skor)), 2)
    if skor >= 75.0:
        label = TeklifSinifi.ONCELIKLI
    elif skor >= 50.0:
        label = TeklifSinifi.UYGUN
    elif skor >= 25.0:
        label = TeklifSinifi.RISKLI
    else:
        label = TeklifSinifi.RED

    confidence = round(max(0.55, min(0.96, 0.55 + abs(skor - 50.0) / 120.0)), 3)
    return ClassifierSonucu(
        tedarikci_id=girdi.tedarikci_id,
        urun=girdi.urun,
        label=label,
        confidence=confidence,
        skor=skor,
        nedenler=tuple(nedenler[:4]) if nedenler else ("Standart piyasa koşulları",),
        kaynak="kural_yedek",
        gecikme_ms=round((time.perf_counter() - t0) * 1000.0, 3),
    )


def _normalize_label(raw_label: object) -> TeklifSinifi:
    text = str(raw_label or "").strip().lower()
    mapping = {
        "oncelikli": TeklifSinifi.ONCELIKLI,
        "öncelikli": TeklifSinifi.ONCELIKLI,
        "uygun": TeklifSinifi.UYGUN,
        "riskli": TeklifSinifi.RISKLI,
        "red": TeklifSinifi.RED,
    }
    if text not in mapping:
        raise ValueError(f"Geçersiz sınıf etiketi: {raw_label!r}")
    return mapping[text]


class MuseSupplierClassifier:
    """Muse Glimmer API kullanan KOBİ-Tedarikçi uygunluk sınıflandırıcısı."""

    def __init__(self, config: MuseClassifierConfig | None = None) -> None:
        self.config = config or load_muse_config()

    def _build_messages(self, girdi: ClassifierGirdisi) -> list[dict[str, str]]:
        user_content = (
            "Aşağıdaki KOBİ, sipariş ve aday tedarikçi verisini sınıflandır:\n"
            + json.dumps(girdi.to_prompt_payload(), ensure_ascii=False)
        )
        return [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ]

    def _post_chat_completions(self, messages: list[dict[str, str]], include_extras: bool = True) -> dict[str, object]:
        url = f"{self.config.base_url.rstrip('/')}/chat/completions"
        payload: dict[str, object] = {
            "model": self.config.model_id,
            "messages": messages,
            "temperature": self.config.temperature,
            "max_tokens": self.config.max_tokens,
        }
        if include_extras:
            payload["response_format"] = {"type": "json_object"}
            payload["reasoning"] = {"effort": self.config.reasoning_effort}

        headers = {
            "Authorization": f"Bearer {self.config.api_key}",
            "Content-Type": "application/json",
        }
        if "openrouter.ai" in self.config.base_url.lower():
            headers["HTTP-Referer"] = "https://localhost/kobi-sim"
            headers["X-Title"] = "KOBI Supplier Classifier"

        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.config.timeout_sn) as resp:
            raw = resp.read().decode("utf-8")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("API yanıtı JSON nesnesi değil.")
        return data

    def siniflandir(self, girdi: ClassifierGirdisi, fallback_aktif: bool = True) -> ClassifierSonucu:
        """Tek bir KOBİ-tedarikçi adayını Muse Glimmer API (veya gerekirse kural yedeği) ile sınıflar."""
        if not self.config.api_key:
            if fallback_aktif:
                return kural_tabanli_siniflandir(girdi)
            raise ValueError("MUSE_API_KEY tanımlı değil.")

        t0 = time.perf_counter()
        messages = self._build_messages(girdi)
        try:
            try:
                api_resp = self._post_chat_completions(messages, include_extras=True)
            except urllib.error.HTTPError as err:
                # Bazı 3. parti sağlayıcılar `reasoning` veya `response_format` alanını reddedebilir (400/422)
                if err.code in (400, 422):
                    api_resp = self._post_chat_completions(messages, include_extras=False)
                else:
                    raise

            choices = api_resp.get("choices")
            if not isinstance(choices, list) or not choices:
                raise ValueError("API yanıtında choices alanı boş.")
            msg = choices[0].get("message", {}) if isinstance(choices[0], dict) else {}
            content = str(msg.get("content", ""))
            parsed = temizle_ve_parse_json(content)

            label = _normalize_label(parsed.get("label"))
            conf = max(0.0, min(1.0, float(parsed.get("confidence", 0.75))))
            skor_ham = parsed.get("skor", 85.0 if label == TeklifSinifi.ONCELIKLI else 65.0 if label == TeklifSinifi.UYGUN else 35.0 if label == TeklifSinifi.RISKLI else 10.0)
            skor = max(0.0, min(100.0, float(skor_ham)))
            raw_reasons = parsed.get("nedenler", [])
            nedenler = tuple(str(x).strip() for x in raw_reasons if str(x).strip())[:4] if isinstance(raw_reasons, list) else ()
            if not nedenler:
                nedenler = ("Muse modeli tarafından sınıflandırıldı",)

            return ClassifierSonucu(
                tedarikci_id=girdi.tedarikci_id,
                urun=girdi.urun,
                label=label,
                confidence=round(conf, 4),
                skor=round(skor, 2),
                nedenler=nedenler,
                kaynak="muse_api",
                gecikme_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            )
        except Exception:
            if fallback_aktif:
                return kural_tabanli_siniflandir(girdi)
            raise

    def siniflandir_liste(self, girdiler: list[ClassifierGirdisi], fallback_aktif: bool = True) -> list[ClassifierSonucu]:
        """Birden fazla tedarikçi adayını sınıflandırır ve önceliğe göre sıralar."""
        sonuclar = [self.siniflandir(g, fallback_aktif=fallback_aktif) for g in girdiler]
        return sorted(sonuclar, key=lambda s: (_SINIF_ONCELIK[s.label], -s.skor, -s.confidence))

    def kobi_agirliklarini_cikar(
        self, kobi: KobiMetadata, fallback_aktif: bool = True
    ) -> KobiTercihAgirliklari:
        """KOBİ JSON metadata'sından fiyat-baskın karar ağırlıklarını (API veya kural yedeği) çıkarır."""
        if not self.config.api_key:
            if fallback_aktif:
                return kural_tabanli_kobi_agirliklari(kobi)
            raise ValueError("MUSE_API_KEY tanımlı değil.")

        messages = [
            {"role": "system", "content": _WEIGHT_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": "Aşağıdaki KOBİ metadata JSON'undan tedarikçi seçim ağırlıklarını çıkar:\n"
                + json.dumps(kobi.to_dict(), ensure_ascii=False),
            },
        ]
        try:
            try:
                api_resp = self._post_chat_completions(messages, include_extras=True)
            except urllib.error.HTTPError as err:
                if err.code in (400, 422):
                    api_resp = self._post_chat_completions(messages, include_extras=False)
                else:
                    raise

            choices = api_resp.get("choices")
            if not isinstance(choices, list) or not choices:
                raise ValueError("API yanıtında choices alanı boş.")
            msg = choices[0].get("message", {}) if isinstance(choices[0], dict) else {}
            parsed = temizle_ve_parse_json(str(msg.get("content", "")))
            return normalize_tercih_agirliklari(
                fiyat=float(parsed.get("fiyat", 0.60)),
                vade=float(parsed.get("vade", 0.14)),
                hiz=float(parsed.get("hiz", 0.14)),
                kalite=float(parsed.get("kalite", 0.12)),
                yuk_denge=0.04,
                kaynak="muse_api",
                aciklama=str(parsed.get("aciklama", "Muse API ile KOBİ metadata ağırlık çıkarımı")),
            )
        except Exception:
            if fallback_aktif:
                return kural_tabanli_kobi_agirliklari(kobi)
            raise

    def tedarikci_olasiliklari_uret(
        self,
        kobi: KobiMetadata,
        tedarikciler: list[TedarikciMetadata],
        sicaklik: float = 0.18,
        secim_adedi: int = 5,
        kesif_havuzu: list[str] | None = None,
        rng: random.Random | None = None,
        fallback_aktif: bool = True,
    ) -> dict[str, object]:
        """KOBİ + tüm aday tedarikçi metadata JSON'larından %100 toplamlı dağılım ve 5(+1) seçim üretir."""
        agirliklar = self.kobi_agirliklarini_cikar(kobi, fallback_aktif=fallback_aktif)
        dagilim = olasilik_dagilimi_hesapla(kobi, tedarikciler, agirliklar, sicaklik=sicaklik)
        aktif_rng = rng if rng is not None else random.Random(42)
        ciftler = [(str(d["tedarikci_id"]), float(d["olasilik"])) for d in dagilim]
        secilen_db = olasilikla_tekrarsiz_sec(ciftler, max(0, secim_adedi), aktif_rng)
        kesif_secim: str | None = None
        if kesif_havuzu:
            uygun_kesif = [t for t in kesif_havuzu if t not in secilen_db]
            if uygun_kesif:
                kesif_secim = aktif_rng.choice(uygun_kesif)
        nihai = list(secilen_db) + ([kesif_secim] if kesif_secim else [])
        return {
            "kobi": kobi.to_dict(),
            "tercih_agirliklari": agirliklar.to_dict(),
            "sicaklik": round(sicaklik, 4),
            "olasilik_toplam_yuzde": round(sum(float(d["olasilik_yuzde"]) for d in dagilim), 2),
            "olasilik_dagilimi": dagilim,
            "secilen_db_5": secilen_db,
            "kesif_1": kesif_secim,
            "nihai_liste": nihai,
        }


_WEIGHT_SYSTEM_PROMPT = (
    "Sen bir B2B tedarik karar analiz motorusun. Sadece geçerli tek bir JSON nesnesi döndür; "
    "açıklama metni yazma. Girdi olarak verilen KOBİ profili, sipariş aciliyeti ve bütçe "
    "bilgilerine göre tedarikçi seçim ağırlıklarını çıkar:\n"
    '{"fiyat": 0.60, "vade": 0.14, "hiz": 0.14, "kalite": 0.12, "aciklama": "kısa gerekçe"}\n'
    "Kurallar: fiyat ağırlığı HER ZAMAN en az 0.50 olmalıdır (fiyat ana belirleyicidir). "
    "Tüm ağırlıklar 0 veya pozitif olmalıdır ve toplamları 1.0'a yakın olmalıdır."
)


@dataclass(frozen=True)
class KobiMetadata:
    """KOBİ profili, sipariş talebi ve serbest tercih notunu tutan JSON metadata."""

    kobi_id: str
    segment: str
    sehir: str
    urun: str
    istenen_miktar: float
    max_stok: float
    kalan_butce_tl: float
    mevcut_efektif_fiyat: float
    oncelik_notu: str = ""
    yillik_enflasyon: float = 0.45

    def to_dict(self) -> dict[str, object]:
        return {
            "kobi_id": self.kobi_id,
            "segment": self.segment,
            "sehir": self.sehir,
            "urun": self.urun,
            "istenen_miktar": round(self.istenen_miktar, 2),
            "max_stok": round(self.max_stok, 2),
            "kalan_butce_tl": round(self.kalan_butce_tl, 2),
            "mevcut_efektif_fiyat": round(self.mevcut_efektif_fiyat, 2),
            "oncelik_notu": self.oncelik_notu,
            "yillik_enflasyon": round(self.yillik_enflasyon, 4),
        }


@dataclass(frozen=True)
class TedarikciMetadata:
    """Aday tedarikçinin DB faturası ve ticari/operasyonel koşullarını tutan JSON metadata."""

    tedarikci_id: str
    sehir: str
    mesafe_km: float
    servis_yaricapi_km: float
    efektif_fiyat: float
    fatura_yasi_gun: int | None = None
    vade_gun: int = 30
    teslimat_suresi_gun: int = 3
    gecikme_olasiligi: float = 0.10
    fire_orani: float = 0.01
    moq_birim: float = 0.0
    son_stok_yok_sayisi: int = 0
    son_7g_yonlendirme: int = 0

    def to_dict(self) -> dict[str, object]:
        return {
            "tedarikci_id": self.tedarikci_id,
            "sehir": self.sehir,
            "mesafe_km": round(self.mesafe_km, 1),
            "servis_yaricapi_km": round(self.servis_yaricapi_km, 1),
            "efektif_fiyat": round(self.efektif_fiyat, 2),
            "fatura_yasi_gun": self.fatura_yasi_gun,
            "vade_gun": self.vade_gun,
            "teslimat_suresi_gun": self.teslimat_suresi_gun,
            "gecikme_olasiligi": round(self.gecikme_olasiligi, 3),
            "fire_orani": round(self.fire_orani, 4),
            "moq_birim": round(self.moq_birim, 1),
            "son_stok_yok_sayisi": self.son_stok_yok_sayisi,
            "son_7g_yonlendirme": self.son_7g_yonlendirme,
        }


@dataclass(frozen=True)
class KobiTercihAgirliklari:
    """KOBİ karar ağırlıkları (fiyat >= 0.50 ve toplam = 1.0)."""

    fiyat: float
    vade: float
    hiz: float
    kalite: float
    yuk_denge: float = 0.04
    kaynak: str = "kural_yedek"
    aciklama: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "fiyat": self.fiyat,
            "vade": self.vade,
            "hiz": self.hiz,
            "kalite": self.kalite,
            "yuk_denge": self.yuk_denge,
            "kaynak": self.kaynak,
            "aciklama": self.aciklama,
        }


def normalize_tercih_agirliklari(
    fiyat: float,
    vade: float,
    hiz: float,
    kalite: float,
    yuk_denge: float = 0.04,
    kaynak: str = "kural_yedek",
    aciklama: str = "",
) -> KobiTercihAgirliklari:
    """Ağırlıkları fiyat >= 0.50 ve toplam = 1.0 olacak şekilde normalize eder."""
    raw_p = max(0.0, float(fiyat))
    raw_others = [
        max(0.0, float(vade)),
        max(0.0, float(hiz)),
        max(0.0, float(kalite)),
        max(0.0, float(yuk_denge)),
    ]
    total = raw_p + sum(raw_others)
    if total <= 0.0:
        return KobiTercihAgirliklari(
            fiyat=0.62, vade=0.12, hiz=0.12, kalite=0.10, yuk_denge=0.04, kaynak=kaynak, aciklama=aciklama
        )

    p = raw_p / total
    others = [x / total for x in raw_others]
    if p < 0.50:
        p = 0.50
        sum_o = sum(others)
        if sum_o > 0.0:
            scale = 0.50 / sum_o
            others = [x * scale for x in others]
        else:
            others = [0.15, 0.15, 0.15, 0.05]

    v_r = round(others[0], 4)
    h_r = round(others[1], 4)
    k_r = round(others[2], 4)
    y_r = round(others[3], 4)
    if v_r + h_r + k_r + y_r > 0.50:
        excess = (v_r + h_r + k_r + y_r) - 0.50
        v_r = round(max(0.0, v_r - excess), 4)
    f_r = round(1.0 - (v_r + h_r + k_r + y_r), 4)
    return KobiTercihAgirliklari(
        fiyat=f_r,
        vade=v_r,
        hiz=h_r,
        kalite=k_r,
        yuk_denge=y_r,
        kaynak=kaynak,
        aciklama=aciklama,
    )


def kural_tabanli_kobi_agirliklari(kobi: KobiMetadata) -> KobiTercihAgirliklari:
    """KOBİ segmenti, bütçe durumu ve öncelik notundan deterministik fiyat-baskın ağırlıklar üretir."""
    seg = kobi.segment.strip().lower()
    if seg == "kucuk":
        w_f, w_v, w_h, w_k, w_y = 0.58, 0.18, 0.11, 0.09, 0.04
    elif seg == "buyuk":
        w_f, w_v, w_h, w_k, w_y = 0.60, 0.09, 0.13, 0.14, 0.04
    else:
        w_f, w_v, w_h, w_k, w_y = 0.62, 0.12, 0.12, 0.10, 0.04

    not_kucuk = kobi.oncelik_notu.lower()
    etiketler: list[str] = [f"segment={seg or 'orta'}"]
    if "vade" in not_kucuk or "nakit" in not_kucuk:
        w_v += 0.08
        w_f -= 0.04
        etiketler.append("vade/nakit öncelikli")
    if "acil" in not_kucuk or "hız" in not_kucuk or "hiz" in not_kucuk:
        w_h += 0.09
        w_f -= 0.04
        etiketler.append("acil teslimat öncelikli")
    if "kalite" in not_kucuk or "fire" in not_kucuk:
        w_k += 0.09
        w_f -= 0.04
        etiketler.append("düşük fire/kalite öncelikli")
    if "ucuz" in not_kucuk or "fiyat" in not_kucuk or "tasarruf" in not_kucuk:
        w_f += 0.12
        etiketler.append("fiyat öncelikli")

    tahmini_siparis = max(0.0, kobi.istenen_miktar) * max(0.0, kobi.mevcut_efektif_fiyat)
    if tahmini_siparis > 0.0 and kobi.kalan_butce_tl < tahmini_siparis * 2.0:
        w_f += 0.08
        w_v += 0.04
        etiketler.append("bütçe sıkışıklığı -> fiyat+vade")

    return normalize_tercih_agirliklari(
        fiyat=w_f,
        vade=w_v,
        hiz=w_h,
        kalite=w_k,
        yuk_denge=w_y,
        kaynak="kural_yedek",
        aciklama="; ".join(etiketler),
    )


def olasilik_dagilimi_hesapla(
    kobi: KobiMetadata,
    tedarikciler: list[TedarikciMetadata],
    agirliklar: KobiTercihAgirliklari,
    sicaklik: float = 0.18,
) -> list[dict[str, object]]:
    """Tüm aday tedarikçilere Softmax seçilme olasılığı (% toplamı = 100.0) üretir."""
    if sicaklik <= 0.0:
        raise ValueError("sicaklik (T) 0'dan büyük olmalıdır.")
    if not tedarikciler:
        return []

    ref_fiyat = (
        kobi.mevcut_efektif_fiyat
        if kobi.mevcut_efektif_fiyat > 0.0
        else sum(max(1e-6, t.efektif_fiyat) for t in tedarikciler) / len(tedarikciler)
    )
    w = normalize_tercih_agirliklari(
        fiyat=agirliklar.fiyat,
        vade=agirliklar.vade,
        hiz=agirliklar.hiz,
        kalite=agirliklar.kalite,
        yuk_denge=agirliklar.yuk_denge,
        kaynak=agirliklar.kaynak,
        aciklama=agirliklar.aciklama,
    )

    fayda_listesi: list[tuple[TedarikciMetadata, float, float]] = []
    for t in tedarikciler:
        rel_price_gain = (ref_fiyat - t.efektif_fiyat) / max(1e-6, ref_fiyat)
        vade_score = min(1.0, max(0.0, t.vade_gun / 90.0))
        hiz_score = 0.65 * max(0.0, 1.0 - max(0, t.teslimat_suresi_gun - 1) / 8.0) + 0.35 * max(
            0.0, 1.0 - t.gecikme_olasiligi / 0.35
        )
        kalite_score = max(0.0, 1.0 - t.fire_orani / 0.06)
        taze_bonus = 0.0
        if t.fatura_yasi_gun is not None:
            if t.fatura_yasi_gun <= 10:
                taze_bonus = 0.03
            elif t.fatura_yasi_gun > 45:
                taze_bonus = -0.04
        ceza = 0.08 * max(0, t.son_stok_yok_sayisi)
        yuk_ceza = w.yuk_denge * math.log1p(max(0, t.son_7g_yonlendirme))
        fayda = (
            w.fiyat * (3.0 * rel_price_gain)
            + w.vade * vade_score
            + w.hiz * hiz_score
            + w.kalite * kalite_score
            + taze_bonus
            - ceza
            - yuk_ceza
        )
        fayda_listesi.append((t, fayda, rel_price_gain))

    u_max = max(item[1] for item in fayda_listesi)
    agirlik_ham = [math.exp(max(-60.0, min(0.0, (u - u_max) / sicaklik))) for _, u, _ in fayda_listesi]
    toplam_exp = sum(agirlik_ham)

    satirlar: list[dict[str, object]] = []
    for (t, u, rel_gain), w_exp in zip(fayda_listesi, agirlik_ham):
        prob = w_exp / toplam_exp if toplam_exp > 0.0 else 1.0 / len(fayda_listesi)
        satirlar.append(
            {
                "tedarikci_id": t.tedarikci_id,
                "efektif_fiyat": round(t.efektif_fiyat, 2),
                "tasarruf_orani_yuzde": round(rel_gain * 100.0, 2),
                "vade_gun": t.vade_gun,
                "teslimat_suresi_gun": t.teslimat_suresi_gun,
                "fire_orani": round(t.fire_orani, 4),
                "son_7g_yonlendirme": t.son_7g_yonlendirme,
                "fayda_skoru": round(u, 4),
                "olasilik": round(prob, 6),
                "olasilik_yuzde": round(prob * 100.0, 2),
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


def olasilikla_tekrarsiz_sec(
    aday_olasiliklari: list[tuple[str, float]],
    adet: int,
    rng: random.Random,
) -> list[str]:
    """Verilen (tedarikci_id, agirlik) listesinden yerine koymadan olasılık ağırlıklı seçim yapar."""
    if adet <= 0 or not aday_olasiliklari:
        return []
    hedef = min(adet, len(aday_olasiliklari))
    havuz = [(tid, max(0.0, float(w))) for tid, w in aday_olasiliklari]
    secilen: list[str] = []

    for _ in range(hedef):
        toplam_w = sum(w for _, w in havuz)
        if toplam_w <= 0.0:
            kalan_ids = [tid for tid, _ in havuz]
            secilen.extend(rng.sample(kalan_ids, hedef - len(secilen)))
            break
        r = rng.random() * toplam_w
        kumulatif = 0.0
        secili_idx = len(havuz) - 1
        for idx, (_, w) in enumerate(havuz):
            kumulatif += w
            if r <= kumulatif:
                secili_idx = idx
                break
        secilen.append(havuz.pop(secili_idx)[0])
    return secilen


def sentetik_ornekler_uret(adet: int = 24, seed: int = 42) -> list[ClassifierGirdisi]:
    """Simülasyon piyasasından gerçekçi (öncelikli/uygun/riskli/red dahil) sentetik test vakaları üretir."""
    cfg = DynamicConfig(gun_sayisi=30, kobi_sayisi=40, tedarikci_sayisi=12, urun_sayisi=15, seed=seed)
    kobiler, tedarikciler = generate_dynamic_market(cfg)
    rng = random.Random(seed + 99)
    ted_list = sorted(tedarikciler.values(), key=lambda t: t.tedarikci)
    not_havuzu = ["", "dengeli", "acil teslimat gerekli", "vade ve nakit oncelikli", "dusuk fire kalite oncelikli"]

    ornekler: list[ClassifierGirdisi] = []
    idx = 0
    for kobi in kobiler:
        for urun, kalem in sorted(kobi.kalemler.items()):
            mevcut_t = tedarikciler[kalem.mevcut_tedarikci]
            mevcut_f = mevcut_t.urunler[urun].guncel_fiyat
            mevcut_ef = hesapla_efektif_fiyat(
                mevcut_f, mevcut_t.vade_gun, cfg.yillik_enflasyon, mevcut_t.fire_orani, mevcut_t.gecikme_olasiligi
            )
            adaylar = [t for t in ted_list if t.tedarikci != kalem.mevcut_tedarikci and urun in t.urunler]
            if not adaylar:
                continue
            aday = adaylar[idx % len(adaylar)]
            dist = haversine_km(kobi.konum, aday.konum)
            baz_fiyat = aday.urunler[urun].guncel_fiyat

            # Tüm 4 sınıfın dengeli temsili için vaka çeşitliliği enjekte et
            mod = idx % 5
            if mod == 0:
                fatura_f = round(mevcut_f * 0.84, 2)
                fatura_yasi: int | None = rng.randint(1, 10)
                stok_yok = 0
            elif mod == 1:
                fatura_f = round(baz_fiyat, 2)
                fatura_yasi = rng.randint(12, 35)
                stok_yok = 0
            elif mod == 2:
                fatura_f = round(mevcut_f * 0.96, 2)
                fatura_yasi = rng.randint(52, 85)
                stok_yok = 2
            elif mod == 3:
                fatura_f = None
                fatura_yasi = None
                stok_yok = 0
            else:
                fatura_f = round(mevcut_f * 1.12, 2)
                fatura_yasi = rng.randint(5, 25)
                stok_yok = 1

            ornekler.append(
                ClassifierGirdisi(
                    kobi_id=kobi.kobi_id,
                    segment=kobi.segment.value,
                    kobi_sehir=kobi.konum.sehir,
                    kalan_butce_tl=kobi.aylik_butce_tl,
                    urun=urun,
                    istenen_miktar=max(5.0, round(kalem.max_stok - kalem.mevcut_stok, 1)),
                    max_stok=kalem.max_stok,
                    mevcut_efektif_fiyat=mevcut_ef,
                    tedarikci_id=aday.tedarikci,
                    tedarikci_sehir=aday.konum.sehir,
                    mesafe_km=dist,
                    servis_yaricapi_km=aday.service_radius_km,
                    fatura_fiyat=fatura_f,
                    fatura_yasi_gun=fatura_yasi,
                    vade_gun=aday.vade_gun,
                    teslimat_suresi_gun=aday.teslimat_suresi_gun,
                    gecikme_olasiligi=aday.gecikme_olasiligi,
                    fire_orani=aday.fire_orani,
                    moq_birim=aday.moq_birim,
                    son_stok_yok_sayisi=stok_yok,
                    oncelik_notu=not_havuzu[idx % len(not_havuzu)],
                    yillik_enflasyon=cfg.yillik_enflasyon,
                )
            )
            idx += 1
            if len(ornekler) >= adet:
                return ornekler
    return ornekler


def kaydet_sft_jsonl(ornekler: list[tuple[ClassifierGirdisi, ClassifierSonucu]], yol: Path | str) -> Path:
    """Etiketlenmiş KOBİ-tedarikçi örneklerini SFT / damıtma uyumlu JSONL dosyasına yazar."""
    hedef = Path(yol)
    hedef.parent.mkdir(parents=True, exist_ok=True)
    with hedef.open("w", encoding="utf-8") as f:
        for girdi, sonuc in ornekler:
            kayit = {
                "messages": [
                    {"role": "system", "content": _SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": "Aşağıdaki KOBİ, sipariş ve aday tedarikçi verisini sınıflandır:\n"
                        + json.dumps(girdi.to_prompt_payload(), ensure_ascii=False),
                    },
                    {"role": "assistant", "content": json.dumps(sonuc.to_json_dict(), ensure_ascii=False)},
                ],
                "meta": {
                    "kobi_id": girdi.kobi_id,
                    "tedarikci_id": girdi.tedarikci_id,
                    "urun": girdi.urun,
                    "kaynak": sonuc.kaynak,
                    "gecikme_ms": sonuc.gecikme_ms,
                },
            }
            f.write(json.dumps(kayit, ensure_ascii=False) + "\n")
    return hedef


def _cli_main() -> None:
    parser = argparse.ArgumentParser(description="Muse Glimmer Tedarikçi Uygunluk Sınıflandırıcı CLI [SENTETİK]")
    parser.add_argument("--demo", action="store_true", help="Sentetik örnekler üzerinde sınıflandırıcıyı çalıştır")
    parser.add_argument(
        "--rank-demo",
        action="store_true",
        help="KOBİ + Tedarikçi JSON metadata'sından % seçilme olasılığı ve 5+1 seçim örneği üret",
    )
    parser.add_argument("--count", type=int, default=6, help="Üretilecek sentetik vaka sayısı")
    parser.add_argument("--seed", type=int, default=42, help="Rastgelelik tohumu")
    parser.add_argument("--sicaklik", type=float, default=0.18, help="Softmax sıcaklık parametresi T")
    parser.add_argument("--env-file", type=str, default=".env", help="API ayarlarının okunacağı .env yolu")
    parser.add_argument("--export-jsonl", type=str, default=None, help="SFT JSONL kayıt yolu (opsiyonel)")
    args = parser.parse_args()

    cfg = load_muse_config(args.env_file)
    clf = MuseSupplierClassifier(cfg)
    mod_etiket = "MUSE API CANLI" if cfg.api_key else "ÇEVRİMDIŞI KURAL YEDEĞİ (MUSE_API_KEY boş)"

    if args.rank_demo:
        cfg_sim = DynamicConfig(gun_sayisi=30, kobi_sayisi=40, tedarikci_sayisi=14, urun_sayisi=12, seed=args.seed)
        kobiler, tedarikciler = generate_dynamic_market(cfg_sim)
        kobi = kobiler[0]
        urun = sorted(kobi.kalemler.keys())[0]
        kalem = kobi.kalemler[urun]
        mevcut_t = tedarikciler[kalem.mevcut_tedarikci]
        mevcut_ef = hesapla_efektif_fiyat(
            mevcut_t.urunler[urun].guncel_fiyat,
            mevcut_t.vade_gun,
            cfg_sim.yillik_enflasyon,
            mevcut_t.fire_orani,
            mevcut_t.gecikme_olasiligi,
        )
        kobi_meta = KobiMetadata(
            kobi_id=kobi.kobi_id,
            segment=kobi.segment.value,
            sehir=kobi.konum.sehir,
            urun=urun,
            istenen_miktar=round(max(10.0, kalem.max_stok - kalem.mevcut_stok), 1),
            max_stok=kalem.max_stok,
            kalan_butce_tl=kobi.kalan_aylik_butce_tl,
            mevcut_efektif_fiyat=round(mevcut_ef, 2),
            oncelik_notu="en dusuk fiyat oncelikli, makul vade",
            yillik_enflasyon=cfg_sim.yillik_enflasyon,
        )
        rng_demo = random.Random(args.seed)
        db_adaylar: list[TedarikciMetadata] = []
        kesif_havuzu: list[str] = []
        for idx, tid in enumerate(sorted(tedarikciler.keys())):
            if tid == kalem.mevcut_tedarikci:
                continue
            t_obj = tedarikciler[tid]
            if urun not in t_obj.urunler:
                continue
            dist = haversine_km(kobi.konum, t_obj.konum)
            if dist > t_obj.service_radius_km:
                continue
            dur = t_obj.urunler[urun]
            ef = hesapla_efektif_fiyat(
                dur.guncel_fiyat,
                t_obj.vade_gun,
                cfg_sim.yillik_enflasyon,
                t_obj.fire_orani,
                t_obj.gecikme_olasiligi,
            )
            if len(db_adaylar) < 7:
                db_adaylar.append(
                    TedarikciMetadata(
                        tedarikci_id=tid,
                        sehir=t_obj.konum.sehir,
                        mesafe_km=dist,
                        servis_yaricapi_km=t_obj.service_radius_km,
                        efektif_fiyat=round(ef, 2),
                        fatura_yasi_gun=rng_demo.randint(2, 25),
                        vade_gun=t_obj.vade_gun,
                        teslimat_suresi_gun=t_obj.teslimat_suresi_gun,
                        gecikme_olasiligi=t_obj.gecikme_olasiligi,
                        fire_orani=t_obj.fire_orani,
                        moq_birim=t_obj.moq_birim,
                        son_stok_yok_sayisi=1 if idx % 6 == 0 else 0,
                        son_7g_yonlendirme=rng_demo.randint(0, 12),
                    )
                )
            else:
                kesif_havuzu.append(tid)

        sonuc = clf.tedarikci_olasiliklari_uret(
            kobi_meta,
            db_adaylar,
            sicaklik=args.sicaklik,
            secim_adedi=5,
            kesif_havuzu=kesif_havuzu,
            rng=rng_demo,
            fallback_aktif=True,
        )
        print("=" * 96)
        print(f"[SENTETİK VERİ] KOBİ+Tedarikçi Metadata -> Olasılık Dağılımı & 5+1 Seçim | Mod: {mod_etiket}")
        print(json.dumps(sonuc, ensure_ascii=False, indent=2))
        print("=" * 96)
        return

    print("=" * 96)
    print(f"[SENTETİK VERİ] Tedarikçi Uygunluk Sınıflandırıcı | Mod: {mod_etiket}")
    print(f"Ayarlar: {cfg}")
    print("-" * 96)

    ornekler = sentetik_ornekler_uret(adet=max(1, args.count), seed=args.seed)
    ciftler: list[tuple[ClassifierGirdisi, ClassifierSonucu]] = []
    for i, girdi in enumerate(ornekler, start=1):
        sonuc = clf.siniflandir(girdi, fallback_aktif=True)
        ciftler.append((girdi, sonuc))
        neden_ozet = " | ".join(sonuc.nedenler)
        print(
            f"[{i:02d}] {girdi.kobi_id} ({girdi.segment:5s}) x {girdi.tedarikci_id} ({girdi.urun}) "
            f"=> {sonuc.label.value.upper():9s} | skor={sonuc.skor:5.1f} | conf={sonuc.confidence:.2f} | "
            f"{sonuc.kaynak} ({sonuc.gecikme_ms:.1f}ms) | {neden_ozet}"
        )

    if args.export_jsonl:
        out_path = kaydet_sft_jsonl(ciftler, args.export_jsonl)
        print("-" * 96)
        print(f"SFT JSONL kaydedildi ({len(ciftler)} kayıt): {out_path}")
    print("=" * 96)


if __name__ == "__main__":
    _cli_main()
