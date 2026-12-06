"""Transport restricted to two server-controlled OpenRouter operations."""

import base64
import hashlib
from decimal import Decimal
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

GLIMMER = "meta/muse-glimmer-30b"
VOICE = "meta/muse-voice-transcribe-1.0"
WHISPER = "openai/whisper-large-v3"
MAX_RESPONSE_BYTES = 128 * 1024
DEFAULT_SOURCE_BYTES = 1024 * 1024
QA_AUDIO_BYTES = 3 * 1024 * 1024
MAX_SOURCE_BASE64 = 4 * ((QA_AUDIO_BYTES + 2) // 3)


class Source(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: Literal[
        "meta/muse-glimmer-30b",
        "meta/muse-voice-transcribe-1.0",
        "openai/whisper-large-v3",
    ]
    operation: Literal["image", "text", "voice"]
    message: str
    digest: str = Field(pattern="^[a-f0-9]{64}$")
    content: str = Field(max_length=MAX_SOURCE_BASE64)
    max_tokens: Literal[768]
    audio_limit_seconds: Literal[60] | None = None

    def bytes(self) -> bytes:
        return base64.b64decode(self.content, validate=True)

    @model_validator(mode="after")
    def verify(self) -> "Source":
        data = self.bytes()
        if hashlib.sha256(data).hexdigest() != self.digest or (
            self.operation == "voice"
        ) != (self.model in {VOICE, WHISPER}):
            raise ValueError("source_mismatch")
        if self.model == WHISPER and self.audio_limit_seconds != 60:
            raise ValueError("qa_audio_policy_required")
        if self.audio_limit_seconds is not None and self.operation != "voice":
            raise ValueError("invalid_audio_policy")
        byte_limit = (
            QA_AUDIO_BYTES if self.audio_limit_seconds else DEFAULT_SOURCE_BYTES
        )
        if not 0 < len(data) <= byte_limit:
            raise ValueError("invalid_source_size")
        return self


class Usage(BaseModel):
    cost: Decimal = Field(ge=0, max_digits=17, decimal_places=10)
    prompt_tokens: int = Field(ge=0, strict=True)
    completion_tokens: int = Field(ge=0, strict=True)


def post(
    source: Source, key: SecretStr, body: dict, transport: httpx.BaseTransport | None
) -> tuple[int, bytes]:
    endpoint = (
        "audio/transcriptions" if source.operation == "voice" else "chat/completions"
    )
    with (
        httpx.Client(
            transport=transport,
            trust_env=False,
            follow_redirects=False,
            timeout=httpx.Timeout(65 if source.audio_limit_seconds else 18, connect=3),
        ) as client,
        client.stream(
            "POST",
            "https://openrouter.ai/api/v1/" + endpoint,
            headers={"Authorization": "Bearer " + key.get_secret_value()},
            json=body,
        ) as response,
    ):
        raw = bytearray()
        for chunk in response.iter_bytes(chunk_size=8192):
            if len(raw) + len(chunk) > MAX_RESPONSE_BYTES:
                raise ValueError("response_too_large")
            raw.extend(chunk)
        return response.status_code, bytes(raw)
