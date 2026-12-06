import asyncio
import json
import wave
from io import BytesIO

import httpx
import pytest

from app.config import Settings
from app.providers.base import ProviderError, Upload
from app.providers.muse import MuseProvider


def wav_fixture() -> bytes:
    buffer = BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(24_000)
        wav.writeframes(b"\x00\x00" * 240)
    return buffer.getvalue()


def test_muse_validates_transcription_tool_arguments():
    settings = Settings(
        model_provider="muse",
        meta_model_api_key="fixture-key",
        glimmer_base_url="http://glimmer.test/v1",
        voice_base_url="https://voice.test/v1",
    )
    requests = []

    def respond(request: httpx.Request):
        requests.append(request.url.path)
        if request.url.path == "/v1/asr/transcribe":
            assert request.headers["authorization"] == "Bearer fixture-key"
            assert b"muse-voice-transcribe-1.0" in request.content
            return httpx.Response(200, json={
                "transcript": "Anadolu Çiftlik, 11 TL, 100 L, nakliye dahil, 30 gün."
            })
        body = json.loads(request.content)
        assert body["tools"][0]["function"]["name"] == "extract_offer"
        price = 11 if requests.count("/v1/chat/completions") == 1 else "geçersiz"
        arguments = {
            "supplier": "Anadolu Çiftlik",
            "unitPrice": price,
            "minimumOrder": 100,
            "shipping": 0,
            "payment": "30 gün",
        }
        calls = [{
            "type": "function",
            "function": {"name": "extract_offer", "arguments": json.dumps(arguments)},
        }]
        return httpx.Response(200, json={"choices": [{"message": {"tool_calls": calls}}]})

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            provider = MuseProvider(settings, client)
            audio = Upload(wav_fixture(), "audio/wav")
            offer = await provider.extract_voice_offer(audio, "sut", "L")
            assert offer.offer.unitPrice == 11
            assert offer.offer.minimumOrder == 100
            with pytest.raises(ProviderError, match="araç çıktısı doğrulanamadı"):
                await provider.extract_voice_offer(audio, "sut", "L")

    asyncio.run(exercise())
    assert requests == ["/v1/asr/transcribe", "/v1/chat/completions"] * 2
