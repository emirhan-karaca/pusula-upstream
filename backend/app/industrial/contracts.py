from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints

from app.industrial.erp_contract import Issue


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, pattern=r"^[a-z0-9][a-z0-9._-]{1,79}$"
        ),
    ]
    password: Annotated[SecretStr, Field(min_length=8, max_length=72)]


class WorkspaceCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expectedRevision: Annotated[int, Field(strict=True, ge=0)]
    command: dict


class SyncReport(BaseModel):
    changes: dict[str, int] = {}
    issues: list[Issue] = []
    elapsedMs: int = 0


class ConnectionStatus(BaseModel):
    id: Literal["synthetic", "excel_csv", "erp_live"]
    status: Literal["connected", "disconnected", "error"]
    lastSync: datetime | None
    lastAttempt: datetime | None
    report: SyncReport


class Recommendation(BaseModel):
    id: str
    materialId: str
    kind: str
    source: str
    level: Literal["critical", "warning"]
    action: str
    reason: str
    forecast: dict
    createdAt: datetime
    updatedAt: datetime


class OutreachCounts(BaseModel):
    conversations: int
    sent: int
    answered: int
    openReviews: int
    ready: int


class Foundation(BaseModel):
    outreach: OutreachCounts
    dataset: Literal["synthetic", "live"]
    canSync: bool
    connections: list[ConnectionStatus]
    recommendations: list[Recommendation]


StockAmount = Annotated[float, Field(ge=0, allow_inf_nan=False)]


class IncomingStock(BaseModel):
    date: date
    quantity: StockAmount
    source: str


class StockView(BaseModel):
    onHand: StockAmount
    physical: StockAmount
    reserved: StockAmount
    daily: StockAmount | None
    safety: StockAmount
    leadDays: Annotated[int, Field(gt=0)]
    leadUnit: Literal["calendar", "business"]
    incoming: list[IncomingStock]


class ForecastPoint(BaseModel):
    date: date
    expected: StockAmount
    lower: StockAmount
    upper: StockAmount


class InventoryForecast(BaseModel):
    asOf: date
    method: str | None
    confidence: Literal["normal", "low", "insufficient"]
    historyDays: int
    leadDate: date
    leadCalendarDays: int
    baseDays: int | None
    coverDays: int | None
    safetyDays: int | None
    safetyDate: date | None
    reorderPoint: float | None
    reorderDate: date | None
    outDate: date | None
    physicalOutDate: date | None
    suggested: float | None
    weekly: float | None
    lowDays: int | None
    highDays: int | None
    level: Literal["critical", "late", "watch", "ok", "unknown"]
    points: list[ForecastPoint]


class MaterialView(BaseModel):
    id: str
    sku: str
    name: str
    category: str
    unit: Literal["adet", "ton", "m"]
    incumbentId: str
    line: str
    specification: str
    previousPrice: int
    currentPrice: int
    source: str
    updatedAt: datetime
    stock: StockView
    forecast: InventoryForecast


class Workspace(BaseModel):
    schemaVersion: Literal[2] = 2
    revision: int
    asOf: date
    updatedAt: datetime
    reporting: dict
    company: dict
    materials: list[MaterialView]
    movements: list[dict]
    suppliers: list[dict]
    rfq: dict
    quotes: list[dict] = []
    decision: dict
    order: None = None
    documents: list[dict]
    risks: list[dict] = []
    purchases: list[dict]
    erp: dict
    activity: list[dict]
    savings: dict
    foundation: Foundation


class WorkspaceEnvelope(BaseModel):
    source: Literal["api"] = "api"
    workspace: Workspace | None
