"""One validation, preview and commit path for file and read-only ERP sources."""

import csv
import io
from datetime import timedelta
from typing import Annotated, Literal, Protocol
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import httpx
from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field, TypeAdapter, ValidationError
from sqlalchemy import select, text
from starlette.concurrency import run_in_threadpool

from app.config import Settings
from app.industrial.contracts import WorkspaceEnvelope
from app.industrial.erp_contract import ERPBatch, Issue, RECORD_TYPES, RejectedBatch
from app.industrial.erp_files import ALIASES, HEADERS, MAX_BYTES, ExcelCSVConnector
from app.industrial.ingestion import merge, validate
from app.industrial.store import digest, now
from app.industrial.sync import synchronize
from app.industrial.tables import organizations
from app.industrial.workspace import workspace

Source = Literal["excel_csv", "erp_live"]
MAX_ERP_BYTES = 4 * 1024 * 1024


class Snapshot(BaseModel):
    batch: ERPBatch
    next_cursor: str | None = Field(default=None, max_length=400)


class DataConnector(Protocol):
    source: Source

    def fetch(self, cursor: str | None) -> Snapshot: ...


class FileDataConnector:
    source: Literal["excel_csv"] = "excel_csv"

    def __init__(self, reader: ExcelCSVConnector):
        self.reader = reader

    def fetch(self, cursor: str | None) -> Snapshot:
        return Snapshot(batch=self.reader.fetch())


class RestErpConnector:
    """Adapter for a customer ERP bridge that returns the canonical schema."""

    source: Literal["erp_live"] = "erp_live"

    def __init__(self, url: str, token: str):
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
            raise ValueError("ERP endpoint must be HTTPS")
        self.url = url
        self._token = token

    def fetch(self, cursor: str | None) -> Snapshot:
        try:
            with httpx.Client(timeout=20, follow_redirects=False, trust_env=False) as client:
                params = {"mode": "incremental", "cursor": cursor} if cursor else {"mode": "full"}
                with client.stream("GET", self.url, params=params,
                                   headers={"Authorization": f"Bearer {self._token}", "Accept": "application/json"}) as response:
                    response.raise_for_status()
                    body = bytearray()
                    for chunk in response.iter_bytes():
                        if len(body) + len(chunk) > MAX_ERP_BYTES:
                            raise RejectedBatch(Issue(code="erp_response_too_large"))
                        body.extend(chunk)
            result = Snapshot.model_validate_json(body)
            if not result.next_cursor:
                raise RejectedBatch(Issue(code="erp_cursor_missing"))
            return result
        except (ValidationError, httpx.HTTPError):
            raise RejectedBatch(Issue(code="erp_connection_failed")) from None


def save_erp_cursor(conn, organization, cursor: str):
    conn.execute(text("""
        INSERT INTO industrial.erp_cursors(organization_id,id,cursor,updated_at)
        VALUES(:org,'erp_live',:cursor,now()) ON CONFLICT(organization_id,id)
        DO UPDATE SET cursor=excluded.cursor,updated_at=excluded.updated_at
        """), {"org": organization, "cursor": cursor})


class Preview(BaseModel):
    plan_id: UUID
    source: Source
    revision: int
    counts: dict[str, int]
    sample: dict[str, list[dict]]


async def read_file(request: Request, kind: Literal["csv", "xlsx"]) -> bytes:
    media = request.headers.get("content-type", "").split(";", 1)[0]
    expected = "text/csv" if kind == "csv" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    if media not in (expected, "application/octet-stream"):
        raise HTTPException(415, "Geçersiz ERP dosya türü.")
    contents = bytearray()
    async for chunk in request.stream():
        if len(contents) + len(chunk) > MAX_BYTES:
            raise HTTPException(413, "ERP dosyası 1 MiB sınırını aşıyor.")
        contents.extend(chunk)
    return bytes(contents)


