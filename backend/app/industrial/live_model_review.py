"""Human-authorized, source-bound model review in the live procurement lane."""

import base64
import json
from decimal import Decimal
from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID, uuid4

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from PIL import Image
from pydantic import StringConstraints
from sqlalchemy import text

from app.industrial import glimmer, model_io, voice, voice_pipeline
from app.industrial.erp_contract import Input, Key
from app.industrial.voice_terms import EXTRA_FIELDS

# Text/image requests use the provider's existing price ceilings. Muse Voice currently
# bills by duration. Reserve a margin over the documented 60-second cost and halt
# additional reservations if the provider reports a cost above the reservation.
RESERVE_USD = {"text": Decimal("0.01"), "image": Decimal("0.01"), "voice": Decimal("0.01")}
FAILURES = {
    "provider": "Model sağlayıcısı şu anda sonuç üretemedi. Kaynağı manuel inceleyebilirsiniz.",
    "invalid": "Modelin sonucu doğrulanamadı. Kaynağı manuel inceleyebilirsiniz.",
    "cost": "Modelin bildirdiği maliyet ayrılan tutarı aştı. Yeni incelemeler durduruldu.",
}


class Consent(Input):
    confirmed: Literal[True]


class ReviewRequest(Consent):
    excerpt: Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=1600)]


def make_source(operation, key, data):
    return model_io.Source(
        model=model_io.VOICE if operation == "voice" else model_io.GLIMMER,
        operation=operation, message=key, digest=sha256(data).hexdigest(),
        content=base64.b64encode(data).decode(), max_tokens=768,
        audio_limit_seconds=voice.QA_AUDIO_SECONDS if operation == "voice" else None,
    )


def thread_source(conn, organization, thread_id, kind, source_id):
    args = dict(o=organization, thread=thread_id, source=source_id)
    if kind == "message":
        body = conn.scalar(text("""
            SELECT body FROM industrial.live_mail_messages
            WHERE organization_id=:o AND thread_id=:thread AND id=:source
                AND sender='supplier' AND state='received'
        """), args)
        if body is None:
            raise HTTPException(404, "Tedarikçi mesajı bulunamadı.")
        excerpt = body.strip()[:1600]
        if len(excerpt) < 10:
            raise HTTPException(422, "İncelemek için yeterli teklif metni bulunamadı.")
        return "text", excerpt.encode()
    row = conn.execute(text("""
        SELECT a.media_type,a.content FROM industrial.live_mail_attachments a
        JOIN industrial.live_mail_messages m ON (a.organization_id,a.message_id)=(m.organization_id,m.id)
        WHERE a.organization_id=:o AND m.thread_id=:thread AND a.id=:source
            AND m.sender='supplier' AND m.state='received'
    """), args).one_or_none()
    if row is None:
        raise HTTPException(404, "Teklif eki bulunamadı.")
    operation = {"image/png": "image", "audio/wav": "voice", "audio/x-wav": "voice",
                 "audio/wave": "voice", "audio/vnd.wave": "voice"}.get(row.media_type)
    if operation is None:
        raise HTTPException(415, "Model incelemesi PNG ve WAV eklerini destekler.")
    return operation, bytes(row.content)


def decode_result(source, payload):
    if not isinstance(payload, dict) or payload.get("model", source.model) != source.model:
        raise ValueError("unexpected_model")
    if source.operation == "voice":
        transcript = voice.Transcript.model_validate(payload).text.strip()
        if not transcript:
            raise ValueError("missing_transcript")
        heard = voice.interpret(voice_pipeline.normalize(transcript))
        result = heard.model_dump(mode="json", exclude_none=True, exclude={"action", "missingField"})
        check = heard.reconciliation() if result else "no_terms"
        return {"transcript": transcript, "terms": result, "check": check,
                "voiceTerms": heard.model_dump(mode="json", include=set(EXTRA_FIELDS), exclude_none=True)}
    if payload.get("provider", "Together") != "Together":
        raise ValueError("unexpected_provider")
    quote = glimmer.validate_observation(glimmer.tool_arguments(payload))
    terms = quote.model_dump(mode="json", exclude_none=True)
    return {"terms": terms, "check": quote.reconciliation() if terms else "no_terms"}


def present(row):
    return {"id": row["id"], "source": row["source_key"], "model": row["model"],
            "state": row["state"], "actualUsd": row["actual_usd"],
            "error": FAILURES.get(row["failure"]), **(row["result"] or {})}


