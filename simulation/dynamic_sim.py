"""Eşik Değerli Dinamik Arz-Talep Simülasyonu.

Özellikler:
- Sistem içi KOBİ'ler için Başlangıçta Boş (0 kayıt) Fatura Veri Tabanı ve Ağ Etkisi
- Gerçekçi ticari koşullar: vade (0/30/60g), teslimat süresi (2-7g), gecikme, fire, MOQ ve miktar iskontosu
- Tedarikçi dinamik üretim kısma ve rakip fiyatına uyum (rekabet)
- Eşik değerli dinamik fiyatlama, enflasyon endeksli bütçe ve karşı-olgusal ikiz piyasa
- Bölgesel servis yarıçapı (menzil içi uniform rastgelelik; nakliye kapalı)
- Tüm veriler SENTETİK test verisidir.
"""

from __future__ import annotations

from collections import defaultdict
import copy
import csv
from dataclasses import asdict, dataclass, field
from enum import Enum
import json
import math
from pathlib import Path
import random

from simulation.sim import SEHIRLER, Konum, haversine_km


class KobiSegment(str, Enum):
    """KOBİ ölçek ve bütçe segmenti."""

    KUCUK = "kucuk"
    ORTA = "orta"
    BUYUK = "buyuk"


@dataclass(frozen=True)
class FaturaKaydi:
    """Sistemdeki KOBİ'lerin yüklediği fatura kaydı (listelenen baz fiyat ve vade)."""

    tedarikci: str
    urun: str
    birim_fiyat: float
    vade_gun: int
    gun: int


@dataclass
class YoldakiSiparis:
    """KOBİ'ye doğru yolda olan (teslimat süresi bekleyen) sipariş."""

    teslim_gunu: int
    saglam_miktar: float
    tedarikci: str
    gecikti_mi: bool = False


def hesapla_kademeli_fiyat(baz_fiyat: float, miktar: float, config: DynamicConfig) -> float:
    """Sipariş miktarına göre kademeli hacim iskontolu birim fiyatı hesaplar."""
    if miktar >= config.kademe_2_miktar:
        return round(baz_fiyat * (1.0 - config.kademe_2_iskonto), 4)
    if miktar >= config.kademe_1_miktar:
        return round(baz_fiyat * (1.0 - config.kademe_1_iskonto), 4)
    return round(baz_fiyat, 4)


def hesapla_efektif_fiyat(
    nominal_fiyat: float,
    vade_gun: int,
    yillik_enflasyon: float,
    fire_orani: float = 0.0,
    gecikme_olasiligi: float = 0.0,
) -> float:
    """Vade kazancı, fire kaybı ve gecikme riskini birleştiren efektif birim maliyet."""
    gunluk_fin = (1.0 + max(0.0, yillik_enflasyon)) ** (1.0 / 365.0) - 1.0
    vade_bugunku_deger = nominal_fiyat / ((1.0 + gunluk_fin) ** max(0, vade_gun))
    kalite_ve_guven = (vade_bugunku_deger / max(0.85, 1.0 - fire_orani)) * (1.0 + 0.08 * gecikme_olasiligi)
    return round(kalite_ve_guven, 4)


def ornekle_karsilastirma_sayisi(
    rng: random.Random,
    max_sayi: int,
    ort: float = 2.0,
    std: float = 0.70,
) -> int:
    """[1, max_sayi] aralığında modu ortalamaya (ör. 2) odaklı kesikli normal örneklem çeker."""
    if max_sayi <= 1:
        return max(0, max_sayi)
    if std <= 0.0:
        return max(1, min(max_sayi, round(ort)))
    ham = round(rng.gauss(ort, std))
    return max(1, min(max_sayi, int(ham)))


def hesapla_tasarruf_dagilimi(degerler: list[float]) -> dict[str, object]:
    """KOBİ tasarruf oranları için ortalama, medyan, persentil ve Tukey IQR uç değer dağılımını hesaplar."""
    if not degerler:
        return {
            "kobi_sayisi": 0,
            "ortalama_pct": 0.0,
            "medyan_pct": 0.0,
            "std_sapma_pct": 0.0,
            "min_pct": 0.0,
            "max_pct": 0.0,
            "p05_pct": 0.0,
            "p10_pct": 0.0,
            "p25_pct": 0.0,
            "p75_pct": 0.0,
            "p90_pct": 0.0,
            "p95_pct": 0.0,
            "iqr_pct": 0.0,
            "alt_uc_esik_pct": 0.0,
            "ust_uc_esik_pct": 0.0,
            "alt_uc_kobi_sayisi": 0,
            "ust_uc_kobi_sayisi": 0,
            "negatif_kobi_sayisi": 0,
            "band_dagilimi": {
                "negatif_sert_lt_m1": 0,
                "negatif_hafif_m1_0": 0,
                "dusuk_0_1": 0,
                "orta_1_3": 0,
                "yuksek_3_5": 0,
                "cok_yuksek_ge_5": 0,
            },
        }

    xs = sorted(float(x) for x in degerler)
    n = len(xs)

    def _pct(p: float) -> float:
        pos = (n - 1) * (p / 100.0)
        lo = math.floor(pos)
        hi = math.ceil(pos)
        if lo == hi:
            return xs[lo]
        return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)

    mean = sum(xs) / n
    std = math.sqrt(sum((x - mean) ** 2 for x in xs) / n)
    p05 = _pct(5.0)
    p10 = _pct(10.0)
    p25 = _pct(25.0)
    med = _pct(50.0)
    p75 = _pct(75.0)
    p90 = _pct(90.0)
    p95 = _pct(95.0)
    iqr = p75 - p25
    alt_esik = p25 - 1.5 * iqr
    ust_esik = p75 + 1.5 * iqr

    return {
        "kobi_sayisi": n,
        "ortalama_pct": round(mean, 2),
        "medyan_pct": round(med, 2),
        "std_sapma_pct": round(std, 2),
        "min_pct": round(xs[0], 2),
        "max_pct": round(xs[-1], 2),
        "p05_pct": round(p05, 2),
        "p10_pct": round(p10, 2),
        "p25_pct": round(p25, 2),
        "p75_pct": round(p75, 2),
        "p90_pct": round(p90, 2),
        "p95_pct": round(p95, 2),
        "iqr_pct": round(iqr, 2),
        "alt_uc_esik_pct": round(alt_esik, 2),
        "ust_uc_esik_pct": round(ust_esik, 2),
        "alt_uc_kobi_sayisi": sum(1 for x in xs if x < alt_esik),
        "ust_uc_kobi_sayisi": sum(1 for x in xs if x > ust_esik),
        "negatif_kobi_sayisi": sum(1 for x in xs if x < 0.0),
        "band_dagilimi": {
            "negatif_sert_lt_m1": sum(1 for x in xs if x < -1.0),
            "negatif_hafif_m1_0": sum(1 for x in xs if -1.0 <= x < 0.0),
            "dusuk_0_1": sum(1 for x in xs if 0.0 <= x < 1.0),
            "orta_1_3": sum(1 for x in xs if 1.0 <= x < 3.0),
            "yuksek_3_5": sum(1 for x in xs if 3.0 <= x < 5.0),
            "cok_yuksek_ge_5": sum(1 for x in xs if x >= 5.0),
        },
    }


@dataclass(frozen=True)
class SegmentConfig:
    """Tek bir KOBİ ölçek segmentinin pay, sepet, stok ve bütçe parametreleri."""

    pay: float
    min_urun: int
    max_urun: int
    gunluk_tuketim_min: float
    gunluk_tuketim_max: float
    depo_gun_min: float
    depo_gun_max: float
    yeniden_siparis_gun: float
    butce_carpani_min: float
    butce_carpani_max: float


@dataclass(frozen=True)
class DynamicConfig:
    """Dinamik arz-talep simülasyonunun tüm ayarlanabilir parametreleri."""

    # Genel
    gun_sayisi: int = 180
    kobi_sayisi: int = 100
    tedarikci_sayisi: int = 18
    urun_sayisi: int = 20
    ikiz_piyasa_aktif: bool = True
    seed: int = 42

    # Sistem katılım oranı
    sistem_kobi_orani: float = 0.40

    # Coğrafya
    min_radius_km: float = 80.0
    max_radius_km: float = 260.0
    tedarikci_konum_jitter_deg: float = 0.10
    kobi_konum_jitter_deg: float = 0.12

    # Fatura veri tabanı ve ağ etkisi (5+1 keşif + canlı teklif / stok-yok geri bildirimi)
    fatura_gecerlilik_gun: int = 45
    kesif_slot_aktif: bool = True
    kesif_slot_sayisi: int = 1
    kesif_bos_db_olasiligi: float = 0.25
    teklif_geri_bildirimi_aktif: bool = True
    stok_yok_sogutma_gun: int = 4

    # Enflasyon ve maliyet
    yillik_enflasyon: float = 0.45
    gunluk_maliyet_volatilitesi: float = 0.004
    ortak_makro_sok_payi: float = 0.70
    maliyet_ortalamaya_donus_hizi: float = 0.002
    gunluk_sok_min: float = -0.05
    gunluk_sok_max: float = 0.08
    urun_baz_maliyet_min_tl: float = 25.0
    urun_baz_maliyet_max_tl: float = 180.0
    tedarikci_maliyet_sapma_min: float = 0.85
    tedarikci_maliyet_sapma_max: float = 1.15

    # Dinamik fiyatlama ve rekabet
    sozlesme_periyodu: int = 30
    maliyet_esigi: float = 0.08
    talep_penceresi_gun: int = 7
    hedef_kar_marji_min: float = 0.18
    hedef_kar_marji_max: float = 0.32
    min_kar_marji: float = 0.05
    arz_talep_orani_min: float = 0.75
    arz_talep_orani_max: float = 1.45
    arz_talep_esneklik_ussu: float = 0.25
    rekabet_uyum_hizi: float = 0.20

    # Tedarikçi kapasite, çeşitlilik ve dinamik üretim
    tedarikci_min_urun_orani: float = 0.45
    tedarikci_max_urun_orani: float = 0.75
    min_gunluk_kapasite: float = 60.0
    kapasite_talep_carpani_min: float = 2.4
    kapasite_talep_carpani_max: float = 3.1
    max_stok_gun_sayisi: float = 30.0
    baslangic_stok_gun_min: float = 12.0
    baslangic_stok_gun_max: float = 16.0
    dinamik_uretim_alt_stok_gun: float = 8.0
    dinamik_uretim_ust_stok_gun: float = 16.0

    # Ticari koşullar (vade, teslimat süresi, fire, MOQ ve kademeli iskonto)
    teslimat_suresi_min_gun: int = 2
    teslimat_suresi_max_gun: int = 7
    gecikme_olasiligi_min: float = 0.05
    gecikme_olasiligi_max: float = 0.25
    fire_orani_min: float = 0.005
    fire_orani_max: float = 0.04
    moq_max_birim: float = 35.0
    kademe_1_miktar: float = 100.0
    kademe_1_iskonto: float = 0.03
    kademe_2_miktar: float = 250.0
    kademe_2_iskonto: float = 0.06

    # Tüketim dalgalanması
    gunluk_tuketim_dalgalanma_min: float = 0.90
    gunluk_tuketim_dalgalanma_max: float = 1.10

    # Sistem içi KOBİ davranışı
    min_gecis_tasarruf_orani: float = 0.05
    tedarikci_sadakat_gun: int = 14
    sistem_liste_max_tedarikci: int = 6
    sistem_kobi_karsilastirma_sayisi: int = 3
    karsilastirma_dagilimi_aktif: bool = True
    karsilastirma_ort: float = 2.0
    karsilastirma_std: float = 0.70
    olasiliksal_secim_aktif: bool = False
    olasilik_sicaklik_T: float = 0.18
    neural_model_yolu: str = ""
    butce_yenileme_periyodu_gun: int = 30
    butce_enflasyon_endeksleme_aktif: bool = True
    butce_enflasyon_uyum_orani: float = 0.95

    # Sistem dışı KOBİ davranışı
    dis_kobi_arama_periyodu_gun: int = 60
    dis_kobi_zam_tepkisi_orani: float = 0.15
    dis_kobi_manuel_teklif_sayisi: int = 2
    dis_kobi_gecis_esigi: float = 0.08

    # KOBİ segmentleri
    segment_kucuk: SegmentConfig = field(
        default_factory=lambda: SegmentConfig(
            pay=0.50,
            min_urun=5,
            max_urun=8,
            gunluk_tuketim_min=2.0,
            gunluk_tuketim_max=8.0,
            depo_gun_min=14.0,
            depo_gun_max=20.0,
            yeniden_siparis_gun=7.0,
            butce_carpani_min=0.95,
            butce_carpani_max=1.40,
        )
    )
    segment_orta: SegmentConfig = field(
        default_factory=lambda: SegmentConfig(
            pay=0.35,
            min_urun=8,
            max_urun=12,
            gunluk_tuketim_min=8.0,
            gunluk_tuketim_max=20.0,
            depo_gun_min=18.0,
            depo_gun_max=25.0,
            yeniden_siparis_gun=7.5,
            butce_carpani_min=1.05,
            butce_carpani_max=1.45,
        )
    )
    segment_buyuk: SegmentConfig = field(
        default_factory=lambda: SegmentConfig(
            pay=0.15,
            min_urun=10,
            max_urun=15,
            gunluk_tuketim_min=20.0,
            gunluk_tuketim_max=45.0,
            depo_gun_min=22.0,
            depo_gun_max=32.0,
            yeniden_siparis_gun=8.5,
            butce_carpani_min=1.15,
            butce_carpani_max=1.55,
        )
    )

    # Ek kısıt bayrakları
    nakliye_aktif: bool = False


