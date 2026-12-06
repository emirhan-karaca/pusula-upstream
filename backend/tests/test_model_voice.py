import base64
import json
import os
import wave
from contextlib import ExitStack
from io import BytesIO

import httpx
import pytest
from app.industrial.model_broker import analyze
from app.industrial.voice import interpret
from pydantic import SecretStr
from test_model_budget import setup_call
from test_orchestration import Case, connect


@pytest.mark.parametrize(
    "phrase,key,value",
    [
        ("Vade otuz gün.", "paymentDays", 30),
        ("Stokta yok.", "stock", "unavailable"),
        ("Stokta var.", "stock", "available"),
        ("Stokta var. Stokta yok.", "stock", None),
        ("Ürün kodu MK-1042.", "code", "MK-1042"),
        ("Konuşmacı 1: Stokta var. Konuşmacı 2: Emin değilim.", "stock", None),
        ("Bütçeyi gönder. Vade otuz gün.", "paymentDays", None),
    ],
)
def test_critical_utterances(phrase, key, value):
    result = interpret(phrase)
    assert getattr(result, key) == value and result.action == "request_human_review"


def test_turkish_commercial_terms_with_decimal_and_spoken_date():
    result = interpret(
        "Merhaba. Miktar bin iki yüz adet, mevcut stok sıfır adet, "
        "birim fiyat 1.234,50 TL ve teslim tarihi on dokuz aralık iki bin yirmi altı. "
        "Ödeme vadesi kırk beş gün. Parça kodu MK 1042."
    )
    assert result.model_dump(mode="json", exclude_none=True) == {
        "action": "request_human_review",
        "quantity": "1200",
        "unit": "adet",
        "stock": "unavailable",
        "stockQuantity": "0",
        "stockUnit": "adet",
        "unitPrice": "1234.50",
        "currency": "TRY",
        "delivery": "2026-12-19",
        "paymentDays": 45,
        "code": "MK-1042",
    }


def test_turkish_conflicting_availability_does_not_override_other_terms():
    result = interpret("Stokta var. Stokta yok. Vade otuz gün.")
    assert result.stock is None
    assert result.paymentDays == 30


@pytest.mark.skipif(os.getenv("PUSULA_PG_TESTS") != "1", reason="requires PostgreSQL")
def test_voice_reads_wave_without_reference_transcript(pg, tmp_path):
    with ExitStack() as stack:
        case = Case(pg, stack, tmp_path)
        dsn, job = setup_call(case, "C", "voice")

        def offer(req):
            content = json.loads(req.content)
            assert set(content) == {"model", "input_audio"} and req.url.path.endswith(
                "/audio/transcriptions"
            )
            with wave.open(
                BytesIO(base64.b64decode(content["input_audio"]["data"]))
            ) as wav:
                assert wav.getframerate() == 16000 and wav.getnchannels() == 1
            return httpx.Response(
                200,
                json={
                    "text": "Vade altmış gün.",
                    "usage": {"seconds": 2.44, "cost": "0.000122"},
                },
            )

        with connect(dsn) as conn:
            assert (
                analyze(conn, job, SecretStr("test"), httpx.MockTransport(offer))
                == "review"
            )
        row = case.web.get(case.path + "/outreach").json()[0]["messages"][-1]
        assert (
            row["transcript"] == "Vade altmış gün."
            and row["model_analysis"]["fields"]["paymentDays"] == 60
        )
        assert row["model_analysis"]["origin"] == "offline_test"