def routes(session, origin, throttle, settings):
    router = APIRouter(prefix="/model-review")
    key = settings.openrouter_api_key
    enabled = settings.industrial_model_review and bool(key.get_secret_value().strip())

    @router.get("")
    def status(request: Request, response: Response):
        with session(request) as (_, actor):
            response.headers["Cache-Control"] = "no-store"
            return {"enabled": enabled and actor.access_role == "planner"}

    @router.get("/threads/{thread_id}")
    def history(request: Request, response: Response, thread_id: Key):
        with session(request) as (conn, actor):
            rows = conn.execute(text("""
                SELECT * FROM industrial.live_model_calls WHERE organization_id=:o AND thread_id=:thread
                ORDER BY created_at,id LIMIT 100
            """), {"o": actor.organization_id, "thread": thread_id}).mappings().all()
        response.headers["Cache-Control"] = "no-store"
        return [present(row) for row in rows]

    def review(request, response, excerpt=None, thread_id=None, kind=None, source_id=None):
        origin(request)
        with session(request, write=True) as (conn, actor):
            if not enabled:
                raise HTTPException(409, "Model bağlantısı yapılandırılmadı.")
            organization = actor.organization_id
            source_key = "excerpt" if excerpt is not None else f"{kind}:{source_id}"
            operation, data = ("text", excerpt.encode()) if excerpt is not None else thread_source(
                conn, organization, thread_id, kind, str(source_id)
            )
            try:
                source = make_source(operation, source_key, data)
                body = voice.request(source) if operation == "voice" else glimmer.request(source)
                if operation == "voice":
                    body["language"] = "tr"
            except (Image.DecompressionBombError, OSError, ValueError):
                raise HTTPException(422, "Kaynak okunamadı. PNG veya en fazla 60 saniyelik mono PCM WAV kullanın.") from None
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
                         {"key": f"model-review:{organization}"})
            args = {"o": organization, "actor": actor.user_id, "thread": thread_id, "source": source_key,
                    "digest": source.digest, "model": source.model, "reserve": RESERVE_USD[operation]}
            prior = conn.execute(text("""
                SELECT * FROM industrial.live_model_calls
                WHERE organization_id=:o AND source_key=:source AND digest=:digest AND model=:model
            """), args).mappings().one_or_none()
            response.headers["Cache-Control"] = "no-store"
            if prior:
                return present(prior)
            throttle(f"live-model:{organization}", 3)
            usage_day = conn.scalar(text("SELECT industrial.reserve_live_model(:amount,:ceiling)"),
                                    {"amount": RESERVE_USD[operation], "ceiling": settings.industrial_model_daily_usd})
            if usage_day is None:
                raise HTTPException(429, "Günlük model harcama sınırı doldu veya model incelemeleri durduruldu.")
            identifier = uuid4()
            conn.execute(text("""
                INSERT INTO industrial.live_model_calls
                  (organization_id,id,actor_id,thread_id,source_key,digest,model,day,reserve_usd,state)
                VALUES(:o,:id,:actor,:thread,:source,:digest,:model,:day,:reserve,'pending')
            """), {**args, "id": identifier, "day": usage_day})

        actual = None
        result = None
        failure = "provider"
        try:
            status_code, raw = model_io.post(source, key, body, None)
            if status_code == 200:
                failure = "invalid"
                payload = json.loads(raw, object_pairs_hook=glimmer.unique_object)
                usage = voice.usage(payload) if operation == "voice" else model_io.Usage.model_validate(payload["usage"])
                actual = usage.cost
                if actual > RESERVE_USD[operation]:
                    failure = "cost"
                else:
                    result = decode_result(source, payload)
                    failure = None
        except (KeyError, TypeError, ValueError, httpx.HTTPError, RecursionError):
            pass

        with session(request, write=True) as (conn, actor):
            if failure == "cost":
                conn.execute(text("SELECT industrial.halt_live_model_day(:day)"), {"day": usage_day})
            row = conn.execute(text("""
                UPDATE industrial.live_model_calls SET state=:state,actual_usd=:actual,failure=:failure,result=CAST(:result AS jsonb)
                WHERE organization_id=:o AND id=:id AND state='pending' RETURNING *
            """), {"state": "ready" if result is not None else "failed", "actual": actual,
                   "failure": failure, "result": json.dumps(result) if result is not None else None,
                   "o": actor.organization_id, "id": identifier}).mappings().one()
        return present(row)

    @router.post("")
    def review_excerpt(request: Request, body: ReviewRequest, response: Response):
        return review(request, response, excerpt=body.excerpt)

    @router.post("/threads/{thread_id}/{kind}/{source_id}")
    def review_thread(request: Request, response: Response, thread_id: Key,
                      kind: Literal["message", "attachment"], source_id: UUID, body: Consent):
        return review(request, response, thread_id=thread_id, kind=kind, source_id=source_id)

    return router