def validate_dynamic_config(config: DynamicConfig) -> None:
    """Simülasyon konfigürasyonunun geçerliliğini doğrular; hatalıysa ValueError fırlatır."""
    if config.gun_sayisi < 1:
        raise ValueError("gun_sayisi en az 1 olmalıdır.")
    if config.kobi_sayisi < 0 or config.tedarikci_sayisi < 1 or config.urun_sayisi < 1:
        raise ValueError("kobi_sayisi >= 0, tedarikci_sayisi >= 1 ve urun_sayisi >= 1 olmalıdır.")
    if not (0.0 <= config.sistem_kobi_orani <= 1.0):
        raise ValueError("sistem_kobi_orani 0 ile 1 arasında olmalıdır.")
    if config.min_radius_km < 0 or config.min_radius_km > config.max_radius_km:
        raise ValueError("min_radius_km <= max_radius_km ve >= 0 olmalıdır.")
    if config.fatura_gecerlilik_gun < 1:
        raise ValueError("fatura_gecerlilik_gun en az 1 gün olmalıdır.")
    if config.kesif_slot_sayisi < 1:
        raise ValueError("kesif_slot_sayisi en az 1 olmalıdır.")
    if not (0.0 <= config.kesif_bos_db_olasiligi <= 1.0):
        raise ValueError("kesif_bos_db_olasiligi 0 ile 1 arasında olmalıdır.")
    if config.stok_yok_sogutma_gun < 0:
        raise ValueError("stok_yok_sogutma_gun >= 0 olmalıdır.")
    if config.sozlesme_periyodu < 1 or config.talep_penceresi_gun < 1 or config.butce_yenileme_periyodu_gun < 1:
        raise ValueError("Periyot ve pencere parametreleri en az 1 gün olmalıdır.")
    if config.gunluk_sok_min > config.gunluk_sok_max:
        raise ValueError("gunluk_sok_min <= gunluk_sok_max olmalıdır.")
    if config.urun_baz_maliyet_min_tl <= 0 or config.urun_baz_maliyet_min_tl > config.urun_baz_maliyet_max_tl:
        raise ValueError("urun_baz_maliyet aralığı geçersiz.")
    if config.tedarikci_maliyet_sapma_min > config.tedarikci_maliyet_sapma_max:
        raise ValueError("tedarikci_maliyet_sapma_min <= tedarikci_maliyet_sapma_max olmalıdır.")
    if config.hedef_kar_marji_min > config.hedef_kar_marji_max:
        raise ValueError("hedef_kar_marji_min <= hedef_kar_marji_max olmalıdır.")
    if config.arz_talep_orani_min <= 0 or config.arz_talep_orani_min > config.arz_talep_orani_max:
        raise ValueError("arz_talep_orani aralığı geçersiz.")
    if not (0.0 <= config.rekabet_uyum_hizi <= 0.8):
        raise ValueError("rekabet_uyum_hizi 0 ile 0.8 arasında olmalıdır.")
    if config.kapasite_talep_carpani_min > config.kapasite_talep_carpani_max:
        raise ValueError("kapasite_talep_carpani aralığı geçersiz.")
    if config.baslangic_stok_gun_min > config.baslangic_stok_gun_max:
        raise ValueError("baslangic_stok_gun aralığı geçersiz.")
    if config.dinamik_uretim_alt_stok_gun < 1.0 or config.dinamik_uretim_ust_stok_gun <= config.dinamik_uretim_alt_stok_gun:
        raise ValueError("dinamik_uretim stok gün eşikleri geçersiz.")
    if config.teslimat_suresi_min_gun < 0 or config.teslimat_suresi_min_gun > config.teslimat_suresi_max_gun:
        raise ValueError("teslimat_suresi aralığı geçersiz.")
    if not (0.0 <= config.gecikme_olasiligi_min <= config.gecikme_olasiligi_max <= 1.0):
        raise ValueError("gecikme_olasiligi aralığı geçersiz.")
    if not (0.0 <= config.fire_orani_min <= config.fire_orani_max < 0.5):
        raise ValueError("fire_orani aralığı geçersiz.")
    if config.moq_max_birim < 0.0 or config.kademe_1_miktar < 0.0 or config.kademe_2_miktar < config.kademe_1_miktar:
        raise ValueError("MOQ veya kademe miktarı geçersiz.")
    if not (0.0 <= config.kademe_1_iskonto <= config.kademe_2_iskonto < 0.5):
        raise ValueError("Kademeli iskonto oranları geçersiz.")
    if config.gunluk_tuketim_dalgalanma_min > config.gunluk_tuketim_dalgalanma_max:
        raise ValueError("gunluk_tuketim_dalgalanma aralığı geçersiz.")
    if not (0.0 <= config.ortak_makro_sok_payi <= 1.0):
        raise ValueError("ortak_makro_sok_payi 0 ile 1 arasında olmalıdır.")
    if not (0.0 <= config.maliyet_ortalamaya_donus_hizi <= 0.5):
        raise ValueError("maliyet_ortalamaya_donus_hizi 0 ile 0.5 arasında olmalıdır.")
    if not (0.0 < config.tedarikci_min_urun_orani <= config.tedarikci_max_urun_orani <= 1.0):
        raise ValueError("tedarikci_min_urun_orani ve tedarikci_max_urun_orani (0, 1] aralığında geçerli olmalıdır.")
    if not (0.0 <= config.butce_enflasyon_uyum_orani <= 1.5):
        raise ValueError("butce_enflasyon_uyum_orani 0 ile 1.5 arasında olmalıdır.")
    if config.sistem_liste_max_tedarikci < 1 or config.sistem_kobi_karsilastirma_sayisi < 1:
        raise ValueError("sistem_liste_max_tedarikci ve sistem_kobi_karsilastirma_sayisi en az 1 olmalıdır.")
    if config.karsilastirma_ort < 1.0 or config.karsilastirma_std < 0.0:
        raise ValueError("karsilastirma_ort >= 1.0 ve karsilastirma_std >= 0.0 olmalıdır.")
    if config.olasilik_sicaklik_T <= 0.0:
        raise ValueError("olasilik_sicaklik_T 0'dan büyük olmalıdır.")

    total_pay = config.segment_kucuk.pay + config.segment_orta.pay + config.segment_buyuk.pay
    if total_pay <= 0:
        raise ValueError("Segment paylarının toplamı 0'dan büyük olmalıdır.")
    for ad, seg in (("kucuk", config.segment_kucuk), ("orta", config.segment_orta), ("buyuk", config.segment_buyuk)):
        if seg.pay < 0 or seg.min_urun < 1 or seg.min_urun > seg.max_urun:
            raise ValueError(f"Segment '{ad}' ürün aralığı veya payı geçersiz.")
        if seg.gunluk_tuketim_min > seg.gunluk_tuketim_max:
            raise ValueError(f"Segment '{ad}' tüketim aralığı geçersiz.")
        if seg.depo_gun_min > seg.depo_gun_max:
            raise ValueError(f"Segment '{ad}' depo gün aralığı geçersiz.")
        if seg.butce_carpani_min > seg.butce_carpani_max:
            raise ValueError(f"Segment '{ad}' bütçe çarpanı aralığı geçersiz.")


def dynamic_config_to_dict(config: DynamicConfig) -> dict[str, object]:
    """DynamicConfig nesnesini açıklamalı, bölümlere ayrılmış JSON sözlüğüne çevirir."""
    return {
        "genel": {
            "_aciklama": "Simülasyon süresi, aktör sayıları ve tekrar üretilebilirlik tohumu",
            "gun_sayisi": config.gun_sayisi,
            "kobi_sayisi": config.kobi_sayisi,
            "tedarikci_sayisi": config.tedarikci_sayisi,
            "urun_sayisi": config.urun_sayisi,
            "ikiz_piyasa_aktif": config.ikiz_piyasa_aktif,
            "seed": config.seed,
        },
        "sistem_katilim": {
            "_aciklama": "Piyasadaki KOBİ'lerin sisteme dahil olma oranı (0.0 - 1.0); tüm tedarikçiler ortaktır",
            "sistem_kobi_orani": config.sistem_kobi_orani,
        },
        "cografya": {
            "_aciklama": "Tedarikçi servis yarıçapı (km) ve bölgesel konum sapması",
            "min_radius_km": config.min_radius_km,
            "max_radius_km": config.max_radius_km,
            "tedarikci_konum_jitter_deg": config.tedarikci_konum_jitter_deg,
            "kobi_konum_jitter_deg": config.kobi_konum_jitter_deg,
        },
        "fatura_veritabani": {
            "_aciklama": "Başlangıçta 0 kayıtlı fatura veri tabanı, 5+1 keşif slotu ve canlı teklif / stok-yok geri bildirimi",
            "fatura_gecerlilik_gun": config.fatura_gecerlilik_gun,
            "kesif_slot_aktif": config.kesif_slot_aktif,
            "kesif_slot_sayisi": config.kesif_slot_sayisi,
            "kesif_bos_db_olasiligi": config.kesif_bos_db_olasiligi,
            "teklif_geri_bildirimi_aktif": config.teklif_geri_bildirimi_aktif,
            "stok_yok_sogutma_gun": config.stok_yok_sogutma_gun,
        },
        "enflasyon_ve_maliyet": {
            "_aciklama": "Yıllık enflasyon, ortak makro şok, ortalamaya dönüş ve başlangıç ürün maliyet aralığı",
            "yillik_enflasyon": config.yillik_enflasyon,
            "gunluk_maliyet_volatilitesi": config.gunluk_maliyet_volatilitesi,
            "ortak_makro_sok_payi": config.ortak_makro_sok_payi,
            "maliyet_ortalamaya_donus_hizi": config.maliyet_ortalamaya_donus_hizi,
            "gunluk_sok_min": config.gunluk_sok_min,
            "gunluk_sok_max": config.gunluk_sok_max,
            "urun_baz_maliyet_min_tl": config.urun_baz_maliyet_min_tl,
            "urun_baz_maliyet_max_tl": config.urun_baz_maliyet_max_tl,
            "tedarikci_maliyet_sapma_min": config.tedarikci_maliyet_sapma_min,
            "tedarikci_maliyet_sapma_max": config.tedarikci_maliyet_sapma_max,
        },
        "dinamik_fiyatlama": {
            "_aciklama": "Eşik değerli dinamik arz-talep fiyatlama ve rakip fiyatına uyum",
            "sozlesme_periyodu": config.sozlesme_periyodu,
            "maliyet_esigi": config.maliyet_esigi,
            "talep_penceresi_gun": config.talep_penceresi_gun,
            "hedef_kar_marji_min": config.hedef_kar_marji_min,
            "hedef_kar_marji_max": config.hedef_kar_marji_max,
            "min_kar_marji": config.min_kar_marji,
            "arz_talep_orani_min": config.arz_talep_orani_min,
            "arz_talep_orani_max": config.arz_talep_orani_max,
            "arz_talep_esneklik_ussu": config.arz_talep_esneklik_ussu,
            "rekabet_uyum_hizi": config.rekabet_uyum_hizi,
        },
        "tedarikci_kapasite_ve_stok": {
            "_aciklama": "Tedarikçi ürün çeşitliliği, kapasite ve dinamik üretim kısma eşikleri",
            "tedarikci_min_urun_orani": config.tedarikci_min_urun_orani,
            "tedarikci_max_urun_orani": config.tedarikci_max_urun_orani,
            "min_gunluk_kapasite": config.min_gunluk_kapasite,
            "kapasite_talep_carpani_min": config.kapasite_talep_carpani_min,
            "kapasite_talep_carpani_max": config.kapasite_talep_carpani_max,
            "max_stok_gun_sayisi": config.max_stok_gun_sayisi,
            "baslangic_stok_gun_min": config.baslangic_stok_gun_min,
            "baslangic_stok_gun_max": config.baslangic_stok_gun_max,
            "dinamik_uretim_alt_stok_gun": config.dinamik_uretim_alt_stok_gun,
            "dinamik_uretim_ust_stok_gun": config.dinamik_uretim_ust_stok_gun,
        },
        "ticari_kosullar": {
            "_aciklama": "Teslimat süresi, gecikme, fire, MOQ ve kademeli miktar iskontosu",
            "teslimat_suresi_min_gun": config.teslimat_suresi_min_gun,
            "teslimat_suresi_max_gun": config.teslimat_suresi_max_gun,
            "gecikme_olasiligi_min": config.gecikme_olasiligi_min,
            "gecikme_olasiligi_max": config.gecikme_olasiligi_max,
            "fire_orani_min": config.fire_orani_min,
            "fire_orani_max": config.fire_orani_max,
            "moq_max_birim": config.moq_max_birim,
            "kademe_1_miktar": config.kademe_1_miktar,
            "kademe_1_iskonto": config.kademe_1_iskonto,
            "kademe_2_miktar": config.kademe_2_miktar,
            "kademe_2_iskonto": config.kademe_2_iskonto,
        },
        "tuketim_dalgalanmasi": {
            "_aciklama": "Günlük KOBİ tüketim dalgalanma bandı",
            "gunluk_tuketim_dalgalanma_min": config.gunluk_tuketim_dalgalanma_min,
            "gunluk_tuketim_dalgalanma_max": config.gunluk_tuketim_dalgalanma_max,
        },
        "kobi_davranisi_sistem_ici": {
            "_aciklama": "Sisteme dahil KOBİ'lerin geçiş eşiği, sadakat süresi, liste/karşılaştırma limiti ve bütçe yenileme",
            "min_gecis_tasarruf_orani": config.min_gecis_tasarruf_orani,
            "tedarikci_sadakat_gun": config.tedarikci_sadakat_gun,
            "sistem_liste_max_tedarikci": config.sistem_liste_max_tedarikci,
            "sistem_kobi_karsilastirma_sayisi": config.sistem_kobi_karsilastirma_sayisi,
            "karsilastirma_dagilimi_aktif": config.karsilastirma_dagilimi_aktif,
            "karsilastirma_ort": config.karsilastirma_ort,
            "karsilastirma_std": config.karsilastirma_std,
            "olasiliksal_secim_aktif": config.olasiliksal_secim_aktif,
            "olasilik_sicaklik_T": config.olasilik_sicaklik_T,
            "neural_model_yolu": config.neural_model_yolu,
            "butce_yenileme_periyodu_gun": config.butce_yenileme_periyodu_gun,
            "butce_enflasyon_endeksleme_aktif": config.butce_enflasyon_endeksleme_aktif,
            "butce_enflasyon_uyum_orani": config.butce_enflasyon_uyum_orani,
        },
        "kobi_davranisi_sistem_disi": {
            "_aciklama": "Sisteme dahil olmayan KOBİ'lerin manuel arama sıklığı, zam tepkisi ve teklif limiti",
            "dis_kobi_arama_periyodu_gun": config.dis_kobi_arama_periyodu_gun,
            "dis_kobi_zam_tepkisi_orani": config.dis_kobi_zam_tepkisi_orani,
            "dis_kobi_manuel_teklif_sayisi": config.dis_kobi_manuel_teklif_sayisi,
            "dis_kobi_gecis_esigi": config.dis_kobi_gecis_esigi,
        },
        "kobi_segmentleri": {
            "_aciklama": "Küçük, orta ve büyük KOBİ'lerin dağılım payı, ürün sayısı, tüketim, depo ve bütçe çarpanları",
            "kucuk": asdict(config.segment_kucuk),
            "orta": asdict(config.segment_orta),
            "buyuk": asdict(config.segment_buyuk),
        },
        "ek_kisitlar": {
            "_aciklama": "Şimdilik kapalı tutulan ek kısıt bayrakları",
            "nakliye_aktif": config.nakliye_aktif,
        },
    }


def _parse_segment(raw: dict[str, object], default: SegmentConfig) -> SegmentConfig:
    return SegmentConfig(
        pay=float(raw.get("pay", default.pay)),
        min_urun=int(raw.get("min_urun", default.min_urun)),
        max_urun=int(raw.get("max_urun", default.max_urun)),
        gunluk_tuketim_min=float(raw.get("gunluk_tuketim_min", default.gunluk_tuketim_min)),
        gunluk_tuketim_max=float(raw.get("gunluk_tuketim_max", default.gunluk_tuketim_max)),
        depo_gun_min=float(raw.get("depo_gun_min", default.depo_gun_min)),
        depo_gun_max=float(raw.get("depo_gun_max", default.depo_gun_max)),
        yeniden_siparis_gun=float(raw.get("yeniden_siparis_gun", default.yeniden_siparis_gun)),
        butce_carpani_min=float(raw.get("butce_carpani_min", default.butce_carpani_min)),
        butce_carpani_max=float(raw.get("butce_carpani_max", default.butce_carpani_max)),
    )


def load_dynamic_config(path: Path | str) -> DynamicConfig:
    """JSON config dosyasını okuyup doğrulanmış DynamicConfig nesnesi döndürür."""
    with Path(path).open("r", encoding="utf-8") as f:
        data = json.load(f)

    defaults = DynamicConfig()
    flat: dict[str, object] = {}
    for key, val in data.items():
        if key.startswith("_") or key == "kobi_segmentleri":
            continue
        if isinstance(val, dict):
            for sub_k, sub_v in val.items():
                if not sub_k.startswith("_"):
                    flat[sub_k] = sub_v
        else:
            flat[key] = val

    seg_raw = data.get("kobi_segmentleri", {})
    seg_kucuk = _parse_segment(seg_raw.get("kucuk", {}), defaults.segment_kucuk) if isinstance(seg_raw, dict) else defaults.segment_kucuk
    seg_orta = _parse_segment(seg_raw.get("orta", {}), defaults.segment_orta) if isinstance(seg_raw, dict) else defaults.segment_orta
    seg_buyuk = _parse_segment(seg_raw.get("buyuk", {}), defaults.segment_buyuk) if isinstance(seg_raw, dict) else defaults.segment_buyuk

    valid_scalar_fields = {
        f_name
        for f_name in defaults.__dataclass_fields__
        if f_name not in ("segment_kucuk", "segment_orta", "segment_buyuk")
    }
    kwargs = {k: v for k, v in flat.items() if k in valid_scalar_fields}
    cfg = DynamicConfig(
        **kwargs,
        segment_kucuk=seg_kucuk,
        segment_orta=seg_orta,
        segment_buyuk=seg_buyuk,
    )
    validate_dynamic_config(cfg)
    return cfg


