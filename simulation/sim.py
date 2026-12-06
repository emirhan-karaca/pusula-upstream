"""Ek kısıtsız basit sentetik satın alma simülasyonu (5–15 ürün + tedarikçi servis yarıçapı).

Not: Bu sürüm kullanıcı talebi üzerine sadeleştirilmiş sentetik prototiptir;
nakliye ücreti, kalite, stok ve B+ güvenlik duvarı kuralları içermez.
"""

from __future__ import annotations

from collections import defaultdict
import csv
from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path
import random
from typing import Callable


@dataclass(frozen=True)
class Konum:
    """Coğrafi koordinat ve şehir adı."""

    lat: float
    lon: float
    sehir: str


SEHIRLER: list[Konum] = [
    Konum(41.0369, 28.9850, "İstanbul (Avrupa)"),
    Konum(40.9910, 29.0230, "İstanbul (Anadolu)"),
    Konum(40.7654, 29.9408, "Kocaeli"),
    Konum(40.1885, 29.0610, "Bursa"),
    Konum(38.4237, 27.1428, "İzmir"),
    Konum(39.9334, 32.8597, "Ankara"),
]


def haversine_km(a: Konum, b: Konum) -> float:
    """İki coğrafi nokta arasındaki kuş uçuşu mesafeyi (km) hesaplar."""
    earth_radius_km = 6371.0
    lat1 = math.radians(a.lat)
    lon1 = math.radians(a.lon)
    lat2 = math.radians(b.lat)
    lon2 = math.radians(b.lon)

    dlat = lat2 - lat1
    dlon = lon2 - lon1

    h = (
        math.sin(dlat / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    )
    c = 2 * math.atan2(math.sqrt(h), math.sqrt(1 - h))
    return round(earth_radius_km * c, 2)


@dataclass(frozen=True)
class Tedarikci:
    """Konumu ve servis yarıçapı (km) olan tedarikçi."""

    tedarikci: str
    konum: Konum
    service_radius_km: float


@dataclass(frozen=True)
class AlimKalemi:
    """Bir KOBİ'nin tek bir ürün için mevcut alış kaydı."""

    urun: str
    mevcut_tedarikci: str
    mevcut_birim_fiyat: float
    aylik_miktar: float

    @property
    def mevcut_aylik_gider(self) -> float:
        return round(self.mevcut_birim_fiyat * self.aylik_miktar, 2)


@dataclass(frozen=True)
class Kobi:
    """5–15 arası üründen oluşan sepete ve konuma sahip sentetik KOBİ."""

    kobi_id: str
    konum: Konum
    kalemler: list[AlimKalemi]

    @property
    def mevcut_aylik_gider(self) -> float:
        return round(sum(k.mevcut_aylik_gider for k in self.kalemler), 2)


@dataclass(frozen=True)
class TedarikciUrunFiyati:
    """Sistemdeki tüm KOBİ girişlerinden oluşan (tedarikçi, ürün) fiyat özeti."""

    tedarikci: str
    urun: str
    ortalama_alis_fiyati: float
    kobi_sayisi: int


@dataclass(frozen=True)
class KalemSonuc:
    """Tek bir KOBİ-ürün kaleminin simülasyon sonucu."""

    kobi_id: str
    urun: str
    mevcut_tedarikci: str
    mevcut_birim_fiyat: float
    aylik_miktar: float
    mevcut_aylik_gider: float
    aday_tedarikciler: list[str]
    secilen_tedarikci: str | None
    secilen_mesafe_km: float | None
    menzil_disi_ucuz_aday_sayisi: int
    yeni_birim_fiyat: float | None
    yeni_aylik_gider: float
    aylik_tasarruf_tl: float
    yillik_tasarruf_tl: float
    gidere_gore_tasarruf_orani_pct: float
    bildirim: str


@dataclass(frozen=True)
class KobiSonuc:
    """Bir KOBİ'nin tüm ürün kalemlerinin toplam simülasyon sonucu."""

    kobi_id: str
    sehir: str
    urun_sayisi: int
    oneri_alan_urun_sayisi: int
    oneri_almayan_urun_sayisi: int
    mevcut_aylik_gider: float
    yeni_aylik_gider: float
    aylik_tasarruf_tl: float
    yillik_tasarruf_tl: float
    gidere_gore_tasarruf_orani_pct: float
    kalem_sonuclari: list[KalemSonuc]


@dataclass(frozen=True)
class SimulasyonOzeti:
    """Toplu simülasyon metrikleri."""

    etiket: str
    kobi_sayisi: int
    tedarikci_sayisi: int
    urun_havuzu_sayisi: int
    toplam_alim_kalemi: int
    kobi_basi_ortalama_urun_sayisi: float
    min_kobi_urun_sayisi: int
    max_kobi_urun_sayisi: int
    oneri_alan_kalem_sayisi: int
    oneri_almayan_kalem_sayisi: int
    oneri_alan_kobi_sayisi: int
    oneri_almayan_kobi_sayisi: int
    toplam_mevcut_aylik_gider_tl: float
    toplam_yeni_aylik_gider_tl: float
    toplam_aylik_tasarruf_tl: float
    toplam_yillik_tasarruf_tl: float
    ortalama_aylik_tasarruf_tum_kobiler_tl: float
    ortalama_aylik_tasarruf_tasarruf_edenler_tl: float
    ortalama_gidere_gore_tasarruf_orani_tum_kobiler_pct: float
    ortalama_gidere_gore_tasarruf_orani_tasarruf_edenler_pct: float
    toplam_agirlikli_tasarruf_orani_pct: float
    secilen_ortalama_mesafe_km: float | None
    secilen_min_mesafe_km: float | None
    secilen_max_mesafe_km: float | None
    menzil_nedeniyle_elenen_ucuz_eslesme_sayisi: int
    tedarikci_dagilimi: dict[str, dict[str, str | float | int]]


SelectionFn = Callable[[list[str], random.Random], str]


def select_uniform(adaylar: list[str], rng: random.Random) -> str:
    """Adaylar arasından eşit (uniform) olasılıkla bir tedarikçi seçer."""
    return rng.choice(adaylar)


def _jitter_konum(rng: random.Random, baz: Konum, max_deg: float = 0.12) -> Konum:
    return Konum(
        lat=round(baz.lat + rng.uniform(-max_deg, max_deg), 4),
        lon=round(baz.lon + rng.uniform(-max_deg, max_deg), 4),
        sehir=baz.sehir,
    )


def generate_market(
    kobi_sayisi: int = 100,
    tedarikci_sayisi: int = 18,
    urun_sayisi: int = 20,
    min_urun: int = 5,
    max_urun: int = 15,
    min_radius_km: float = 80.0,
    max_radius_km: float = 260.0,
    seed: int = 42,
) -> tuple[list[Kobi], dict[str, Tedarikci]]:
    """Sentetik KOBİ'leri (5–15 ürün) ve servis yarıçaplı tedarikçileri üretir."""
    effective_max = min(max_urun, urun_sayisi)
    if min_urun < 1 or min_urun > effective_max:
        raise ValueError(f"Geçersiz ürün sayısı aralığı: min={min_urun}, max={effective_max}")

    rng = random.Random(seed)
    tedarikci_adlari = [f"TED-{i:02d}" for i in range(1, tedarikci_sayisi + 1)]
    urunler = [f"URUN-{i:02d}" for i in range(1, urun_sayisi + 1)]

    tedarikciler: dict[str, Tedarikci] = {}
    for idx, ted in enumerate(tedarikci_adlari):
        baz_sehir = SEHIRLER[idx % len(SEHIRLER)]
        konum = _jitter_konum(rng, baz_sehir, max_deg=0.10)
        raw_radius = rng.uniform(min_radius_km, max_radius_km)
        radius = round(round(raw_radius / 10.0) * 10.0, 1)
        tedarikciler[ted] = Tedarikci(
            tedarikci=ted,
            konum=konum,
            service_radius_km=max(min_radius_km, min(max_radius_km, radius)),
        )

    urun_baz_fiyat = {u: round(rng.uniform(25.0, 250.0), 2) for u in urunler}
    ted_urun_baz = {
        (t, u): round(urun_baz_fiyat[u] * rng.uniform(0.80, 1.25), 2)
        for t in tedarikci_adlari
        for u in urunler
    }

    kobiler: list[Kobi] = []
    for idx in range(1, kobi_sayisi + 1):
        baz_sehir = SEHIRLER[(idx - 1) % len(SEHIRLER)]
        kobi_konum = _jitter_konum(rng, baz_sehir, max_deg=0.12)

        menzil_ici_tedarikciler = [
            t.tedarikci
            for t in tedarikciler.values()
            if haversine_km(kobi_konum, t.konum) <= t.service_radius_km
        ]
        if not menzil_ici_tedarikciler:
            en_yakin = min(
                tedarikciler.values(),
                key=lambda t: haversine_km(kobi_konum, t.konum),
            )
            menzil_ici_tedarikciler = [en_yakin.tedarikci]

        sepet_boyutu = rng.randint(min_urun, effective_max)
        secilen_urunler = rng.sample(urunler, sepet_boyutu)
        kalemler: list[AlimKalemi] = []
        for u in secilen_urunler:
            ted = rng.choice(menzil_ici_tedarikciler)
            birim_fiyat = round(ted_urun_baz[(ted, u)] * rng.uniform(0.96, 1.04), 2)
            aylik_miktar = round(rng.uniform(20.0, 300.0), 0)
            kalemler.append(
                AlimKalemi(
                    urun=u,
                    mevcut_tedarikci=ted,
                    mevcut_birim_fiyat=birim_fiyat,
                    aylik_miktar=aylik_miktar,
                )
            )
        kobiler.append(Kobi(kobi_id=f"KOBI-{idx:03d}", konum=kobi_konum, kalemler=kalemler))

    return kobiler, tedarikciler


def generate_smes(
    kobi_sayisi: int = 100,
    tedarikci_sayisi: int = 18,
    urun_sayisi: int = 20,
    min_urun: int = 5,
    max_urun: int = 15,
    seed: int = 42,
) -> list[Kobi]:
    """Yalnızca sentetik KOBİ listesini döndüren yardımcı sarmalayıcı."""
    kobiler, _ = generate_market(
        kobi_sayisi=kobi_sayisi,
        tedarikci_sayisi=tedarikci_sayisi,
        urun_sayisi=urun_sayisi,
        min_urun=min_urun,
        max_urun=max_urun,
        seed=seed,
    )
    return kobiler


def build_supplier_price_table(kobiler: list[Kobi]) -> dict[tuple[str, str], TedarikciUrunFiyati]:
    """Sistemdeki tüm KOBİ girişlerinden (tedarikçi, ürün) ortalama alış fiyatı tablosunu kurar."""
    gruplar: dict[tuple[str, str], list[float]] = defaultdict(list)
    for kobi in kobiler:
        for kalem in kobi.kalemler:
            gruplar[(kalem.mevcut_tedarikci, kalem.urun)].append(kalem.mevcut_birim_fiyat)

    return {
        (ted, urun): TedarikciUrunFiyati(
            tedarikci=ted,
            urun=urun,
            ortalama_alis_fiyati=round(sum(fiyatlar) / len(fiyatlar), 2),
            kobi_sayisi=len(fiyatlar),
        )
        for (ted, urun), fiyatlar in sorted(gruplar.items())
    }


def run_simulation(
    kobiler: list[Kobi],
    tedarikciler: dict[str, Tedarikci],
    seed: int = 42,
    selection_fn: SelectionFn = select_uniform,
) -> tuple[list[KobiSonuc], SimulasyonOzeti, dict[tuple[str, str], TedarikciUrunFiyati]]:
    """Servis yarıçapı filtreli ve çoklu ürün sepetli basit simülasyonu çalıştırır."""
    rng = random.Random(seed)
    fiyat_tablosu = build_supplier_price_table(kobiler)

    urun_tedarikcileri: dict[str, list[TedarikciUrunFiyati]] = defaultdict(list)
    tum_urunler: set[str] = set()
    mevcut_kalem_sayisi: dict[str, int] = defaultdict(int)

    for (ted, urun), kayit in fiyat_tablosu.items():
        urun_tedarikcileri[urun].append(kayit)
        tum_urunler.add(urun)
        mevcut_kalem_sayisi[ted] += kayit.kobi_sayisi

    aday_gosterilme: dict[str, int] = defaultdict(int)
    secilme_sayisi: dict[str, int] = defaultdict(int)
    secilen_mesafeler: list[float] = []
    toplam_menzil_disi_elenen = 0
    kobi_sonuclari: list[KobiSonuc] = []

    for kobi in kobiler:
        kalem_sonuclari: list[KalemSonuc] = []
        for kalem in kobi.kalemler:
            mevcut_gider = kalem.mevcut_aylik_gider

            adaylar: list[str] = []
            aday_mesafe: dict[str, float] = {}
            menzil_disi_ucuz = 0

            for kayit in urun_tedarikcileri.get(kalem.urun, []):
                if kayit.tedarikci == kalem.mevcut_tedarikci:
                    continue
                if kayit.ortalama_alis_fiyati >= kalem.mevcut_birim_fiyat:
                    continue

                ted_obj = tedarikciler.get(kayit.tedarikci)
                if ted_obj is None:
                    continue
                dist_km = haversine_km(kobi.konum, ted_obj.konum)
                if dist_km <= ted_obj.service_radius_km:
                    adaylar.append(kayit.tedarikci)
                    aday_mesafe[kayit.tedarikci] = dist_km
                else:
                    menzil_disi_ucuz += 1

            toplam_menzil_disi_elenen += menzil_disi_ucuz
            rng.shuffle(adaylar)

            for ted in adaylar:
                aday_gosterilme[ted] += 1

            if not adaylar:
                kalem_sonuclari.append(
                    KalemSonuc(
                        kobi_id=kobi.kobi_id,
                        urun=kalem.urun,
                        mevcut_tedarikci=kalem.mevcut_tedarikci,
                        mevcut_birim_fiyat=kalem.mevcut_birim_fiyat,
                        aylik_miktar=kalem.aylik_miktar,
                        mevcut_aylik_gider=mevcut_gider,
                        aday_tedarikciler=[],
                        secilen_tedarikci=None,
                        secilen_mesafe_km=None,
                        menzil_disi_ucuz_aday_sayisi=menzil_disi_ucuz,
                        yeni_birim_fiyat=None,
                        yeni_aylik_gider=mevcut_gider,
                        aylik_tasarruf_tl=0.0,
                        yillik_tasarruf_tl=0.0,
                        gidere_gore_tasarruf_orani_pct=0.0,
                        bildirim="Servis yarıçapı içinde daha düşük fiyatlı alternatif tedarikçi bulunamadı; öneri yok.",
                    )
                )
                continue

            secilen = selection_fn(adaylar, rng)
            secilme_sayisi[secilen] += 1
            secilen_dist = aday_mesafe[secilen]
            secilen_mesafeler.append(secilen_dist)

            yeni_fiyat = fiyat_tablosu[(secilen, kalem.urun)].ortalama_alis_fiyati
            yeni_gider = round(yeni_fiyat * kalem.aylik_miktar, 2)
            aylik_tasarruf = round(mevcut_gider - yeni_gider, 2)
            yillik_tasarruf = round(aylik_tasarruf * 12, 2)
            oran_pct = round((aylik_tasarruf / mevcut_gider) * 100, 2) if mevcut_gider > 0 else 0.0

            kalem_sonuclari.append(
                KalemSonuc(
                    kobi_id=kobi.kobi_id,
                    urun=kalem.urun,
                    mevcut_tedarikci=kalem.mevcut_tedarikci,
                    mevcut_birim_fiyat=kalem.mevcut_birim_fiyat,
                    aylik_miktar=kalem.aylik_miktar,
                    mevcut_aylik_gider=mevcut_gider,
                    aday_tedarikciler=adaylar,
                    secilen_tedarikci=secilen,
                    secilen_mesafe_km=secilen_dist,
                    menzil_disi_ucuz_aday_sayisi=menzil_disi_ucuz,
                    yeni_birim_fiyat=yeni_fiyat,
                    yeni_aylik_gider=yeni_gider,
                    aylik_tasarruf_tl=aylik_tasarruf,
                    yillik_tasarruf_tl=yillik_tasarruf,
                    gidere_gore_tasarruf_orani_pct=oran_pct,
                    bildirim=(
                        f"{len(adaylar)} menzil içi aday içinden {secilen} ({secilen_dist:.2f} km) seçildi; "
                        f"aylık {aylik_tasarruf:.2f} TL (%{oran_pct:.2f}) tasarruf."
                    ),
                )
            )

        kobi_mevcut = round(sum(ks.mevcut_aylik_gider for ks in kalem_sonuclari), 2)
        kobi_yeni = round(sum(ks.yeni_aylik_gider for ks in kalem_sonuclari), 2)
        kobi_tasarruf = round(kobi_mevcut - kobi_yeni, 2)
        kobi_yillik = round(kobi_tasarruf * 12, 2)
        kobi_oran = round((kobi_tasarruf / kobi_mevcut) * 100, 2) if kobi_mevcut > 0 else 0.0
        oneri_alan_urun = sum(1 for ks in kalem_sonuclari if ks.secilen_tedarikci is not None)

        kobi_sonuclari.append(
            KobiSonuc(
                kobi_id=kobi.kobi_id,
                sehir=kobi.konum.sehir,
                urun_sayisi=len(kalem_sonuclari),
                oneri_alan_urun_sayisi=oneri_alan_urun,
                oneri_almayan_urun_sayisi=len(kalem_sonuclari) - oneri_alan_urun,
                mevcut_aylik_gider=kobi_mevcut,
                yeni_aylik_gider=kobi_yeni,
                aylik_tasarruf_tl=kobi_tasarruf,
                yillik_tasarruf_tl=kobi_yillik,
                gidere_gore_tasarruf_orani_pct=kobi_oran,
                kalem_sonuclari=kalem_sonuclari,
            )
        )

    oneri_alan_kobiler = [k for k in kobi_sonuclari if k.oneri_alan_urun_sayisi > 0]
    oneri_almayan_kobiler = [k for k in kobi_sonuclari if k.oneri_alan_urun_sayisi == 0]

    toplam_kalem = sum(k.urun_sayisi for k in kobi_sonuclari)
    oneri_alan_kalem = sum(k.oneri_alan_urun_sayisi for k in kobi_sonuclari)
    oneri_almayan_kalem = toplam_kalem - oneri_alan_kalem

    toplam_mevcut_gider = round(sum(k.mevcut_aylik_gider for k in kobi_sonuclari), 2)
    toplam_yeni_gider = round(sum(k.yeni_aylik_gider for k in kobi_sonuclari), 2)
    toplam_aylik_tasarruf = round(sum(k.aylik_tasarruf_tl for k in kobi_sonuclari), 2)
    toplam_yillik_tasarruf = round(toplam_aylik_tasarruf * 12, 2)

    n_tum = len(kobi_sonuclari)
    n_alan = len(oneri_alan_kobiler)

    ort_tasarruf_tum = round(toplam_aylik_tasarruf / n_tum, 2) if n_tum else 0.0
    ort_tasarruf_alan = round(toplam_aylik_tasarruf / n_alan, 2) if n_alan else 0.0
    ort_oran_tum = (
        round(sum(k.gidere_gore_tasarruf_orani_pct for k in kobi_sonuclari) / n_tum, 2)
        if n_tum
        else 0.0
    )
    ort_oran_alan = (
        round(sum(k.gidere_gore_tasarruf_orani_pct for k in oneri_alan_kobiler) / n_alan, 2)
        if n_alan
        else 0.0
    )
    agirlikli_oran = (
        round((toplam_aylik_tasarruf / toplam_mevcut_gider) * 100, 2)
        if toplam_mevcut_gider > 0
        else 0.0
    )

    urun_sayilari = [k.urun_sayisi for k in kobi_sonuclari]
    tedarikci_dagilimi: dict[str, dict[str, str | float | int]] = {
        ted: {
            "sehir": ted_obj.konum.sehir,
            "service_radius_km": ted_obj.service_radius_km,
            "mevcut_kalem_sayisi": mevcut_kalem_sayisi[ted],
            "aday_gosterilme_sayisi": aday_gosterilme[ted],
            "secilme_sayisi": secilme_sayisi[ted],
        }
        for ted, ted_obj in sorted(tedarikciler.items())
    }

    ozet = SimulasyonOzeti(
        etiket="[SENTETİK VERİ / B+ DIŞI BASİT SİMÜLASYON + SERVİS YARIÇAPI]",
        kobi_sayisi=n_tum,
        tedarikci_sayisi=len(tedarikciler),
        urun_havuzu_sayisi=len(tum_urunler),
        toplam_alim_kalemi=toplam_kalem,
        kobi_basi_ortalama_urun_sayisi=round(toplam_kalem / n_tum, 2) if n_tum else 0.0,
        min_kobi_urun_sayisi=min(urun_sayilari) if urun_sayilari else 0,
        max_kobi_urun_sayisi=max(urun_sayilari) if urun_sayilari else 0,
        oneri_alan_kalem_sayisi=oneri_alan_kalem,
        oneri_almayan_kalem_sayisi=oneri_almayan_kalem,
        oneri_alan_kobi_sayisi=n_alan,
        oneri_almayan_kobi_sayisi=len(oneri_almayan_kobiler),
        toplam_mevcut_aylik_gider_tl=toplam_mevcut_gider,
        toplam_yeni_aylik_gider_tl=toplam_yeni_gider,
        toplam_aylik_tasarruf_tl=toplam_aylik_tasarruf,
        toplam_yillik_tasarruf_tl=toplam_yillik_tasarruf,
        ortalama_aylik_tasarruf_tum_kobiler_tl=ort_tasarruf_tum,
        ortalama_aylik_tasarruf_tasarruf_edenler_tl=ort_tasarruf_alan,
        ortalama_gidere_gore_tasarruf_orani_tum_kobiler_pct=ort_oran_tum,
        ortalama_gidere_gore_tasarruf_orani_tasarruf_edenler_pct=ort_oran_alan,
        toplam_agirlikli_tasarruf_orani_pct=agirlikli_oran,
        secilen_ortalama_mesafe_km=(
            round(sum(secilen_mesafeler) / len(secilen_mesafeler), 2)
            if secilen_mesafeler
            else None
        ),
        secilen_min_mesafe_km=min(secilen_mesafeler) if secilen_mesafeler else None,
        secilen_max_mesafe_km=max(secilen_mesafeler) if secilen_mesafeler else None,
        menzil_nedeniyle_elenen_ucuz_eslesme_sayisi=toplam_menzil_disi_elenen,
        tedarikci_dagilimi=tedarikci_dagilimi,
    )
    return kobi_sonuclari, ozet, fiyat_tablosu


def export_outputs(
    output_dir: Path,
    sonuclar: list[KobiSonuc],
    ozet: SimulasyonOzeti,
    fiyat_tablosu: dict[tuple[str, str], TedarikciUrunFiyati],
    tedarikciler: dict[str, Tedarikci],
) -> dict[str, Path]:
    """Özet JSON, KOBİ sonuçları, kalem sonuçları, tedarikçi fiyatları ve tedarikçi konum/yarıçap CSV yazar."""
    output_dir.mkdir(parents=True, exist_ok=True)

    summary_path = output_dir / "summary.json"
    with summary_path.open("w", encoding="utf-8") as f:
        json.dump(asdict(ozet), f, ensure_ascii=False, indent=2)

    kobi_path = output_dir / "kobi_results.csv"
    with kobi_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "kobi_id",
                "sehir",
                "urun_sayisi",
                "oneri_alan_urun_sayisi",
                "oneri_almayan_urun_sayisi",
                "mevcut_aylik_gider",
                "yeni_aylik_gider",
                "aylik_tasarruf_tl",
                "yillik_tasarruf_tl",
                "gidere_gore_tasarruf_orani_pct",
            ]
        )
        for k in sonuclar:
            writer.writerow(
                [
                    k.kobi_id,
                    k.sehir,
                    k.urun_sayisi,
                    k.oneri_alan_urun_sayisi,
                    k.oneri_almayan_urun_sayisi,
                    k.mevcut_aylik_gider,
                    k.yeni_aylik_gider,
                    k.aylik_tasarruf_tl,
                    k.yillik_tasarruf_tl,
                    k.gidere_gore_tasarruf_orani_pct,
                ]
            )

    item_path = output_dir / "item_results.csv"
    with item_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "kobi_id",
                "urun",
                "mevcut_tedarikci",
                "mevcut_birim_fiyat",
                "aylik_miktar",
                "mevcut_aylik_gider",
                "aday_sayisi",
                "menzil_disi_ucuz_aday_sayisi",
                "aday_tedarikciler",
                "secilen_tedarikci",
                "secilen_mesafe_km",
                "yeni_birim_fiyat",
                "yeni_aylik_gider",
                "aylik_tasarruf_tl",
                "yillik_tasarruf_tl",
                "gidere_gore_tasarruf_orani_pct",
                "bildirim",
            ]
        )
        for k in sonuclar:
            for s in k.kalem_sonuclari:
                writer.writerow(
                    [
                        s.kobi_id,
                        s.urun,
                        s.mevcut_tedarikci,
                        s.mevcut_birim_fiyat,
                        s.aylik_miktar,
                        s.mevcut_aylik_gider,
                        len(s.aday_tedarikciler),
                        s.menzil_disi_ucuz_aday_sayisi,
                        ";".join(s.aday_tedarikciler),
                        s.secilen_tedarikci or "",
                        s.secilen_mesafe_km if s.secilen_mesafe_km is not None else "",
                        s.yeni_birim_fiyat if s.yeni_birim_fiyat is not None else "",
                        s.yeni_aylik_gider,
                        s.aylik_tasarruf_tl,
                        s.yillik_tasarruf_tl,
                        s.gidere_gore_tasarruf_orani_pct,
                        s.bildirim,
                    ]
                )

    suppliers_price_path = output_dir / "supplier_prices.csv"
    with suppliers_price_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["tedarikci", "urun", "ortalama_alis_fiyati", "kobi_sayisi"])
        for (ted, urun), kayit in fiyat_tablosu.items():
            writer.writerow([ted, urun, kayit.ortalama_alis_fiyati, kayit.kobi_sayisi])

    suppliers_path = output_dir / "suppliers.csv"
    with suppliers_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["tedarikci", "sehir", "lat", "lon", "service_radius_km"])
        for ted, t_obj in sorted(tedarikciler.items()):
            writer.writerow(
                [
                    ted,
                    t_obj.konum.sehir,
                    t_obj.konum.lat,
                    t_obj.konum.lon,
                    t_obj.service_radius_km,
                ]
            )

    return {
        "summary": summary_path,
        "kobi_results": kobi_path,
        "item_results": item_path,
        "supplier_prices": suppliers_price_path,
        "suppliers": suppliers_path,
    }
