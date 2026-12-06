from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from app.config import BackendMode
from app.domain.invoice_fields import invoice_date, invoice_number, invoice_number_value, normalize_currency, safe_label

NonEmpty = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Identifier = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,100}$")]
Amount = Annotated[float, Field(ge=0, le=1e12, allow_inf_nan=False)]
PositiveAmount = Annotated[float, Field(gt=0, le=1e12, allow_inf_nan=False)]
ProductStatus = Literal["signal", "realized", "aligned", "no-index"]
ActivityStatus = Literal["success", "blocked", "working", "info", "error"]


class Schema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProductMonth(Schema):
    month: str
    price: PositiveAmount
    index: PositiveAmount | None = None


class Product(Schema):
    id: Identifier
    name: str
    shortName: str
    specification: str
    unit: str
    unitLabel: str
    monthlyQuantity: PositiveAmount
    supplier: str
    status: ProductStatus
    statusLabel: str
    history: list[ProductMonth] = Field(min_length=1)
    referenceName: str | None = None
    referencePrice: PositiveAmount | None = None
    monthlyDeviation: Amount | None = None
    realizedSaving: Amount | None = None


class Opportunity(Schema):
    id: Identifier
    productId: Identifier
    productName: str
    specification: str
    state: str
    deviationPercent: float
    deviationAmount: Amount
    currentPrice: PositiveAmount
    expectedPrice: PositiveAmount
    explanation: str


class Supplier(Schema):
    id: Identifier
    name: str
    category: str
    region: str
    fit: str
    source: str


class OfferInput(Schema):
    supplier: NonEmpty
    unitPrice: PositiveAmount
    minimumOrder: Amount
    shipping: Amount
    payment: NonEmpty


class Offer(OfferInput):
    id: Identifier
    tag: str
    source: str
    isCurrent: bool | None = None
    isRecommended: bool | None = None


class OfferDraft(Schema):
    id: Identifier
    transcript: str
    offer: OfferInput


class SaveOfferRequest(Schema):
    id: Identifier
    offer: OfferInput


class OfferTotal(Schema):
    offerId: Identifier
    monthlyTotal: Amount
    comparable: bool


class OfferComparison(Schema):
    monthlyQuantity: PositiveAmount
    totals: list[OfferTotal]
    recommendedOfferId: Identifier | None = None
    potentialSavingMonthly: Amount | None = None
    potentialSavingYearly: Amount | None = None


class OpportunityDetail(Schema):
    opportunity: Opportunity
    suppliers: list[Supplier]
    offers: list[Offer]
    unit: str
    comparison: OfferComparison


class ActivityEvent(Schema):
    id: Identifier
    actor: str
    tool: str | None = None
    model: str | None = None
    message: str
    time: str
    status: ActivityStatus


class InvoiceLine(Schema):
    id: Identifier
    rawName: NonEmpty | None = None
    name: NonEmpty | None = None
    quantity: PositiveAmount | None = None
    quantityLabel: str | None = None
    unit: NonEmpty | None = None
    unitPrice: PositiveAmount | None = None
    normalizedPrice: str | None = None
    total: Amount | None = None
    confidence: Annotated[int, Field(ge=0, le=100)] | None = None
    needsReview: bool | None = None
    isNew: bool | None = None

    @field_validator("quantity", "unitPrice", mode="before")
    @classmethod
    def check_critical_number(cls, value: object) -> float | None:
        if value is None:
            return None
        parsed = invoice_number_value(value, precision=6, positive=True)
        if parsed is None:
            raise ValueError("Pozitif ve belirsiz olmayan bir sayı girin.")
        return parsed


class InvoiceIssue(Schema):
    field: Literal[
        "supplier", "date", "invoiceNumber", "currency", "subtotal", "taxTotal",
        "discountTotal", "total", "name", "quantity", "unit", "unitPrice", "lineTotal", "scale",
    ]
    message: str
    blocking: bool = False
    lineId: Identifier | None = None


class InvoiceRecord(Schema):
    id: Identifier
    invoiceNumber: NonEmpty | None = None
    supplier: NonEmpty | None = None
    date: NonEmpty | None = None
    currency: Literal["TRY", "USD", "EUR", "GBP"] | None = None
    total: Amount | None = None
    subtotal: Amount | None = None
    taxTotal: Amount | None = None
    discountTotal: Amount | None = None
    computedSubtotal: Amount | None = None
    issues: list[InvoiceIssue] = Field(default_factory=list)
    maskedFields: list[str]
    lines: list[InvoiceLine] = Field(min_length=1, max_length=300)

    @field_validator("invoiceNumber", "supplier", "date", "currency", mode="before")
    @classmethod
    def check_header(cls, value: object, info) -> str | None:
        if value is None or value == "":
            return None
        parsers = {
            "invoiceNumber": invoice_number, "supplier": safe_label,
            "date": invoice_date, "currency": normalize_currency,
        }
        parsed = parsers[info.field_name](value)
        if parsed is None:
            raise ValueError("Bu fatura alanını kontrol edin.")
        return parsed

    @field_validator("total", "subtotal", "taxTotal", "discountTotal", mode="before")
    @classmethod
    def check_header_amount(cls, value: object) -> float | None:
        if value is None:
            return None
        parsed = invoice_number_value(value, precision=2)
        if parsed is None:
            raise ValueError("Geçerli bir fatura tutarı girin.")
        return parsed


class ConfirmedInvoiceLine(InvoiceLine):
    name: NonEmpty
    quantity: PositiveAmount
    unit: NonEmpty
    unitPrice: PositiveAmount
    total: Amount


class ConfirmedInvoice(InvoiceRecord):
    currency: Literal["TRY"]
    lines: list[ConfirmedInvoiceLine] = Field(min_length=1, max_length=300)


class MonthlySpend(Schema):
    month: str
    value: Amount


class OverviewData(Schema):
    monthlySpend: list[MonthlySpend]
    products: list[Product]
    opportunities: list[Opportunity]
    activity: list[ActivityEvent]
    potentialSavingMonthly: Amount | None = None
    potentialSavingYearly: Amount | None = None
    realizedSaving: Amount
    referenceOverspend: Amount
    mode: BackendMode = "demo"
    invoiceCount: int = 0


class SourceLayer(Schema):
    id: Identifier
    title: str
    description: str
    state: Literal["open", "closed"]


class AuditRecord(Schema):
    id: Identifier
    action: str
    source: str
    time: str
    result: Literal["allowed", "blocked"]


class PrivacyData(Schema):
    layers: list[SourceLayer]
    audit: list[AuditRecord]


class ExpertAnswer(Schema):
    text: str
    sourceStamp: str
    blocked: bool | None = None
    alternative: str | None = None


class ExpertRequest(Schema):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