def save_dynamic_config(config: DynamicConfig, path: Path | str) -> Path:
    """DynamicConfig nesnesini biçimlendirilmiş JSON config dosyası olarak kaydeder."""
    validate_dynamic_config(config)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8") as f:
        json.dump(dynamic_config_to_dict(config), f, ensure_ascii=False, indent=2)
    return target


@dataclass
class TedarikciUrunDurumu:
    """Tek bir tedarikçinin tek bir üründeki dinamik maliyet, stok ve fiyat durumu."""

    tedarikci: str
    urun: str
    birim_maliyet: float
    baslangic_fiyat: float
    hedef_kar_marji: float
    guncel_fiyat: float
    son_guncelleme_fiyati: float
    gunluk_kapasite: float
    mevcut_stok: float
    max_stok: float
    sozlesme_periyodu: int
    maliyet_esigi: float
    son_talep_gecmisi: list[float] = field(default_factory=list)
    periyodik_guncelleme_sayisi: int = 0
    esik_guncelleme_sayisi: int = 0
    toplam_satilan_miktar: float = 0.0
    karsilanamayan_talep_miktari: float = 0.0
    stockout_olay_sayisi: int = 0


@dataclass
class DynamicTedarikci:
    """Konum, servis yarıçapı, ticari koşullar ve ürün stoklarına sahip tedarikçi."""

    tedarikci: str
    konum: Konum
    service_radius_km: float
    urunler: dict[str, TedarikciUrunDurumu] = field(default_factory=dict)
    vade_gun: int = 30
    teslimat_suresi_gun: int = 3
    gecikme_olasiligi: float = 0.10
    fire_orani: float = 0.01
    moq_birim: float = 0.0


@dataclass
class KobiUrunStoku:
    """KOBİ'nin tek bir üründeki stok, yoldaki siparişler, tedarikçi ve sadakat durumu."""

    urun: str
    mevcut_tedarikci: str
    gunluk_tuketim: float
    mevcut_stok: float
    max_stok: float
    yeniden_siparis_esigi: float
    son_gecis_gunu: int = -999
    son_manuel_arama_gunu: int = 0
    manuel_arama_araligi_gun: int = 0
    son_alis_fiyati: float = 0.0
    toplam_efektif_harcama_tl: float = 0.0
    toplam_alinan_miktar: float = 0.0
    yoldaki_siparisler: list[YoldakiSiparis] = field(default_factory=list)

    @property
    def yoldaki_toplam_miktar(self) -> float:
        return round(sum(s.saglam_miktar for s in self.yoldaki_siparisler), 2)


@dataclass
class DynamicKobi:
    """Segment, bütçe, sistem üyeliği ve ürün stoklarına sahip dinamik KOBİ."""

    kobi_id: str
    segment: KobiSegment
    konum: Konum
    aylik_butce_tl: float
    kalan_aylik_butce_tl: float
    sistemde_mi: bool = True
    kalemler: dict[str, KobiUrunStoku] = field(default_factory=dict)
    toplam_mevcut_tedarikci_maliyeti_tl: float = 0.0
    toplam_gercek_harcama_tl: float = 0.0
    toplam_efektif_harcama_tl: float = 0.0
    toplam_tasarruf_tl: float = 0.0
    toplam_alinan_miktar: float = 0.0
    siparis_sayisi: int = 0
    oneri_ile_gecis_sayisi: int = 0
    manuel_gecis_sayisi: int = 0
    butce_sikismasi_sayisi: int = 0
    stockout_etkilenme_sayisi: int = 0
    w_fiyat: float = 0.62
    w_vade: float = 0.12
    w_hiz: float = 0.12
    w_kalite: float = 0.10
    w_yuk: float = 0.04


@dataclass(frozen=True)
class GunlukMetrik:
    """Simülasyonun tek bir gününe ait piyasa ve tasarruf özeti."""

    gun: int
    ortalama_maliyet_tl: float
    ortalama_fiyat_tl: float
    fiyat_guncelleme_sayisi: int
    periyodik_guncelleme: int
    esik_guncelleme: int
    toplam_talep_miktari: float
    karsilanan_talep_miktari: float
    karsilanamayan_talep_miktari: float
    stockout_olay_sayisi: int
    gunluk_tasarruf_tl: float
    kumulatif_tasarruf_tl: float
    ortalama_tedarikci_stok_doluluk_pct: float
    db_kapsama_pct: float = 0.0
    toplam_fatura_sayisi: int = 0


@dataclass(frozen=True)
class DynamicSimulasyonOzeti:
    """Dinamik arz-talep simülasyonu genel özet metrikleri."""

    etiket: str
    gun_sayisi: int
    kobi_sayisi: int
    sistem_kobi_sayisi: int
    sistem_disi_kobi_sayisi: int
    tedarikci_sayisi: int
    urun_havuzu_sayisi: int
    yillik_enflasyon_pct: float
    sozlesme_periyodu_gun: int
    maliyet_esigi_pct: float
    talep_penceresi_gun: int
    min_gecis_tasarruf_orani_pct: float
    tedarikci_sadakat_gun: int
    toplam_harcama_tl: float
    mevcut_tedarikcide_kalsa_gider_tl: float
    toplam_tasarruf_tl: float
    ortalama_kobi_tasarruf_tl: float
    ortalama_gidere_gore_tasarruf_orani_pct: float
    agirlikli_tasarruf_orani_pct: float
    baslangic_ort_fiyat_tl: float
    bitis_ort_fiyat_tl: float
    fiyat_artis_orani_pct: float
    toplam_fiyat_guncelleme: int
    periyodik_guncelleme: int
    esik_guncelleme: int
    toplam_talep: float
    karsilanamayan_talep: float
    fill_rate_pct: float
    stockout_olay_sayisi: int
    butce_sikismasi_sayisi: int
    oneri_ile_gecis_sayisi: int
    manuel_gecis_sayisi: int
    secilen_ortalama_mesafe_km: float | None
    sistem_kiyaslama: dict[str, dict[str, float | int]]
    segment_ozeti: dict[str, dict[str, float | int]]
    bolge_ozeti: dict[str, dict[str, float | int]]
    tedarikci_ozeti: dict[str, dict[str, str | bool | float | int]]
    ikiz_piyasa: dict[str, object] = field(default_factory=dict)
    fatura_veritabani: dict[str, object] = field(default_factory=dict)


def _jitter_konum(rng: random.Random, baz: Konum, max_deg: float = 0.10) -> Konum:
    return Konum(
        lat=round(baz.lat + rng.uniform(-max_deg, max_deg), 4),
        lon=round(baz.lon + rng.uniform(-max_deg, max_deg), 4),
        sehir=baz.sehir,
    )


def generate_dynamic_market(
    config: DynamicConfig,
    sehirler: list[Konum] | None = None,
) -> tuple[list[DynamicKobi], dict[str, DynamicTedarikci]]:
    """Sistem içi/dışı KOBİ'leri (bütçe + stok) ve kalibre kapasiteli tedarikçileri üretir."""
    validate_dynamic_config(config)
    aktif_sehirler = list(sehirler) if sehirler else SEHIRLER
    rng = random.Random(config.seed)
    ted_adlari = [f"TED-{i:02d}" for i in range(1, config.tedarikci_sayisi + 1)]
    urunler = [f"URUN-{i:02d}" for i in range(1, config.urun_sayisi + 1)]
    urun_baz_maliyet = {
        u: round(rng.uniform(config.urun_baz_maliyet_min_tl, config.urun_baz_maliyet_max_tl), 2)
        for u in urunler
    }

    ted_bilgileri: list[tuple[str, Konum, float, int, int, float, float, float]] = []
    for idx, ted in enumerate(ted_adlari):
        baz_sehir = aktif_sehirler[idx % len(aktif_sehirler)]
        konum = _jitter_konum(rng, baz_sehir, max_deg=config.tedarikci_konum_jitter_deg)
        raw_r = rng.uniform(config.min_radius_km, config.max_radius_km)
        radius = round(round(raw_r / 10.0) * 10.0, 1)
        radius = max(config.min_radius_km, min(config.max_radius_km, radius))
        vade_gun = rng.choices([0, 30, 60], weights=[0.30, 0.45, 0.25], k=1)[0]
        teslimat_gun = rng.randint(config.teslimat_suresi_min_gun, config.teslimat_suresi_max_gun)
        gecikme_p = round(rng.uniform(config.gecikme_olasiligi_min, config.gecikme_olasiligi_max), 3)
        fire_p = round(rng.uniform(config.fire_orani_min, config.fire_orani_max), 4)
        moq = 0.0 if (idx % 2 == 0 or config.moq_max_birim <= 0.0) else float(
            min(config.moq_max_birim, rng.choice([15.0, 25.0, 35.0]))
        )
        ted_bilgileri.append((ted, konum, radius, vade_gun, teslimat_gun, gecikme_p, fire_p, moq))

    ted_moq = {ted: moq for ted, _, _, _, _, _, _, moq in ted_bilgileri}

    # Tedarikçi ürün çeşitliliği: her tedarikçi belirli bir alt ürün portföyü taşır
    min_ted_urun = max(1, round(config.urun_sayisi * config.tedarikci_min_urun_orani))
    max_ted_urun = max(min_ted_urun, min(config.urun_sayisi, round(config.urun_sayisi * config.tedarikci_max_urun_orani)))
    ted_urunleri: dict[str, set[str]] = {
        ted: set(rng.sample(urunler, rng.randint(min_ted_urun, max_ted_urun)))
        for ted, _, _, _, _, _, _, _ in ted_bilgileri
    }

    # Bölgesel anti-tekel + düşük-MOQ kapsama garantisi
    for sehir in aktif_sehirler:
        sehir_tedleri = [
            ted for ted, t_konum, radius, *_ in ted_bilgileri if haversine_km(sehir, t_konum) <= radius
        ]
        if not sehir_tedleri:
            en_yakin = min(ted_bilgileri, key=lambda item: haversine_km(sehir, item[1]))
            sehir_tedleri = [en_yakin[0]]
        hedef_tasiyan = min(2, len(sehir_tedleri))
        sehir_dusuk_moq = [t for t in sehir_tedleri if ted_moq[t] <= 15.0]
        hedef_dusuk = min(2, len(sehir_dusuk_moq))

        for u in urunler:
            tasiyanlar = [t for t in sehir_tedleri if u in ted_urunleri[t]]
            while len(tasiyanlar) < hedef_tasiyan:
                aday = min(
                    (t for t in sehir_tedleri if t not in tasiyanlar),
                    key=lambda t: (len(ted_urunleri[t]), t),
                )
                ted_urunleri[aday].add(u)
                tasiyanlar.append(aday)

            dusuk_tasiyan = [t for t in sehir_dusuk_moq if u in ted_urunleri[t]]
            while len(dusuk_tasiyan) < hedef_dusuk:
                aday_d = min(
                    (t for t in sehir_dusuk_moq if t not in dusuk_tasiyan),
                    key=lambda t: (len(ted_urunleri[t]), t),
                )
                ted_urunleri[aday_d].add(u)
                dusuk_tasiyan.append(aday_d)

    for u in urunler:
        if not any(u in ted_urunleri[t] for t in ted_adlari):
            aday_global = min(ted_adlari, key=lambda t: (len(ted_urunleri[t]), t))
            ted_urunleri[aday_global].add(u)

    segment_specs: dict[KobiSegment, SegmentConfig] = {
        KobiSegment.KUCUK: config.segment_kucuk,
        KobiSegment.ORTA: config.segment_orta,
        KobiSegment.BUYUK: config.segment_buyuk,
    }
    toplam_pay = config.segment_kucuk.pay + config.segment_orta.pay + config.segment_buyuk.pay
    p_kucuk = config.segment_kucuk.pay / toplam_pay
    p_orta = (config.segment_kucuk.pay + config.segment_orta.pay) / toplam_pay

    # Sistem içi KOBİ bayraklarını segment/şehirlere dengeli dağıt
    n_sis_kobi = max(0, min(config.kobi_sayisi, round(config.kobi_sayisi * config.sistem_kobi_orani)))
    kobi_sistem_bayraklari = [True] * n_sis_kobi + [False] * (config.kobi_sayisi - n_sis_kobi)
    rng.shuffle(kobi_sistem_bayraklari)

    kobiler: list[DynamicKobi] = []
    beklenen_talep_payi: dict[tuple[str, str], float] = defaultdict(float)

    for idx in range(1, config.kobi_sayisi + 1):
        roll = rng.random()
        if roll < p_kucuk:
            seg = KobiSegment.KUCUK
        elif roll < p_orta:
            seg = KobiSegment.ORTA
        else:
            seg = KobiSegment.BUYUK

        sp = segment_specs[seg]
        baz_sehir = aktif_sehirler[(idx - 1) % len(aktif_sehirler)]
        konum = _jitter_konum(rng, baz_sehir, max_deg=config.kobi_konum_jitter_deg)

        menzil_ici = [
            ted for ted, t_konum, radius, *_ in ted_bilgileri if haversine_km(konum, t_konum) <= radius
        ]
        if not menzil_ici:
            en_yakin = min(ted_bilgileri, key=lambda item: haversine_km(konum, item[1]))
            menzil_ici = [en_yakin[0]]

        uygun_urunler = [u for u in urunler if any(u in ted_urunleri[t] for t in menzil_ici)]
        if not uygun_urunler:
            uygun_urunler = list(urunler)

        sepet_sayisi = rng.randint(min(sp.min_urun, len(uygun_urunler)), min(sp.max_urun, len(uygun_urunler)))
        secilen_urunler = rng.sample(uygun_urunler, sepet_sayisi)

        kalemler: dict[str, KobiUrunStoku] = {}
        beklenen_aylik_harcama = 0.0
        ort_marj = 0.5 * (config.hedef_kar_marji_min + config.hedef_kar_marji_max)
        for u in secilen_urunler:
            u_tedler = [t for t in menzil_ici if u in ted_urunleri[t]]
            if not u_tedler:
                u_tedler = [t for t in ted_adlari if u in ted_urunleri[t]]
            tuketim = round(rng.uniform(sp.gunluk_tuketim_min, sp.gunluk_tuketim_max), 2)
            depo_gun = rng.uniform(sp.depo_gun_min, sp.depo_gun_max)
            max_stok = round(tuketim * depo_gun, 1)
            esik = round(tuketim * sp.yeniden_siparis_gun, 1)
            baslangic_stok = round(rng.uniform(esik * 0.9, max_stok * 0.9), 1)
            u_tedler_moq = [t for t in u_tedler if ted_moq[t] <= max_stok] or u_tedler
            per = max(1, config.dis_kobi_arama_periyodu_gun)
            ilk_son_arama = rng.randint(-(per - 1), 0) if per > 1 else 0
            min_aralik = max(1, round(per * 0.70))
            max_aralik = max(min_aralik, round(per * 1.30))
            ilk_aralik = rng.randint(min_aralik, max_aralik)
            kalemler[u] = KobiUrunStoku(
                urun=u,
                mevcut_tedarikci=rng.choice(u_tedler_moq),
                gunluk_tuketim=tuketim,
                mevcut_stok=baslangic_stok,
                max_stok=max_stok,
                yeniden_siparis_esigi=esik,
                son_manuel_arama_gunu=ilk_son_arama,
                manuel_arama_araligi_gun=ilk_aralik,
            )
            beklenen_aylik_harcama += tuketim * float(config.butce_yenileme_periyodu_gun) * urun_baz_maliyet[u] * (1.0 + ort_marj)
            pay = tuketim / len(u_tedler)
            for ted_id in u_tedler:
                beklenen_talep_payi[(ted_id, u)] += pay

        butce = round(beklenen_aylik_harcama * rng.uniform(sp.butce_carpani_min, sp.butce_carpani_max), 2)
        meta_rng = random.Random(config.seed * 1009 + idx)
        if seg == KobiSegment.KUCUK:
            wf, wv, wh, wk = 0.58, 0.18, 0.11, 0.09
        elif seg == KobiSegment.BUYUK:
            wf, wv, wh, wk = 0.60, 0.09, 0.13, 0.14
        else:
            wf, wv, wh, wk = 0.62, 0.12, 0.12, 0.10
        wy = 0.04
        wf_j = wf + meta_rng.uniform(-0.04, 0.06)
        wv_j = max(0.02, wv + meta_rng.uniform(-0.03, 0.04))
        wh_j = max(0.02, wh + meta_rng.uniform(-0.03, 0.04))
        wk_j = max(0.02, wk + meta_rng.uniform(-0.03, 0.04))
        w_tot = wf_j + wv_j + wh_j + wk_j + wy
        wf_n = max(0.50, wf_j / w_tot)
        kalan_w = 1.0 - wf_n
        alt_sum = wv_j + wh_j + wk_j + wy
        wv_n = round(kalan_w * (wv_j / alt_sum), 4)
        wh_n = round(kalan_w * (wh_j / alt_sum), 4)
        wk_n = round(kalan_w * (wk_j / alt_sum), 4)
        wy_n = round(kalan_w * (wy / alt_sum), 4)
        wf_n = round(1.0 - (wv_n + wh_n + wk_n + wy_n), 4)
        kobiler.append(
            DynamicKobi(
                kobi_id=f"KOBI-{idx:03d}",
                segment=seg,
                konum=konum,
                aylik_butce_tl=butce,
                kalan_aylik_butce_tl=butce,
                sistemde_mi=kobi_sistem_bayraklari[idx - 1],
                kalemler=kalemler,
                w_fiyat=wf_n,
                w_vade=wv_n,
                w_hiz=wh_n,
                w_kalite=wk_n,
                w_yuk=wy_n,
            )
        )

    # Tedarikçileri taşıdığı ürün portföyü, ticari koşullar ve bölgesel beklenen talebe göre oluştur
    tedarikciler: dict[str, DynamicTedarikci] = {}
    for ted, konum, radius, vade_gun, teslimat_gun, gecikme_p, fire_p, moq in ted_bilgileri:
        urun_durumlari: dict[str, TedarikciUrunDurumu] = {}
        for u in sorted(ted_urunleri[ted]):
            maliyet = round(
                urun_baz_maliyet[u] * rng.uniform(config.tedarikci_maliyet_sapma_min, config.tedarikci_maliyet_sapma_max),
                2,
            )
            marj = round(rng.uniform(config.hedef_kar_marji_min, config.hedef_kar_marji_max), 4)
            fiyat = round(maliyet * (1.0 + marj), 2)
            beklenen_gunluk = beklenen_talep_payi.get((ted, u), 25.0)
            kapasite = max(
                config.min_gunluk_kapasite,
                round(beklenen_gunluk * rng.uniform(config.kapasite_talep_carpani_min, config.kapasite_talep_carpani_max), 1),
            )
            max_stok = round(kapasite * config.max_stok_gun_sayisi, 1)
            baslangic_stok = round(
                kapasite * rng.uniform(config.baslangic_stok_gun_min, config.baslangic_stok_gun_max),
                1,
            )
            urun_durumlari[u] = TedarikciUrunDurumu(
                tedarikci=ted,
                urun=u,
                birim_maliyet=maliyet,
                baslangic_fiyat=fiyat,
                hedef_kar_marji=marj,
                guncel_fiyat=fiyat,
                son_guncelleme_fiyati=fiyat,
                gunluk_kapasite=kapasite,
                mevcut_stok=baslangic_stok,
                max_stok=max_stok,
                sozlesme_periyodu=config.sozlesme_periyodu,
                maliyet_esigi=config.maliyet_esigi,
            )

        tedarikciler[ted] = DynamicTedarikci(
            tedarikci=ted,
            konum=konum,
            service_radius_km=radius,
            urunler=urun_durumlari,
            vade_gun=vade_gun,
            teslimat_suresi_gun=teslimat_gun,
            gecikme_olasiligi=gecikme_p,
            fire_orani=fire_p,
            moq_birim=moq,
        )

    return kobiler, tedarikciler


