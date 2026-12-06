from datetime import date
from decimal import Decimal
from typing import Annotated, Literal, Protocol

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

Key = Annotated[
    str,
    StringConstraints(
        min_length=1, max_length=80, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._:-]*$"
    ),
]
Label = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=120,
        pattern=r"^[^=@+\s\-<>][^<>\x00-\x1f]*$",
    ),
]
Description = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=240,
        pattern=r"^[^=@+\s\-<>][^<>\x00-\x1f]*$",
    ),
]
Quantity = Annotated[
    Decimal,
    Field(
        ge=0,
        le=Decimal("1000000000"),
        max_digits=16,
        decimal_places=6,
        allow_inf_nan=False,
    ),
]
Positive = Annotated[Quantity, Field(gt=0)]
SignedQuantity = Annotated[
    Decimal,
    Field(
        ge=-1000000000,
        le=1000000000,
        max_digits=16,
        decimal_places=6,
        allow_inf_nan=False,
    ),
]
Money = Annotated[
    Decimal,
    Field(
        ge=0,
        le=Decimal("100000000"),
        max_digits=11,
        decimal_places=2,
        allow_inf_nan=False,
    ),
]


def date_value(value):
    if type(value) is date:
        return value
    if isinstance(value, str) and len(value) == 10 and value[4] == value[7] == "-":
        return date.fromisoformat(value)
    raise ValueError("expected_iso_business_date")


BusinessDate = Annotated[date, BeforeValidator(date_value)]


class Input(BaseModel):
    model_config = ConfigDict(
        extra="forbid", str_strip_whitespace=True, allow_inf_nan=False
    )


class Material(Input):
    id: Key
    sku: Key
    name: Label
    category: Label
    unit: Literal["adet", "ton", "m"]
    specification: Description
    production_line: Label
    supplier_id: Key | None = None
    lead_days: Annotated[int, Field(ge=1, le=60)]
    lead_unit: Literal["calendar", "business"] = "calendar"
    safety: Quantity
    target_days: Annotated[int, Field(ge=1, le=90)]
    minimum_order: Quantity
    pack_size: Positive
    previous_price: Money = Decimal(0)
    current_price: Money = Decimal(0)


class Inventory(Input):
    # Material external ID. One opening balance per material per snapshot.
    id: Key
    as_of: BusinessDate
    on_hand: Quantity
    reserved: Quantity = Decimal(0)

    @model_validator(mode="after")
    def reserved_within_stock(self):
        if self.reserved > self.on_hand:
            raise ValueError("reserved_exceeds_stock")
        return self


class StockMovement(Input):
    id: Key
    material_id: Key
    date: BusinessDate
    kind: Literal["consumption", "receipt", "adjustment"]
    quantity: SignedQuantity

    @model_validator(mode="after")
    def direction(self):
        valid = {
            "consumption": self.quantity < 0,
            "receipt": self.quantity > 0,
            "adjustment": self.quantity != 0,
        }
        if not valid[self.kind]:
            raise ValueError("invalid_movement_direction")
        return self


class OpenOrder(Input):
    id: Key
    material_id: Key
    due_date: BusinessDate
    remaining: Positive


class Arrival(Input):
    id: Key
    material_id: Key
    date: BusinessDate
    quantity: Positive
    order_id: Key | None = None


class ProductionNeed(Input):
    id: Key
    material_id: Key
    date: BusinessDate
    quantity: Positive
    reserved: Quantity = Decimal(0)
    kind: Literal["covered", "incremental"] = "covered"

    @model_validator(mode="after")
    def reserved_within_plan(self):
        if self.reserved > self.quantity:
            raise ValueError("reserved_exceeds_need")
        return self


class SupplierImport(Input):
    id: Key
    name: Label
    city: Annotated[Label, Field(max_length=80)]
    category: Annotated[Label, Field(max_length=80)]
    channel: Annotated[Label, Field(max_length=40)] = "E-posta"


class PurchaseImport(Input):
    id: Key
    material_id: Key
    supplier_id: Key
    date: BusinessDate
    quantity: Positive
    unit_price: Money
    currency: Literal["TRY"] = "TRY"


# Used by both read-only adapters and the transactional importer. Lists are partial updates, never replacement sets.
Record = Material | Inventory | StockMovement | OpenOrder | Arrival | ProductionNeed | SupplierImport | PurchaseImport
RECORD_TYPES: dict[str, tuple[str, type[Record]]] = {
    "supplier": ("suppliers", SupplierImport),
    "material": ("materials", Material),
    "stock": ("inventory", Inventory),
    "movement": ("stock_movements", StockMovement),
    "open_order": ("open_purchase_orders", OpenOrder),
    "arrival": ("expected_arrivals", Arrival),
    "production": ("production_requirements", ProductionNeed),
    "purchase": ("purchase_records", PurchaseImport),
}


class ERPBatch(Input):
    suppliers: list[SupplierImport] = Field(default_factory=list)
    materials: list[Material] = Field(default_factory=list)
    inventory: list[Inventory] = Field(default_factory=list)
    stock_movements: list[StockMovement] = Field(default_factory=list)
    open_purchase_orders: list[OpenOrder] = Field(default_factory=list)
    expected_arrivals: list[Arrival] = Field(default_factory=list)
    production_requirements: list[ProductionNeed] = Field(default_factory=list)
    purchase_records: list[PurchaseImport] = Field(default_factory=list)


class ERPConnector(Protocol):
    source: Literal["synthetic", "excel_csv", "erp_live"]

    def fetch(self) -> ERPBatch:
        """Read materials, stock, movements, open orders, expected receipts and production needs."""


class Issue(Input):
    code: str
    row: int | None = None
    field: str | None = None


class RejectedBatch(Exception):
    def __init__(self, *issues: Issue):
        self.issues = list(issues)
        super().__init__("ERP batch rejected")
