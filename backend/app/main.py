from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import create_router
from app.catalog import Catalog, DemoSeed
from app.config import Settings
from app.db import Database
from app.industrial.api import create_router as industrial_router
from app.industrial.store import IndustrialDatabase
from app.providers.base import ModelProvider
from app.providers.fake import FakeProvider
from app.providers.muse import MuseProvider


def create_app(settings: Settings | None = None, *, transport: httpx.AsyncBaseTransport | None = None) -> FastAPI:
    settings = settings or Settings()
    industrial_url = settings.industrial_database_url.get_secret_value()
    if industrial_url and not settings.industrial_live and settings.model_provider != "fake":
        raise ValueError("Industrial deployments require the offline provider until model budgets are enforced")
    industrial = IndustrialDatabase(industrial_url) if industrial_url else None
    database = client = legacy_router = None
    if not settings.industrial_live:
        database = Database(settings.synthetic_database_url if settings.mode == "synthetic" else settings.database_url)
        seed = DemoSeed.load()
        client = httpx.AsyncClient(
            timeout=httpx.Timeout(settings.model_timeout_seconds, connect=5.0),
            transport=transport, follow_redirects=False, trust_env=False,
        )
        provider: ModelProvider = (
            MuseProvider(settings, client)
            if settings.model_provider != "fake"
            else FakeProvider(seed.invoiceRecord, next(offer for offer in seed.offers if offer.id == "offer-c"))
        )
        legacy_router = create_router(
            settings, Catalog(seed, database, mode=settings.mode), provider,
            offline=isinstance(transport, httpx.MockTransport),
        )

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        try:
            if database is not None:
                database.initialize()
            if industrial:
                industrial.check_role()
            yield
        finally:
            if client is not None:
                await client.aclose()
            if database is not None:
                database.engine.dispose()
            if industrial:
                industrial.engine.dispose()

    application = FastAPI(title="Pusula API", version="0.1.0", lifespan=lifespan)

    @application.middleware("http")
    async def isolate_demo(request: Request, call_next):
        if request.url.path.startswith("/api/") and request.cookies.get("pusula_view") == "demo":
            return JSONResponse(status_code=403, content={"detail": "Demo canlı API'ye erişemez."},
                                headers={"Cache-Control": "no-store"})
        return await call_next(request)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "Idempotency-Key", "Last-Event-ID"],
    )
    if legacy_router is not None:
        application.include_router(legacy_router)
    if industrial:
        application.include_router(industrial_router(settings, industrial))

    @application.exception_handler(RequestValidationError)
    async def invalid_request(_: Request, error: RequestValidationError):
        # Do not reflect user fields, raw OCR or secrets in validation responses.
        return JSONResponse(status_code=422, content={"detail": [
            {"loc": item["loc"], "type": item["type"], "msg": "Geçersiz veya eksik alan."}
            for item in error.errors()
        ]})

    @application.get("/health")
    def health():
        if settings.industrial_live:
            return {"status": "ok", "mode": "industrial-live", "supplierOutreach": settings.industrial_mail_mode}
        return {
            "status": "ok", "provider": settings.model_provider,
            "mode": settings.mode,
        }

    return application


app = create_app()
