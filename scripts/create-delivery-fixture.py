"""Generate disposable records for the clean-install browser test."""

import argparse
import csv
import json
from datetime import date, timedelta
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    destination = parser.parse_args().directory
    destination.mkdir(parents=True, exist_ok=True)
    today = date.today()
    rows = [
        dict(type="supplier", id="SUP-01", name="Eksen Test Tedarik", city="Bursa", category="Rulman"),
        dict(type="material", id="MAT-01", sku="RUL-6205", name="6205 2RS Rulman", category="Rulman",
             unit="adet", specification="6205 2RS", production_line="Montaj hattı",
             supplier_id="SUP-01", lead_days=12, safety=60, target_days=28, minimum_order=10, pack_size=10),
        dict(type="stock", id="MAT-01", as_of=today, on_hand=110),
        dict(type="purchase", id="PO-01", material_id="MAT-01", supplier_id="SUP-01",
             date=today - timedelta(days=9), quantity=250, unit_price="38.90"),
    ]
    for day in range(1, 25):
        rows.append(dict(type="movement", id=f"CON-{day:02}", material_id="MAT-01",
                         date=today - timedelta(days=day), kind="consumption", quantity=-20))
    with (destination / "records.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(dict.fromkeys(key for row in rows for key in row)))
        writer.writeheader()
        writer.writerows(rows)
    pilot = {
        "slug": "teslimat-testi", "name": "Pusula Test Atölyesi", "location": "Bursa",
        "username": "delivery-planner", "display_name": "Test Planlamacısı",
        "request": {"material_id": "MAT-01", "quantity": 300,
                    "deadline": str(today + timedelta(days=14)), "destination": "Bursa",
                    "certificate": "ISO 9001", "supplier_ids": ["SUP-01"]},
        "verified_supplier_emails": {"SUP-01": "supplier@example.invalid"},
    }
    (destination / "pilot.json").write_text(json.dumps(pilot, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
