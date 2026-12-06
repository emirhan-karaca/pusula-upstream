"""Local-only QA API. A model worker is started only after committed user consent."""

import base64
import subprocess
import sys
from functools import partial
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import text
from starlette.concurrency import run_in_threadpool

from app.industrial import voice, voice_pipeline
from app.industrial.model_io import (
    DEFAULT_SOURCE_BYTES,
    MAX_SOURCE_BASE64,
    QA_AUDIO_BYTES,
)

MAX_JSON_BYTES = MAX_SOURCE_BASE64 + 4096
SAMPLES = {
    "pilot.png": "6b5e8a763333f7a5922bcef1bbf6d96abe9dbb507461c3b4e5500f5b1784685b",
    "contract-financial.png": "54d252adfd287931965d1c0d53815a15dd5e77aa170a2b74b4c80cbdc4354c95",
    "table.png": "ddfe1ccb1549ffed57425846941080ee3c9f34a66838cfe9b19245ad1fdc13fb",
}
FIXTURES = Path(__file__).resolve().parents[2] / "tests/fixtures/model_eval"
PRIVATE = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}


class SendRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    operation: Literal["image", "voice", "text"]
    sha256: Annotated[str, Field(pattern="^[a-f0-9]{64}$")]
    data: Annotated[str, Field(max_length=MAX_SOURCE_BASE64, min_length=4)] | None = (
        None
    )
    transcript_id: UUID | None = None
    stt_model: (
        Literal["meta/muse-voice-transcribe-1.0", "openai/whisper-large-v3"] | None
    ) = None
    providerConsent: Literal[True]
    fictionalOnly: Literal[True]


class TranscriptVersion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    correction: Annotated[str, Field(min_length=1, max_length=12000)] | None = None


def dispatch(state: Path, task: UUID) -> str:
    # The normal app role never opens the scoped credentials file or the model key.
    try:
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "app.industrial.manual_qa_launcher",
                "work",
                str(state),
                str(task),
            ],
            cwd=Path(__file__).resolve().parents[2],
            text=True,
            capture_output=True,
            timeout=88,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired):
        return "unconfirmed"
    status = result.stdout.strip()
    if status in {"review", "failed", "denied", "scope_ended"}:
        return status
    return "unconfirmed"


