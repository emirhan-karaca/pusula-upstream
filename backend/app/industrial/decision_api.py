"""Planner-only commands for evidence review and internal purchase drafts."""

import json
from collections.abc import Callable
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Request, Response
from pydantic import Field, StringConstraints
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError

from app.industrial.decision_engine import Profile
from app.industrial.decision_store import Decision, OfferRecord, read_decision
from app.industrial.erp_contract import (
    BusinessDate,
    Input,
    Key,
    Money,
    Positive,
    Quantity,
)
from app.industrial.procurement import Session, require_campaign

Percent = Annotated[Decimal, Field(ge=0, le=100, decimal_places=4, allow_inf_nan=False)]
DocumentTotal = Annotated[
    Decimal, Field(ge=0, max_digits=16, decimal_places=2, allow_inf_nan=False)
]
CommercialUnit = Literal["adet", "kg", "g", "m", "mm"]
IdempotencyKey = Annotated[UUID, Header(alias="Idempotency-Key")]


class Selection(Input):
    profile: Profile
    offer: UUID
    token: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
    confirmed: Literal[True]


class Corrections(Input):
    stock: Quantity | None = None
    offered: Quantity | None = None
    minimum: Quantity | None = None
    pack: Positive | None = None
    unitPrice: Money | None = None
    freight: Money | None = None
    declaredNet: DocumentTotal | None = None
    declaredTotal: DocumentTotal | None = None
    discountPct: Percent | None = None
    vatPct: Percent | None = None
    depositPct: Percent | None = None
    paymentDays: Annotated[int, Field(ge=0, le=730)] | None = None
    delivery: BusinessDate | None = None
    validUntil: BusinessDate | None = None
    currency: Literal["TRY"] | None = None
    unit: CommercialUnit | None = None
    priceUnit: CommercialUnit | None = None
    technical: Literal["conforming", "different"] | None = None
    code: (
        Annotated[
            str,
            StringConstraints(
                strip_whitespace=True,
                min_length=1,
                max_length=80,
                pattern=r"^[A-Za-z0-9][A-Za-z0-9 ./_-]*$",
            ),
        ]
        | None
    ) = None


class Review(Selection):
    edits: Corrections
    reason: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=8,
            max_length=500,
            pattern=r"^[^\x00-\x1f<>]+$",
        ),
    ]


def _check(view: Decision, body: Selection) -> OfferRecord:
    if view.draft or view.token != body.token:
        raise HTTPException(409, "Karar görünümü değişti. Teklifleri tekrar inceleyin.")
    offer = next((item for item in view.offers if item.id == str(body.offer)), None)
    if offer is None or offer.source_message is None:
        raise HTTPException(404, "Teklif kaynağı bulunamadı.")
    return offer


def _lock(conn: Connection, org: UUID, campaign: str) -> None:
    require_campaign(conn, org, campaign)
    conn.execute(text("SELECT procurement.decision_lock(:c)"), {"c": campaign})


def _problem(exc: DBAPIError) -> HTTPException:
    code = getattr(exc.orig, "sqlstate", None)
    if code == "42501":
        return HTTPException(403, "Karar için planlamacı yetkisi gerekiyor.")
    if code == "P0002":
        return HTTPException(404, "Kampanya bulunamadı.")
    if code in {"P0001", "40001", "40P01", "23505"}:
        return HTTPException(
            409, "Kampanya veya teklif değişti. Güncel kararı tekrar açın."
        )
    return HTTPException(503, "Karar kaydedilemedi.")


