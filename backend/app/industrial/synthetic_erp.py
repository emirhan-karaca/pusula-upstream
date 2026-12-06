"""A local ERP feed shared by bootstrap and sync, independent of the frontend bundle."""

import json
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from app.industrial.erp_contract import ERPBatch

DEFAULT_FEED = Path(__file__).parent / "data" / "synthetic_erp.json"


def read_feed(path: Path = DEFAULT_FEED):
    with path.open(encoding="utf-8") as source:
        document = json.load(source, parse_float=Decimal)
    if document["revision"] != 1:
        raise ValueError("Unknown synthetic ERP format")
    return document["organizations"]


def batch_for(company: dict) -> ERPBatch:
    first = date.fromisoformat(company["history_start"])
    as_of = date.fromisoformat(company["company"]["as_of"])
    movements = list(company["receipt_history"])
    for history in company["histories"]:
        material_id = history["material_id"]
        if first + timedelta(days=len(history["daily_out"])) != as_of:
            raise ValueError("Synthetic ERP history must end at the opening balance")
        for step, quantity in enumerate(history["daily_out"]):
            if quantity == 0:
                continue
            day = first + timedelta(days=step)
            movements.append(
                {
                    "id": f"OUT-{material_id}-{day.isoformat()}",
                    "material_id": material_id,
                    "date": day,
                    "kind": "consumption",
                    "quantity": -quantity,
                }
            )
    return ERPBatch(
        materials=company["materials"],
        inventory=company["inventory"],
        stock_movements=movements,
        open_purchase_orders=company["open_purchase_orders"],
        expected_arrivals=company["expected_arrivals"],
        production_requirements=company["production_requirements"],
    )


class SyntheticERPConnector:
    source = "synthetic"

    def __init__(self, slug: str, path: Path = DEFAULT_FEED):
        self.slug = slug
        self.path = path

    def fetch(self) -> ERPBatch:
        company = next(
            company
            for company in read_feed(self.path)
            if company["company"]["slug"] == self.slug
        )
        return batch_for(company)