def routes(session, origin, establish, settings: Settings) -> APIRouter:
    router = APIRouter(prefix="/data")

    def stage(request, connector: DataConnector, authorization: str, cursor: str | None = None):
        try:
            result = connector.fetch(cursor)
            with session(request, write=True, preauthorized=authorization) as (conn, actor):
                org = conn.execute(select(organizations).where(
                    organizations.c.id == actor.organization_id)).mappings().one()
                current_cursor = conn.scalar(text(
                    "SELECT cursor FROM industrial.erp_cursors WHERE organization_id=:org AND id='erp_live'"
                ), {"org": actor.organization_id}) if connector.source == "erp_live" else None
                if connector.source == "erp_live" and cursor != current_cursor:
                    raise HTTPException(409, "ERP konumu değişti. Yeniden önizleyin.")
                at = now()
                data, writes, _ = merge(conn, org, result.batch, connector.source, at)
                validate(conn, org, data)
                plan_id = uuid4()
                conn.execute(text("""
                    INSERT INTO industrial.import_plans
                      (organization_id,id,actor_id,revision,source,batch,next_cursor,created_at,expires_at)
                    VALUES (:org,:id,:actor,:revision,:source,CAST(:batch AS jsonb),:cursor,:at,:expiry)
                    """), {"org": actor.organization_id, "id": str(plan_id), "actor": actor.user_id,
                           "revision": org["revision"], "source": connector.source,
                           "batch": result.batch.model_dump_json(), "cursor": result.next_cursor,
                           "at": at, "expiry": at + timedelta(minutes=20)})
                rows = result.batch.model_dump(mode="json")
                return Preview(plan_id=plan_id, source=connector.source, revision=org["revision"],
                               counts={key: len(items) for key, items in writes.items()},
                               sample={key: items[:3] for key, items in rows.items() if items})
        except RejectedBatch as exc:
            raise HTTPException(422, {"code": "erp_rejected", "issues": [
                issue.model_dump() for issue in exc.issues
            ]}) from None

    @router.get("/columns")
    def columns(request: Request, response: Response):
        with session(request):
            response.headers["Cache-Control"] = "no-store"
            return {"fields": sorted(HEADERS), "aliases": ALIASES,
                    "types": {kind: list(model.model_fields) for kind, (_, model) in RECORD_TYPES.items()}}

    @router.get("/template.csv")
    def template(request: Request):
        with session(request):
            stream = io.StringIO()
            csv.writer(stream).writerow(["type", "id", *sorted(HEADERS - {"type", "id"})])
            return Response("\ufeff" + stream.getvalue(), media_type="text/csv",
                            headers={"Content-Disposition": 'attachment; filename="pusula-veri.csv"'})

    @router.post("/preview", response_model=Preview)
    async def preview_file(request: Request, format: Literal["csv", "xlsx"],
                           mapping: Annotated[str, Query(max_length=4000)] = "{}"):
        origin(request)
        authorization = await run_in_threadpool(establish, request, True)
        try:
            aliases = TypeAdapter(dict[str, str]).validate_json(mapping)
        except ValidationError:
            raise HTTPException(422, "Sütun eşleştirmesini kontrol edin.") from None
        blob = await read_file(request, format)
        return await run_in_threadpool(stage, request, FileDataConnector(
            ExcelCSVConnector(format, blob, aliases)), authorization)

    def erp_access(request):
        origin(request)
        authorization = establish(request, True)
        with session(request, write=True, preauthorized=authorization) as (conn, actor):
            if (settings.industrial_erp_tenant != actor.organization_id
                or not settings.industrial_erp_url or not settings.industrial_erp_token.get_secret_value()):
                raise HTTPException(409, "Bu işletmenin ERP bağlantısı yapılandırılmadı.")
            cursor = conn.scalar(text(
                "SELECT cursor FROM industrial.erp_cursors WHERE organization_id=:o AND id='erp_live'"
            ), {"o": actor.organization_id})
        return RestErpConnector(settings.industrial_erp_url,
                                settings.industrial_erp_token.get_secret_value()), authorization, cursor

    @router.post("/erp/preview", response_model=Preview)
    def preview_erp(request: Request):
        connector, authorization, cursor = erp_access(request)
        return stage(request, connector, authorization, cursor)

    @router.post("/erp/check")
    def check_erp(request: Request):
        connector, _, cursor = erp_access(request)
        try:
            connector.fetch(cursor)
        except RejectedBatch:
            raise HTTPException(502, "Salt okunur ERP bağlantısı doğrulanamadı.") from None
        return {"connected": True}

    @router.post("/plans/{plan_id}/commit")
    def commit(request: Request, plan_id: UUID) -> WorkspaceEnvelope:
        origin(request)
        with session(request, write=True) as (conn, actor):
            args = {"org": actor.organization_id, "id": str(plan_id)}
            org = conn.execute(select(organizations).where(
                organizations.c.id == actor.organization_id).with_for_update()).mappings().one()
            plan = conn.execute(text("""
                SELECT * FROM industrial.import_plans WHERE organization_id=:org AND id=:id FOR UPDATE
                """), args).mappings().one_or_none()
            if not plan or plan["actor_id"] != actor.user_id:
                raise HTTPException(404, "Önizleme bulunamadı.")
            if plan["applied_at"]:
                return WorkspaceEnvelope(workspace=workspace(conn, actor))
            if plan["expires_at"] <= now() or plan["revision"] != org["revision"]:
                raise HTTPException(409, "Kayıtlar değişti veya önizlemenin süresi doldu.")
            report = synchronize(conn, actor, org, plan["source"],
                                 lambda: ERPBatch.model_validate(plan["batch"]), "import:" + str(plan_id),
                                 digest("import:" + str(plan_id)))
            if report.issues:
                raise HTTPException(422, {"code": "erp_rejected", "issues": [
                    issue.model_dump() for issue in report.issues
                ]})
            if plan["source"] == "erp_live":
                save_erp_cursor(conn, actor.organization_id, plan["next_cursor"])
            conn.execute(text("""
                UPDATE industrial.import_plans SET applied_at=now(), batch='{}'::jsonb
                WHERE organization_id=:org AND id=:id
                """), args)
            return WorkspaceEnvelope(workspace=workspace(conn, actor))

    return router
