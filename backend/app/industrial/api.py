from collections.abc import Callable
from contextlib import contextmanager
from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, Request, Response
from sqlalchemy import select, text
from starlette.concurrency import run_in_threadpool

from app.config import Settings
from app.industrial.tables import organizations
from app.http_security import check_origin, new_session_token, token_digest
from app.industrial.contracts import (
    ConnectionStatus,
    Credentials,
    MaterialView,
    Recommendation,
    WorkspaceCommand,
    WorkspaceEnvelope,
)
from app.industrial.decision_api import routes as decision_routes
from app.industrial.data_gateway import routes as data_routes
from app.industrial.erp_files import MAX_BYTES, ExcelCSVConnector
from app.industrial.live_mail import routes as mail_routes
from app.industrial.live_model_review import routes as model_review_routes
from app.industrial.live_savings import routes as savings_routes
from app.industrial.muse_marketplace import routes as muse_routes
from app.industrial.outreach_api import routes as outreach_routes
from app.industrial.procurement import routes as procurement_routes
from app.industrial.store import (
    API_PREFIX,
    SESSION_COOKIE,
    SESSION_SECONDS,
    IndustrialDatabase,
    digest,
    end_session,
    identity,
)
from app.industrial.sync import (
    StaleRevision,
    fetch_synthetic,
    lock_organization,
    synchronize,
)
from app.industrial.synthetic_erp import SyntheticERPConnector
from app.industrial.workspace import (
    connection_status,
    material_detail,
    recommendations,
    workspace,
)

IdempotencyKey = Annotated[UUID, Header(alias="Idempotency-Key")]