def routes(session, origin, *, state: Path):
    router = APIRouter(prefix="/manual-qa", tags=["local-manual-qa"])

    def result(conn, run_id):
        view = conn.scalar(text("SELECT manual_qa.result(:id)"), {"id": run_id})
        if view is None:
            raise HTTPException(404, "QA kaydı bulunamadı.")
        analysis = view.get("analysis")
        if view["operation"] == "voice" and analysis and analysis.get("transcript"):
            analysis.setdefault(
                "normalizedTranscript", voice_pipeline.normalize(analysis["transcript"])
            )
        return view

    @router.post("/runs/{run_id}/transcripts")
    def save_transcript(
        run_id: UUID, version: TranscriptVersion, request: Request, response: Response
    ):
        origin(request)
        if request.headers.get("origin") is None:
            raise HTTPException(403, "Yerel QA oturumu gerekli.")
        with session(request, write=True) as (conn, _):
            parent = result(conn, run_id)
            raw = (parent.get("analysis") or {}).get("transcript")
            if parent["operation"] != "voice" or not raw:
                raise HTTPException(409, "İşlenecek bir ses transkripti bulunamadı.")
            kind = "normalized" if version.correction is None else "corrected"
            contents = (
                voice_pipeline.normalize(raw)
                if version.correction is None
                else version.correction.strip()
            )
            if not contents:
                raise HTTPException(422, "Düzeltme boş olamaz.")
            version_id = conn.scalar(
                text("SELECT manual_qa.save_transcript(:parent,:kind,:contents)"),
                {"parent": run_id, "kind": kind, "contents": contents},
            )
            if not version_id:
                raise HTTPException(409, "Transkript sürümü kaydedilemedi.")
        response.headers.update(PRIVATE)
        return {
            "id": version_id,
            "kind": kind,
            "text": contents,
            "sha256": sha256(contents.encode("utf8")).hexdigest(),
        }

    @router.get("/status")
    def get_status(request: Request, response: Response):
        with session(request) as (conn, _):
            budget = conn.scalar(text("SELECT manual_qa.available()"))
            if budget is None:
                raise HTTPException(403, "Bu oturum yerel QA için yetkili değil.")
        response.headers.update(PRIVATE)
        return {
            "budget": budget,
            "samples": list(SAMPLES),
            "max_audio_seconds": voice.QA_AUDIO_SECONDS,
            "max_audio_bytes": QA_AUDIO_BYTES,
            "max_image_bytes": DEFAULT_SOURCE_BYTES,
        }

    @router.get("/samples/{name}")
    def sample(name: str, request: Request):
        with session(request) as (conn, _):
            if conn.scalar(text("SELECT manual_qa.available()")) is None:
                raise HTTPException(403, "QA yetkisi gerekli.")
        if name not in SAMPLES:
            raise HTTPException(404, "Örnek bulunamadı.")
        data = (FIXTURES / name).read_bytes()
        if sha256(data).hexdigest() != SAMPLES[name]:
            raise HTTPException(503, "QA örneği doğrulanamadı.")
        return Response(
            data,
            media_type="image/png",
            headers={
                **PRIVATE,
                "Content-Disposition": f'attachment; filename="{name}"',
            },
        )

    @router.post("/runs")
    async def send(request: Request, response: Response):
        origin(request)
        if request.headers.get("origin") is None:
            raise HTTPException(403, "Yerel QA ekranından açık gönderim onayı gerekir.")
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > MAX_JSON_BYTES:
                raise HTTPException(413, "Kaynak yükleme sınırını aşıyor.")
            raw.extend(chunk)
        try:
            submission = SendRequest.model_validate_json(raw)
            content = None
            if submission.operation == "text":
                if submission.data is not None or submission.transcript_id is None:
                    raise ValueError("transcript_version_required")
            else:
                if submission.data is None or submission.transcript_id is not None:
                    raise ValueError("invalid_media_source")
                content = base64.b64decode(submission.data, validate=True)
                maximum = (
                    QA_AUDIO_BYTES
                    if submission.operation == "voice"
                    else DEFAULT_SOURCE_BYTES
                )
                if (
                    len(content) > maximum
                    or sha256(content).hexdigest() != submission.sha256
                ):
                    raise ValueError("source_mismatch")
                if submission.operation == "image":
                    if submission.sha256 not in SAMPLES.values():
                        raise ValueError("unapproved_png")
                else:
                    await run_in_threadpool(
                        voice.read_pcm, content, voice.QA_AUDIO_SECONDS
                    )
        except (ValueError, ValidationError):
            raise HTTPException(
                422,
                "Kaynağı ve onayları kontrol edin. Listelenen PNG’ler veya en fazla 60 saniye ve 3 MiB mono PCM16 WAV kabul edilir.",
            ) from None

        def submit():
            with session(request, write=True) as (conn, _):
                return conn.execute(
                    text(
                        "SELECT * FROM manual_qa.submit(:id,:mode,:body,:digest,:consent,:fictional,:transcript,:stt)"
                    ),
                    {
                        "id": submission.id,
                        "mode": submission.operation,
                        "body": content,
                        "digest": bytes.fromhex(submission.sha256),
                        "consent": submission.providerConsent,
                        "fictional": submission.fictionalOnly,
                        "transcript": submission.transcript_id,
                        "stt": submission.stt_model,
                    },
                ).one_or_none()

        job = await run_in_threadpool(submit)
        if job is None:
            raise HTTPException(
                409, "QA yetkisi, kaynağı veya sürmekte olan işlemi kontrol edin."
            )
        worker_state = (
            await run_in_threadpool(partial(dispatch, state, job.task_id))
            if job.is_new
            else None
        )

        def read_result():
            with session(request) as (conn, _):
                return result(conn, submission.id)

        view = await run_in_threadpool(read_result)
        response.headers.update(PRIVATE)
        return {**view, "dispatch": worker_state}

    @router.get("/runs/{run_id}")
    def get_result(run_id: UUID, request: Request, response: Response):
        response.headers.update(PRIVATE)
        with session(request) as (conn, _):
            return result(conn, run_id)

    @router.get("/runs/{run_id}/source")
    def media(run_id: UUID, request: Request):
        with session(request) as (conn, _):
            row = conn.execute(
                text("SELECT * FROM manual_qa.media(:id)"), {"id": run_id}
            ).one_or_none()
        if row is None:
            raise HTTPException(404, "QA kaynağı bulunamadı.")
        return Response(bytes(row.content), media_type=row.mime, headers=PRIVATE)

    return router