def _run_dynamic_core(
    config: DynamicConfig,
    kobiler: list[DynamicKobi] | None = None,
    tedarikciler: dict[str, DynamicTedarikci] | None = None,
    record_timeline: bool = False,
    baslangic_fatura_db: dict[tuple[str, str], FaturaKaydi] | None = None,
    _is_twin: bool = False,
    _daily_kobi_totals_out: list[list[list[tuple[float, float]]]] | None = None,
    _only_final_totals: bool = False,
) -> tuple[
    list[GunlukMetrik],
    list[DynamicKobi],
    dict[str, DynamicTedarikci],
    DynamicSimulasyonOzeti,
    dict[str, object] | None,
]:
    """Eşik değerli dinamik arz-talep çekirdek motoru (boş fatura DB, ticari koşullar ve ikiz piyasa)."""
    validate_dynamic_config(config)
    if kobiler is None or tedarikciler is None:
        kobiler, tedarikciler = generate_dynamic_market(config)

    twin_daily: list[list[list[tuple[float, float]]]] = []
    if not _is_twin and config.ikiz_piyasa_aktif and any(k.sistemde_mi for k in kobiler):
        twin_kobiler = copy.deepcopy(kobiler)
        twin_tedarikciler = copy.deepcopy(tedarikciler)
        for tk in twin_kobiler:
            tk.sistemde_mi = False
        _run_dynamic_core(
            config=config,
            kobiler=twin_kobiler,
            tedarikciler=twin_tedarikciler,
            record_timeline=False,
            baslangic_fatura_db=None,
            _is_twin=True,
            _daily_kobi_totals_out=twin_daily,
            _only_final_totals=not record_timeline,
        )

    rng_piyasa = random.Random(config.seed + 101)
    rng_karar = random.Random(config.seed + 202)
    gunluk_drift = (1.0 + config.yillik_enflasyon) ** (1.0 / 365.0) - 1.0

    tum_durumlar = [d for tid in sorted(tedarikciler.keys()) for _, d in sorted(tedarikciler[tid].urunler.items())]
    urun_durumlari_by_u: dict[str, list[TedarikciUrunDurumu]] = defaultdict(list)
    for d in tum_durumlar:
        urun_durumlari_by_u[d.urun].append(d)

    baslangic_ort_fiyat = (
        round(sum(d.baslangic_fiyat for d in tum_durumlar) / len(tum_durumlar), 2)
        if tum_durumlar
        else 0.0
    )
    baslangic_butceler = {k.kobi_id: k.aylik_butce_tl for k in kobiler}

    # Sistem veri tabanı başlangıçta 0 kayıt (testler için opsiyonel başlangıç verilebilir)
    fatura_db: dict[tuple[str, str], FaturaKaydi] = dict(baslangic_fatura_db) if baslangic_fatura_db else {}
    toplam_yuklenen_fatura = 0
    bayat_veri_surpriz_sayisi = 0
    toplam_teslimat_gun_sum = 0
    toplam_teslimat_adedi = 0
    geciken_teslimat_sayisi = 0

    stok_yok_sogutma: dict[tuple[str, str], int] = {}
    stok_yok_sayaci: dict[tuple[str, str], int] = {}
    yonlendirme_gunleri: dict[tuple[str, str], list[int]] = defaultdict(list)
    toplam_teklif_geri_bildirimi = 0
    stok_yok_bildirim_sayisi = 0
    stok_yok_engelleme_sayisi = 0
    karsilastirma_sayac: dict[int, int] = defaultdict(int)

    neural_clf = None
    if config.olasiliksal_secim_aktif:
        from simulation.supplier_classifier import (
            KobiMetadata,
            KobiTercihAgirliklari,
            TedarikciMetadata,
            olasilik_dagilimi_hesapla,
            olasilikla_tekrarsiz_sec,
        )
        if config.neural_model_yolu:
            if config.neural_model_yolu.lower().endswith(".json"):
                from simulation.neural_lite import PureNeuralSupplierClassifier

                neural_clf = PureNeuralSupplierClassifier.yukle(config.neural_model_yolu)
            else:
                from simulation.neural_classifier import NeuralSupplierClassifier

                neural_clf = NeuralSupplierClassifier.yukle(config.neural_model_yolu)

    gunluk_metrikler: list[GunlukMetrik] = []
    kumulatif_tasarruf = 0.0
    prev_ikiz_sis_net = 0.0
    secilen_mesafeler: list[float] = []

    sorted_supplier_ids = sorted(tedarikciler.keys())
    sme_idx_map = {k.kobi_id: idx for idx, k in enumerate(kobiler)}
    kobi_urun_sirasi = [sorted(k.kalemler.keys()) for k in kobiler]
    prev_ted_satis: dict[str, float] = {tid: 0.0 for tid in sorted_supplier_ids}
    all_products_sorted: list[str] = []
    prod_idx_map: dict[str, int] = {}
    sup_idx_map: dict[str, int] = {}
    market_price_series: dict[int, dict[int, list[float]]] = {}
    if record_timeline:
        all_products_sorted = sorted(
            {u for k in kobiler for u in k.kalemler.keys()}
            | {u for t in tedarikciler.values() for u in t.urunler.keys()}
        )
        prod_idx_map = {u: i for i, u in enumerate(all_products_sorted)}
        sup_idx_map = {tid: i for i, tid in enumerate(sorted_supplier_ids)}
        market_price_series = {p_i: {} for p_i in range(len(all_products_sorted))}
        for tid in sorted_supplier_ids:
            s_i = sup_idx_map[tid]
            for u in tedarikciler[tid].urunler.keys():
                market_price_series[prod_idx_map[u]][s_i] = []

    # Statik coğrafi menzil, MOQ uyumluluğu ve efektif maliyet çarpanları önbelleği
    gunluk_fin = (1.0 + max(0.0, config.yillik_enflasyon)) ** (1.0 / 365.0) - 1.0
    ted_vade_bolen = {
        tid: (1.0 + gunluk_fin) ** max(0, t_obj.vade_gun)
        for tid, t_obj in tedarikciler.items()
    }
    ted_fire_bolen = {
        tid: max(0.85, 1.0 - t_obj.fire_orani)
        for tid, t_obj in tedarikciler.items()
    }
    ted_gecikme_carpan = {
        tid: 1.0 + 0.08 * t_obj.gecikme_olasiligi
        for tid, t_obj in tedarikciler.items()
    }
    k1_miktar = config.kademe_1_miktar
    k1_carpan = 1.0 - config.kademe_1_iskonto
    k2_miktar = config.kademe_2_miktar
    k2_carpan = 1.0 - config.kademe_2_iskonto

    def _kademeli_hizli(baz: float, mik: float) -> float:
        if mik >= k2_miktar:
            return round(baz * k2_carpan, 4)
        if mik >= k1_miktar:
            return round(baz * k1_carpan, 4)
        return round(baz, 4)

    def _efektif_hizli(nominal: float, tid: str, vade_override: int | None = None) -> float:
        vade_b = (
            ted_vade_bolen[tid]
            if vade_override is None or vade_override == tedarikciler[tid].vade_gun
            else (1.0 + gunluk_fin) ** max(0, vade_override)
        )
        return round(((nominal / vade_b) / ted_fire_bolen[tid]) * ted_gecikme_carpan[tid], 4)

    mesafe_cache: dict[tuple[str, str], float] = {}
    uygun_tedarikciler_cache: dict[tuple[str, str], list[tuple[str, DynamicTedarikci, TedarikciUrunDurumu]]] = {}
    for k in kobiler:
        menzil_ici_tedler: list[tuple[str, DynamicTedarikci]] = []
        for tid, t_obj in tedarikciler.items():
            dist = haversine_km(k.konum, t_obj.konum)
            if dist <= t_obj.service_radius_km:
                mesafe_cache[(k.kobi_id, tid)] = dist
                menzil_ici_tedler.append((tid, t_obj))
        for u, kalem in k.kalemler.items():
            uygun_tedarikciler_cache[(k.kobi_id, u)] = [
                (tid, t_obj, t_obj.urunler[u])
                for tid, t_obj in menzil_ici_tedler
                if u in t_obj.urunler and t_obj.moq_birim <= kalem.max_stok
            ]

    timeline_days: list[dict[str, object]] = []
    timeline_meta: dict[str, object] | None = None

    if record_timeline:
        all_products = sorted({u for k in kobiler for u in k.kalemler.keys()} | {u for t in tedarikciler.values() for u in t.urunler.keys()})
        timeline_meta = {
            "config": dynamic_config_to_dict(config),
            "products": all_products,
            "suppliers": [
                {
                    "id": tid,
                    "city": tedarikciler[tid].konum.sehir,
                    "lat": tedarikciler[tid].konum.lat,
                    "lon": tedarikciler[tid].konum.lon,
                    "radius_km": tedarikciler[tid].service_radius_km,
                    "vade_gun": tedarikciler[tid].vade_gun,
                    "teslimat_suresi_gun": tedarikciler[tid].teslimat_suresi_gun,
                    "gecikme_olasiligi": tedarikciler[tid].gecikme_olasiligi,
                    "fire_orani": tedarikciler[tid].fire_orani,
                    "moq_birim": tedarikciler[tid].moq_birim,
                    "product_count": len(tedarikciler[tid].urunler),
                    "products": sorted(tedarikciler[tid].urunler.keys()),
                }
                for tid in sorted_supplier_ids
            ],
            "smes": [
                {
                    "id": k.kobi_id,
                    "segment": k.segment.value,
                    "city": k.konum.sehir,
                    "lat": k.konum.lat,
                    "lon": k.konum.lon,
                    "in_system": k.sistemde_mi,
                    "budget": k.aylik_butce_tl,
                    "initial_edges": {u: kalem.mevcut_tedarikci for u, kalem in k.kalemler.items()},
                }
                for k in kobiler
            ],
        }

    periyot_baz = max(1, config.dis_kobi_arama_periyodu_gun)
    min_manuel_aralik = max(1, round(periyot_baz * 0.70))
    max_manuel_aralik = max(min_manuel_aralik, round(periyot_baz * 1.30))

    def _manuel_piyasa_ara(
        kobi: DynamicKobi,
        kalem: KobiUrunStoku,
        u: str,
        istenen: float,
        mevcut_efektif: float,
        gun: int,
    ) -> str | None:
        """Dar ve rastgele aralıklı manuel teklif toplaması (sistem dışı ve DB körlüğü yedeği)."""
        kalem.son_manuel_arama_gunu = gun
        kalem.manuel_arama_araligi_gun = rng_karar.randint(min_manuel_aralik, max_manuel_aralik)
        aday_havuzu = [
            ted_id
            for ted_id, _, dur in uygun_tedarikciler_cache[(kobi.kobi_id, u)]
            if ted_id != kalem.mevcut_tedarikci and dur.mevcut_stok > 0
        ]
        soru_adedi = min(max(0, config.dis_kobi_manuel_teklif_sayisi), len(aday_havuzu))
        sorulanlar = rng_karar.sample(aday_havuzu, soru_adedi) if soru_adedi > 0 else []

        manuel_tavan = mevcut_efektif * (1.0 - config.dis_kobi_gecis_esigi)
        uygun_tam: list[tuple[str, float]] = []
        uygun_kismi: list[tuple[str, float]] = []
        for tid in sorulanlar:
            t_obj = tedarikciler[tid]
            durum = t_obj.urunler[u]
            hedef_m = min(kalem.max_stok, max(istenen, t_obj.moq_birim))
            teklif_kademeli = _kademeli_hizli(durum.guncel_fiyat, hedef_m)
            teklif_efektif = _efektif_hizli(teklif_kademeli, tid)
            if teklif_efektif <= manuel_tavan:
                if durum.mevcut_stok >= hedef_m:
                    uygun_tam.append((tid, teklif_efektif))
                else:
                    uygun_kismi.append((tid, teklif_efektif))

        aday_secim = uygun_tam or uygun_kismi
        return min(aday_secim, key=lambda item: item[1])[0] if aday_secim else None

    for gun in range(1, config.gun_sayisi + 1):
        day_edge_updates: list[list[object]] = []

        # 0. Yoldaki siparişlerin teslimatı
        for k in kobiler:
            for kalem in k.kalemler.values():
                if not kalem.yoldaki_siparisler:
                    continue
                kalan_yol: list[YoldakiSiparis] = []
                for sip in kalem.yoldaki_siparisler:
                    if sip.teslim_gunu <= gun:
                        kalem.mevcut_stok = round(kalem.mevcut_stok + sip.saglam_miktar, 2)
                    else:
                        kalan_yol.append(sip)
                kalem.yoldaki_siparisler = kalan_yol

        if gun == 1 or (gun - 1) % config.butce_yenileme_periyodu_gun == 0:
            if config.butce_enflasyon_endeksleme_aktif and baslangic_ort_fiyat > 0.0 and tum_durumlar:
                guncel_ort_fiyat = sum(d.guncel_fiyat for d in tum_durumlar) / len(tum_durumlar)
                fiyat_endeksi = max(0.5, guncel_ort_fiyat / baslangic_ort_fiyat)
                butce_carpan = fiyat_endeksi ** config.butce_enflasyon_uyum_orani
                for k in kobiler:
                    yeni_butce = round(baslangic_butceler[k.kobi_id] * butce_carpan, 2)
                    k.aylik_butce_tl = yeni_butce
                    k.kalan_aylik_butce_tl = yeni_butce
            else:
                for k in kobiler:
                    k.kalan_aylik_butce_tl = k.aylik_butce_tl

        # 1. Ortak makro + ürün bazlı maliyet şoku, ortalamaya dönüş ve dinamik üretim kısma
        makro_sok = rng_piyasa.gauss(0.0, config.gunluk_maliyet_volatilitesi)
        w_ortak = config.ortak_makro_sok_payi
        w_ozel = max(0.0, 1.0 - w_ortak)
        stok_span = max(0.1, config.dinamik_uretim_ust_stok_gun - config.dinamik_uretim_alt_stok_gun)
        for u in sorted(urun_durumlari_by_u.keys()):
            ds_u = urun_durumlari_by_u[u]
            urun_sok = rng_piyasa.gauss(0.0, config.gunluk_maliyet_volatilitesi)
            ort_maliyet_u = sum(d.birim_maliyet for d in ds_u) / len(ds_u)
            ortak_bilesen = 0.6 * makro_sok + 0.8 * urun_sok
            apply_mr = (
                config.maliyet_ortalamaya_donus_hizi > 0.0
                and config.gunluk_maliyet_volatilitesi > 0.0
                and len(ds_u) > 1
            )
            for d in ds_u:
                ozel_bilesen = rng_piyasa.gauss(0.0, config.gunluk_maliyet_volatilitesi)
                rastgele_sok = math.sqrt(w_ortak) * ortak_bilesen + math.sqrt(w_ozel) * ozel_bilesen
                donus_etkisi = (
                    config.maliyet_ortalamaya_donus_hizi * ((ort_maliyet_u - d.birim_maliyet) / max(1.0, d.birim_maliyet))
                    if apply_mr
                    else 0.0
                )
                sok = max(
                    config.gunluk_sok_min,
                    min(config.gunluk_sok_max, gunluk_drift + rastgele_sok + donus_etkisi),
                )
                d.birim_maliyet = max(1.0, round(d.birim_maliyet * (1.0 + sok), 4))

                stok_gun = d.mevcut_stok / max(1.0, d.gunluk_kapasite)
                if stok_gun <= config.dinamik_uretim_alt_stok_gun:
                    uretim_orani = 1.0
                elif stok_gun >= config.dinamik_uretim_ust_stok_gun:
                    uretim_orani = 0.0
                else:
                    uretim_orani = (config.dinamik_uretim_ust_stok_gun - stok_gun) / stok_span
                d.mevcut_stok = round(min(d.max_stok, d.mevcut_stok + d.gunluk_kapasite * uretim_orani), 2)

        gun_talep: dict[tuple[str, str], float] = defaultdict(float)
        gun_karsilanan = 0.0
        gun_karsilanamayan = 0.0
        gun_stockout_olay = 0
        gun_tasarruf = 0.0

        # Sabit sırada dışsal günlük tüketim çarpanları (ikiz piyasa ile birebir aynı talep için)
        gun_tuketim_carpanlari: dict[tuple[str, str], float] = {}
        tuketim_min = config.gunluk_tuketim_dalgalanma_min
        tuketim_max = config.gunluk_tuketim_dalgalanma_max
        for idx_k, k in enumerate(kobiler):
            kid = k.kobi_id
            for u in kobi_urun_sirasi[idx_k]:
                gun_tuketim_carpanlari[(kid, u)] = rng_piyasa.uniform(tuketim_min, tuketim_max)

        kobi_sirasi = list(kobiler)
        rng_karar.shuffle(kobi_sirasi)

        for kobi in kobi_sirasi:
            for u, kalem in kobi.kalemler.items():
                tuketim = kalem.gunluk_tuketim * gun_tuketim_carpanlari[(kobi.kobi_id, u)]
                kalem.mevcut_stok = max(0.0, round(kalem.mevcut_stok - tuketim, 2))

                # Yoldaki stok dahil envanter pozisyonu kontrolü (çift siparişi önler)
                stok_pozisyonu = (
                    kalem.mevcut_stok + kalem.yoldaki_toplam_miktar
                    if kalem.yoldaki_siparisler
                    else kalem.mevcut_stok
                )
                if stok_pozisyonu > kalem.yeniden_siparis_esigi:
                    continue

                istenen = max(1.0, round(kalem.max_stok - stok_pozisyonu, 1))
                kobi.siparis_sayisi += 1

                mevcut_ted_obj = tedarikciler.get(kalem.mevcut_tedarikci)
                if mevcut_ted_obj is None or u not in mevcut_ted_obj.urunler:
                    continue
                mevcut_durum = mevcut_ted_obj.urunler[u]
                mevcut_baz_fiyat = mevcut_durum.guncel_fiyat
                mevcut_kademeli = _kademeli_hizli(mevcut_baz_fiyat, istenen)
                mevcut_efektif = _efektif_hizli(mevcut_kademeli, kalem.mevcut_tedarikci)

                secilen_ted = kalem.mevcut_tedarikci
                gecis_yapildi = False
                manuel_gecis = False

                aktif_periyot = (
                    kalem.manuel_arama_araligi_gun
                    if kalem.manuel_arama_araligi_gun > 0
                    else config.dis_kobi_arama_periyodu_gun
                )
                periyot_geldi = (gun - kalem.son_manuel_arama_gunu) >= aktif_periyot
                zam_tepkisi = (
                    kalem.son_alis_fiyati > 0.0
                    and (mevcut_kademeli - kalem.son_alis_fiyati) / kalem.son_alis_fiyati
                    >= config.dis_kobi_zam_tepkisi_orani
                )

                if kobi.sistemde_mi:
                    sadakat_doldu = (gun - kalem.son_gecis_gunu) >= config.tedarikci_sadakat_gun
                    mevcut_stok_yeterli = mevcut_durum.mevcut_stok >= istenen
                    aday_cache = uygun_tedarikciler_cache[(kobi.kobi_id, u)]

                    if sadakat_doldu or not mevcut_stok_yeterli:
                        # Sistem SADECE Fatura Veri Tabanındaki taze kayıtları görür (Tanrı Gözü YOK)
                        esik_tavan = mevcut_efektif * (1.0 - config.min_gecis_tasarruf_orani)
                        db_adaylar: list[str] = []
                        db_meta_adaylar: list[tuple[str, DynamicTedarikci, FaturaKaydi, float]] = []
                        kesif_havuzu: list[str] = []

                        for ted_id, t_obj, _ in aday_cache:
                            if ted_id == kalem.mevcut_tedarikci:
                                continue
                            if config.teklif_geri_bildirimi_aktif and gun < stok_yok_sogutma.get((ted_id, u), 0):
                                stok_yok_engelleme_sayisi += 1
                                continue
                            kayit = fatura_db.get((ted_id, u))
                            if kayit is not None and (gun - kayit.gun) <= config.fatura_gecerlilik_gun:
                                hedef_m = min(kalem.max_stok, max(istenen, t_obj.moq_birim))
                                db_kademeli = _kademeli_hizli(kayit.birim_fiyat, hedef_m)
                                db_efektif = _efektif_hizli(db_kademeli, ted_id, kayit.vade_gun)
                                if db_efektif <= esik_tavan:
                                    db_adaylar.append(ted_id)
                                    if config.olasiliksal_secim_aktif:
                                        db_meta_adaylar.append((ted_id, t_obj, kayit, db_efektif))
                            elif config.kesif_slot_aktif:
                                kesif_havuzu.append(ted_id)

                        def _sec_db_adaylar(kota: int) -> list[str]:
                            if kota <= 0 or not db_adaylar:
                                return []
                            if len(db_adaylar) <= kota:
                                return list(db_adaylar)
                            if not config.olasiliksal_secim_aktif:
                                return rng_karar.sample(db_adaylar, kota)
                            not_parcalari: list[str] = []
                            if kobi.w_fiyat >= 0.64:
                                not_parcalari.append("en dusuk fiyat oncelikli")
                            if kobi.w_vade >= 0.16:
                                not_parcalari.append("vade ve nakit oncelikli")
                            if kobi.w_hiz >= 0.14:
                                not_parcalari.append("acil teslimat hiz oncelikli")
                            if kobi.w_kalite >= 0.14:
                                not_parcalari.append("kalite ve dusuk fire oncelikli")
                            kobi_meta = KobiMetadata(
                                kobi_id=kobi.kobi_id,
                                segment=kobi.segment.value,
                                sehir=kobi.konum.sehir,
                                urun=u,
                                istenen_miktar=istenen,
                                max_stok=kalem.max_stok,
                                kalan_butce_tl=kobi.kalan_aylik_butce_tl,
                                mevcut_efektif_fiyat=mevcut_efektif,
                                oncelik_notu=", ".join(not_parcalari),
                                yillik_enflasyon=config.yillik_enflasyon,
                            )
                            aday_metalar = []
                            for m_tid, m_tobj, m_kayit, m_ef in db_meta_adaylar:
                                yon_list = [g for g in yonlendirme_gunleri.get((m_tid, u), []) if gun - g < 7]
                                yonlendirme_gunleri[(m_tid, u)] = yon_list
                                aday_metalar.append(
                                    TedarikciMetadata(
                                        tedarikci_id=m_tid,
                                        sehir=m_tobj.konum.sehir,
                                        mesafe_km=mesafe_cache.get((kobi.kobi_id, m_tid), 0.0),
                                        servis_yaricapi_km=m_tobj.service_radius_km,
                                        efektif_fiyat=m_ef,
                                        fatura_yasi_gun=gun - m_kayit.gun,
                                        vade_gun=m_kayit.vade_gun,
                                        teslimat_suresi_gun=m_tobj.teslimat_suresi_gun,
                                        gecikme_olasiligi=m_tobj.gecikme_olasiligi,
                                        fire_orani=m_tobj.fire_orani,
                                        moq_birim=m_tobj.moq_birim,
                                        son_stok_yok_sayisi=stok_yok_sayaci.get((m_tid, u), 0),
                                        son_7g_yonlendirme=len(yon_list),
                                    )
                                )
                            if neural_clf is not None:
                                return neural_clf.olasilikla_sec_hizli(kobi_meta, aday_metalar, kota, rng_karar)
                            agirlik = KobiTercihAgirliklari(
                                fiyat=kobi.w_fiyat,
                                vade=kobi.w_vade,
                                hiz=kobi.w_hiz,
                                kalite=kobi.w_kalite,
                                yuk_denge=kobi.w_yuk,
                                kaynak="kobi_profil",
                            )
                            dagilim = olasilik_dagilimi_hesapla(
                                kobi_meta, aday_metalar, agirlik, sicaklik=config.olasilik_sicaklik_T
                            )
                            return olasilikla_tekrarsiz_sec(
                                [(str(d["tedarikci_id"]), float(d["olasilik"])) for d in dagilim],
                                kota,
                                rng_karar,
                            )

                        listelenen: list[str] = []
                        db_aday_set = set(db_adaylar)
                        if config.kesif_slot_aktif and kesif_havuzu:
                            kesif_adedi = min(config.kesif_slot_sayisi, len(kesif_havuzu))
                            if db_adaylar:
                                db_kota = max(0, config.sistem_liste_max_tedarikci - kesif_adedi)
                                listelenen = _sec_db_adaylar(db_kota)
                                if kesif_adedi == 1:
                                    listelenen.append(rng_karar.choice(kesif_havuzu))
                                else:
                                    listelenen.extend(rng_karar.sample(kesif_havuzu, kesif_adedi))
                            elif rng_karar.random() < config.kesif_bos_db_olasiligi:
                                if kesif_adedi == 1:
                                    listelenen = [rng_karar.choice(kesif_havuzu)]
                                else:
                                    listelenen = rng_karar.sample(kesif_havuzu, kesif_adedi)
                        elif db_adaylar:
                            listelenen = _sec_db_adaylar(config.sistem_liste_max_tedarikci)

                        if listelenen:
                            ust_limit = min(config.sistem_kobi_karsilastirma_sayisi, len(listelenen))
                            if config.karsilastirma_dagilimi_aktif:
                                k_sayisi = ornekle_karsilastirma_sayisi(
                                    rng_karar,
                                    ust_limit,
                                    config.karsilastirma_ort,
                                    config.karsilastirma_std,
                                )
                            else:
                                k_sayisi = ust_limit
                            karsilastirma_sayac[k_sayisi] += 1
                            karsilastirilanlar = rng_karar.sample(listelenen, k_sayisi)

                            # KOBİ seçtiği tedarikçileri arayıp CANLI fiyat & stok teklifi alır
                            canli_tam: list[tuple[str, float]] = []
                            canli_kismi: list[tuple[str, float]] = []
                            canli_gorulen_tedler: list[str] = []
                            for tid in karsilastirilanlar:
                                t_obj = tedarikciler[tid]
                                durum = t_obj.urunler[u]
                                if durum.mevcut_stok <= 0:
                                    if config.teklif_geri_bildirimi_aktif:
                                        stok_yok_sogutma[(tid, u)] = gun + config.stok_yok_sogutma_gun
                                        stok_yok_bildirim_sayisi += 1
                                    stok_yok_sayaci[(tid, u)] = stok_yok_sayaci.get((tid, u), 0) + 1
                                    continue
                                stok_yok_sayaci.pop((tid, u), None)
                                if config.teklif_geri_bildirimi_aktif:
                                    fatura_db[(tid, u)] = FaturaKaydi(
                                        tedarikci=tid,
                                        urun=u,
                                        birim_fiyat=durum.guncel_fiyat,
                                        vade_gun=t_obj.vade_gun,
                                        gun=gun,
                                    )
                                    canli_gorulen_tedler.append(tid)
                                hedef_m = min(kalem.max_stok, max(istenen, t_obj.moq_birim))
                                canli_kademeli = _kademeli_hizli(durum.guncel_fiyat, hedef_m)
                                canli_efektif = _efektif_hizli(canli_kademeli, tid)
                                if canli_efektif <= esik_tavan:
                                    if durum.mevcut_stok >= hedef_m:
                                        canli_tam.append((tid, canli_efektif))
                                    else:
                                        canli_kismi.append((tid, canli_efektif))

                            canli_havuz = canli_tam or canli_kismi
                            if canli_havuz:
                                secilen_ted = min(canli_havuz, key=lambda item: item[1])[0]
                                gecis_yapildi = True
                            elif any(tid in db_aday_set for tid in karsilastirilanlar):
                                bayat_veri_surpriz_sayisi += 1

                            if config.teklif_geri_bildirimi_aktif and canli_gorulen_tedler:
                                toplam_teklif_geri_bildirimi += sum(
                                    1 for tid in canli_gorulen_tedler if not (gecis_yapildi and tid == secilen_ted)
                                )

                        if not gecis_yapildi and mevcut_durum.mevcut_stok <= 0:
                            yedek_acil = [
                                ted_id
                                for ted_id, _, dur in aday_cache
                                if ted_id != kalem.mevcut_tedarikci and dur.mevcut_stok > 0
                            ]
                            if yedek_acil:
                                k_acil = min(config.sistem_kobi_karsilastirma_sayisi, len(yedek_acil))
                                acil_secilen = rng_karar.sample(yedek_acil, k_acil)
                                acil_tam: list[tuple[str, float]] = []
                                acil_kismi: list[tuple[str, float]] = []
                                for tid in acil_secilen:
                                    t_obj = tedarikciler[tid]
                                    durum = t_obj.urunler[u]
                                    hedef_m = min(kalem.max_stok, max(istenen, t_obj.moq_birim))
                                    a_kademeli = _kademeli_hizli(durum.guncel_fiyat, hedef_m)
                                    a_efektif = _efektif_hizli(a_kademeli, tid)
                                    if durum.mevcut_stok >= hedef_m:
                                        acil_tam.append((tid, a_efektif))
                                    else:
                                        acil_kismi.append((tid, a_efektif))
                                acil_havuz = acil_tam or acil_kismi
                                if acil_havuz:
                                    secilen_ted = min(acil_havuz, key=lambda item: item[1])[0]

                    if not gecis_yapildi and mevcut_durum.mevcut_stok > 0 and sadakat_doldu and (periyot_geldi or zam_tepkisi):
                        bulunan = _manuel_piyasa_ara(kobi, kalem, u, istenen, mevcut_efektif, gun)
                        if bulunan is not None:
                            secilen_ted = bulunan
                            manuel_gecis = True
                else:
                    # Sistem dışı KOBİ: yavaş, dar ve rastgele aralıklı manuel piyasa araması
                    if mevcut_durum.mevcut_stok > 0 and (periyot_geldi or zam_tepkisi):
                        bulunan = _manuel_piyasa_ara(kobi, kalem, u, istenen, mevcut_efektif, gun)
                        if bulunan is not None:
                            secilen_ted = bulunan
                            manuel_gecis = True
                    elif mevcut_durum.mevcut_stok <= 0:
                        kor_yedek = [
                            ted_id
                            for ted_id, _, dur in uygun_tedarikciler_cache[(kobi.kobi_id, u)]
                            if ted_id != kalem.mevcut_tedarikci and dur.mevcut_stok > 0
                        ]
                        if kor_yedek:
                            secilen_ted = rng_karar.choice(kor_yedek)

                secilen_t_obj = tedarikciler[secilen_ted]
                secilen_durum = secilen_t_obj.urunler[u]
                hedef_miktar = min(kalem.max_stok, max(istenen, secilen_t_obj.moq_birim))
                on_fiyat = _kademeli_hizli(secilen_durum.guncel_fiyat, hedef_miktar)

                if gecis_yapildi:
                    secilen_mesafeler.append(
                        mesafe_cache.get((kobi.kobi_id, secilen_ted))
                        or haversine_km(kobi.konum, secilen_t_obj.konum)
                    )

                max_butce_miktar = math.floor(kobi.kalan_aylik_butce_tl / max(0.01, on_fiyat))
                if max_butce_miktar < hedef_miktar:
                    kobi.butce_sikismasi_sayisi += 1
                    butce_sinirli_hedef = max(0.0, float(max_butce_miktar))
                    while butce_sinirli_hedef > 0.0:
                        gercek_birim = hesapla_kademeli_fiyat(secilen_durum.guncel_fiyat, butce_sinirli_hedef, config)
                        if butce_sinirli_hedef * gercek_birim <= kobi.kalan_aylik_butce_tl + 1e-6:
                            break
                        butce_sinirli_hedef = float(math.floor(kobi.kalan_aylik_butce_tl / max(0.01, gercek_birim)))
                else:
                    butce_sinirli_hedef = hedef_miktar

                if butce_sinirli_hedef <= 0.0:
                    continue

                gun_talep[(secilen_ted, u)] += butce_sinirli_hedef

                alinan = min(butce_sinirli_hedef, secilen_durum.mevcut_stok)
                karsilanamayan = round(butce_sinirli_hedef - alinan, 2)

                if karsilanamayan > 0:
                    secilen_durum.karsilanamayan_talep_miktari = round(
                        secilen_durum.karsilanamayan_talep_miktari + karsilanamayan, 2
                    )
                    secilen_durum.stockout_olay_sayisi += 1
                    kobi.stockout_etkilenme_sayisi += 1
                    gun_karsilanamayan += karsilanamayan
                    gun_stockout_olay += 1

                if alinan <= 0:
                    continue

                alim_fiyati = hesapla_kademeli_fiyat(secilen_durum.guncel_fiyat, alinan, config)
                if alinan * alim_fiyati > kobi.kalan_aylik_butce_tl + 1e-6:
                    alinan = float(math.floor(kobi.kalan_aylik_butce_tl / max(0.01, alim_fiyati)))
                    if alinan > 0:
                        alim_fiyati = hesapla_kademeli_fiyat(secilen_durum.guncel_fiyat, alinan, config)
                        if alinan * alim_fiyati > kobi.kalan_aylik_butce_tl + 1e-6:
                            alinan = float(math.floor(kobi.kalan_aylik_butce_tl / max(0.01, secilen_durum.guncel_fiyat)))
                            alim_fiyati = hesapla_kademeli_fiyat(secilen_durum.guncel_fiyat, alinan, config) if alinan > 0 else alim_fiyati
                    if alinan <= 0:
                        continue
                efektif_birim = hesapla_efektif_fiyat(
                    alim_fiyati,
                    secilen_t_obj.vade_gun,
                    config.yillik_enflasyon,
                    secilen_t_obj.fire_orani,
                    secilen_t_obj.gecikme_olasiligi,
                )

                secilen_durum.mevcut_stok = round(secilen_durum.mevcut_stok - alinan, 2)
                secilen_durum.toplam_satilan_miktar = round(
                    secilen_durum.toplam_satilan_miktar + alinan, 2
                )
                gun_karsilanan += alinan

                gercek_tutar = round(alinan * alim_fiyati, 2)
                efektif_tutar = round(alinan * efektif_birim, 2)
                referans_tutar = round(alinan * mevcut_kademeli, 2)
                gecis_tasarrufu_var = gecis_yapildi or manuel_gecis
                tasarruf = max(0.0, round(referans_tutar - gercek_tutar, 2)) if gecis_tasarrufu_var else 0.0

                kobi.kalan_aylik_butce_tl = max(0.0, round(kobi.kalan_aylik_butce_tl - gercek_tutar, 2))
                kobi.toplam_gercek_harcama_tl = round(kobi.toplam_gercek_harcama_tl + gercek_tutar, 2)
                kobi.toplam_efektif_harcama_tl = round(kobi.toplam_efektif_harcama_tl + efektif_tutar, 2)
                kobi.toplam_mevcut_tedarikci_maliyeti_tl = round(
                    kobi.toplam_mevcut_tedarikci_maliyeti_tl + (referans_tutar if gecis_tasarrufu_var else gercek_tutar),
                    2,
                )
                kobi.toplam_tasarruf_tl = round(kobi.toplam_tasarruf_tl + tasarruf, 2)
                kobi.toplam_alinan_miktar = round(kobi.toplam_alinan_miktar + alinan, 2)
                kalem.toplam_efektif_harcama_tl = round(kalem.toplam_efektif_harcama_tl + efektif_tutar, 2)
                kalem.toplam_alinan_miktar = round(kalem.toplam_alinan_miktar + alinan, 2)
                gun_tasarruf = round(gun_tasarruf + tasarruf, 2)

                # Teslimat süresi, gecikme ve fire sonrası depoya giriş planlaması
                gecikti = rng_karar.random() < secilen_t_obj.gecikme_olasiligi
                ek_gecikme = rng_karar.randint(1, 3) if gecikti else 0
                teslim_suresi = secilen_t_obj.teslimat_suresi_gun + ek_gecikme
                saglam_miktar = round(alinan * (1.0 - secilen_t_obj.fire_orani), 2)
                toplam_teslimat_gun_sum += teslim_suresi
                toplam_teslimat_adedi += 1
                if gecikti:
                    geciken_teslimat_sayisi += 1

                if teslim_suresi == 0:
                    kalem.mevcut_stok = round(kalem.mevcut_stok + saglam_miktar, 2)
                else:
                    kalem.yoldaki_siparisler.append(
                        YoldakiSiparis(
                            teslim_gunu=gun + teslim_suresi,
                            saglam_miktar=saglam_miktar,
                            tedarikci=secilen_ted,
                            gecikti_mi=gecikti,
                        )
                    )

                kalem.son_alis_fiyati = alim_fiyati
                if gecis_yapildi:
                    kalem.mevcut_tedarikci = secilen_ted
                    kalem.son_gecis_gunu = gun
                    kobi.oneri_ile_gecis_sayisi += 1
                    if config.olasiliksal_secim_aktif:
                        yonlendirme_gunleri[(secilen_ted, u)].append(gun)
                    if record_timeline:
                        day_edge_updates.append([sme_idx_map[kobi.kobi_id], u, secilen_ted, "sys"])
                elif manuel_gecis:
                    kalem.mevcut_tedarikci = secilen_ted
                    kalem.son_gecis_gunu = gun
                    kobi.manuel_gecis_sayisi += 1
                    if record_timeline:
                        day_edge_updates.append([sme_idx_map[kobi.kobi_id], u, secilen_ted, "manual"])

                # Sistem içi KOBİ alımı tamamladığında faturayı veri tabanına yükler
                if kobi.sistemde_mi:
                    fatura_db[(secilen_ted, u)] = FaturaKaydi(
                        tedarikci=secilen_ted,
                        urun=u,
                        birim_fiyat=secilen_durum.guncel_fiyat,
                        vade_gun=secilen_t_obj.vade_gun,
                        gun=gun,
                    )
                    toplam_yuklenen_fatura += 1

        # 5. 7 Günlük Hareketli Ortalama Talep + Rakip Fiyatına Uyum + Çift Tetikleyici
        gun_periyodik = 0
        gun_esik = 0
        doluluk_toplam = 0.0
        pencere = max(1, config.talep_penceresi_gun)
        urun_ort_fiyat = {
            u: sum(d.guncel_fiyat for d in ds_u) / max(1, len(ds_u))
            for u, ds_u in urun_durumlari_by_u.items()
        }

        for d in tum_durumlar:
            doluluk_toplam += (d.mevcut_stok / max(1.0, d.max_stok)) * 100.0
            bugun_talep = gun_talep.get((d.tedarikci, d.urun), 0.0)
            d.son_talep_gecmisi.append(bugun_talep)
            if len(d.son_talep_gecmisi) > pencere:
                d.son_talep_gecmisi = d.son_talep_gecmisi[-pencere:]

            eksik_gun = max(0, pencere - len(d.son_talep_gecmisi))
            ort_talep = (sum(d.son_talep_gecmisi) + eksik_gun * d.gunluk_kapasite) / pencere
            arz_talep_orani = ort_talep / max(1.0, d.gunluk_kapasite)
            guvenli_oran = max(config.arz_talep_orani_min, min(config.arz_talep_orani_max, arz_talep_orani))
            talep_carpani = guvenli_oran ** config.arz_talep_esneklik_ussu

            maliyet_fiyat = d.birim_maliyet * (1.0 + d.hedef_kar_marji) * talep_carpani
            rekabetci_fiyat = (
                (1.0 - config.rekabet_uyum_hizi) * maliyet_fiyat
                + config.rekabet_uyum_hizi * urun_ort_fiyat.get(d.urun, maliyet_fiyat)
            )
            taban_fiyat = d.birim_maliyet * (1.0 + config.min_kar_marji)
            beklenen_fiyat = max(taban_fiyat, rekabetci_fiyat)
            sapma = abs(beklenen_fiyat - d.son_guncelleme_fiyati) / max(0.01, d.son_guncelleme_fiyati)

            periyodik_tetik = (gun % d.sozlesme_periyodu == 0)
            esik_tetik = (sapma >= d.maliyet_esigi)

            if periyodik_tetik or esik_tetik:
                d.guncel_fiyat = round(beklenen_fiyat, 2)
                d.son_guncelleme_fiyati = d.guncel_fiyat
                if periyodik_tetik:
                    d.periyodik_guncelleme_sayisi += 1
                    gun_periyodik += 1
                else:
                    d.esik_guncelleme_sayisi += 1
                    gun_esik += 1

        kumulatif_tasarruf = round(kumulatif_tasarruf + gun_tasarruf, 2)
        n_durum = max(1, len(tum_durumlar))
        ort_maliyet = round(sum(d.birim_maliyet for d in tum_durumlar) / n_durum, 2)
        ort_fiyat = round(sum(d.guncel_fiyat for d in tum_durumlar) / n_durum, 2)
        ort_doluluk = round(doluluk_toplam / n_durum, 2)

        taze_kayit_sayisi = sum(
            1 for rec in fatura_db.values() if (gun - rec.gun) <= config.fatura_gecerlilik_gun
        )
        db_kapsama_pct = round((taze_kayit_sayisi / n_durum) * 100.0, 1) if tum_durumlar else 0.0

        gunluk_metrikler.append(
            GunlukMetrik(
                gun=gun,
                ortalama_maliyet_tl=ort_maliyet,
                ortalama_fiyat_tl=ort_fiyat,
                fiyat_guncelleme_sayisi=gun_periyodik + gun_esik,
                periyodik_guncelleme=gun_periyodik,
                esik_guncelleme=gun_esik,
                toplam_talep_miktari=round(gun_karsilanan + gun_karsilanamayan, 2),
                karsilanan_talep_miktari=round(gun_karsilanan, 2),
                karsilanamayan_talep_miktari=round(gun_karsilanamayan, 2),
                stockout_olay_sayisi=gun_stockout_olay,
                gunluk_tasarruf_tl=gun_tasarruf,
                kumulatif_tasarruf_tl=kumulatif_tasarruf,
                ortalama_tedarikci_stok_doluluk_pct=ort_doluluk,
                db_kapsama_pct=db_kapsama_pct,
                toplam_fatura_sayisi=toplam_yuklenen_fatura,
            )
        )

        if _daily_kobi_totals_out is not None and (not _only_final_totals or gun == config.gun_sayisi):
            _daily_kobi_totals_out.append(
                [
                    [(k.kalemler[u].toplam_efektif_harcama_tl, k.kalemler[u].toplam_alinan_miktar) for u in kobi_urun_sirasi[idx]]
                    for idx, k in enumerate(kobiler)
                ]
            )

        if record_timeline:
            sis_k = [k for k in kobiler if k.sistemde_mi]
            dis_k = [k for k in kobiler if not k.sistemde_mi]
            top_harc = round(sum(k.toplam_gercek_harcama_tl for k in kobiler), 2)
            top_ref = round(sum(k.toplam_mevcut_tedarikci_maliyeti_tl for k in kobiler), 2)
            sis_tas = round(sum(k.toplam_tasarruf_tl for k in sis_k), 2)
            dis_tas = round(sum(k.toplam_tasarruf_tl for k in dis_k), 2)
            sis_ref = sum(k.toplam_mevcut_tedarikci_maliyeti_tl for k in sis_k)
            dis_ref = sum(k.toplam_mevcut_tedarikci_maliyeti_tl for k in dis_k)
            sis_harc = sum(k.toplam_gercek_harcama_tl for k in sis_k)
            dis_harc = sum(k.toplam_gercek_harcama_tl for k in dis_k)
            sis_efek_harc = sum(k.toplam_efektif_harcama_tl for k in sis_k)
            sis_mik = sum(k.toplam_alinan_miktar for k in sis_k)
            dis_mik = sum(k.toplam_alinan_miktar for k in dis_k)
            sis_birim = round(sis_harc / sis_mik, 2) if sis_mik > 0 else 0.0
            sis_efek_birim = round(sis_efek_harc / sis_mik, 2) if sis_mik > 0 else 0.0
            dis_birim = round(dis_harc / dis_mik, 2) if dis_mik > 0 else 0.0
            birim_av = round(((dis_birim - sis_birim) / dis_birim) * 100.0, 2) if dis_birim > 0 and sis_birim > 0 else 0.0
            cum_kars = sum(g.karsilanan_talep_miktari for g in gunluk_metrikler)
            cum_eksik = sum(g.karsilanamayan_talep_miktari for g in gunluk_metrikler)
            cum_talep = cum_kars + cum_eksik
            cum_fill = round((cum_kars / cum_talep) * 100.0, 2) if cum_talep > 0 else 100.0

            # İkiz Piyasa (Karşı-Olgusal: Efektif Vade + Fire + Fiyat Avantajı)
            ikiz_gun_aktif = bool(twin_daily and gun - 1 < len(twin_daily))
            ikiz_sis_esdeger = 0.0
            ikiz_sis_net = 0.0
            ikiz_tum_net = 0.0
            tw_sis_harc = 0.0
            tw_sis_mik = 0.0
            sme_ikiz_list: list[tuple[float, float]] = []
            if ikiz_gun_aktif:
                tw_row = twin_daily[gun - 1]
                for idx, k in enumerate(kobiler):
                    re_h = k.toplam_efektif_harcama_tl
                    esdeger_gider = 0.0
                    for u_idx, u in enumerate(kobi_urun_sirasi[idx]):
                        kal = k.kalemler[u]
                        re_uh = kal.toplam_efektif_harcama_tl
                        re_um = kal.toplam_alinan_miktar
                        tw_uh, tw_um = tw_row[idx][u_idx]
                        esdeger_gider += (tw_uh / tw_um) * re_um if (tw_um > 0.0 and re_um > 0.0) else re_uh
                        if k.sistemde_mi:
                            tw_sis_harc += tw_uh
                            tw_sis_mik += tw_um
                    net_sav = round(esdeger_gider - re_h, 2)
                    net_pct = round((net_sav / esdeger_gider) * 100.0, 2) if esdeger_gider > 0.0 else 0.0
                    sme_ikiz_list.append((net_pct, net_sav))
                    ikiz_tum_net += net_sav
                    if k.sistemde_mi:
                        ikiz_sis_esdeger += esdeger_gider
                        ikiz_sis_net += net_sav
                ikiz_sis_net = round(ikiz_sis_net, 2)
                ikiz_tum_net = round(ikiz_tum_net, 2)
            else:
                sme_ikiz_list = [(0.0, 0.0) for _ in kobiler]

            ikiz_gunluk_net = round(ikiz_sis_net - prev_ikiz_sis_net, 2)
            prev_ikiz_sis_net = ikiz_sis_net
            ikiz_sis_yok_birim = round(tw_sis_harc / tw_sis_mik, 2) if tw_sis_mik > 0 else 0.0
            ikiz_birim_av = (
                round(((ikiz_sis_yok_birim - sis_efek_birim) / ikiz_sis_yok_birim) * 100.0, 2)
                if ikiz_sis_yok_birim > 0 and sis_efek_birim > 0
                else 0.0
            )
            ikiz_sis_oran = round((ikiz_sis_net / ikiz_sis_esdeger) * 100.0, 2) if ikiz_sis_esdeger > 0 else 0.0

            for d in tum_durumlar:
                market_price_series[prod_idx_map[d.urun]][sup_idx_map[d.tedarikci]].append(round(d.guncel_fiyat, 2))
            supplier_rows: list[list[float]] = []
            for tid in sorted_supplier_ids:
                ds_sup = tedarikciler[tid].urunler.values()
                ort_s = round(sum(d.guncel_fiyat for d in ds_sup) / max(1, len(ds_sup)), 2)
                stok_s = round(
                    (sum(d.mevcut_stok for d in ds_sup) / max(1.0, sum(d.max_stok for d in ds_sup))) * 100.0,
                    1,
                )
                cum_s = round(sum(d.toplam_satilan_miktar for d in ds_sup), 1)
                gun_s = round(max(0.0, cum_s - prev_ted_satis[tid]), 1)
                prev_ted_satis[tid] = cum_s
                supplier_rows.append([ort_s, stok_s, cum_s, gun_s])

            timeline_days.append(
                {
                    "gun": gun,
                    "kpis": {
                        "toplam_tasarruf_tl": kumulatif_tasarruf,
                        "gunluk_tasarruf_tl": gun_tasarruf,
                        "toplam_harcama_tl": top_harc,
                        "ref_gider_tl": top_ref,
                        "sistem_ici_tasarruf_tl": sis_tas,
                        "sistem_disi_tasarruf_tl": dis_tas,
                        "sistem_ici_oran_pct": round((sis_tas / sis_ref) * 100.0, 2) if sis_ref > 0 else 0.0,
                        "sistem_disi_oran_pct": round((dis_tas / dis_ref) * 100.0, 2) if dis_ref > 0 else 0.0,
                        "sistem_ici_birim_tl": sis_efek_birim if ikiz_gun_aktif else sis_birim,
                        "sistem_disi_birim_tl": dis_birim,
                        "birim_avantaj_pct": birim_av,
                        "ikiz_aktif": ikiz_gun_aktif,
                        "ikiz_sis_net_tasarruf_tl": ikiz_sis_net,
                        "ikiz_gunluk_net_tasarruf_tl": ikiz_gunluk_net,
                        "ikiz_sis_oran_pct": ikiz_sis_oran,
                        "ikiz_birim_avantaj_pct": ikiz_birim_av,
                        "ikiz_sistem_yok_birim_tl": ikiz_sis_yok_birim,
                        "ikiz_tum_piyasa_net_tasarruf_tl": ikiz_tum_net,
                        "db_kapsama_pct": db_kapsama_pct,
                        "fatura_sayisi_cum": toplam_yuklenen_fatura,
                        "bayat_surpriz_cum": bayat_veri_surpriz_sayisi,
                        "ort_fiyat_tl": ort_fiyat,
                        "ort_maliyet_tl": ort_maliyet,
                        "fill_rate_pct": cum_fill,
                        "stockout_cum": sum(g.stockout_olay_sayisi for g in gunluk_metrikler),
                        "oneri_gecis_cum": sum(k.oneri_ile_gecis_sayisi for k in kobiler),
                        "manuel_gecis_cum": sum(k.manuel_gecis_sayisi for k in kobiler),
                        "bugun_gecis_sayisi": len(day_edge_updates),
                    },
                    "smes": [
                        [
                            round((k.toplam_tasarruf_tl / k.toplam_mevcut_tedarikci_maliyeti_tl) * 100.0, 2)
                            if k.toplam_mevcut_tedarikci_maliyeti_tl > 0
                            else 0.0,
                            k.toplam_tasarruf_tl,
                            k.toplam_gercek_harcama_tl,
                            k.oneri_ile_gecis_sayisi,
                            k.manuel_gecis_sayisi,
                            sme_ikiz_list[idx][0],
                            sme_ikiz_list[idx][1],
                        ]
                        for idx, k in enumerate(kobiler)
                    ],
                    "suppliers": supplier_rows,
                    "edge_updates": day_edge_updates,
                }
            )

    # Özetler
    sistem_kobileri = [k for k in kobiler if k.sistemde_mi]
    dis_kobileri = [k for k in kobiler if not k.sistemde_mi]

    toplam_harcama = round(sum(k.toplam_gercek_harcama_tl for k in kobiler), 2)
    toplam_ref_gider = round(sum(k.toplam_mevcut_tedarikci_maliyeti_tl for k in kobiler), 2)
    toplam_tasarruf = round(sum(k.toplam_tasarruf_tl for k in kobiler), 2)
    sis_tasarruf = round(sum(k.toplam_tasarruf_tl for k in sistem_kobileri), 2)

    n_sis = len(sistem_kobileri)
    sis_oranlari = [
        (k.toplam_tasarruf_tl / k.toplam_mevcut_tedarikci_maliyeti_tl) * 100.0
        if k.toplam_mevcut_tedarikci_maliyeti_tl > 0
        else 0.0
        for k in sistem_kobileri
    ]
    ort_tasarruf = round(sis_tasarruf / n_sis, 2) if n_sis else 0.0
    ort_oran = round(sum(sis_oranlari) / n_sis, 2) if n_sis else 0.0
    sis_ref = sum(k.toplam_mevcut_tedarikci_maliyeti_tl for k in sistem_kobileri)
    agirlikli_oran = round((sis_tasarruf / sis_ref) * 100.0, 2) if sis_ref > 0 else 0.0

    def _group_stats(grup: list[DynamicKobi]) -> dict[str, float | int]:
        g_harcama = round(sum(k.toplam_gercek_harcama_tl for k in grup), 2)
        g_miktar = round(sum(k.toplam_alinan_miktar for k in grup), 2)
        g_ref = round(sum(k.toplam_mevcut_tedarikci_maliyeti_tl for k in grup), 2)
        g_tasarruf = round(sum(k.toplam_tasarruf_tl for k in grup), 2)
        return {
            "kobi_sayisi": len(grup),
            "toplam_harcama_tl": g_harcama,
            "toplam_alinan_miktar": g_miktar,
            "ort_birim_maliyet_tl": round(g_harcama / g_miktar, 2) if g_miktar > 0 else 0.0,
            "toplam_tasarruf_tl": g_tasarruf,
            "ortalama_tasarruf_tl": round(g_tasarruf / len(grup), 2) if grup else 0.0,
            "tasarruf_orani_pct": round((g_tasarruf / g_ref) * 100.0, 2) if g_ref > 0 else 0.0,
            "butce_sikismasi_sayisi": sum(k.butce_sikismasi_sayisi for k in grup),
            "oneri_ile_gecis_sayisi": sum(k.oneri_ile_gecis_sayisi for k in grup),
            "manuel_gecis_sayisi": sum(k.manuel_gecis_sayisi for k in grup),
        }

    ic_stats = _group_stats(sistem_kobileri)
    dis_stats = _group_stats(dis_kobileri)
    ic_birim = float(ic_stats["ort_birim_maliyet_tl"])
    dis_birim = float(dis_stats["ort_birim_maliyet_tl"])
    birim_avantaj_pct = (
        round(((dis_birim - ic_birim) / dis_birim) * 100.0, 2)
        if dis_birim > 0 and ic_birim > 0
        else 0.0
    )

    sistem_kiyaslama: dict[str, dict[str, float | int]] = {
        "sistem_ici": ic_stats,
        "sistem_disi": dis_stats,
        "ozet_fark": {"birim_maliyet_avantaji_pct": birim_avantaj_pct},
    }

    bitis_ort_fiyat = (
        round(sum(d.guncel_fiyat for d in tum_durumlar) / len(tum_durumlar), 2)
        if tum_durumlar
        else 0.0
    )
    fiyat_artis_pct = (
        round(((bitis_ort_fiyat - baslangic_ort_fiyat) / baslangic_ort_fiyat) * 100.0, 2)
        if baslangic_ort_fiyat > 0
        else 0.0
    )
    periyodik_top = sum(d.periyodik_guncelleme_sayisi for d in tum_durumlar)
    esik_top = sum(d.esik_guncelleme_sayisi for d in tum_durumlar)

    toplam_karsilanan = sum(g.karsilanan_talep_miktari for g in gunluk_metrikler)
    toplam_karsilanamayan = sum(g.karsilanamayan_talep_miktari for g in gunluk_metrikler)
    toplam_talep = round(toplam_karsilanan + toplam_karsilanamayan, 2)
    fill_rate = round((toplam_karsilanan / toplam_talep) * 100.0, 2) if toplam_talep > 0 else 100.0

    segment_ozeti: dict[str, dict[str, float | int]] = {}
    for seg in KobiSegment:
        grup = [k for k in kobiler if k.segment == seg]
        if not grup:
            continue
        seg_harcama = round(sum(k.toplam_gercek_harcama_tl for k in grup), 2)
        seg_ref = round(sum(k.toplam_mevcut_tedarikci_maliyeti_tl for k in grup), 2)
        seg_tasarruf = round(sum(k.toplam_tasarruf_tl for k in grup), 2)
        segment_ozeti[seg.value] = {
            "kobi_sayisi": len(grup),
            "sistem_kobi_sayisi": sum(1 for k in grup if k.sistemde_mi),
            "toplam_harcama_tl": seg_harcama,
            "toplam_tasarruf_tl": seg_tasarruf,
            "ortalama_tasarruf_tl": round(seg_tasarruf / len(grup), 2),
            "tasarruf_orani_pct": round((seg_tasarruf / seg_ref) * 100.0, 2) if seg_ref > 0 else 0.0,
            "butce_sikismasi_sayisi": sum(k.butce_sikismasi_sayisi for k in grup),
        }

    bolge_gruplari: dict[str, list[DynamicKobi]] = defaultdict(list)
    for k in kobiler:
        bolge_gruplari[k.konum.sehir].append(k)
    bolge_ozeti: dict[str, dict[str, float | int]] = {}
    for sehir, grup in sorted(bolge_gruplari.items()):
        b_harcama = round(sum(k.toplam_gercek_harcama_tl for k in grup), 2)
        b_ref = round(sum(k.toplam_mevcut_tedarikci_maliyeti_tl for k in grup), 2)
        b_tasarruf = round(sum(k.toplam_tasarruf_tl for k in grup), 2)
        bolge_ozeti[sehir] = {
            "kobi_sayisi": len(grup),
            "sistem_kobi_sayisi": sum(1 for k in grup if k.sistemde_mi),
            "toplam_harcama_tl": b_harcama,
            "toplam_tasarruf_tl": b_tasarruf,
            "tasarruf_orani_pct": round((b_tasarruf / b_ref) * 100.0, 2) if b_ref > 0 else 0.0,
            "stockout_etkilenme_sayisi": sum(k.stockout_etkilenme_sayisi for k in grup),
        }

    tedarikci_ozeti: dict[str, dict[str, str | bool | float | int]] = {}
    for ted_id, t_obj in sorted(tedarikciler.items()):
        ds = list(t_obj.urunler.values())
        ort_bas = round(sum(d.baslangic_fiyat for d in ds) / len(ds), 2)
        ort_son = round(sum(d.guncel_fiyat for d in ds) / len(ds), 2)
        tedarikci_ozeti[ted_id] = {
            "sehir": t_obj.konum.sehir,
            "service_radius_km": t_obj.service_radius_km,
            "urun_cesit_sayisi": len(ds),
            "baslangic_ort_fiyat_tl": ort_bas,
            "bitis_ort_fiyat_tl": ort_son,
            "toplam_satis_miktari": round(sum(d.toplam_satilan_miktar for d in ds), 2),
            "karsilanamayan_talep": round(sum(d.karsilanamayan_talep_miktari for d in ds), 2),
            "stockout_olay_sayisi": sum(d.stockout_olay_sayisi for d in ds),
            "periyodik_guncelleme": sum(d.periyodik_guncelleme_sayisi for d in ds),
            "esik_guncelleme": sum(d.esik_guncelleme_sayisi for d in ds),
            "son_toplam_stok": round(sum(d.mevcut_stok for d in ds), 2),
        }

    # Final İkiz Piyasa Özeti (efektif birim maliyet ve KOBİ dağılımı üzerinden)
    if twin_daily:
        tw_final = twin_daily[-1]
        sis_gercek_top = round(sum(k.toplam_gercek_harcama_tl for k in sistem_kobileri), 2)
        sis_efek_top = sum(k.toplam_efektif_harcama_tl for k in sistem_kobileri)
        sis_mik_top = sum(k.toplam_alinan_miktar for k in sistem_kobileri)
        sis_esdeger_top = 0.0
        sis_net_top = 0.0
        tum_net_top = 0.0
        tw_sis_harc_top = 0.0
        tw_sis_mik_top = 0.0
        sis_kobi_net_oranlari: list[float] = []
        for idx, k in enumerate(kobiler):
            re_h = k.toplam_efektif_harcama_tl
            esdeger = 0.0
            for u_idx, u in enumerate(kobi_urun_sirasi[idx]):
                kal = k.kalemler[u]
                re_uh = kal.toplam_efektif_harcama_tl
                re_um = kal.toplam_alinan_miktar
                tw_uh, tw_um = tw_final[idx][u_idx]
                esdeger += (tw_uh / tw_um) * re_um if (tw_um > 0.0 and re_um > 0.0) else re_uh
                if k.sistemde_mi:
                    tw_sis_harc_top += tw_uh
                    tw_sis_mik_top += tw_um
            net_s = esdeger - re_h
            tum_net_top += net_s
            if k.sistemde_mi:
                sis_esdeger_top += esdeger
                sis_net_top += net_s
                sis_kobi_net_oranlari.append(round((net_s / esdeger) * 100.0, 2) if esdeger > 0.0 else 0.0)
        sis_esdeger_top = round(sis_esdeger_top, 2)
        sis_net_top = round(sis_net_top, 2)
        tum_net_top = round(tum_net_top, 2)
        sis_birim_son = round(sis_efek_top / sis_mik_top, 2) if sis_mik_top > 0 else 0.0
        tw_sis_birim_son = round(tw_sis_harc_top / tw_sis_mik_top, 2) if tw_sis_mik_top > 0 else 0.0
        ikiz_av_son = (
            round(((tw_sis_birim_son - sis_birim_son) / tw_sis_birim_son) * 100.0, 2)
            if tw_sis_birim_son > 0 and sis_birim_son > 0
            else 0.0
        )
        ikiz_piyasa_ozet: dict[str, object] = {
            "aktif": True,
            "sistem_ici_gercek_harcama_tl": sis_gercek_top,
            "sistem_ici_ikiz_esdeger_gider_tl": sis_esdeger_top,
            "sistem_ici_net_tasarruf_tl": sis_net_top,
            "sistem_ici_net_tasarruf_orani_pct": round((sis_net_top / sis_esdeger_top) * 100.0, 2)
            if sis_esdeger_top > 0
            else 0.0,
            "sistem_ici_birim_maliyet_tl": sis_birim_son,
            "ikiz_sistem_yok_birim_maliyet_tl": tw_sis_birim_son,
            "ikiz_birim_maliyet_avantaji_pct": ikiz_av_son,
            "tum_piyasa_net_tasarruf_tl": tum_net_top,
            "kobi_dagilimi": hesapla_tasarruf_dagilimi(sis_kobi_net_oranlari),
        }
    else:
        ikiz_piyasa_ozet = {
            "aktif": bool(config.ikiz_piyasa_aktif and not _is_twin),
            "sistem_ici_gercek_harcama_tl": 0.0,
            "sistem_ici_ikiz_esdeger_gider_tl": 0.0,
            "sistem_ici_net_tasarruf_tl": 0.0,
            "sistem_ici_net_tasarruf_orani_pct": 0.0,
            "sistem_ici_birim_maliyet_tl": 0.0,
            "ikiz_sistem_yok_birim_maliyet_tl": 0.0,
            "ikiz_birim_maliyet_avantaji_pct": 0.0,
            "tum_piyasa_net_tasarruf_tl": 0.0,
            "kobi_dagilimi": hesapla_tasarruf_dagilimi([]),
        }

    son_taze_kayit = sum(
        1 for rec in fatura_db.values() if (config.gun_sayisi - rec.gun) <= config.fatura_gecerlilik_gun
    )
    fatura_db_ozet: dict[str, object] = {
        "toplam_yuklenen_fatura": toplam_yuklenen_fatura,
        "son_gun_taze_kayit": son_taze_kayit,
        "toplam_tedarikci_urun_cifti": len(tum_durumlar),
        "son_gun_kapsama_pct": round((son_taze_kayit / max(1, len(tum_durumlar))) * 100.0, 1) if tum_durumlar else 0.0,
        "bayat_veri_surpriz_sayisi": bayat_veri_surpriz_sayisi,
        "teklif_geri_bildirimi_sayisi": toplam_teklif_geri_bildirimi,
        "stok_yok_bildirim_sayisi": stok_yok_bildirim_sayisi,
        "stok_yok_engelleme_sayisi": stok_yok_engelleme_sayisi,
        "karsilastirma_dagilimi": dict(sorted(karsilastirma_sayac.items())),
        "ortalama_teslimat_gun": round(toplam_teslimat_gun_sum / toplam_teslimat_adedi, 2) if toplam_teslimat_adedi > 0 else 0.0,
        "geciken_teslimat_sayisi": geciken_teslimat_sayisi,
    }

    ozet = DynamicSimulasyonOzeti(
        etiket="[SENTETİK VERİ / FATURA DB + VADE/LEAD TIME/MOQ + REKABET]",
        gun_sayisi=config.gun_sayisi,
        kobi_sayisi=len(kobiler),
        sistem_kobi_sayisi=n_sis,
        sistem_disi_kobi_sayisi=len(dis_kobileri),
        tedarikci_sayisi=len(tedarikciler),
        urun_havuzu_sayisi=config.urun_sayisi,
        yillik_enflasyon_pct=round(config.yillik_enflasyon * 100.0, 2),
        sozlesme_periyodu_gun=config.sozlesme_periyodu,
        maliyet_esigi_pct=round(config.maliyet_esigi * 100.0, 2),
        talep_penceresi_gun=pencere,
        min_gecis_tasarruf_orani_pct=round(config.min_gecis_tasarruf_orani * 100.0, 2),
        tedarikci_sadakat_gun=config.tedarikci_sadakat_gun,
        toplam_harcama_tl=toplam_harcama,
        mevcut_tedarikcide_kalsa_gider_tl=toplam_ref_gider,
        toplam_tasarruf_tl=toplam_tasarruf,
        ortalama_kobi_tasarruf_tl=ort_tasarruf,
        ortalama_gidere_gore_tasarruf_orani_pct=ort_oran,
        agirlikli_tasarruf_orani_pct=agirlikli_oran,
        baslangic_ort_fiyat_tl=baslangic_ort_fiyat,
        bitis_ort_fiyat_tl=bitis_ort_fiyat,
        fiyat_artis_orani_pct=fiyat_artis_pct,
        toplam_fiyat_guncelleme=periyodik_top + esik_top,
        periyodik_guncelleme=periyodik_top,
        esik_guncelleme=esik_top,
        toplam_talep=toplam_talep,
        karsilanamayan_talep=round(toplam_karsilanamayan, 2),
        fill_rate_pct=fill_rate,
        stockout_olay_sayisi=sum(g.stockout_olay_sayisi for g in gunluk_metrikler),
        butce_sikismasi_sayisi=sum(k.butce_sikismasi_sayisi for k in kobiler),
        oneri_ile_gecis_sayisi=sum(k.oneri_ile_gecis_sayisi for k in kobiler),
        manuel_gecis_sayisi=sum(k.manuel_gecis_sayisi for k in kobiler),
        secilen_ortalama_mesafe_km=(
            round(sum(secilen_mesafeler) / len(secilen_mesafeler), 2)
            if secilen_mesafeler
            else None
        ),
        sistem_kiyaslama=sistem_kiyaslama,
        segment_ozeti=segment_ozeti,
        bolge_ozeti=bolge_ozeti,
        tedarikci_ozeti=tedarikci_ozeti,
        ikiz_piyasa=ikiz_piyasa_ozet,
        fatura_veritabani=fatura_db_ozet,
    )
    timeline_payload: dict[str, object] | None = None
    if record_timeline and timeline_meta is not None:
        timeline_payload = {
            **timeline_meta,
            "days": timeline_days,
            "summary": asdict(ozet),
            "market_prices": {
                "products": all_products_sorted,
                "suppliers": sorted_supplier_ids,
                "series": {
                    str(p_i): {str(s_i): vals for s_i, vals in smap.items()}
                    for p_i, smap in market_price_series.items()
                },
            },
        }
    return gunluk_metrikler, kobiler, tedarikciler, ozet, timeline_payload