def create_router(
    settings: Settings,
    database: IndustrialDatabase,
    *,
    local_qa: Callable[..., APIRouter] | None = None,
) -> APIRouter:
    router = APIRouter(prefix=API_PREFIX, tags=["industrial"])
    cookie_name = "pusula_manual_qa_session" if local_qa is not None else SESSION_COOKIE
    dataset = "live" if settings.industrial_live else "synthetic"

    def throttle(key: str, limit: int):
        if not database.rate_allowed(key, limit):
            raise HTTPException(
                429, "İstek sınırına ulaşıldı.", headers={"Retry-After": "60"}
            )

    def session_digest(request: Request) -> str | None:
        return token_digest(request.cookies.get(cookie_name))

    def validate_access(conn, token_digest, write):
        actor = identity(conn, token_digest)
        if not actor:
            raise HTTPException(401, "Endüstriyel oturumunuz sona erdi.")
        actor_dataset = conn.scalar(
            select(organizations.c.dataset).where(organizations.c.id == actor.organization_id)
        )
        if actor_dataset != dataset:
            raise HTTPException(401, "Bu ortam için oturum açın.")
        if write and actor.access_role != "planner":
            raise HTTPException(403, "ERP işlemi için planlamacı yetkisi gerekir.")
        return actor

    def establish(request: Request, write: bool) -> str:
        token_digest = session_digest(request)
        if token_digest is None:
            raise HTTPException(401, "Endüstriyel oturum açın.")
        with database.engine.begin() as conn:
            actor = validate_access(conn, token_digest, write)
        scope = "write" if write else "read"
        maximum = (
            settings.industrial_write_rate if write else settings.industrial_read_rate
        )
        throttle(f"{scope}:{actor.organization_id}:{actor.user_id}", maximum)
        return token_digest

    @contextmanager
    def session(request: Request, *, write=False, preauthorized: str | None = None):
        token_digest = preauthorized or establish(request, write)
        with database.engine.connect() as conn:
            if not write:
                conn = conn.execution_options(isolation_level="REPEATABLE READ")
            with conn.begin():
                yield conn, validate_access(conn, token_digest, write)

    def origin(request: Request):
        check_origin(request, settings.cors_origins)

    @router.post("/session", status_code=204)
    def login(request: Request, credentials: Credentials):
        origin(request)
        if not settings.industrial_live and not settings.industrial_demo_auth:
            raise HTTPException(503, "Sentetik oturum açma bu sunucuda kapalı.")
        peer = request.client.host if request.client else "unknown"
        throttle(f"login:{peer}", settings.industrial_login_rate)
        secret = credentials.password.get_secret_value()
        if len(secret.encode()) > 72:
            raise HTTPException(401, "Kullanıcı adı veya parola geçersiz.")
        token = new_session_token()
        with database.engine.begin() as connection:
            issue = (
                "SELECT industrial.issue_live_session(:login, :secret, :digest)"
                if settings.industrial_live
                else "SELECT industrial.issue_demo_session(:login, :secret, :digest)"
            )
            allowed = connection.scalar(
                text(issue),
                {
                    "login": credentials.username,
                    "secret": secret,
                    "digest": digest(token),
                },
            )
            if not allowed:
                raise HTTPException(401, "Kullanıcı adı veya parola geçersiz.")
            previous = session_digest(request)
            if previous:
                end_session(connection, previous)
        response = Response(status_code=204, headers={"Cache-Control": "no-store"})
        response.set_cookie(
            cookie_name,
            token,
            max_age=SESSION_SECONDS,
            httponly=True,
            samesite="strict",
            secure=settings.industrial_secure_cookie,
            path=API_PREFIX,
        )
        return response

    @router.post("/session/end", status_code=204)
    def logout(request: Request):
        origin(request)
        token_digest = session_digest(request)
        if token_digest:
            with database.engine.begin() as conn:
                end_session(conn, token_digest)
        response = Response(status_code=204, headers={"Cache-Control": "no-store"})
        response.delete_cookie(
            cookie_name,
            path=API_PREFIX,
            secure=settings.industrial_secure_cookie,
            httponly=True,
            samesite="strict",
        )
        return response

    if local_qa is not None:
        router.include_router(local_qa(session, origin))
        return router

    @router.get("/workspace")
    def read_workspace(request: Request, response: Response) -> WorkspaceEnvelope:
        with session(request) as (conn, actor):
            result = WorkspaceEnvelope(workspace=workspace(conn, actor))
        response.headers["Cache-Control"] = "no-store"
        return result

    @router.get("/materials/{identifier}")
    def read_material(
        request: Request, response: Response, identifier: str
    ) -> MaterialView:
        with session(request) as (conn, actor):
            found = material_detail(conn, actor, identifier)
        if found is None:
            raise HTTPException(404, "Malzeme bulunamadı.")
        response.headers["Cache-Control"] = "no-store"
        return found

    @router.get("/recommendations")
    def read_recommendations(
        request: Request, response: Response
    ) -> list[Recommendation]:
        with session(request) as (conn, actor):
            result = recommendations(conn, actor)
        response.headers["Cache-Control"] = "no-store"
        return result

    @router.get("/erp/status")
    def read_status(request: Request, response: Response) -> list[ConnectionStatus]:
        with session(request) as (conn, actor):
            result = connection_status(conn, actor, live=settings.industrial_live)
        response.headers["Cache-Control"] = "no-store"
        return result

    def apply(
        request,
        response,
        revision,
        request_id,
        operation,
        fingerprint,
        fetch,
        preauthorized=None,
    ) -> WorkspaceEnvelope:
        origin(request)
        try:
            with session(request, write=True, preauthorized=preauthorized) as (
                conn,
                actor,
            ):
                org = lock_organization(
                    conn, actor, revision, str(request_id), fingerprint
                )
                report = None
                if org is not None:
                    report = synchronize(
                        conn,
                        actor,
                        org,
                        operation,
                        lambda: fetch(org),
                        str(request_id),
                        fingerprint,
                    )
                if report is None or not report.issues:
                    response.headers["Cache-Control"] = "no-store"
                    return WorkspaceEnvelope(workspace=workspace(conn, actor))
        except StaleRevision:
            raise HTTPException(409, "Kayıt güncelliğini yitirdi.") from None
        # Commit the rejection status and audit before returning its HTTP error.
        raise HTTPException(
            422, {"code": "erp_rejected", **report.model_dump(mode="json")}
        )

    @router.post("/commands")
    def command(
        request: Request,
        response: Response,
        body: WorkspaceCommand,
        key: IdempotencyKey,
    ) -> WorkspaceEnvelope:
        origin(request)
        if settings.industrial_live:
            with session(request, write=True):
                raise HTTPException(409, "Canlı çalışma alanı için gerçek ERP dosyası yükleyin.")
        if body.command != {"type": "sync"}:
            with session(request, write=True):
                raise HTTPException(
                    501, "Bu satın alma işlemi henüz kullanıma açılmadı."
                )
        return apply(
            request,
            response,
            body.expectedRevision,
            key,
            "synthetic",
            digest("sync"),
            lambda org: fetch_synthetic(
                SyntheticERPConnector(org["slug"], settings.industrial_feed_path)
            ),
        )

    @router.post("/erp/import")
    async def import_file(
        request: Request,
        response: Response,
        key: IdempotencyKey,
        format: Literal["csv", "xlsx"],
        expectedRevision: Annotated[int, Query(ge=0)],
    ) -> WorkspaceEnvelope:
        origin(request)
        authorization = await run_in_threadpool(establish, request, True)
        if settings.industrial_live:
            raise HTTPException(409, "Dosyayı önizleyip onaylayın.")
        # Body is bounded before Excel/CSV parsing or ZIP decompression.
        media = request.headers.get("content-type", "").split(";", maxsplit=1)[0]
        expected = {
            "csv": "text/csv",
            "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        }
        if media not in {expected[format], "application/octet-stream"}:
            raise HTTPException(415, "Geçersiz ERP dosya türü.")
        size = request.headers.get("content-length")
        if size and (not size.isdecimal() or int(size) > MAX_BYTES):
            raise HTTPException(413, "ERP dosyası 1 MiB sınırını aşıyor.")
        contents = bytearray()
        async for chunk in request.stream():
            if len(contents) + len(chunk) > MAX_BYTES:
                raise HTTPException(413, "ERP dosyası 1 MiB sınırını aşıyor.")
            contents.extend(chunk)
        key_hash = sha256(format.encode() + b":" + contents).hexdigest()
        connector = ExcelCSVConnector(format, bytes(contents))
        return await run_in_threadpool(
            apply,
            request,
            response,
            expectedRevision,
            key,
            "excel_csv",
            key_hash,
            lambda _: connector.fetch(),
            authorization,
        )

    router.include_router(muse_routes(session, origin))
    if settings.industrial_live:
        router.include_router(data_routes(session, origin, establish, settings))
        router.include_router(mail_routes(session, origin, settings))
        router.include_router(model_review_routes(session, origin, throttle, settings))
        router.include_router(savings_routes(session, origin))
    else:
        router.include_router(procurement_routes(session, origin))
        router.include_router(outreach_routes(session, origin))
        router.include_router(decision_routes(session, origin))
    return router
