import subprocess
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from app.industrial.erp_contract import (
    Arrival,
    Inventory,
    OpenOrder,
    ProductionNeed,
    StockMovement,
)
from app.industrial.forecast import backtest, daily_history, forecast
from app.industrial.synthetic_erp import SyntheticERPConnector
from pydantic import ValidationError

AS_OF = date(2026, 12, 5)


def test_offline_jury_fixture_matches_synthetic_erp():
    script = Path(__file__).resolve().parents[2] / "scripts/update_jury_fixture.py"
    subprocess.run([sys.executable, str(script), "--check"], check=True)


@pytest.fixture
def bearing():
    batch = SyntheticERPConnector("demirtas").fetch()
    return (
        batch.materials[0],
        batch.inventory[0],
        [move for move in batch.stock_movements if move.material_id == "rul"],
    )


def run(bearing, orders=(), arrivals=(), needs=()):
    return forecast(*bearing, list(orders), list(arrivals), list(needs))


def test_jury_case_and_order_policy_are_independent(bearing):
    result = run(bearing)
    assert result.daily == 140 and result.weekly == 980
    assert result.history_days == 98 and result.confidence == "normal"
    assert result.out_date == result.physical_out_date == date(2026, 12, 11)
    assert result.cover_days == 6 and result.safety_days == 1
    assert result.reorder_point == 1820 and result.reorder_date == AS_OF
    assert result.safety_date == date(2026, 12, 6)
    assert result.lead_calendar_days == 8 and result.lead_risk is True
    assert result.suggested == 4100
    assert all(
        metric.mae == metric.wape == metric.stockout_mae_days == 0
        for metric in result.metrics.values()
    )


def test_receipt_counted_once_and_delays_only_when_arrival_is_usable(bearing):
    eta = AS_OF + timedelta(days=4)
    order = OpenOrder(id="po", material_id="rul", remaining=420, due_date=eta)
    receipt = Arrival(
        id="first", material_id="rul", quantity=210, date=eta, order_id="po"
    )
    result = run(bearing, [order], [receipt])
    assert sum(line.quantity for line in result.expected_arrivals) == 420
    assert result.cover_days == 9 and result.points[4].expected == 700
    assert result.lead_risk is False
    late = order.model_copy(update={"due_date": AS_OF - timedelta(days=1)})
    result = run(bearing, [late])
    assert result.overdue_arrivals == 1 and result.cover_days == 6


def test_reservations_and_overlapping_production_orders(bearing):
    material, stock, movements = bearing
    stock = stock.model_copy(update={"reserved": Decimal(100)})
    needs = [
        ProductionNeed(
            id="job",
            material_id="rul",
            date=AS_OF + timedelta(days=1),
            quantity=200,
            reserved=100,
        ),
        ProductionNeed(
            id="extra",
            material_id="rul",
            date=AS_OF + timedelta(days=1),
            quantity=10,
            kind="incremental",
        ),
    ]
    result = run((material, stock, movements), needs=needs)
    assert result.points[0].expected == 740
    assert result.points[1].expected == 630  # 740 - (max(140, 200) + 10 - 100)
    assert result.reorder_point == 1790
    assert result.weekly == 950


def test_linear_model_and_future_rows_excluded(bearing):
    material, stock, _ = bearing
    moves = [
        StockMovement(
            id=f"out-{n}",
            material_id="rul",
            date=AS_OF - timedelta(days=90 - n),
            kind="consumption",
            quantity=-(50 + n),
        )
        for n in range(90)
    ]
    result = run((material, stock, moves))
    assert result.method == "linear_regression" and result.daily == 140
    assert result.weekly == 1001 and result.metrics["linear_regression"].mae == 0
    future = StockMovement(
        id="future", material_id="rul", date=AS_OF, kind="consumption", quantity=-9999
    )
    assert run((material, stock, [*moves, future])) == result
    assert daily_history(AS_OF, moves)[-1] == 139


def test_varying_intermittent_and_missing_history(bearing):
    batch = SyntheticERPConnector("demirtas").fetch()
    results = {
        material.id: run(
            (
                material,
                stock,
                [
                    move
                    for move in batch.stock_movements
                    if move.material_id == material.id
                ],
            )
        )
        for material, stock in zip(batch.materials, batch.inventory)
    }
    assert results["kes"].daily != results["pnm"].daily
    assert results["kes"].metrics["naive"].mae > 0
    assert results["sns"].confidence in {"low", "insufficient"}
    material, stock, moves = bearing
    result = run((material, stock, moves[-4:]))
    assert result.confidence == "insufficient"
    assert (
        result.out_date is None
        and result.reorder_point is None
        and result.daily is None
    )
    metrics, _ = backtest([Decimal(0)] * 60)
    assert metrics["naive"].wape is None


def test_business_lead_and_decimal_pack_rounding(bearing):
    material, stock, movements = bearing
    material = material.model_copy(
        update={
            "lead_days": 2,
            "lead_unit": "business",
            "pack_size": Decimal("25"),
            "minimum_order": Decimal(5000),
        }
    )
    result = run((material, stock, movements))
    assert result.lead_date == date(2026, 12, 8) and result.lead_calendar_days == 3
    assert result.reorder_point == 1120 and result.suggested == 5000


@pytest.mark.parametrize(
    ("kind", "value"), [("consumption", 5), ("receipt", -1), ("adjustment", 0)]
)
def test_invalid_signed_movement(kind, value):
    with pytest.raises(ValidationError):
        StockMovement(
            id="movement", material_id="rul", date=AS_OF, kind=kind, quantity=value
        )


def test_negative_balance_and_excess_reservation_are_rejected():
    with pytest.raises(ValidationError):
        Inventory(id="rul", as_of=AS_OF, on_hand=-1)
    with pytest.raises(ValidationError):
        Inventory(id="rul", as_of=AS_OF, on_hand=1, reserved=2)
