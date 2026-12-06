import asyncio
import logging
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from app.catalog import Catalog
from app.config import Settings
from app.domain.expert import answer_with_tool, privacy_verdict
from app.domain.invoice_privacy import InvoicePreparationError, prepare_invoice
from app.domain.synthetic_invoice import SyntheticInvoiceError, load_synthetic_invoice
from app.providers.base import ModelProvider, ProviderError, Upload
from app.schemas.domain import (
    ExpertRequest,
    InvoiceRecord,
    Opportunity,
    OpportunityDetail,
    OverviewData,
    PrivacyData,
    Product,
    SaveOfferRequest,
)
from app.schemas.events import EventStream
from app.workspace import WORKSPACE_COOKIE, check_origin, new_workspace_token, workspace_id

LOGGER = logging.getLogger(__name__)
MEDIA_INVOICE = {"application/pdf", "image/jpeg", "image/png", "image/webp"}
MEDIA_VOICE = {"audio/wav", "audio/wave", "audio/x-wav", "application/octet-stream"}
MAX_UPLOAD_BYTES = 12 * 1024 * 1024


async def read_upload(file: UploadFile | None, accepted: set[str]) -> Upload | None:
    if file is None:
        return None
    try:
        content_type = file.content_type or ""
        if content_type not in accepted:
            raise HTTPException(status_code=415, detail="Dosya türü desteklenmiyor.")
        content = await file.read(MAX_UPLOAD_BYTES + 1)
        if not content:
            raise HTTPException(status_code=422, detail="Boş dosya yüklenemez.")
        if len(content) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Dosya 12 MB sınırını geçiyor.")
        return Upload(content=content, content_type=content_type)
    finally:
        await file.close()


def sse(stream: EventStream, events: AsyncIterator[str]) -> StreamingResponse:
    async def validated_events() -> AsyncIterator[str]:
        try:
            async for event in events:
                yield event
        except (ProviderError, InvoicePreparationError, SyntheticInvoiceError) as error:
            yield stream.emit("stream.error", message=str(error), status="error")
        except ValidationError:
            yield stream.emit("stream.error", message="İşlem çıktısı doğrulanamadı.", status="error")
        except Exception as error:
            LOGGER.error("SSE job %s failed (%s)", stream.id, type(error).__name__)
            yield stream.emit("stream.error", message="İşlem tamamlanamadı. Tekrar deneyin.", status="error")

    return StreamingResponse(
        validated_events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no"},
    )


