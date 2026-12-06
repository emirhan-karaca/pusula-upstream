"""Authenticated synthetic conversation reads and human decisions."""

from collections.abc import Callable
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, Request, Response
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.industrial.erp_contract import Key
from app.industrial.operations import Operations, read_operations
from app.industrial.outreach_contracts import ReviewResolution
from app.industrial.outreach_reader import Thread, threads
from app.industrial.procurement import (
    Campaign,
    Session,
    campaign_view,
    require_campaign,
)


def routes(session: Session, origin: Callable[[Request], None]) -> APIRouter:
    router = APIRouter(prefix="/campaigns")

    @router.get("/{campaign}/operations")
    def operations(request: Request, response: Response, campaign: Key) -> Operations:
        response.headers["Cache-Control"] = "no-store"
        with session(request) as (conn, actor):
            return read_operations(conn, actor.organization_id, campaign)

    @router.get("/{campaign}/outreach")
    def outreach(
        request: Request,
        response: Response,
        campaign: Key,
        revision: Annotated[int | None, Query(gt=0)] = None,
    ) -> list[Thread]:
        response.headers["Cache-Control"] = "no-store"
        with session(request) as (conn, actor):
            require_campaign(conn, actor.organization_id, campaign)
            return threads(conn, actor.organization_id, campaign, revision)

    @router.post("/{campaign}/reviews/{thread}/resolve")
    def resolve(
        request: Request,
        response: Response,
        campaign: Key,
        thread: UUID,
        body: ReviewResolution,
        key: Annotated[UUID, Header(alias="Idempotency-Key")],
    ) -> Campaign:
        origin(request)
        response.headers["Cache-Control"] = "no-store"
        try:
            with session(request, write=True) as (conn, actor):
                require_campaign(conn, actor.organization_id, campaign)
                conn.execute(
                    text("SELECT procurement.resolve_review(:c,:t,:v,:k,:r)"),
                    {
                        "c": campaign,
                        "t": str(thread),
                        "v": body.expectedVersion,
                        "k": key,
                        "r": body.resolution,
                    },
                )
                return campaign_view(conn, actor.organization_id, campaign)
        except DBAPIError as exc:
            if getattr(exc.orig, "sqlstate", None) == "42501":
                raise HTTPException(
                    403, "İnceleme kararı için yetki gerekiyor."
                ) from None
            if getattr(exc.orig, "sqlstate", None) in {"P0001", "40001", "40P01"}:
                raise HTTPException(
                    409, "İncelemeyi güncel durumu ile tekrar açın."
                ) from None
            raise HTTPException(503, "İnceleme kararı kaydedilemedi.") from None

    @router.get("/{campaign}/media/{message}")
    def media(request: Request, campaign: Key, message: UUID) -> Response:
        with session(request) as (conn, actor):
            row = conn.execute(
                text("""SELECT mime,content FROM procurement.delivered_media
              WHERE organization_id=:o AND campaign_id=:c AND message_id=:m"""),
                {"o": actor.organization_id, "c": campaign, "m": str(message)},
            ).one_or_none()
            if row is None:
                raise HTTPException(404, "Kaynak bulunamadı.")
            return Response(
                bytes(row.content),
                media_type=row.mime,
                headers={
                    "Cache-Control": "no-store",
                    "X-Content-Type-Options": "nosniff",
                },
            )

    return router
