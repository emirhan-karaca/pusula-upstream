"""Project public jury quantities from the versioned synthetic ERP file for the offline UI."""

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "backend/app/industrial/data/synthetic_erp.json"
TARGET = ROOT / "frontend/src/features/industrial/mock/jury.json"


def jury_quantities() -> dict[str, int]:
    feed = json.loads(SOURCE.read_text(encoding="utf-8"))
    company = next(
        row for row in feed["organizations"] if row["company"]["slug"] == "demirtas"
    )
    campaign = company["campaign"]
    material_id = campaign["material_id"]
    material = next(row for row in company["materials"] if row["id"] == material_id)
    stock = next(row for row in company["inventory"] if row["id"] == material_id)
    history = next(
        row for row in company["histories"] if row["material_id"] == material_id
    )
    daily = set(history["daily_out"])
    if len(daily) != 1:
        raise ValueError(
            "The offline jury scenario requires a constant daily consumption series."
        )
    quantities = {
        "available": stock["on_hand"] - stock["reserved"],
        "daily": daily.pop(),
        "safety": material["safety"],
        "leadDays": material["lead_days"],
        "targetDays": material["target_days"],
        "campaignQuantity": campaign["quantity"],
    }
    if any(type(value) is not int or value < 0 for value in quantities.values()):
        raise ValueError(
            "Expected whole, nonnegative quantities for the bearing scenario."
        )
    return quantities


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    expected = json.dumps(jury_quantities(), indent=2) + "\n"
    if args.check:
        if expected != TARGET.read_text(encoding="utf-8"):
            raise SystemExit(
                "Refresh the synthetic UI quantities with scripts/update_jury_fixture.py"
            )
    else:
        TARGET.write_text(expected, encoding="utf-8")
