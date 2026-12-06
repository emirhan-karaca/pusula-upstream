"""Request contracts and tenant-scoped reads for persisted procurement jobs."""

from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal, Protocol
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import AwareDatetime, BaseModel, Field, TypeAdapter, model_validator
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError

from app.industrial.erp_contract import BusinessDate, Input, Key, Label, Positive
from app.industrial.outreach_contracts import OutreachApproval, Tool
from app.industrial.store import Identity
from app.industrial.supplier_discovery import Candidate, DiscoveryApproval, candidates
from app.schemas.events import encode_event


class Session(Protocol):
    def __call__(
        self, request: Request, *, write: bool = False
    ) -> AbstractContextManager[tuple[Connection, Identity]]: ...


class Approval(Input):
    action: Literal["approve"]
    snapshot: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    expiresAt: AwareDatetime | None = None
    maxTasks: Literal[1]


class Amendment(Input):
    action: Literal["amend"]
    quantity: Positive | None = None
    deadline: BusinessDate | None = None
    certificate: Annotated[Label, Field(max_length=80)] | None = None

    @model_validator(mode="after")
    def require_change(self) -> "Amendment":
        if all(v is None for v in (self.quantity, self.deadline, self.certificate)):
            raise ValueError("Empty amendment")
        return self


class Transition(Input):
    action: Literal[
        "submit", "start", "pause", "resume", "cancel", "revoke", "complete"
    ]


class Command(Input):
    expectedVersion: Annotated[int, Field(gt=0, le=2**53 - 1)]
    command: Annotated[Approval | DiscoveryApproval | OutreachApproval | Amendment | Transition, Field(discriminator="action")]


class Parameters(BaseModel):
    recipients: list[str] = Field(default_factory=list)
    maxFollowups: int | None = None
    concurrency: int | None = None
    discoveryRevision: int | None = None
    technical: dict[str,str] = Field(default_factory=dict)
    category: str | None = None
    region: str | None = None
    material: str
    specification: str
    certificate: str
    quantity: Decimal
    deadline: date
    destination: str
    suppliers: list[str]
    confidence: Literal["normal", "low", "insufficient"] | None
    daily: Decimal | None
    suggested: Decimal | None


class Campaign(BaseModel):
    id: str
    status: Literal[
        "draft",
        "awaiting_approval",
        "approved",
        "running",
        "paused",
        "reapproval_required",
        "ready_for_evaluation",
        "cancelled",
        "failed",
        "completed",
    ]
    version: int
    revision: int
    parameters: Parameters
    snapshot: str
    cursor: int
    canManage: bool


class Event(BaseModel):
    id: int
    campaign_id: str
    revision: int
    version: int
    kind: str
    occurred_at: datetime
    message: str
    task_id: UUID | None
    source: str


class Authorization(BaseModel):
    organization_id: UUID
    campaign_id: str
    revision: int
    approved_by: UUID
    parameters: Parameters
    tools: list[str]
    channels: list[str]
    shared_fields: list[str]
    max_tasks: int
    max_messages: int
    valid_from: datetime
    expires_at: datetime
    revoked_at: datetime | None
    revoke_reason: str | None
    policy_version: int


class TaskStatus(BaseModel):
    id: UUID
    revision: int
    kind: Tool | Literal["synthetic.review"]
    state: Literal["queued", "leased", "succeeded", "failed", "cancelled"]
    attempts: int
    max_attempts: int
    created_at: datetime
    completed_at: datetime | None
    error_code: str | None


def campaigns(
    conn: Connection, org: UUID, campaign: str | None = None
) -> list[Campaign]:
    rows = conn.execute(
        text("""
        SELECT r.id,r.status,r.version,r.revision,p.parameters,
          (SELECT access_role='planner' FROM industrial.request_identity()) AS "canManage",
          encode(sha256(convert_to(p.parameters::text,'UTF8')),'hex') AS snapshot,
          coalesce((SELECT max(e.id) FROM procurement.events e
                    WHERE (e.organization_id,e.campaign_id)=(r.organization_id,r.id)),0) AS cursor
        FROM industrial.rfq_campaigns r CROSS JOIN LATERAL
          procurement.parameters(r.organization_id,r.id) p(parameters)
        WHERE r.organization_id=:org AND (CAST(:campaign AS text) IS NULL OR r.id=:campaign)
        ORDER BY r.created_at DESC,r.id
    """),
        {"org": org, "campaign": campaign},
    ).mappings()
    return [Campaign.model_validate(row) for row in rows]


def campaign_view(conn: Connection, org: UUID, campaign: str) -> Campaign:
    result = campaigns(conn, org, campaign)
    if not result:
        raise HTTPException(404, "Kampanya bulunamadı.")
    return result[0]


def require_campaign(conn: Connection, org: UUID, campaign: str) -> None:
    if not conn.scalar(
        text(
            "SELECT 1 FROM industrial.rfq_campaigns WHERE organization_id=:org AND id=:c"
        ),
        {"org": org, "c": campaign},
    ):
        raise HTTPException(404, "Kampanya bulunamadı.")