def run_dynamic_simulation(
    config: DynamicConfig,
    kobiler: list[DynamicKobi] | None = None,
    tedarikciler: dict[str, DynamicTedarikci] | None = None,
    baslangic_fatura_db: dict[tuple[str, str], FaturaKaydi] | None = None,
) -> tuple[list[GunlukMetrik], list[DynamicKobi], dict[str, DynamicTedarikci], DynamicSimulasyonOzeti]:
    """Eşik değerli, fatura veri tabanlı dinamik arz-talep simülasyonunu çalıştırır."""
    gunluk, son_k, son_t, ozet, _ = _run_dynamic_core(
        config=config,
        kobiler=kobiler,
        tedarikciler=tedarikciler,
        record_timeline=False,
        baslangic_fatura_db=baslangic_fatura_db,
    )
    return gunluk, son_k, son_t, ozet


def run_dynamic_simulation_with_timeline(config: DynamicConfig) -> dict[str, object]:
    """Web görselleştirme arayüzü için gün gün ağ ve KPI zaman çizelgesini üretir."""
    _, _, _, _, payload = _run_dynamic_core(config=config, record_timeline=True)
    assert payload is not None
    return payload


def export_dynamic_outputs(
    output_dir: Path,
    gunluk: list[GunlukMetrik],
    kobiler: list[DynamicKobi],
    tedarikciler: dict[str, DynamicTedarikci],
    ozet: DynamicSimulasyonOzeti,
) -> dict[str, Path]:
    """Dinamik simülasyon çıktılarını JSON ve CSV olarak diske yazar."""
    output_dir.mkdir(parents=True, exist_ok=True)

    summary_path = output_dir / "dynamic_summary.json"
    with summary_path.open("w", encoding="utf-8") as f:
        json.dump(asdict(ozet), f, ensure_ascii=False, indent=2)

    daily_path = output_dir / "daily_metrics.csv"
    with daily_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "gun",
                "ortalama_maliyet_tl",
                "ortalama_fiyat_tl",
                "fiyat_guncelleme_sayisi",
                "periyodik_guncelleme",
                "esik_guncelleme",
                "toplam_talep_miktari",
                "karsilanan_talep_miktari",
                "karsilanamayan_talep_miktari",
                "stockout_olay_sayisi",
                "gunluk_tasarruf_tl",
                "kumulatif_tasarruf_tl",
                "ortalama_tedarikci_stok_doluluk_pct",
            ]
        )
        for g in gunluk:
            writer.writerow(
                [
                    g.gun,
                    g.ortalama_maliyet_tl,
                    g.ortalama_fiyat_tl,
                    g.fiyat_guncelleme_sayisi,
                    g.periyodik_guncelleme,
                    g.esik_guncelleme,
                    g.toplam_talep_miktari,
                    g.karsilanan_talep_miktari,
                    g.karsilanamayan_talep_miktari,
                    g.stockout_olay_sayisi,
                    g.gunluk_tasarruf_tl,
                    g.kumulatif_tasarruf_tl,
                    g.ortalama_tedarikci_stok_doluluk_pct,
                ]
            )

    kobi_path = output_dir / "dynamic_kobi_results.csv"
    with kobi_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "kobi_id",
                "sistemde_mi",
                "segment",
                "sehir",
                "urun_sayisi",
                "aylik_butce_tl",
                "mevcut_tedarikcide_kalsa_gider_tl",
                "toplam_gercek_harcama_tl",
                "toplam_alinan_miktar",
                "toplam_tasarruf_tl",
                "tasarruf_orani_pct",
                "siparis_sayisi",
                "oneri_ile_gecis_sayisi",
                "manuel_gecis_sayisi",
                "butce_sikismasi_sayisi",
                "stockout_etkilenme_sayisi",
            ]
        )
        for k in kobiler:
            oran = (
                round((k.toplam_tasarruf_tl / k.toplam_mevcut_tedarikci_maliyeti_tl) * 100.0, 2)
                if k.toplam_mevcut_tedarikci_maliyeti_tl > 0
                else 0.0
            )
            writer.writerow(
                [
                    k.kobi_id,
                    k.sistemde_mi,
                    k.segment.value,
                    k.konum.sehir,
                    len(k.kalemler),
                    k.aylik_butce_tl,
                    k.toplam_mevcut_tedarikci_maliyeti_tl,
                    k.toplam_gercek_harcama_tl,
                    k.toplam_alinan_miktar,
                    k.toplam_tasarruf_tl,
                    oran,
                    k.siparis_sayisi,
                    k.oneri_ile_gecis_sayisi,
                    k.manuel_gecis_sayisi,
                    k.butce_sikismasi_sayisi,
                    k.stockout_etkilenme_sayisi,
                ]
            )

    sup_path = output_dir / "dynamic_supplier_results.csv"
    with sup_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "tedarikci",
                "sehir",
                "service_radius_km",
                "baslangic_ort_fiyat_tl",
                "bitis_ort_fiyat_tl",
                "toplam_satis_miktari",
                "karsilanamayan_talep",
                "stockout_olay_sayisi",
                "periyodik_guncelleme",
                "esik_guncelleme",
                "son_toplam_stok",
            ]
        )
        for ted_id, stats in ozet.tedarikci_ozeti.items():
            writer.writerow(
                [
                    ted_id,
                    stats["sehir"],
                    stats["service_radius_km"],
                    stats["baslangic_ort_fiyat_tl"],
                    stats["bitis_ort_fiyat_tl"],
                    stats["toplam_satis_miktari"],
                    stats["karsilanamayan_talep"],
                    stats["stockout_olay_sayisi"],
                    stats["periyodik_guncelleme"],
                    stats["esik_guncelleme"],
                    stats["son_toplam_stok"],
                ]
            )

    return {
        "summary": summary_path,
        "daily_metrics": daily_path,
        "kobi_results": kobi_path,
        "supplier_results": sup_path,
    }