def routes(session: Session, origin: Callable[[Request], None]) -> APIRouter:
    router = APIRouter(prefix="/campaigns/{campaign}/decision")

    @router.get("")
    def get(
        request: Request, response: Response, campaign: Key, profile: Profile = "cost"
    ) -> Decision:
        response.headers["Cache-Control"] = "no-store"
        with session(request) as (conn, actor):
            return read_decision(conn, actor.organization_id, campaign, profile)

    @router.post("/review")
    def review(
        request: Request,
        response: Response,
        campaign: Key,
        body: Review,
        key: IdempotencyKey,
    ) -> Decision:
        origin(request)
        response.headers["Cache-Control"] = "no-store"
        try:
            with session(request, write=True) as (conn, actor):
                org = actor.organization_id
                _lock(conn, org, campaign)
                view = read_decision(conn, org, campaign, body.profile)
                edits = body.edits.model_dump(mode="json", exclude_none=True)
                existing = conn.execute(
                    text("""
                    SELECT campaign_id,conversation_id,reviewed_by,reviewed_values,reason
                    FROM industrial.offer_reviews WHERE (organization_id,id)=(:org,:key)
                """),
                    {"org": org, "key": key},
                ).one_or_none()
                if existing:
                    if (
                        existing.campaign_id,
                        existing.conversation_id,
                        existing.reviewed_by,
                        existing.reason,
                    ) == (
                        campaign,
                        str(body.offer),
                        actor.user_id,
                        body.reason,
                    ) and all(
                        existing.reviewed_values.get(name) == str(value)
                        for name, value in edits.items()
                    ):
                        return view
                    raise HTTPException(
                        409, "Bu işlem anahtarı başka bir incelemeye ait."
                    )
                offer = _check(view, body)
                if not offer.review_allowed:
                    raise HTTPException(
                        409, "Bu güvenlik kararı teklif düzeltmesiyle kaldırılamaz."
                    )
                merged = {
                    name: field.value
                    for name, field in offer.fields.items()
                    if field.status == "human_reviewed"
                }
                merged.update({name: str(value) for name, value in edits.items()})
                conn.execute(
                    text(
                        "SELECT procurement.record_offer_review(:c,:t,:m,:v,:k,CAST(:edits AS jsonb),:note)"
                    ),
                    {
                        "c": campaign,
                        "t": offer.id,
                        "m": offer.source_message,
                        "v": offer.version,
                        "k": key,
                        "edits": json.dumps(merged),
                        "note": body.reason,
                    },
                )
                return read_decision(conn, org, campaign, body.profile)
        except DBAPIError as exc:
            raise _problem(exc) from None

    @router.post("/draft")
    def approve(
        request: Request,
        response: Response,
        campaign: Key,
        body: Selection,
        key: IdempotencyKey,
    ) -> Decision:
        origin(request)
        response.headers["Cache-Control"] = "no-store"
        try:
            with session(request, write=True) as (conn, actor):
                org = actor.organization_id
                _lock(conn, org, campaign)
                view = read_decision(conn, org, campaign, body.profile)
                if view.draft and (
                    view.draft.id,
                    view.draft.approved_by,
                    view.draft.selected.id,
                    view.draft.profile,
                ) == (str(key), actor.user_id, str(body.offer), body.profile):
                    return view
                offer = _check(view, body)
                if offer.status != "eligible" or offer.amounts is None:
                    raise HTTPException(
                        409, "Taslak için uygun ve mutabık teklif seçin."
                    )
                snapshot = {
                    "revision": view.revision,
                    "profile": view.profile,
                    "weights": view.weights,
                    "as_of": view.as_of.isoformat(),
                    "selected": offer.model_dump(mode="json"),
                    "ranked": view.ranked,
                    "recommended": view.recommended,
                    "provisional": view.provisional,
                    "terms": {field: offer.value(field) for field in offer.fields},
                }
                conn.execute(
                    text(
                        "SELECT procurement.make_decision_draft(:c,:t,:m,:v,:k,CAST(:snapshot AS jsonb))"
                    ),
                    {
                        "c": campaign,
                        "t": offer.id,
                        "m": offer.source_message,
                        "v": offer.version,
                        "k": key,
                        "snapshot": json.dumps(snapshot),
                    },
                )
                return read_decision(conn, org, campaign, body.profile)
        except DBAPIError as exc:
            raise _problem(exc) from None

    return router
