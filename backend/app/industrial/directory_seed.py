"""Public synthetic catalog declarations, independent of stock and quotation data."""

import json
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection

# Catalog model, dimensions, material and tolerance come from the synthetic directory.
PRODUCTS = {
    "rul": ("6205-2RS", "25x52x15 mm", "100Cr6", "C3", "6205-2RS / C3, çift keçeli"),
    "pnm": ("P50-200", "50x200 mm", "Al", "ISO 15552", "Silindir 50 mm, strok 200 mm"),
    "kes": ("CNMG 120408", "12 mm", "karbür", "ISO M", "CNMG 120408, karbür"),
    "sac": ("S235", "2x1500x3000 mm", "S235", "EN 10051", "S235, 2 mm, 1500 × 3000"),
    "cvt": ("DIN 912", "M8x25", "8.8", "6g", "DIN 912 M8×25, sınıf 8.8"),
    "alu": ("40-4063", "40x40 mm", "EN AW-6063", "T5", "40 × 40 mm, EN AW-6063"),
    "sns": ("M18-PNP", "M18", "paslanmaz", "10–30 VDC", "M18, PNP NO, 10–30 VDC"),
}


def seed_directory(conn: Connection, org: UUID, company: dict) -> None:
    incumbent = {m["supplier_id"]: m["id"] for m in company["materials"]}
    material_rows = {m["id"]: m for m in company["materials"]}
    requirements = {}
    for key, (model, dimensions, alloy, tolerance, _) in PRODUCTS.items():
        if key not in material_rows:
            continue
        m = material_rows[key]
        requirements[key] = {
            "code": m["sku"],
            "model": model,
            "dimensions": dimensions,
            "material": alloy,
            "tolerance": tolerance,
        }
        conn.execute(
            text(
                "UPDATE industrial.materials SET discovery_requirements=CAST(:p AS jsonb) WHERE organization_id=:o AND id=:id AND discovery_requirements IS NULL"
            ),
            {"o": org, "id": key, "p": json.dumps(requirements[key])},
        )
    for supplier in company["suppliers"]:
        sid = supplier["id"]
        product = incumbent.get(
            sid, "rul" if supplier["category"] in {"Rulman", "Rulmanlar"} else None
        )
        if product is None or product not in requirements:
            continue
        fields = dict(
            requirements[product], specification=PRODUCTS[product][4], brand="Sentetik Teknik"
        )
        if sid in {"B", "s7", "s11"}:
            fields.pop("tolerance")
        if company["company"]["slug"] == "atlas" and sid == "s9":
            fields["model"] = "6206-ZZ"
        profile = {
            "category": material_rows[product]["category"],
            "fields": fields,
            "certificates": ["ISO 9001"],
            "region": "TR",
            "kind": "manufacturer" if sid in incumbent else "distributor",
            "syntheticChannel": sid != "mar",
            "source": "synthetic-catalog-v1",
            "asOf": company["company"]["as_of"],
        }
        conn.execute(
            text(
                "UPDATE industrial.suppliers SET directory_profile=CAST(:p AS jsonb) WHERE organization_id=:o AND id=:id AND directory_profile IS NULL"
            ),
            {"o": org, "id": sid, "p": json.dumps(profile)},
        )
