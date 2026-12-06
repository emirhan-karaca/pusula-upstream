"""Deterministic daily inventory forecasts. No I/O or model providers."""

from collections import defaultdict
from datetime import date, timedelta
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from typing import Literal

from pydantic import BaseModel

from app.industrial.erp_contract import (
    Arrival,
    Inventory,
    Material,
    OpenOrder,
    ProductionNeed,
    StockMovement,
)

ZERO = Decimal(0)
ONE = Decimal(1)
VERSION = "rolling-v1.2"
HISTORY_DAYS = 120
HORIZON = 180
CHART_DAYS = 21
SCORE_DAYS = 28
MIN_TRAIN = 28
OUTAGE_WINDOW = 14
METHODS = ("naive", "moving_average", "exponential_smoothing", "linear_regression")


class ErrorMetrics(BaseModel):
    windows: int
    mae: Decimal
    wape: Decimal | None
    stockout_mae_days: Decimal | None
    stockout_windows: int
    stockout_missed: int
    stockout_false_alarm: int


class Projection(BaseModel):
    date: date
    expected: Decimal
    lower: Decimal
    upper: Decimal


class ExpectedReceipt(BaseModel):
    date: date
    quantity: Decimal
    reference: str


class Forecast(BaseModel):
    as_of: date
    method: str | None = None
    confidence: Literal["normal", "low", "insufficient"] = "insufficient"
    history_days: int = 0
    sources: list[str] = []
    metrics: dict[str, ErrorMetrics] = {}
    daily: Decimal | None = None
    weekly: Decimal | None = None
    base_days: int | None = None
    cover_days: int | None = None
    safety_days: int | None = None
    safety_date: date | None = None
    out_date: date | None = None
    physical_out_date: date | None = None
    earliest_out_days: int | None = None
    latest_out_days: int | None = None
    reorder_point: Decimal | None = None
    reorder_date: date | None = None
    suggested: Decimal | None = None
    lead_date: date
    lead_calendar_days: int
    lead_risk: bool | None = None
    level: Literal["critical", "late", "watch", "ok", "unknown"] = "unknown"
    points: list[Projection] = []
    expected_arrivals: list[ExpectedReceipt] = []
    overdue_arrivals: int = 0


def rounded(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)


def average(values: list[Decimal]) -> Decimal:
    return sum(values, ZERO) / len(values)


def predict(method: str, history: list[Decimal], days: int) -> list[Decimal]:
    if method == "naive":
        return [history[-1]] * days
    if method == "moving_average":
        return [average(history[-7:])] * days
    if method == "exponential_smoothing":
        level = history[0]
        alpha = Decimal("0.3")
        for value in history[1:]:
            level = alpha * value + (ONE - alpha) * level
        return [level] * days

    recent = history[-28:]
    center = Decimal(len(recent) - 1) / 2
    mean = average(recent)
    variance = sum(((index - center) ** 2 for index in range(len(recent))), ZERO)
    slope = (
        sum(
            ((index - center) * (value - mean) for index, value in enumerate(recent)),
            ZERO,
        )
        / variance
    )
    cap = max(recent) * 2
    return [
        max(ZERO, min(cap, mean + slope * (center + step)))
        for step in range(1, days + 1)
    ]


def crossing(
    opening: Decimal,
    demands: list[Decimal],
    incoming: dict[int, Decimal],
    threshold=ZERO,
) -> int | None:
    balance = opening + incoming.get(0, ZERO)
    if balance <= threshold:
        return 0
    for step, demand in enumerate(demands, start=1):
        balance += incoming.get(step, ZERO) - demand
        if balance <= threshold:
            return step
    return None