def create_router(settings: Settings, catalog: Catalog, provider: ModelProvider, *, offline: bool = False) -> APIRouter:
    router = APIRouter(prefix="/api/v1")
    synthetic = catalog.mode == "synthetic"

    def model_access(request: Request) -> None:
        if offline or settings.model_provider == "fake":
            return
        if not settings.local_model_access:
            raise HTTPException(503, "Bu sunucuda ücretli model erişimi kapalı.")
        loopback = {"127.0.0.1", "::1"}
        proxied = any(h == "forwarded" or h.startswith("x-forwarded-") for h in request.headers)
        if (not request.client or request.client.host not in loopback or proxied
                or request.url.hostname not in {*loopback, "localhost"}):
            raise HTTPException(403, "Model erişimi yalnızca doğrudan yerel bağlantıya açık.")

    model_gate = [Depends(model_access)]

    async def pause() -> None:
        if settings.model_provider == "fake" and settings.fake_step_delay_ms:
            await asyncio.sleep(settings.fake_step_delay_ms / 1000)

    def active_catalog(request: Request) -> Catalog:
        return catalog.for_workspace(workspace_id(request.cookies.get(WORKSPACE_COOKIE), synthetic=synthetic))

    def require_opportunity(active: Catalog, opportunity_id: str) -> OpportunityDetail:
        detail = active.opportunity(opportunity_id)
        if detail is None:
            raise HTTPException(status_code=404, detail="Fırsat bulunamadı.")
        return detail

    @router.get("/overview", response_model_exclude_none=True)
    def overview(request: Request) -> OverviewData:
        return active_catalog(request).overview()

    @router.get("/products", response_model_exclude_none=True)
    def products(request: Request) -> list[Product]:
        return active_catalog(request).products()

    @router.get("/products/{product_id}", response_model_exclude_none=True)
    def product(request: Request, product_id: str) -> Product:
        found = next((item for item in active_catalog(request).products() if item.id == product_id), None)
        if found is None:
            raise HTTPException(status_code=404, detail="Ürün bulunamadı.")
        return found

    @router.get("/opportunities", response_model_exclude_none=True)
    def opportunities(request: Request) -> list[Opportunity]:
        return active_catalog(request).opportunities()

    @router.get("/opportunities/{opportunity_id}", response_model_exclude_none=True)
    def opportunity(request: Request, opportunity_id: str) -> OpportunityDetail:
        return require_opportunity(active_catalog(request), opportunity_id)

    @router.get("/privacy", response_model_exclude_none=True)
    def privacy(request: Request) -> PrivacyData:
        return active_catalog(request).privacy()

    @router.get("/invoices", response_model_exclude_none=True)
    def invoices(request: Request) -> list[InvoiceRecord]:
        return [draft.invoice for draft in catalog.database.confirmed_invoices(active_catalog(request).workspace)]

    def analyze_document(request: Request, upload: Upload | None = None) -> StreamingResponse:
        active = active_catalog(request)
        cookie = None if active.workspace else new_workspace_token()
        workspace = active.workspace or workspace_id(cookie, synthetic=synthetic)
        stream = EventStream()

        async def events() -> AsyncIterator[str]:
            yield stream.emit("stream.started", jobId=stream.id, message="Fatura analizi başladı")
            await pause()
            document = None
            if synthetic:
                document = await run_in_threadpool(load_synthetic_invoice)
                yield stream.emit(
                    "agent.message", actor="Belge Kaynağı",
                    message="Onaylı sentetik fatura görseli doğrulandı", progress=20, status="success",
                )
                yield stream.emit(
                    "progress", actor="Document Agent", model=provider.label, tool="extract_invoice",
                    message="Sentetik görsel Glimmer ile analiz ediliyor", progress=35, status="working",
                )
            elif not catalog.demo and upload is not None:
                yield stream.emit("progress", actor="Privacy Engine", message="Belge yerelde okunuyor", progress=12)
                document = await run_in_threadpool(prepare_invoice, upload.content, upload.content_type)
                message = (
                    "Yerel OCR tamamlandı · " + ", ".join(document.masked_fields) + " maskelendi"
                    if document.masked_fields else
                    "Yerel metin çıkarımı ve hassas alan taraması tamamlandı"
                )
                yield stream.emit(
                    "agent.message", actor="Privacy Engine", tool="pre_authorize",
                    message=message, progress=25, status="success",
                )
            else:
                yield stream.emit(
                    "agent.message", actor="Privacy Engine", tool="pre_authorize",
                    message="Sentetik demo faturası seçildi", progress=25, status="success",
                )
            await pause()
            draft = await provider.extract_invoice(document)
            draft = await run_in_threadpool(
                catalog.database.store_draft, draft.model_copy(update={"workspace": workspace})
            )
            invoice = draft.invoice
            yield stream.emit(
                "agent.message", actor="Document Agent", model=provider.label, tool="extract_invoice",
                message=f"{len(invoice.lines)} satır bulundu", progress=55, status="info",
            )
            await pause()
            for line in invoice.lines:
                scale = draft.scales.get(line.id)
                if scale and scale.unitsPerPackage != 1 and line.normalizedPrice:
                    yield stream.emit(
                        "agent.message", actor="Birim Fiyat Hesabı", tool="normalize_product",
                        message=f"{line.name or 'Satır'} · {scale.purchaseUnit} → {line.normalizedPrice}",
                        progress=76, status="success",
                    )
            await pause()
            yield stream.emit(
                "review.required", actor="Belge İnceleme", tool="review_invoice",
                message="Taslak hazır · kayıttan önce belgeyi kontrol edin",
                progress=92, invoice=invoice, status="working",
            )
            yield stream.emit("stream.completed", message="Çıkarma tamamlandı · kullanıcı kontrolü bekleniyor", status="info")

        response = sse(stream, events())
        if cookie:
            response.set_cookie(
                WORKSPACE_COOKIE, cookie, httponly=True, samesite="lax", secure=request.url.scheme == "https",
            )
        return response

    if synthetic:
        @router.post("/invoices/synthetic/analyze/stream", response_class=StreamingResponse, dependencies=model_gate)
        async def analyze_synthetic_invoice(request: Request):
            check_origin(request, settings.cors_origins)
            if request.query_params:
                raise HTTPException(status_code=422, detail="Sentetik analiz sunucudaki onaylı örneği kullanır.")
            async for chunk in request.stream():
                if chunk:
                    raise HTTPException(status_code=422, detail="Sentetik analiz dosya veya metin kabul etmez.")
            return analyze_document(request)
    else:
        @router.post("/invoices/analyze/stream", response_class=StreamingResponse, dependencies=model_gate)
        async def analyze_invoice(request: Request, file: Annotated[UploadFile | None, File()] = None):
            check_origin(request, settings.cors_origins)
            upload = await read_upload(file, MEDIA_INVOICE)
            if not catalog.demo and upload is None:
                raise HTTPException(status_code=422, detail="Analiz için fatura görseli veya PDF seçin.")
            return analyze_document(request, upload)

    @router.post("/invoices", response_class=StreamingResponse)
    async def save_invoice(request: Request, invoice: InvoiceRecord):
        check_origin(request, settings.cors_origins)
        workspace = active_catalog(request).workspace
        if workspace is None:
            raise HTTPException(status_code=403, detail="Bu fatura taslağına erişim izniniz yok.")
        stream = EventStream()

        async def events() -> AsyncIterator[str]:
            yield stream.emit("progress", actor="Firewall", message="Kaynak ve kullanım amacı denetleniyor")
            await pause()
            try:
                saved = await run_in_threadpool(catalog.database.save_invoice, invoice, workspace)
            except PermissionError:
                yield stream.emit(
                    "firewall.verdict", actor="Firewall", allowed=False,
                    message="Fatura taslağına erişim verilmedi.", status="blocked",
                )
                raise ProviderError("Bu fatura taslağına erişim izniniz yok.") from None
            except ValueError as error:
                raise ProviderError(str(error)) from error
            yield stream.emit(
                "firewall.verdict", actor="Firewall",
                message="Kendi belgeniz · analiz için izin verildi", allowed=True,
            )
            yield stream.emit(
                "stream.completed", actor="Market Intelligence",
                message=f"{len(saved.lines)} kalem kaydedildi · satın alma geçmişi güncellendi",
            )

        return sse(stream, events())

    @router.post("/opportunities/{opportunity_id}/offers/transcribe/stream", response_class=StreamingResponse, dependencies=model_gate)
    async def transcribe_offer(
        request: Request, opportunity_id: str, file: Annotated[UploadFile | None, File()] = None
    ):
        check_origin(request, settings.cors_origins)
        detail = await run_in_threadpool(require_opportunity, active_catalog(request), opportunity_id)
        audio = await read_upload(file, MEDIA_VOICE)
        stream = EventStream()

        async def events() -> AsyncIterator[str]:
            yield stream.emit("stream.started", jobId=stream.id, message="Sesli teklif alındı")
            await pause()
            yield stream.emit(
                "progress", actor="Voice Agent", tool="transcribe_offer",
                message="Ses metne dönüştürülüyor", progress=40,
            )
            offer = await provider.extract_voice_offer(audio, opportunity_id, detail.unit)
            await pause()
            yield stream.emit(
                "review.required", actor="Procurement Agent", model=provider.label,
                message="Teklif alanları onayınıza hazır", progress=92, offer=offer,
            )
            yield stream.emit("stream.completed", message="Sesli teklif yapılandırıldı")

        return sse(stream, events())

    @router.post("/opportunities/{opportunity_id}/offers", response_model_exclude_none=True)
    def save_offer(request: Request, opportunity_id: str, payload: SaveOfferRequest) -> OpportunityDetail:
        check_origin(request, settings.cors_origins)
        active = active_catalog(request)
        detail = require_opportunity(active, opportunity_id)
        try:
            active.save_offer(detail, payload)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        return require_opportunity(active, opportunity_id)

    @router.post("/expert/stream", response_class=StreamingResponse, dependencies=model_gate)
    async def expert(request: Request, payload: ExpertRequest):
        check_origin(request, settings.cors_origins)
        if synthetic:
            raise HTTPException(status_code=403, detail="Sentetik modda Uzman Masası işlem günlüğünü gösterir.")
        active = active_catalog(request)
        stream = EventStream()

        async def events() -> AsyncIterator[str]:
            yield stream.emit("stream.started", message="Uzman soruyu aldı")
            await pause()
            yield stream.emit(
                "progress", actor="Recommendation Firewall",
                message="Kaynak, amaç ve çıkarım riski denetleniyor",
            )
            answer = privacy_verdict(payload.question, demo=active.demo)
            if answer:
                await run_in_threadpool(
                    catalog.database.append_audit,
                    "Uzman sorgusu · özel veri talebi", answer.sourceStamp, True, active.workspace,
                )
                yield stream.emit("firewall.verdict", actor="Firewall", answer=answer, allowed=False)
                yield stream.emit("stream.completed", message="İstek güvenle engellendi")
                return
            intent = await provider.choose_expert_tool(payload.question)
            answer = await run_in_threadpool(answer_with_tool, active, intent)
            await pause()
            yield stream.emit("agent.message", actor="Uzman", model=provider.label, answer=answer)
            yield stream.emit("stream.completed", message="Yanıt tamamlandı")

        return sse(stream, events())

    return router
