"""Operator-only provisioning of private offline counterpart mailboxes."""

import json
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
from hmac import digest
from io import BytesIO
from pathlib import Path
from uuid import UUID

from PIL import Image, ImageDraw
from sqlalchemy import text
from sqlalchemy.engine import Connection

# Different counterpart policies for the synthetic directory, never added to a worker prompt.
BEHAVIORS = {
    "A": "image",
    "B": "missing_payment",
    "C": "audio",
    "D": "revision",
    "s5": "partial",
    "s6": "unavailable",
    "s7": "wrong_product",
    "s8": "alternative",
    "s9": "late",
    "s10": "missing_warranty",
    "s11": "no_response",
    "s12": "nda",
    "s13": "commitment",
    "s14": "conflict",
    "s15": "unsafe",
    "s16": "short_stock",
    "s17": "missing_freight",
    "s18": "foreign_currency",
    "s19": "unknown_spec",
    "s20": "restricted_terms",
    "s21": "request_competitor",
}


def quote_image(code: str, price: str, currency: str) -> bytes:
    img = Image.new("RGB", (560, 150), "white")
    draw = ImageDraw.Draw(img)
    for i, line in enumerate(
        ("SYNTHETIC QUOTATION", code, "Unit price: " + price + " " + currency)
    ):
        draw.text((24, 20 + 36 * i), line, fill="black", font_size=22)
    out = BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def seed_mailboxes(conn: Connection, org: UUID, company: dict, secret: str) -> None:
    # Commercial values use an operator-held seed. A scoped login cannot derive them from public ids.
    existing = set(
        conn.scalars(
            text(
                "SELECT supplier_id FROM supplier_sim.mailboxes WHERE organization_id=:o"
            ),
            {"o": org},
        )
    )
    incumbent = {m["supplier_id"]: m for m in company["materials"]}
    bearing = next(m for m in company["materials"] if m["id"] == "rul")
    for supplier in company["suppliers"]:
        sid = supplier["id"]
        if sid in existing:
            continue
        material = incumbent.get(sid, bearing)
        sample = int.from_bytes(
            digest(secret.encode(), f"{org}/{sid}".encode(), sha256)[:4], "big"
        )
        price = str((Decimal(15000 + sample % 2400) / 100).quantize(Decimal(".01")))
        behavior = BEHAVIORS.get(sid, "complete")
        day = date.fromisoformat(company["campaign"]["deadline"])
        fields = {
            "code": material["sku"],
            "technical": "conforming",
            "stock": str(5000 + sample % 2000),
            "offered": str(5000 + sample % 2000),
            "unitPrice": price,
            "currency": "TRY",
            "discountPct": "2",
            "vatPct": "20",
            "freight": "150.00",
            "minimum": "100",
            "pack": "10",
            "delivery": str(day - timedelta(days=1)),
            "partial": "not_needed",
            "paymentDays": "30",
            "depositPct": "0",
            "warranty": "24 months",
            "returns": "30 days",
            "validUntil": str(day + timedelta(days=15)),
        }
        if behavior in {"short_stock", "partial"}:
            fields.update(
                stock="1750",
                offered="1750",
                partial="two lots" if behavior == "partial" else "unavailable",
            )
        if behavior == "unavailable":
            fields.update(stock="0", offered="0")
        if behavior in {"wrong_product", "alternative"}:
            fields.update(code="ALT-6206", technical="different")
        if behavior == "unknown_spec":
            fields["technical"] = "unconfirmed"
        if behavior == "late":
            fields["delivery"] = str(day + timedelta(days=5))
        if behavior == "foreign_currency":
            fields["currency"] = "EUR"
        if behavior == "conflict":
            fields["declaredNet"] = "1.00"
        conn.execute(
            text("""INSERT INTO supplier_sim.mailboxes(organization_id,supplier_id,behavior,facts,image,audio,delay_ms)
                     VALUES(:o,:s,:b,CAST(:f AS jsonb),:image,:audio,:delay)"""),
            {
                "o": org,
                "s": sid,
                "b": behavior,
                "f": json.dumps(fields),
                "image": quote_image(fields["code"], price, "TRY")
                if behavior == "image"
                else None,
                "audio": (
                    Path(__file__).with_name("data") / "synthetic-payment.wav"
                ).read_bytes()
                if behavior == "audio"
                else None,
                "delay": 25 + sample % 90,
            },
        )
