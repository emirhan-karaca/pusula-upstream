"""Explicit, read-only model review for short quotation excerpts."""

import base64
import json
from hashlib import sha256
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import StringConstraints

from app.industrial import glimmer, model_io
from app.industrial.erp_contract import Input


class ReviewRequest(Input):
    excerpt: Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=1600)]
    confirmed: Literal[True]


def routes(session, origin, throttle, settings):
    router = APIRouter(prefix="/model-review")
    key = settings.openrouter_api_key
    enabled = settings.industrial_model_review and bool(key.get_secret_value().strip())

    @router.get("")
    def status(request: Request, response: Response):
        with session(request) as (_, actor):
            response.headers["Cache-Control"] = "no-store"
            return {"enabled": enabled and actor.access_role == "planner"}

    @router.post("")
    def review(request: Request, body: ReviewRequest, response: Response):
        origin(request)
        with session(request, write=True) as (_, actor):
            organization = actor.organization_id
        if not enabled:
            raise HTTPException(409, "Model bağlantısı yapılandırılmadı.")
        throttle(f"live-model:{organization}", 3)
        data = body.excerpt.encode("utf-8")
        source = model_io.Source(
            model=model_io.GLIMMER, operation="text", message="planner-quote-review",
            digest=sha256(data).hexdigest(), content=base64.b64encode(data).decode(), max_tokens=768,
        )
        try:
            status_code, raw = model_io.post(source, key, glimmer.request(source), None)
            if status_code != 200:
                raise ValueError("Provider request failed")
            quote = glimmer.validate_observation(glimmer.tool_arguments(json.loads(raw)))
        except (TypeError, ValueError, httpx.HTTPError):
            raise HTTPException(502, "Model sonucu alınamadı. Anahtarı ve model erişimini kontrol edin.") from None
        response.headers["Cache-Control"] = "no-store"
        return {"terms": quote, "check": quote.reconciliation()}

    return router
