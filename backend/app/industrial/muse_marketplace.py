"""Tenant-scoped Muse 5+1 supplier recommender backed by Pusula's own industrial.* PostgreSQL tables."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
import json
import math
from pathlib import Path
import random
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.engine import Connection

_WEIGHTS_PATH = Path(__file__).resolve().parent / "data" / "supplier_net_muse_weights.json"
_INV_SQRT2 = 1.0 / math.sqrt(2.0)

_TR_FOLD = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")

_CITY_TABLE: list[tuple[str, str, tuple[float, float]]] = [
    ("kocaeli", "Kocaeli", (40.765, 29.940)),
    ("gebze", "Kocaeli", (40.802, 29.431)),
    ("dilovasi", "Kocaeli", (40.785, 29.537)),
    ("bursa", "Bursa", (40.189, 29.061)),
    ("nosab", "Bursa", (40.236, 28.943)),
    ("nilufer", "Bursa", (40.214, 28.972)),
    ("istanbul (anadolu)", "İstanbul (Anadolu)", (40.990, 29.029)),
    ("kartal", "İstanbul (Anadolu)", (40.889, 29.185)),
    ("tuzla", "İstanbul (Anadolu)", (40.816, 29.301)),
    ("pendik", "İstanbul (Anadolu)", (40.875, 29.233)),
    ("istanbul", "İstanbul (Avrupa)", (41.015, 28.979)),
    ("ikitelli", "İstanbul (Avrupa)", (41.069, 28.804)),
    ("beylikduzu", "İstanbul (Avrupa)", (41.001, 28.641)),
    ("ankara", "Ankara", (39.933, 32.859)),
    ("ostim", "Ankara", (39.972, 32.742)),
    ("ivedik", "Ankara", (39.992, 32.739)),
    ("izmir", "İzmir", (38.423, 27.143)),
    ("cigli", "İzmir", (38.496, 27.012)),
    ("tekirdag", "Tekirdağ", (40.978, 27.511)),
    ("corlu", "Tekirdağ", (41.159, 27.800)),
    ("sakarya", "Sakarya", (40.773, 30.394)),
    ("eskisehir", "Eskişehir", (39.776, 30.520)),
    ("konya", "Konya", (37.871, 32.484)),
    ("manisa", "Manisa", (38.619, 27.428)),
    ("denizli", "Denizli", (37.776, 29.086)),
    ("kayseri", "Kayseri", (38.731, 35.478)),
    ("gaziantep", "Gaziantep", (37.066, 37.383)),
    ("adana", "Adana", (37.000, 35.321)),
    ("mersin", "Mersin", (36.812, 34.641)),
    ("samsun", "Samsun", (41.286, 36.330)),
    ("antalya", "Antalya", (36.896, 30.713)),
]

_DEFAULT_CITIES = [
    "Bursa",
    "Kocaeli",
    "İstanbul (Avrupa)",
    "İstanbul (Anadolu)",
    "Ankara",
    "İzmir",
    "Sakarya",
    "Tekirdağ",
    "Eskişehir",
    "Konya",
]


def _fold(text_val: str | None) -> str:
    return (text_val or "").translate(_TR_FOLD).lower().strip()


def _city_coords(raw_city: str | None) -> tuple[float, float]:
    folded = _fold(raw_city)
    for needle, _, coords in _CITY_TABLE:
        if needle in folded:
            return coords
    return (40.189, 29.061)


def _category_stems(text_val: str | None) -> set[str]:
    folded = _fold(text_val)
    tokens: set[str] = set()
    for part in folded.replace("/", " ").replace("·", " ").replace("-", " ").split():
        clean = "".join(ch for ch in part if ch.isalnum())
        if len(clean) >= 3:
            tokens.add(clean[:5] if len(clean) >= 5 else clean)
    return tokens


def _categories_match(mat_cat: str | None, sup_cat: str | None, profile_cat: str | None) -> bool:
    mat_stems = _category_stems(mat_cat)
    sup_stems = _category_stems(sup_cat) | _category_stems(profile_cat)
    if not mat_stems or not sup_stems:
        return False
    return bool(mat_stems & sup_stems)


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lam = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lam / 2.0) ** 2
    return round(2.0 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a))), 2)


def _volume_discount_price(base_price: float, qty: float) -> float:
    if qty >= 250.0:
        return round(base_price * 0.94, 4)
    if qty >= 100.0:
        return round(base_price * 0.97, 4)
    return round(base_price, 4)


def _effective_price(
    nominal_price: float,
    vade_gun: int,
    annual_inflation: float,
    fire_rate: float,
    delay_prob: float,
) -> float:
    daily_fin = (1.0 + max(0.0, annual_inflation)) ** (1.0 / 365.0) - 1.0
    vade_b = (1.0 + daily_fin) ** max(0, vade_gun)
    fire_b = max(0.85, 1.0 - max(0.0, fire_rate))
    delay_c = 1.0 + 0.08 * max(0.0, delay_prob)
    return round(((nominal_price / vade_b) / fire_b) * delay_c, 2)


def _clamp(val: float, low: float, high: float) -> float:
    return max(low, min(high, val))


def _linear(x: list[float], w: list[list[float]], b: list[float]) -> list[float]:
    return [sum(xi * wi for xi, wi in zip(x, row_w)) + bi for row_w, bi in zip(w, b)]


def _layernorm_gelu(x: list[float], g: list[float], b: list[float], eps: float = 1e-5) -> list[float]:
    n = len(x)
    mean = sum(x) / n
    var = sum((xi - mean) * (xi - mean) for xi in x) / n
    inv_std = 1.0 / math.sqrt(var + eps)
    out: list[float] = []
    for xi, gi, bi in zip(x, g, b):
        h = ((xi - mean) * inv_std) * gi + bi
        out.append(0.5 * h * (1.0 + math.erf(h * _INV_SQRT2)))
    return out


class _MuseLiteModel:
    """Saf-Python `supplier_net_muse_weights.json` çalıştırıcı."""

    def __init__(self, payload: dict[str, object]) -> None:
        self.feat_mean: list[float] = [float(v) for v in payload["feat_mean"]]  # type: ignore[index]
        self.feat_std: list[float] = [float(v) for v in payload["feat_std"]]  # type: ignore[index]
        self.metrics: dict[str, object] = dict(payload.get("metrics", {}))  # type: ignore[arg-type]
        layers = payload["layers"]  # type: ignore[index]
        self.w0: list[list[float]] = layers["l0_weight"]  # type: ignore[index]
        self.b0: list[float] = layers["l0_bias"]  # type: ignore[index]
        self.ln1_w: list[float] = layers["ln1_weight"]  # type: ignore[index]
        self.ln1_b: list[float] = layers["ln1_bias"]  # type: ignore[index]
        self.w4: list[list[float]] = layers["l4_weight"]  # type: ignore[index]
        self.b4: list[float] = layers["l4_bias"]  # type: ignore[index]
        self.ln5_w: list[float] = layers["ln5_weight"]  # type: ignore[index]
        self.ln5_b: list[float] = layers["ln5_bias"]  # type: ignore[index]
        self.w7_row: list[float] = layers["l7_weight"][0]  # type: ignore[index]
        self.b7_val: float = float(layers["l7_bias"][0])  # type: ignore[index]

    def score_candidates(
        self,
        *,
        segment: str,
        requested_qty: float,
        max_stok: float,
        remaining_budget_tl: float,
        ref_effective_price: float,
        priority_note: str,
        candidates: list[dict[str, object]],
        temperature: float = 1.0,
    ) -> list[dict[str, object]]:
        if not candidates:
            return []
        ef_list = [max(1e-6, float(c["effective_price_tl"])) for c in candidates]
        mean_ef = sum(ef_list) / len(ef_list)
        min_ef = min(ef_list)
        ref_ef = ref_effective_price if ref_effective_price > 0.0 else mean_ef

        seg = segment.strip().lower()
        seg_k = 1.0 if seg == "kucuk" else 0.0
        seg_o = 1.0 if seg == "orta" else 0.0
        seg_b = 1.0 if seg == "buyuk" else 0.0

        est_order = max(0.0, requested_qty) * max(0.0, ref_ef)
        butce_baskisi = 1.0 if (est_order > 0.0 and remaining_budget_tl < est_order * 2.0) else 0.0

        note_l = priority_note.lower()
        not_fiyat = 1.0 if any(k in note_l for k in ("ucuz", "fiyat", "tasarruf", "maliyet")) else 0.0
        not_vade = 1.0 if any(k in note_l for k in ("vade", "nakit")) else 0.0
        not_hiz = 1.0 if any(k in note_l for k in ("acil", "hız", "hiz")) else 0.0
        not_kalite = 1.0 if any(k in note_l for k in ("kalite", "fire")) else 0.0

        logits: list[float] = []
        for c in candidates:
            ef = max(1e-6, float(c["effective_price_tl"]))
            f_age = 30 if c.get("invoice_age_days") is None else max(0, min(90, int(c["invoice_age_days"])))
            row = [
                _clamp((ref_ef - ef) / max(1e-6, ref_ef), -0.5, 0.5),
                _clamp((ef - min_ef) / max(1e-6, min_ef), 0.0, 0.5),
                _clamp((mean_ef - ef) / max(1e-6, mean_ef), -0.5, 0.5),
                _clamp(float(c["vade_gun"]) / 90.0, 0.0, 1.0),
                max(0.0, 1.0 - max(0, int(c["teslimat_suresi_gun"]) - 1) / 8.0),
                max(0.0, 1.0 - float(c["gecikme_olasiligi"]) / 0.35),
                max(0.0, 1.0 - float(c["fire_orani"]) / 0.06),
                max(0.0, 1.0 - f_age / 90.0),
                _clamp(float(c["distance_km"]) / max(1.0, float(c["service_radius_km"])), 0.0, 1.5),
                _clamp(float(c["moq_birim"]) / max(1.0, max_stok), 0.0, 1.5),
                _clamp(max(0, int(c["stockout_count"])) / 3.0, 0.0, 1.0),
                math.log1p(max(0, int(c["referrals_7d"]))) / 3.0,
                seg_k,
                seg_o,
                seg_b,
                butce_baskisi,
                not_fiyat,
                not_vade,
                not_hiz,
                not_kalite,
            ]
            x = [(v - m) / s for v, m, s in zip(row, self.feat_mean, self.feat_std)]
            h1 = _layernorm_gelu(_linear(x, self.w0, self.b0), self.ln1_w, self.ln1_b)
            h2 = _layernorm_gelu(_linear(h1, self.w4, self.b4), self.ln5_w, self.ln5_b)
            z = sum(hi * wi for hi, wi in zip(h2, self.w7_row)) + self.b7_val
            logits.append(z)

        t_safe = max(0.05, float(temperature))
        z_max = max(logits)
        exps = [math.exp(max(-60.0, min(0.0, (z - z_max) / t_safe))) for z in logits]
        tot = sum(exps)
        probs = [e / tot for e in exps]

        ranked = []
        for c, z, p in zip(candidates, logits, probs):
            ranked.append({
                **c,
                "logit": round(z, 4),
                "probability": round(p, 6),
                "probability_pct": round(p * 100.0, 2),
                "saving_pct_vs_current": round(
                    ((ref_ef - float(c["effective_price_tl"])) / max(1e-6, ref_ef)) * 100.0, 2
                ),
            })
        ranked.sort(key=lambda r: (-float(r["probability"]), -float(r["logit"]), float(r["effective_price_tl"])))
        pct_sum = round(sum(float(r["probability_pct"]) for r in ranked), 2)
        diff = round(100.0 - pct_sum, 2)
        if ranked and abs(diff) > 0.0:
            ranked[0]["probability_pct"] = round(float(ranked[0]["probability_pct"]) + diff, 2)
        return ranked


def _weighted_sample_without_replacement(items: list[tuple[str, float]], k: int, rng: random.Random) -> list[str]:
    if k <= 0 or not items:
        return []
    target = min(k, len(items))
    pool = [(tid, max(0.0, float(w))) for tid, w in items]
    chosen: list[str] = []
    for _ in range(target):
        tot = sum(w for _, w in pool)
        if tot <= 0.0:
            chosen.extend(rng.sample([tid for tid, _ in pool], target - len(chosen)))
            break
        r = rng.random() * tot
        acc = 0.0
        pick_idx = len(pool) - 1
        for i, (_, w) in enumerate(pool):
            acc += w
            if r <= acc:
                pick_idx = i
                break
        chosen.append(pool.pop(pick_idx)[0])
    return chosen


class RecommendRequest(BaseModel):
    material_id: str = Field(..., min_length=1, max_length=100)
    quantity: float = Field(100.0, gt=0.0, le=1_000_000.0)
    current_effective_price_tl: float = Field(0.0, ge=0.0, le=10_000_000.0)
    segment: Literal["kucuk", "orta", "buyuk"] = "orta"
    city: str = Field("Bursa", max_length=80)
    remaining_budget_tl: float = Field(180_000.0, ge=0.0, le=100_000_000.0)
    priority_note: str = Field("en dusuk fiyat oncelikli", max_length=240)
    temperature: float = Field(1.0, gt=0.05, le=5.0)
    seed: int | None = None


class SelectedSlot(BaseModel):
    supplier_id: str = Field(..., min_length=1, max_length=100)
    slot_type: Literal["db", "kesif"] = "db"
    probability_pct: float = Field(0.0, ge=0.0, le=100.0)
    quoted_unit_price_tl: float | None = Field(None, gt=0.0, le=10_000_000.0)
    vade_gun: int | None = Field(None, ge=0, le=365)
    delivery_days: int | None = Field(None, ge=1, le=90)
    in_stock: bool | None = None
    available_qty: float | None = Field(None, ge=0.0, le=10_000_000.0)


class CollectQuotesRequest(BaseModel):
    material_id: str = Field(..., min_length=1, max_length=100)
    quantity: float = Field(..., gt=0.0, le=1_000_000.0)
    current_effective_price_tl: float = Field(0.0, ge=0.0, le=10_000_000.0)
    selected: list[SelectedSlot] = Field(..., min_length=1, max_length=12)


class UpsertOfferRequest(BaseModel):
    supplier_id: str = Field(..., min_length=1, max_length=100)
    material_id: str = Field(..., min_length=1, max_length=100)
    unit_price_tl: float = Field(..., gt=0.0, le=10_000_000.0)
    stock_qty: float = Field(..., ge=0.0, le=10_000_000.0)
    vade_gun: int = Field(30, ge=0, le=365)
    delivery_days: int = Field(5, ge=1, le=90)
    moq_qty: float = Field(100.0, ge=0.0, le=1_000_000.0)
    reset_cooldown: bool = True


_MODEL_CACHE: _MuseLiteModel | None = None


def _get_model() -> _MuseLiteModel:
    global _MODEL_CACHE
    if _MODEL_CACHE is None:
        if not _WEIGHTS_PATH.exists():
            raise RuntimeError(f"Muse model ağırlık dosyası bulunamadı: {_WEIGHTS_PATH}")
        payload = json.loads(_WEIGHTS_PATH.read_text(encoding="utf-8"))
        _MODEL_CACHE = _MuseLiteModel(payload)
    return _MODEL_CACHE


def _load_org_context(conn: Connection, org_id) -> dict[str, object]:
    org = conn.execute(
        text("""
            SELECT id, slug, name, location, as_of, dataset
            FROM industrial.organizations
            WHERE id = :org
        """),
        {"org": org_id},
    ).mappings().first()
    if not org:
        raise HTTPException(404, "Organizasyon kaydı bulunamadı.")

    materials = [
        dict(r)
        for r in conn.execute(
            text("""
                SELECT m.id, m.sku, m.name, m.category, m.unit, m.specification,
                       m.production_line, m.supplier_id AS incumbent_id, m.lead_days,
                       m.safety, m.minimum_order, m.pack_size, m.previous_price, m.current_price,
                       COALESCE(i.on_hand, 0) AS on_hand, COALESCE(i.reserved, 0) AS reserved
                FROM industrial.materials m
                LEFT JOIN industrial.inventory i
                  ON i.organization_id = m.organization_id AND i.id = m.id
                WHERE m.organization_id = :org
                ORDER BY m.id
            """),
            {"org": org_id},
        ).mappings()
    ]

    suppliers = [
        dict(r)
        for r in conn.execute(
            text("""
                SELECT s.id, s.name, s.city, s.category, s.channel, s.directory_profile,
                       p.orders, p.on_time_percent, p.defect_percent, p.spend
                FROM industrial.suppliers s
                LEFT JOIN LATERAL (
                    SELECT sp.orders, sp.on_time_percent, sp.defect_percent, sp.spend
                    FROM industrial.supplier_performance sp
                    WHERE sp.organization_id = s.organization_id AND sp.supplier_id = s.id
                    ORDER BY sp.period_end DESC
                    LIMIT 1
                ) p ON TRUE
                WHERE s.organization_id = :org
                ORDER BY s.name
            """),
            {"org": org_id},
        ).mappings()
    ]

    muse_offers = [
        dict(r)
        for r in conn.execute(
            text("""
                SELECT supplier_id, material_id, unit_price, vade_gun, delivery_days,
                       stock_qty, moq_qty, service_radius_km,
                       invoice_updated_at, cooldown_until, stockout_count, source, updated_at
                FROM industrial.muse_supplier_offers
                WHERE organization_id = :org
            """),
            {"org": org_id},
        ).mappings()
    ]

    latest_purchases: dict[tuple[str, str], dict[str, object]] = {}
    for r in conn.execute(
        text("""
            SELECT DISTINCT ON (supplier_id, material_id)
                   supplier_id, material_id, unit_price, quantity, date, source
            FROM industrial.purchase_records
            WHERE organization_id = :org
            ORDER BY supplier_id, material_id, date DESC, synced_at DESC
        """),
        {"org": org_id},
    ).mappings():
        latest_purchases[(r["supplier_id"], r["material_id"])] = dict(r)

    latest_rfq_quotes: dict[tuple[str, str], dict[str, object]] = {}
    for r in conn.execute(
        text("""
            SELECT DISTINCT ON (cs.supplier_id, pr.material_id)
                   cs.supplier_id, pr.material_id, q.unit_price, q.available,
                   q.terms, q.created_at
            FROM industrial.quotations q
            JOIN industrial.campaign_suppliers cs
              ON cs.organization_id = q.organization_id AND cs.id = q.participant_id
            JOIN industrial.rfq_campaigns rc
              ON rc.organization_id = cs.organization_id AND rc.id = cs.campaign_id
            JOIN industrial.purchase_requests pr
              ON pr.organization_id = rc.organization_id AND pr.id = rc.request_id
            WHERE q.organization_id = :org
            ORDER BY cs.supplier_id, pr.material_id, q.created_at DESC
        """),
        {"org": org_id},
    ).mappings():
        latest_rfq_quotes[(r["supplier_id"], r["material_id"])] = dict(r)

    referrals_map: dict[str, int] = {
        r["supplier_id"]: int(r["cnt"])
        for r in conn.execute(
            text("""
                SELECT supplier_id, count(*)::int AS cnt
                FROM industrial.muse_recommendations
                WHERE organization_id = :org
                  AND created_at >= now() - interval '7 days'
                GROUP BY supplier_id
            """),
            {"org": org_id},
        ).mappings()
    }

    return {
        "org": dict(org),
        "materials": materials,
        "suppliers": suppliers,
        "muse_offers": {(r["supplier_id"], r["material_id"]): r for r in muse_offers},
        "purchases": latest_purchases,
        "rfq_quotes": latest_rfq_quotes,
        "referrals": referrals_map,
    }


def _resolve_offer_for_pair(
    *,
    mat: dict[str, object],
    sup: dict[str, object],
    offer_row: dict[str, object] | None,
    purchase_row: dict[str, object] | None,
    rfq_row: dict[str, object] | None,
    now_dt: datetime,
) -> dict[str, object]:
    mid = str(mat["id"])
    sid = str(sup["id"])
    lead_default = max(1, int(mat.get("lead_days") or 5))
    moq_default = float(mat.get("minimum_order") or 100.0)
    on_time = float(sup["on_time_percent"]) if sup.get("on_time_percent") is not None else 91.0
    defects = float(sup["defect_percent"]) if sup.get("defect_percent") is not None else 1.2
    delay_prob = round(_clamp((100.0 - on_time) / 100.0, 0.02, 0.35), 4)
    fire_rate = round(_clamp(defects / 100.0, 0.002, 0.08), 4)

    unit_price: float | None = None
    invoice_dt: datetime | None = None
    source = "kesif_havuzu"
    vade_gun = 30
    delivery_days = lead_default
    stock_qty = max(moq_default * 4.0, 500.0)
    moq_qty = moq_default
    service_radius_km = 650
    cooldown_until: datetime | None = None
    stockout_count = 0

    if offer_row is not None:
        vade_gun = int(offer_row["vade_gun"])
        delivery_days = int(offer_row["delivery_days"])
        stock_qty = float(offer_row["stock_qty"])
        moq_qty = float(offer_row["moq_qty"])
        service_radius_km = int(offer_row["service_radius_km"])
        cooldown_until = offer_row.get("cooldown_until")  # type: ignore[assignment]
        stockout_count = int(offer_row.get("stockout_count") or 0)
        if offer_row.get("unit_price") is not None:
            unit_price = float(offer_row["unit_price"])
            invoice_dt = offer_row.get("invoice_updated_at")  # type: ignore[assignment]
            source = str(offer_row.get("source") or "muse_offer")

    if unit_price is None and rfq_row is not None and rfq_row.get("unit_price") is not None:
        unit_price = float(rfq_row["unit_price"])
        invoice_dt = rfq_row.get("created_at")  # type: ignore[assignment]
        stock_qty = float(rfq_row.get("available") or stock_qty)
        terms = rfq_row.get("terms") or {}
        if isinstance(terms, dict) and terms.get("paymentDays") is not None:
            vade_gun = int(terms["paymentDays"])
        source = "rfq_quotation"

    if unit_price is None and purchase_row is not None and purchase_row.get("unit_price") is not None:
        unit_price = float(purchase_row["unit_price"])
        p_date = purchase_row.get("date")
        if p_date is not None:
            invoice_dt = datetime(p_date.year, p_date.month, p_date.day, tzinfo=UTC)  # type: ignore[attr-defined]
        source = "purchase_record"

    if unit_price is None and str(mat.get("incumbent_id") or "") == sid:
        unit_price = float(mat["current_price"])
        invoice_dt = now_dt - timedelta(days=5)
        source = "incumbent_erp"

    return {
        "supplier_id": sid,
        "material_id": mid,
        "unit_price_tl": unit_price,
        "vade_gun": vade_gun,
        "delivery_days": delivery_days,
        "stock_qty": stock_qty,
        "moq_qty": moq_qty,
        "service_radius_km": service_radius_km,
        "delay_prob": delay_prob,
        "fire_rate": fire_rate,
        "invoice_updated_at": invoice_dt,
        "cooldown_until": cooldown_until,
        "stockout_count": stockout_count,
        "source": source,
    }


def _candidate_suppliers_for_material(
    mat: dict[str, object],
    ctx: dict[str, object],
) -> list[dict[str, object]]:
    mid = str(mat["id"])
    mat_cat = str(mat.get("category") or "")
    incumbent = str(mat.get("incumbent_id") or "")
    muse_offers: dict[tuple[str, str], dict[str, object]] = ctx["muse_offers"]  # type: ignore[assignment]
    purchases: dict[tuple[str, str], dict[str, object]] = ctx["purchases"]  # type: ignore[assignment]
    rfq_quotes: dict[tuple[str, str], dict[str, object]] = ctx["rfq_quotes"]  # type: ignore[assignment]

    primary: list[dict[str, object]] = []
    secondary: list[dict[str, object]] = []
    for sup in ctx["suppliers"]:  # type: ignore[attr-defined]
        sid = str(sup["id"])
        dp = sup.get("directory_profile")
        dp_cat = dp.get("category") if isinstance(dp, dict) else None
        has_record = (sid, mid) in muse_offers or (sid, mid) in purchases or (sid, mid) in rfq_quotes
        if sid == incumbent or has_record or _categories_match(mat_cat, str(sup.get("category") or ""), dp_cat):
            primary.append(sup)
        else:
            secondary.append(sup)

    if len(primary) < 12:
        needed = 12 - len(primary)
        primary.extend(secondary[:needed])
    return primary


def routes(session, origin) -> APIRouter:
    """Mount tenant-scoped Muse 5+1 routes inside `/api/v2/industrial/muse`."""
    router = APIRouter(prefix="/muse", tags=["muse-recommender"])

    @router.get("/catalog")
    def get_catalog(request: Request) -> dict[str, object]:
        with session(request) as (conn, actor):
            ctx = _load_org_context(conn, actor.organization_id)
            now_dt = datetime.now(UTC)
            org = ctx["org"]  # type: ignore[assignment]
            materials = ctx["materials"]  # type: ignore[assignment]
            suppliers = ctx["suppliers"]  # type: ignore[assignment]
            muse_offers = ctx["muse_offers"]  # type: ignore[assignment]
            purchases = ctx["purchases"]  # type: ignore[assignment]
            rfq_quotes = ctx["rfq_quotes"]  # type: ignore[assignment]

            merged_offers: list[dict[str, object]] = []
            total_pairs = 0
            fresh_pairs = 0
            cutoff = now_dt - timedelta(days=90)

            for mat in materials:
                pool = _candidate_suppliers_for_material(mat, ctx)
                for sup in pool:
                    sid = str(sup["id"])
                    mid = str(mat["id"])
                    total_pairs += 1
                    resolved = _resolve_offer_for_pair(
                        mat=mat,
                        sup=sup,
                        offer_row=muse_offers.get((sid, mid)),
                        purchase_row=purchases.get((sid, mid)),
                        rfq_row=rfq_quotes.get((sid, mid)),
                        now_dt=now_dt,
                    )
                    inv_at = resolved["invoice_updated_at"]
                    is_fresh = resolved["unit_price_tl"] is not None and (inv_at is None or inv_at >= cutoff)
                    if is_fresh:
                        fresh_pairs += 1
                    merged_offers.append({
                        "supplier_id": sid,
                        "supplier_name": sup["name"],
                        "supplier_city": sup["city"],
                        "material_id": mid,
                        "material_sku": mat["sku"],
                        "material_name": mat["name"],
                        "unit_price_tl": resolved["unit_price_tl"],
                        "vade_gun": resolved["vade_gun"],
                        "delivery_days": resolved["delivery_days"],
                        "stock_qty": round(float(resolved["stock_qty"]), 2),
                        "moq_qty": round(float(resolved["moq_qty"]), 2),
                        "invoice_updated_at": inv_at.isoformat() if isinstance(inv_at, datetime) else None,
                        "cooldown_until": (
                            resolved["cooldown_until"].isoformat()
                            if isinstance(resolved["cooldown_until"], datetime)
                            else None
                        ),
                        "source": resolved["source"],
                    })

            recent_quotes = [
                {
                    "id": r["id"],
                    "request_id": r["request_id"],
                    "supplier_id": r["supplier_id"],
                    "supplier_name": r["supplier_name"],
                    "material_id": r["material_id"],
                    "material_sku": r["material_sku"],
                    "material_name": r["material_name"],
                    "slot_type": r["slot_type"],
                    "probability_pct": float(r["probability_pct"]),
                    "requested_qty": float(r["requested_qty"]),
                    "quoted_unit_price_tl": float(r["quoted_unit_price"]) if r["quoted_unit_price"] is not None else None,
                    "effective_price_tl": float(r["effective_price"]) if r["effective_price"] is not None else None,
                    "vade_gun": int(r["vade_gun"]),
                    "delivery_days": int(r["delivery_days"]),
                    "in_stock": bool(r["in_stock"]),
                    "status": r["status"],
                    "created_at": r["created_at"].isoformat(),
                }
                for r in conn.execute(
                    text("""
                        SELECT mr.*, s.name AS supplier_name, m.sku AS material_sku, m.name AS material_name
                        FROM industrial.muse_recommendations mr
                        JOIN industrial.suppliers s
                          ON s.organization_id = mr.organization_id AND s.id = mr.supplier_id
                        JOIN industrial.materials m
                          ON m.organization_id = mr.organization_id AND m.id = mr.material_id
                        WHERE mr.organization_id = :org
                        ORDER BY mr.created_at DESC
                        LIMIT 24
                    """),
                    {"org": actor.organization_id},
                ).mappings()
            ]

            model = _get_model()
            cities = list(dict.fromkeys([str(org["location"]).split(" ")[0], *_DEFAULT_CITIES]))

            return {
                "company": {
                    "id": str(org["id"]),
                    "slug": org["slug"],
                    "name": org["name"],
                    "location": org["location"],
                    "dataset": org["dataset"],
                },
                "materials": [
                    {
                        "id": m["id"],
                        "sku": m["sku"],
                        "name": m["name"],
                        "category": m["category"],
                        "unit": m["unit"],
                        "specification": m["specification"],
                        "incumbent_id": m["incumbent_id"],
                        "lead_days": int(m["lead_days"]),
                        "minimum_order": float(m["minimum_order"]),
                        "previous_price_tl": float(m["previous_price"]),
                        "current_price_tl": float(m["current_price"]),
                        "on_hand": float(m["on_hand"]),
                        "reserved": float(m["reserved"]),
                    }
                    for m in materials
                ],
                "suppliers": [
                    {
                        "id": s["id"],
                        "name": s["name"],
                        "city": s["city"],
                        "category": s["category"],
                        "channel": s["channel"],
                        "orders": int(s["orders"]) if s["orders"] is not None else 0,
                        "on_time_percent": float(s["on_time_percent"]) if s["on_time_percent"] is not None else None,
                        "defect_percent": float(s["defect_percent"]) if s["defect_percent"] is not None else None,
                    }
                    for s in suppliers
                ],
                "offers": merged_offers,
                "recent_quotes": recent_quotes,
                "cities": cities,
                "stats": {
                    "material_count": len(materials),
                    "supplier_count": len(suppliers),
                    "total_pairs": total_pairs,
                    "fresh_db_pairs": fresh_pairs,
                    "db_coverage_pct": round((fresh_pairs / max(1, total_pairs)) * 100.0, 1),
                },
                "model_metrics": model.metrics,
            }

    @router.post("/recommend")
    def recommend(request: Request, req: RecommendRequest) -> dict[str, object]:
        origin(request)
        with session(request) as (conn, actor):
            ctx = _load_org_context(conn, actor.organization_id)
            materials: list[dict[str, object]] = ctx["materials"]  # type: ignore[assignment]
            mat = next((m for m in materials if m["id"] == req.material_id), None)
            if not mat:
                raise HTTPException(404, f"Malzeme bulunamadı: {req.material_id}")

            now_dt = datetime.now(UTC)
            cutoff = now_dt - timedelta(days=90)
            req_coords = _city_coords(req.city)
            muse_offers: dict[tuple[str, str], dict[str, object]] = ctx["muse_offers"]  # type: ignore[assignment]
            purchases: dict[tuple[str, str], dict[str, object]] = ctx["purchases"]  # type: ignore[assignment]
            rfq_quotes: dict[tuple[str, str], dict[str, object]] = ctx["rfq_quotes"]  # type: ignore[assignment]
            referrals: dict[str, int] = ctx["referrals"]  # type: ignore[assignment]

            pool = _candidate_suppliers_for_material(mat, ctx)
            known_candidates: list[dict[str, object]] = []
            exploration_candidates: list[dict[str, object]] = []
            cooldown_excluded: list[str] = []

            for sup in pool:
                sid = str(sup["id"])
                resolved = _resolve_offer_for_pair(
                    mat=mat,
                    sup=sup,
                    offer_row=muse_offers.get((sid, req.material_id)),
                    purchase_row=purchases.get((sid, req.material_id)),
                    rfq_row=rfq_quotes.get((sid, req.material_id)),
                    now_dt=now_dt,
                )
                cd_until = resolved["cooldown_until"]
                if isinstance(cd_until, datetime) and cd_until > now_dt:
                    cooldown_excluded.append(sid)
                    continue

                sup_coords = _city_coords(str(sup["city"]))
                dist_km = _haversine_km(req_coords[0], req_coords[1], sup_coords[0], sup_coords[1])
                if float(resolved["stock_qty"]) > 0.0 and float(resolved["stock_qty"]) < req.quantity * 0.25:
                    continue

                unit_price = resolved["unit_price_tl"]
                inv_at = resolved["invoice_updated_at"]
                is_fresh = unit_price is not None and (inv_at is None or inv_at >= cutoff)

                if is_fresh and unit_price is not None:
                    nom = _volume_discount_price(float(unit_price), req.quantity)
                    eff = _effective_price(
                        nom,
                        int(resolved["vade_gun"]),
                        0.40,
                        float(resolved["fire_rate"]),
                        float(resolved["delay_prob"]),
                    )
                    inv_age = 0 if inv_at is None else max(0, (now_dt - inv_at).days)
                    known_candidates.append({
                        "supplier_id": sid,
                        "name": sup["name"],
                        "city": sup["city"],
                        "category": sup["category"],
                        "distance_km": dist_km,
                        "service_radius_km": int(resolved["service_radius_km"]),
                        "vade_gun": int(resolved["vade_gun"]),
                        "teslimat_suresi_gun": int(resolved["delivery_days"]),
                        "gecikme_olasiligi": float(resolved["delay_prob"]),
                        "fire_orani": float(resolved["fire_rate"]),
                        "moq_birim": float(resolved["moq_qty"]),
                        "stock_qty": round(float(resolved["stock_qty"]), 2),
                        "referrals_7d": int(referrals.get(sid, 0)),
                        "stockout_count": int(resolved["stockout_count"]),
                        "unit_price_tl": round(float(unit_price), 2),
                        "nominal_qty_price_tl": round(nom, 2),
                        "effective_price_tl": eff,
                        "invoice_age_days": inv_age,
                        "source": resolved["source"],
                        "is_incumbent": sid == str(mat.get("incumbent_id") or ""),
                    })
                else:
                    exploration_candidates.append({
                        "supplier_id": sid,
                        "name": sup["name"],
                        "city": sup["city"],
                        "category": sup["category"],
                        "distance_km": dist_km,
                        "service_radius_km": int(resolved["service_radius_km"]),
                        "vade_gun": int(resolved["vade_gun"]),
                        "teslimat_suresi_gun": int(resolved["delivery_days"]),
                        "gecikme_olasiligi": float(resolved["delay_prob"]),
                        "fire_orani": float(resolved["fire_rate"]),
                        "moq_birim": float(resolved["moq_qty"]),
                        "stock_qty": round(float(resolved["stock_qty"]), 2),
                        "referrals_7d": int(referrals.get(sid, 0)),
                        "stockout_count": int(resolved["stockout_count"]),
                        "unit_price_tl": None,
                        "nominal_qty_price_tl": None,
                        "effective_price_tl": None,
                        "invoice_age_days": None,
                        "source": "kesif_bilinmiyor",
                        "is_incumbent": sid == str(mat.get("incumbent_id") or ""),
                    })

            if not known_candidates:
                raise HTTPException(
                    409,
                    "Bu malzeme için veritabanında güncel tedarikçi fiyatı bulunamadı; 'Fiyat / Stok Güncelle' ile en az bir teklif ekleyin.",
                )

            ref_eff = (
                float(req.current_effective_price_tl)
                if req.current_effective_price_tl > 0.0
                else float(mat["current_price"]) * 1.03
            )
            max_stok = max(100.0, max(float(c["stock_qty"]) for c in known_candidates))
            model = _get_model()
            scored_db = model.score_candidates(
                segment=req.segment,
                requested_qty=req.quantity,
                max_stok=max_stok,
                remaining_budget_tl=req.remaining_budget_tl,
                ref_effective_price=ref_eff,
                priority_note=req.priority_note,
                candidates=known_candidates,
                temperature=req.temperature,
            )

            rng = random.Random(req.seed) if req.seed is not None else random.Random()
            db_count = 5 if exploration_candidates else min(6, len(scored_db))
            picked_db_ids = _weighted_sample_without_replacement(
                [(str(r["supplier_id"]), float(r["probability"])) for r in scored_db],
                min(db_count, len(scored_db)),
                rng,
            )
            by_id = {str(r["supplier_id"]): r for r in scored_db}
            selected_5_plus_1: list[dict[str, object]] = [
                {**by_id[sid], "slot_type": "db"} for sid in picked_db_ids
            ]

            if exploration_candidates:
                # Yakın mesafe, güvenilir teslimat ve düşük yönlendirme yükü olan keşif tedarikçisi seçilir
                exploration_candidates.sort(
                    key=lambda x: (
                        int(x["referrals_7d"]),
                        float(x["distance_km"]),
                        float(x["gecikme_olasiligi"]),
                    )
                )
                top_pool = exploration_candidates[: min(4, len(exploration_candidates))]
                weights = [1.0 / (1.0 + int(x["referrals_7d"]) + float(x["distance_km"]) / 500.0) for x in top_pool]
                pick_exp = rng.choices(top_pool, weights=weights, k=1)[0]
                selected_5_plus_1.append({
                    **pick_exp,
                    "slot_type": "kesif",
                    "probability_pct": 0.0,
                    "saving_pct_vs_current": None,
                })

            total_pool = len(known_candidates) + len(exploration_candidates)
            return {
                "material": {
                    "id": mat["id"],
                    "sku": mat["sku"],
                    "name": mat["name"],
                    "category": mat["category"],
                    "unit": mat["unit"],
                    "current_price_tl": float(mat["current_price"]),
                },
                "ref_effective_price_tl": round(ref_eff, 2),
                "db_coverage": {
                    "fresh_in_range": len(known_candidates),
                    "exploration_in_range": len(exploration_candidates),
                    "cooldown_excluded": cooldown_excluded,
                    "total_carrying_product": total_pool,
                    "coverage_pct": round((len(known_candidates) / max(1, total_pool)) * 100.0, 1),
                },
                "selected_5_plus_1": selected_5_plus_1,
                "all_db_probabilities": scored_db,
            }

    @router.post("/quotes/collect")
    def collect_quotes(request: Request, req: CollectQuotesRequest) -> dict[str, object]:
        origin(request)
        with session(request, write=True) as (conn, actor):
            ctx = _load_org_context(conn, actor.organization_id)
            materials: list[dict[str, object]] = ctx["materials"]  # type: ignore[assignment]
            mat = next((m for m in materials if m["id"] == req.material_id), None)
            if not mat:
                raise HTTPException(404, f"Malzeme bulunamadı: {req.material_id}")

            sup_map = {str(s["id"]): s for s in ctx["suppliers"]}  # type: ignore[attr-defined]
            muse_offers: dict[tuple[str, str], dict[str, object]] = ctx["muse_offers"]  # type: ignore[assignment]
            purchases: dict[tuple[str, str], dict[str, object]] = ctx["purchases"]  # type: ignore[assignment]
            rfq_quotes: dict[tuple[str, str], dict[str, object]] = ctx["rfq_quotes"]  # type: ignore[assignment]

            now_dt = datetime.now(UTC)
            request_id = f"MREQ-{uuid4().hex[:10].upper()}"
            ref_eff = (
                float(req.current_effective_price_tl)
                if req.current_effective_price_tl > 0.0
                else float(mat["current_price"]) * 1.03
            )
            results: list[dict[str, object]] = []
            db_updated: list[str] = []
            cooldown_triggered: list[str] = []

            for slot in req.selected:
                sup = sup_map.get(slot.supplier_id)
                if not sup:
                    raise HTTPException(404, f"Tedarikçi bulunamadı: {slot.supplier_id}")
                resolved = _resolve_offer_for_pair(
                    mat=mat,
                    sup=sup,
                    offer_row=muse_offers.get((slot.supplier_id, req.material_id)),
                    purchase_row=purchases.get((slot.supplier_id, req.material_id)),
                    rfq_row=rfq_quotes.get((slot.supplier_id, req.material_id)),
                    now_dt=now_dt,
                )

                vade_gun = int(slot.vade_gun if slot.vade_gun is not None else resolved["vade_gun"])
                delivery_days = int(slot.delivery_days if slot.delivery_days is not None else resolved["delivery_days"])
                avail_qty = float(slot.available_qty if slot.available_qty is not None else resolved["stock_qty"])

                if slot.in_stock is not None:
                    in_stock = slot.in_stock and avail_qty >= req.quantity * 0.25
                else:
                    in_stock = avail_qty >= req.quantity * 0.5

                if slot.quoted_unit_price_tl is not None:
                    list_price = float(slot.quoted_unit_price_tl)
                    quoted_price = list_price
                else:
                    base_p = (
                        float(resolved["unit_price_tl"])
                        if resolved["unit_price_tl"] is not None
                        else float(mat["current_price"]) * random.uniform(0.92, 1.06)
                    )
                    list_price = round(base_p, 2)
                    quoted_price = round(_volume_discount_price(list_price, req.quantity), 2)

                quote_id = f"MQ-{uuid4().hex[:10].upper()}"

                if not in_stock:
                    cooldown_until = now_dt + timedelta(days=4)
                    conn.execute(
                        text("""
                            INSERT INTO industrial.muse_recommendations (
                                organization_id, id, request_id, material_id, supplier_id,
                                slot_type, probability_pct, requested_qty,
                                quoted_unit_price, effective_price, vade_gun, delivery_days,
                                in_stock, status, created_at
                            ) VALUES (
                                :org, :id, :req_id, :mid, :sid,
                                :slot, :prob, :qty,
                                NULL, NULL, :vade, :dlv,
                                FALSE, 'stockout', :now_dt
                            )
                        """),
                        {
                            "org": actor.organization_id,
                            "id": quote_id,
                            "req_id": request_id,
                            "mid": req.material_id,
                            "sid": slot.supplier_id,
                            "slot": slot.slot_type,
                            "prob": round(slot.probability_pct, 2),
                            "qty": round(req.quantity, 4),
                            "vade": vade_gun,
                            "dlv": delivery_days,
                            "now_dt": now_dt,
                        },
                    )
                    conn.execute(
                        text("""
                            INSERT INTO industrial.muse_supplier_offers (
                                organization_id, supplier_id, material_id, unit_price,
                                vade_gun, delivery_days, stock_qty, moq_qty, service_radius_km,
                                invoice_updated_at, cooldown_until, stockout_count, source, updated_at
                            ) VALUES (
                                :org, :sid, :mid, :price,
                                :vade, :dlv, 0, :moq, :rad,
                                :inv_at, :cd, 1, 'stockout_report', :now_dt
                            )
                            ON CONFLICT (organization_id, supplier_id, material_id) DO UPDATE SET
                                stock_qty = 0,
                                cooldown_until = :cd,
                                stockout_count = industrial.muse_supplier_offers.stockout_count + 1,
                                updated_at = :now_dt
                        """),
                        {
                            "org": actor.organization_id,
                            "sid": slot.supplier_id,
                            "mid": req.material_id,
                            "price": resolved["unit_price_tl"],
                            "vade": vade_gun,
                            "dlv": delivery_days,
                            "moq": resolved["moq_qty"],
                            "rad": resolved["service_radius_km"],
                            "inv_at": resolved["invoice_updated_at"],
                            "cd": cooldown_until,
                            "now_dt": now_dt,
                        },
                    )
                    cooldown_triggered.append(slot.supplier_id)
                    results.append({
                        "quote_id": quote_id,
                        "supplier_id": slot.supplier_id,
                        "name": sup["name"],
                        "city": sup["city"],
                        "slot_type": slot.slot_type,
                        "probability_pct": round(slot.probability_pct, 2),
                        "in_stock": False,
                        "available_qty": round(avail_qty, 1),
                        "quoted_unit_price_tl": None,
                        "effective_price_tl": None,
                        "vade_gun": vade_gun,
                        "delivery_days": delivery_days,
                        "saving_tl": None,
                        "saving_pct": None,
                        "status": "stockout",
                    })
                    continue

                eff = _effective_price(
                    quoted_price,
                    vade_gun,
                    0.40,
                    float(resolved["fire_rate"]),
                    float(resolved["delay_prob"]),
                )
                saving_tl = round((ref_eff - eff) * req.quantity, 2)
                saving_pct = round(((ref_eff - eff) / max(1e-6, ref_eff)) * 100.0, 2)

                conn.execute(
                    text("""
                        INSERT INTO industrial.muse_recommendations (
                            organization_id, id, request_id, material_id, supplier_id,
                            slot_type, probability_pct, requested_qty,
                            quoted_unit_price, effective_price, vade_gun, delivery_days,
                            in_stock, status, created_at
                        ) VALUES (
                            :org, :id, :req_id, :mid, :sid,
                            :slot, :prob, :qty,
                            :q_price, :eff, :vade, :dlv,
                            TRUE, 'quoted', :now_dt
                        )
                    """),
                    {
                        "org": actor.organization_id,
                        "id": quote_id,
                        "req_id": request_id,
                        "mid": req.material_id,
                        "sid": slot.supplier_id,
                        "slot": slot.slot_type,
                        "prob": round(slot.probability_pct, 2),
                        "qty": round(req.quantity, 4),
                        "q_price": round(quoted_price, 2),
                        "eff": eff,
                        "vade": vade_gun,
                        "dlv": delivery_days,
                        "now_dt": now_dt,
                    },
                )
                conn.execute(
                    text("""
                        INSERT INTO industrial.muse_supplier_offers (
                            organization_id, supplier_id, material_id, unit_price,
                            vade_gun, delivery_days, stock_qty, moq_qty, service_radius_km,
                            invoice_updated_at, cooldown_until, stockout_count, source, updated_at
                        ) VALUES (
                            :org, :sid, :mid, :list_price,
                            :vade, :dlv, :stock, :moq, :rad,
                            :now_dt, NULL, 0, 'quote_feedback', :now_dt
                        )
                        ON CONFLICT (organization_id, supplier_id, material_id) DO UPDATE SET
                            unit_price = :list_price,
                            vade_gun = :vade,
                            delivery_days = :dlv,
                            stock_qty = :stock,
                            invoice_updated_at = :now_dt,
                            cooldown_until = NULL,
                            source = 'quote_feedback',
                            updated_at = :now_dt
                    """),
                    {
                        "org": actor.organization_id,
                        "sid": slot.supplier_id,
                        "mid": req.material_id,
                        "list_price": round(list_price, 2),
                        "vade": vade_gun,
                        "dlv": delivery_days,
                        "stock": round(avail_qty, 4),
                        "moq": resolved["moq_qty"],
                        "rad": resolved["service_radius_km"],
                        "now_dt": now_dt,
                    },
                )
                db_updated.append(slot.supplier_id)
                results.append({
                    "quote_id": quote_id,
                    "supplier_id": slot.supplier_id,
                    "name": sup["name"],
                    "city": sup["city"],
                    "slot_type": slot.slot_type,
                    "probability_pct": round(slot.probability_pct, 2),
                    "in_stock": True,
                    "available_qty": round(avail_qty, 1),
                    "quoted_unit_price_tl": round(quoted_price, 2),
                    "list_unit_price_tl": round(list_price, 2),
                    "effective_price_tl": eff,
                    "vade_gun": vade_gun,
                    "delivery_days": delivery_days,
                    "saving_tl": saving_tl,
                    "saving_pct": saving_pct,
                    "status": "quoted",
                })

            results.sort(
                key=lambda x: (
                    0 if x["in_stock"] else 1,
                    float(x["effective_price_tl"]) if x["effective_price_tl"] is not None else 1e9,
                )
            )
            return {
                "request_id": request_id,
                "ref_effective_price_tl": round(ref_eff, 2),
                "quotes": results,
                "db_updated": db_updated,
                "cooldown_triggered": cooldown_triggered,
            }

    @router.post("/quotes/{quote_id}/accept")
    def accept_quote(request: Request, quote_id: str) -> dict[str, object]:
        origin(request)
        with session(request, write=True) as (conn, actor):
            row = conn.execute(
                text("""
                    SELECT mr.*, o.dataset, o.as_of
                    FROM industrial.muse_recommendations mr
                    JOIN industrial.organizations o ON o.id = mr.organization_id
                    WHERE mr.organization_id = :org AND mr.id = :qid
                """),
                {"org": actor.organization_id, "qid": quote_id},
            ).mappings().first()
            if not row:
                raise HTTPException(404, "Teklif kaydı bulunamadı.")
            if not row["in_stock"] or row["quoted_unit_price"] is None:
                raise HTTPException(409, "Stok dışı teklif satın alma olarak onaylanamaz.")

            conn.execute(
                text("""
                    UPDATE industrial.muse_recommendations
                    SET status = 'accepted'
                    WHERE organization_id = :org AND id = :qid
                """),
                {"org": actor.organization_id, "qid": quote_id},
            )

            purchase_saved = False
            purchase_id = f"MUSE-{quote_id[:20]}"
            if row["dataset"] == "live":
                qty = Decimal(str(row["requested_qty"])).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
                unit_p = Decimal(str(row["quoted_unit_price"])).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                total = (qty * unit_p).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                conn.execute(
                    text("""
                        INSERT INTO industrial.purchase_records (
                            organization_id, id, material_id, supplier_id,
                            date, quantity, unit_price, total, currency, source, synced_at
                        ) VALUES (
                            :org, :pid, :mid, :sid,
                            :dt, :qty, :unit_p, :total, 'TRY', 'muse_quote', now()
                        )
                        ON CONFLICT (organization_id, id) DO NOTHING
                    """),
                    {
                        "org": actor.organization_id,
                        "pid": purchase_id,
                        "mid": row["material_id"],
                        "sid": row["supplier_id"],
                        "dt": row["as_of"],
                        "qty": qty,
                        "unit_p": unit_p,
                        "total": total,
                    },
                )
                purchase_saved = True

            return {
                "accepted_quote_id": quote_id,
                "status": "accepted",
                "purchase_id": purchase_id if purchase_saved else None,
                "recorded_in_ledger": purchase_saved,
            }

    @router.post("/offers/upsert")
    def upsert_offer(request: Request, req: UpsertOfferRequest) -> dict[str, object]:
        origin(request)
        with session(request, write=True) as (conn, actor):
            exists = conn.scalar(
                text("""
                    SELECT EXISTS(
                        SELECT 1
                        FROM industrial.suppliers s, industrial.materials m
                        WHERE s.organization_id = :org AND s.id = :sid
                          AND m.organization_id = :org AND m.id = :mid
                    )
                """),
                {"org": actor.organization_id, "sid": req.supplier_id, "mid": req.material_id},
            )
            if not exists:
                raise HTTPException(404, "Seçilen tedarikçi veya malzeme bu kurumda bulunamadı.")

            now_dt = datetime.now(UTC)
            conn.execute(
                text("""
                    INSERT INTO industrial.muse_supplier_offers (
                        organization_id, supplier_id, material_id, unit_price,
                        vade_gun, delivery_days, stock_qty, moq_qty, service_radius_km,
                        invoice_updated_at, cooldown_until, stockout_count, source, updated_at
                    ) VALUES (
                        :org, :sid, :mid, :price,
                        :vade, :dlv, :stock, :moq, 650,
                        :now_dt, NULL, 0, 'manual_erp', :now_dt
                    )
                    ON CONFLICT (organization_id, supplier_id, material_id) DO UPDATE SET
                        unit_price = :price,
                        vade_gun = :vade,
                        delivery_days = :dlv,
                        stock_qty = :stock,
                        moq_qty = :moq,
                        invoice_updated_at = :now_dt,
                        cooldown_until = CASE WHEN :reset_cd THEN NULL ELSE industrial.muse_supplier_offers.cooldown_until END,
                        stockout_count = CASE WHEN :reset_cd THEN 0 ELSE industrial.muse_supplier_offers.stockout_count END,
                        source = 'manual_erp',
                        updated_at = :now_dt
                """),
                {
                    "org": actor.organization_id,
                    "sid": req.supplier_id,
                    "mid": req.material_id,
                    "price": round(req.unit_price_tl, 2),
                    "vade": req.vade_gun,
                    "dlv": req.delivery_days,
                    "stock": round(req.stock_qty, 4),
                    "moq": round(req.moq_qty, 4),
                    "reset_cd": req.reset_cooldown,
                    "now_dt": now_dt,
                },
            )
            return {
                "ok": True,
                "supplier_id": req.supplier_id,
                "material_id": req.material_id,
                "unit_price_tl": round(req.unit_price_tl, 2),
                "stock_qty": round(req.stock_qty, 2),
            }

    return router