def routes(session: Session, origin: Callable[[Request], None]) -> APIRouter:
    router = APIRouter(prefix="/campaigns")

    @router.get("")
    def listing(request: Request, response: Response) -> list[Campaign]:
        response.headers["Cache-Control"] = "no-store"
        with session(request) as (conn, actor):
            return campaigns(conn, actor.organization_id)

    @router.get("/{campaign}")
    def detail(request: Request, response: Response, campaign: Key) -> Campaign:
        response.headers["Cache-Control"] = "no-store"
        with session(request) as (conn, actor):
            return campaign_view(conn, actor.organization_id, campaign)

    @router.post("/{campaign}/commands")
    def change(
        request: Request,
        response: Response,
        campaign: Key,
        body: Command,
        key: Annotated[UUID, Header(alias="Idempotency-Key")],
    ) -> Campaign:
        origin(request)
        response.headers["Cache-Control"] = "no-store"
        try:
            with session(request, write=True) as (conn, actor):
                conn.execute(
                    text("SELECT procurement.approve_workflow(:c,:v,:k,CAST(:b AS jsonb))"
                         if isinstance(body.command, (DiscoveryApproval, OutreachApproval)) else "SELECT procurement.command(:c,:v,:k,CAST(:b AS jsonb))"),
                    {
                        "c": campaign,
                        "v": body.expectedVersion,
                        "k": key,
                        "b": body.command.model_dump_json(exclude_none=True),
                    },
                )
                return campaign_view(conn, actor.organization_id, campaign)
        except DBAPIError as exc:
            code = getattr(exc.orig, "sqlstate", None)
            if code in {"P0001", "40001", "40P01", "23505"}:
                raise HTTPException(
                    409, "Kampanya sürümünü, durumunu ve yetki süresini kontrol edin."
                ) from None
            if code == "P0002":
                raise HTTPException(404, "Kampanya bulunamadı.") from None
            if code == "42501":
                raise HTTPException(403, "Kampanya yetkisi geçersiz.") from None
            raise HTTPException(503, "Kampanya işlemi tamamlanamadı.") from None

    @router.get("/{campaign}/discovery")
    def discovered(request: Request,response: Response,campaign: Key) -> list[Candidate]:
        response.headers["Cache-Control"]="no-store"
        with session(request) as (conn,actor):
            require_campaign(conn,actor.organization_id,campaign)
            return candidates(conn,actor.organization_id,campaign)

    @router.get("/{campaign}/authorizations")
    def approvals(
        request: Request,
        response: Response,
        campaign: Key,
        before: Annotated[int, Query(gt=0)] = 2**63 - 1,
    ) -> list[Authorization]:
        response.headers["Cache-Control"] = "no-store"
        with session(request) as (conn, actor):
            require_campaign(conn, actor.organization_id, campaign)
            rows = conn.execute(
                text("""
                SELECT organization_id,campaign_id,revision,approved_by,parameters,tools,channels,shared_fields,
                       max_tasks,max_messages,valid_from,expires_at,revoked_at,revoke_reason,policy_version
                FROM procurement.authorizations
                WHERE organization_id=:o AND campaign_id=:c AND revision<:before ORDER BY revision DESC LIMIT 50
            """),
                {"o": actor.organization_id, "c": campaign, "before": before},
            ).mappings()
            return [Authorization.model_validate(row) for row in rows]

    @router.get("/{campaign}/tasks")
    def tasks(
        request: Request,
        response: Response,
        campaign: Key,
        before: Annotated[int, Query(gt=0, le=2**63 - 1)] = 2**63 - 1,
        beforeId: UUID | None = None,
    ) -> list[TaskStatus]:
        response.headers["Cache-Control"] = "no-store"
        with session(request) as (conn, actor):
            require_campaign(conn, actor.organization_id, campaign)
            rows = conn.execute(
                text("""
                SELECT id,revision,kind,state,attempts,max_attempts,created_at,completed_at,error_code
                FROM procurement.tasks WHERE organization_id=:o AND campaign_id=:c
                  AND (revision<:before OR (revision=:before AND id<CAST(:before_id AS uuid)))
                ORDER BY revision DESC,id DESC LIMIT 50
            """),
                {"o": actor.organization_id, "c": campaign, "before": before,"before_id":beforeId},
            ).mappings()
            return [TaskStatus.model_validate(row) for row in rows]

    @router.get("/{campaign}/events")
    def events(
        request: Request,
        campaign: Key,
        after: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,
        last: Annotated[
            int | None, Header(alias="Last-Event-ID", ge=0, le=2**63 - 1)
        ] = None,
    ) -> StreamingResponse:
        # A bounded SSE page closes after the batch. Native EventSource reconnects,
        # authenticates again and sends its last delivered id. No open DB transaction.
        with session(request) as (conn, actor):
            require_campaign(conn, actor.organization_id, campaign)
            rows = conn.execute(
                text("""
                SELECT id,campaign_id,revision,version,kind,occurred_at,message,task_id,source
                FROM procurement.events WHERE organization_id=:org AND campaign_id=:c AND id>:cursor
                ORDER BY id LIMIT 100
            """),
                {
                    "org": actor.organization_id,
                    "c": campaign,
                    "cursor": last if last is not None else after,
                },
            ).mappings()
            batch = TypeAdapter(list[Event]).validate_python(list(rows))
        frames = [
            encode_event(str(e.id), "campaign.event", e.model_dump_json())
            for e in batch
        ]
        return StreamingResponse(
            iter(["retry: 5000\n\n", *frames]),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-store, no-transform",
                "X-Accel-Buffering": "no",
            },
        )

    return router
