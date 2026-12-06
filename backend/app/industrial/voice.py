"""Validate and normalize mono PCM audio before the provider receives it."""

import base64
import struct
import sys
import wave
from array import array
from io import BytesIO

from pydantic import BaseModel, Field

from app.industrial.model_io import WHISPER, Source, Usage
from app.industrial.voice_terms import interpret

__all__ = [
    "QA_AUDIO_SECONDS",
    "Transcript",
    "interpret",
    "read_pcm",
    "request",
    "usage",
]

QA_AUDIO_SECONDS = 60


class Transcript(BaseModel):
    text: str = Field(min_length=1, max_length=12000)


def read_pcm(data: bytes, max_seconds: int) -> tuple[int, int, bytes]:
    # Verify the RIFF container boundaries and the declared data length before wave reads it.
    if len(data) < 44 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise ValueError("invalid_wav")
    if int.from_bytes(data[4:8], "little") + 8 != len(data):
        raise ValueError("invalid_wav_length")
    pos = 12
    data_size = None
    while pos + 8 <= len(data):
        chunk = data[pos : pos + 4]
        size = int.from_bytes(data[pos + 4 : pos + 8], "little")
        pos += 8 + size + (size % 2)
        if pos > len(data):
            raise ValueError("truncated_wav")
        if chunk == b"data":
            if data_size is not None or size % 2:
                raise ValueError("invalid_wav_data")
            data_size = size
    if pos != len(data) or data_size is None:
        raise ValueError("invalid_wav")
    try:
        with wave.open(BytesIO(data)) as wav:
            rate = wav.getframerate()
            frames = wav.getnframes()
            if (
                wav.getcomptype() != "NONE"
                or wav.getnchannels() != 1
                or wav.getsampwidth() != 2
                or rate not in {16000, 22050, 24000}
                or not 0 < frames <= max_seconds * rate
                or 2 * frames != data_size
            ):
                raise ValueError("unsupported_wav")
            raw = wav.readframes(frames)
            if len(raw) != data_size:
                raise ValueError("truncated_wav")
    except (wave.Error, EOFError, struct.error) as exc:
        raise ValueError("invalid_wav") from exc
    return rate, frames, raw


def request(source: Source) -> dict:
    if source.operation != "voice":
        raise ValueError("wrong_modality")
    rate, frames, raw = read_pcm(source.bytes(), source.audio_limit_seconds or 3)
    if rate == 22050:
        samples = array("h")
        samples.frombytes(raw)
        if sys.byteorder != "little":
            samples.byteswap()
        converted = array("h")
        for i in range(frames * 16000 // rate):
            j, r = divmod(i * rate, 16000)
            converted.append(
                (samples[j] * (16000 - r) + samples[min(j + 1, frames - 1)] * r)
                // 16000
            )
        if sys.byteorder != "little":
            converted.byteswap()
        raw = converted.tobytes()
        rate = 16000
    clean = BytesIO()
    with wave.open(clean, "wb") as out:
        out.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        out.writeframes(raw)
    return {
        "model": source.model,
        **({"language": "tr"} if source.model == WHISPER else {}),
        "input_audio": {
            "format": "wav",
            "data": base64.b64encode(clean.getvalue()).decode("ascii"),
        },
    }


def usage(payload: dict) -> Usage:
    reported = payload["usage"]
    # Seconds-priced routes can omit token counts.
    return Usage(
        cost=reported["cost"],
        prompt_tokens=reported.get("input_tokens", 0),
        completion_tokens=reported.get("output_tokens", 0),
    )