def backtest(
    history: list[Decimal],
) -> tuple[dict[str, ErrorMetrics], dict[str, Decimal]]:
    metrics, bands = {}, {}
    origins = range(max(MIN_TRAIN, len(history) - SCORE_DAYS), len(history))
    linear_smallest = history[: origins.start]
    methods = (
        METHODS
        if sum(value > 0 for value in linear_smallest) >= MIN_TRAIN * 3 // 4
        else METHODS[:-1]
    )
    for method in methods:
        errors, outage_errors = [], []
        actual_sum = ZERO
        missed = false_alarm = 0
        for origin in origins:
            train = history[:origin]
            actual = history[origin : origin + OUTAGE_WINDOW]
            expected = predict(method, train, len(actual))
            errors.append(abs(expected[0] - actual[0]))
            actual_sum += actual[0]
            if len(actual) < OUTAGE_WINDOW:
                continue
            opening = average(train[-7:]) * 5
            if opening <= 0:
                continue
            actual_out = crossing(opening, actual, {})
            forecast_out = crossing(opening, expected, {})
            if actual_out is not None and forecast_out is not None:
                outage_errors.append(Decimal(abs(actual_out - forecast_out)))
            elif actual_out is not None:
                missed += 1
            elif forecast_out is not None:
                false_alarm += 1
        if not errors:
            continue
        metrics[method] = ErrorMetrics(
            windows=len(errors),
            mae=rounded(average(errors)),
            wape=rounded(sum(errors, ZERO) / actual_sum) if actual_sum else None,
            stockout_mae_days=rounded(average(outage_errors))
            if outage_errors
            else None,
            stockout_windows=len(outage_errors),
            stockout_missed=missed,
            stockout_false_alarm=false_alarm,
        )
        bands[method] = sorted(errors)[(9 * len(errors) - 1) // 10]
    return metrics, bands


def date_after(day: date, days: int, unit: str) -> date:
    if unit == "calendar":
        return day + timedelta(days=days)
    while days:
        day += timedelta(days=1)
        if day.weekday() < 5:
            days -= 1
    return day


def reconcile_receipts(as_of: date, orders: list[OpenOrder], arrivals: list[Arrival]):
    scheduled: dict[str, Decimal] = defaultdict(Decimal)
    terms = {order.id: order.due_date for order in orders}
    expected = []
    overdue = 0
    for item in arrivals:
        if item.order_id:
            scheduled[item.order_id] += item.quantity
        if item.date < as_of:
            overdue += 1
        else:
            if (
                item.order_id
                and item.order_id in terms
                and item.date > terms[item.order_id]
            ):
                overdue += 1
            expected.append(
                ExpectedReceipt(
                    date=item.date, quantity=item.quantity, reference=item.id
                )
            )
    for order in orders:
        remainder = order.remaining - scheduled[order.id]
        if remainder <= 0:
            continue
        if order.due_date < as_of:
            overdue += 1
        else:
            expected.append(
                ExpectedReceipt(
                    date=order.due_date, quantity=remainder, reference=order.id
                )
            )
    return sorted(expected, key=lambda entry: (entry.date, entry.reference)), overdue


def daily_history(as_of: date, movements: list[StockMovement]) -> list[Decimal]:
    start = max(
        min(
            (movement.date for movement in movements if movement.date < as_of),
            default=as_of,
        ),
        as_of - timedelta(days=HISTORY_DAYS),
    )
    totals: dict[date, Decimal] = defaultdict(Decimal)
    for movement in movements:
        if movement.kind == "consumption" and start <= movement.date < as_of:
            totals[movement.date] -= movement.quantity
    return [
        totals[start + timedelta(days=step)] for step in range((as_of - start).days)
    ]


def suggested_quantity(
    material: Material,
    available: Decimal,
    demand: list[Decimal],
    incoming: dict[int, Decimal],
    lead: int,
    reorder_day: int | None,
) -> Decimal:
    window = max(lead, material.target_days)
    gap = (
        material.safety
        + sum(demand[:window], ZERO)
        - available
        - sum((incoming.get(day, ZERO) for day in range(window + 1)), ZERO)
    )
    if gap <= 0 or reorder_day is None:
        return ZERO
    packs = (max(gap, material.minimum_order) / material.pack_size).to_integral_value(
        rounding=ROUND_CEILING
    )
    return rounded(packs * material.pack_size)


def forecast(
    material: Material,
    stock: Inventory,
    movements: list[StockMovement],
    orders: list[OpenOrder],
    arrivals: list[Arrival],
    needs: list[ProductionNeed],
) -> Forecast:
    as_of = stock.as_of
    lead_date = date_after(as_of, material.lead_days, material.lead_unit)
    lead = (lead_date - as_of).days
    history = daily_history(as_of, movements)
    receipts, overdue = reconcile_receipts(as_of, orders, arrivals)
    result = Forecast(
        as_of=as_of,
        lead_date=lead_date,
        lead_calendar_days=lead,
        history_days=len(history),
        expected_arrivals=receipts,
        overdue_arrivals=overdue,
    )

    last_observation = max(
        (item.date for item in movements if item.date < as_of), default=as_of
    )
    age = (as_of - last_observation).days
    if (
        len(history) < MIN_TRAIN + 7
        or sum(value > 0 for value in history) < 7
        or age > 14
    ):
        return result
    metrics, bands = backtest(history)
    method = min(metrics, key=lambda name: metrics[name].mae)
    error = metrics[method]
    sparse = sum(value > 0 for value in history[-28:]) < 14
    low_confidence = (
        sparse or age > 7 or error.wape is None or error.wape > Decimal("0.35")
    )
    base = predict(method, history, HORIZON + 90)
    # A last observation of zero can win on intermittent data. Refuse to promise a depletion date from it.
    if not any(base[:7]):
        result.metrics = metrics
        return result

    incoming: dict[int, Decimal] = defaultdict(Decimal)
    for item in receipts:
        incoming[(item.date - as_of).days] += item.quantity
    covered: dict[int, Decimal] = defaultdict(Decimal)
    incremental: dict[int, Decimal] = defaultdict(Decimal)
    reserved: dict[int, Decimal] = defaultdict(Decimal)
    for need in needs:
        if need.date < as_of:
            continue
        step = max(1, (need.date - as_of).days)
        consumption = covered if need.kind == "covered" else incremental
        consumption[step] += need.quantity
        reserved[step] += need.reserved

    def demand(rate: Decimal, step: int) -> Decimal:
        return max(ZERO, max(rate, covered[step]) + incremental[step] - reserved[step])

    expected = [demand(value, i) for i, value in enumerate(base, start=1)]
    band = bands[method]
    lower_demand = [demand(value - band, i) for i, value in enumerate(base, start=1)]
    upper_demand = [demand(value + band, i) for i, value in enumerate(base, start=1)]
    available = stock.on_hand - stock.reserved

    actual_days = crossing(available, expected[:HORIZON], incoming)
    physical_demands = [
        max(rate, covered[step]) + incremental[step]
        for step, rate in enumerate(base[:HORIZON], start=1)
    ]
    physical_days = crossing(stock.on_hand, physical_demands, incoming)
    base_days = crossing(available, expected[:HORIZON], {})
    safety_days = crossing(available, expected[:HORIZON], incoming, material.safety)
    lead_risk = actual_days is not None and actual_days < lead
    point = material.safety + sum(expected[:lead], ZERO)

    def replenishment_date():
        balance = available + incoming[0]
        for day in range(HORIZON):
            remaining_lead = (
                date_after(
                    as_of + timedelta(days=day), material.lead_days, material.lead_unit
                )
                - as_of
            ).days
            pending = sum(
                (incoming.get(i, ZERO) for i in range(day + 1, remaining_lead + 1)),
                ZERO,
            )
            if balance + pending <= material.safety + sum(
                expected[day:remaining_lead], ZERO
            ):
                return day
            balance += incoming[day + 1] - expected[day]
        return None

    reorder = 0 if lead_risk else replenishment_date()

    points = []
    baseline = low = high = available + incoming[0]
    for step in range(CHART_DAYS):
        if step:
            baseline += incoming[step] - expected[step - 1]
            low += incoming[step] - upper_demand[step - 1]
            high += incoming[step] - lower_demand[step - 1]
        points.append(
            Projection(
                date=as_of + timedelta(days=step),
                expected=rounded(max(ZERO, baseline)),
                lower=rounded(max(ZERO, low)),
                upper=rounded(max(ZERO, high)),
            )
        )

    result.method = method
    result.confidence = "low" if low_confidence else "normal"
    result.metrics = metrics
    result.daily = rounded(expected[0])
    result.weekly = rounded(sum(expected[:7], ZERO))
    result.base_days = base_days
    result.cover_days = actual_days
    result.safety_days = safety_days
    result.safety_date = (
        as_of + timedelta(days=safety_days) if safety_days is not None else None
    )
    result.out_date = (
        as_of + timedelta(days=actual_days) if actual_days is not None else None
    )
    result.physical_out_date = (
        as_of + timedelta(days=physical_days) if physical_days is not None else None
    )
    result.earliest_out_days = crossing(available, upper_demand[:HORIZON], incoming)
    result.latest_out_days = crossing(available, lower_demand[:HORIZON], incoming)
    result.reorder_point = rounded(point)
    result.reorder_date = (
        as_of + timedelta(days=reorder) if reorder is not None else None
    )
    result.suggested = suggested_quantity(
        material, available, expected, incoming, lead, reorder
    )
    result.lead_risk = lead_risk
    result.level = (
        "critical"
        if lead_risk
        else "late"
        if reorder == 0
        else "watch"
        if reorder is not None and reorder <= 7
        else "ok"
    )
    result.points = points
    return result
