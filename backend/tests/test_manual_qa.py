"""Offline QA integration against a disposable manual QA database."""

import base64
import hashlib
import json
import os
import wave
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import httpx
import psycopg
import pytest
from app.industrial import manual_qa
from app.industrial.local import local_config
from app.industrial.manual_qa_launcher import FRONTEND, app_for, dsn, setup, state_info
from app.industrial.model_broker import analyze
from app.industrial.worker import claim
from dotenv import dotenv_values
from fastapi.testclient import TestClient
from psycopg import sql
from pydantic import SecretStr

pytestmark = pytest.mark.skipif(
    os.getenv("PUSULA_PG_TESTS") != "1", reason="requires PostgreSQL"
)
API = "/api/v2/industrial"
QA = API + "/manual-qa"


@pytest.fixture
def sandbox(monkeypatch):
    state, info = state_info(setup())
    cfg = local_config()
    creds = (
        (state / "test-account.txt").read_text("utf8").splitlines()[-1].split(" ", 1)[1]
    )
    worker_name = info["worker"].removeprefix(".env.worker.")
    dispatched = []
    target = dsn(cfg, state.name, owner=True).render_as_string(hide_password=False)

    def dispatch(_, task):
        login = dotenv_values(state / info["worker"])["PROCUREMENT_WORKER_DSN"]

        def reply(req):
            body = json.loads(req.content)
            dispatched.append(body)
            if req.url.path.endswith("/audio/transcriptions"):
                if body["model"] == "openai/whisper-large-v3":
                    assert body["language"] == "tr"
                    return httpx.Response(
                        200,
                        json={
                            "model": "openai/whisper-large-v3",
                            "text": "Vade otuz gün.",
                            "usage": {"cost": 0.000008, "seconds": 1},
                        },
                    )
                assert set(body) == {"model", "input_audio"}
                wire = base64.b64decode(body["input_audio"]["data"])
                with wave.open(BytesIO(wire)) as wav:
                    seconds = wav.getnframes() / wav.getframerate()
                with psycopg.connect(target) as owner:
                    reserved = owner.execute(
                        "SELECT reserved FROM model_gate.calls WHERE task=%s", (task,)
                    ).fetchone()[0]
                assert str(reserved) == "0.00305000"
                if seconds == 60:
                    return httpx.Response(
                        200,
                        json={
                            "text": "Miktar yüz yirmi adet. Stokta iki yüz adet var. Birim fiyat yüz yetmiş beş lira yirmi beş kuruş. Teslimat beş iş günü içinde. Ödeme vadesi otuz gün. Ürün kodu MK 1042.",
                            "usage": {"cost": 0.003, "seconds": 60},
                        },
                    )
                return httpx.Response(
                    200,
                    json={
                        "text": "payment is due in 30 days.",
                        "usage": {"cost": 0.000124, "seconds": 2.48},
                    },
                )
            if isinstance(body["messages"][1]["content"], str):
                assert (
                    body["messages"][1]["content"]
                    == "Vade kırk beş gün. Ürün kodu 6205-2RS J3."
                )
                arguments = json.dumps(
                    {
                        "observations": [
                            {
                                "field": "paymentDays",
                                "value": "45",
                                "evidence": "Vade kırk beş gün",
                            },
                            {
                                "field": "code",
                                "value": "6205-2RS",
                                "evidence": "Ürün kodu 6205-2RS J3",
                            },
                            {
                                "field": "codeQualifier",
                                "value": "J3",
                                "evidence": "Ürün kodu 6205-2RS J3",
                            },
                        ]
                    }
                )
                return httpx.Response(
                    200,
                    json={
                        "model": "meta/muse-glimmer-30b",
                        "provider": "Together",
                        "usage": {
                            "cost": 0.001,
                            "prompt_tokens": 10,
                            "completion_tokens": 8,
                        },
                        "choices": [
                            {
                                "message": {
                                    "tool_calls": [
                                        {
                                            "type": "function",
                                            "function": {
                                                "name": "record_supplier_quote",
                                                "arguments": arguments,
                                            },
                                        }
                                    ]
                                }
                            }
                        ],
                    },
                )
            assert body["messages"][1]["content"][0]["type"] == "image_url"
            return httpx.Response(
                200,
                json={
                    "model": "meta/muse-glimmer-30b",
                    "provider": "Together",
                    "usage": {
                        "cost": 0.001,
                        "prompt_tokens": 10,
                        "completion_tokens": 8,
                    },
                    "choices": [
                        {
                            "message": {
                                "tool_calls": [
                                    {
                                        "type": "function",
                                        "function": {
                                            "name": "record_supplier_quote",
                                            "arguments": '{"action":"extract_quote","code":"MK-1042","unitPrice":173.21,"currency":"TRY"}',
                                        },
                                    }
                                ]
                            }
                        }
                    ],
                },
            )

        with psycopg.connect(login, autocommit=True) as conn:
            job = claim(conn)
            assert job and job[0] == task
            conn.execute("SELECT manual_qa.extend_voice_lease(%s,%s,%s)", job)
            is_text = conn.execute(
                "SELECT manual_qa.is_voice_text(%s)", (task,)
            ).fetchone()[0]
            return analyze(
                conn,
                job,
                SecretStr("offline-only"),
                httpx.MockTransport(reply),
                voice_transcript=is_text,
            )

    monkeypatch.setattr(manual_qa, "dispatch", dispatch)
    try:
        with TestClient(
            app_for(state),
            base_url="http://127.0.0.1:8225",
            headers={"Origin": FRONTEND},
        ) as client:
            assert (
                client.post(
                    API + "/session", json={"username": "demirtas", "password": creds}
                ).status_code
                == 204
            )
            yield client, dispatched, state
    finally:
        with psycopg.connect(
            dsn(cfg, "postgres", owner=True).render_as_string(hide_password=False),
            autocommit=True,
        ) as conn:
            conn.execute(
                sql.SQL("DROP DATABASE {} WITH (FORCE)").format(
                    sql.Identifier(state.name)
                )
            )
            conn.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(worker_name)))
        for filename in ("state.json", "test-account.txt", info["worker"]):
            (state / filename).unlink()
        state.rmdir()


def submission(content: bytes, operation: str, **overrides):
    return {
        "id": str(uuid4()),
        "operation": operation,
        "sha256": hashlib.sha256(content).hexdigest(),
        "data": base64.b64encode(content).decode(),
        "providerConsent": True,
        "fictionalOnly": True,
        **overrides,
    }


def test_user_gestures_source_bindings_and_no_implicit_spend(sandbox):
    client, dispatched, _ = sandbox
    assert client.get(QA + "/status").json()["budget"] == {
        "limit": 0.5,
        "used_or_reserved": 0.0,
    }
    png = (manual_qa.FIXTURES / "pilot.png").read_bytes()
    assert client.get(QA + "/samples/pilot.png").content == png
    assert (
        client.post(
            QA + "/runs", json=submission(png, "image", providerConsent=False)
        ).status_code
        == 422
    )
    assert (
        client.post(
            QA + "/runs", json=submission(png + b"not_approved", "image")
        ).status_code
        == 422
    )
    assert (
        client.post(
            QA + "/runs",
            json=submission(png, "image"),
            headers={"Origin": "http://127.0.0.1:3001"},
        ).status_code
        == 403
    )
    assert dispatched == []
    inbound = submission(png, "image")
    result = client.post(QA + "/runs", json=inbound)
    assert result.status_code == 200 and result.json()["analysis"]["validSchema"]
    assert result.json()["analysis"]["fields"]["unitPrice"] == "173.21"
    assert result.json()["review_required"]
    assert client.get(f"{QA}/runs/{inbound['id']}/source").content == png
    assert client.post(QA + "/runs", json=inbound).status_code == 200
    assert len(dispatched) == 1

    wav = (
        Path(manual_qa.__file__)
        .with_name("data")
        .joinpath("synthetic-payment.wav")
        .read_bytes()
    )
    inbound = submission(wav, "voice")
    result = client.post(QA + "/runs", json=inbound)
    assert result.status_code == 200
    assert result.json()["analysis"]["transcript"] == "payment is due in 30 days."
    assert result.json()["analysis"]["fields"]["paymentDays"] == 30
    assert result.json()["review_required"]
    assert client.get(f"{QA}/runs/{inbound['id']}/source").content == wav
    assert len(dispatched) == 2
    assert client.get(QA + "/status").json()["budget"]["used_or_reserved"] == 0.001124

    assert client.post(API + "/session/end").status_code == 204
    assert client.get(f"{QA}/runs/{inbound['id']}/source").status_code == 401


def pcm_wav(frames: int, *, rate: int = 24000, channels: int = 1) -> bytes:
    data = BytesIO()
    with wave.open(data, "wb") as wav:
        wav.setparams((channels, 2, rate, 0, "NONE", "not compressed"))
        wav.writeframes(b"\x00" * frames * channels * 2)
    return data.getvalue()


def test_full_minute_preserves_consent_budget_and_commercial_terms(sandbox):
    client, dispatched, _ = sandbox
    seconds = client.get(QA + "/status").json()["max_audio_seconds"]
    assert seconds == 60
    assert (
        client.post(
            QA + "/runs", json=submission(pcm_wav(24000 * 60 + 1), "voice")
        ).status_code
        == 422
    )
    assert (
        client.post(
            QA + "/runs", json=submission(pcm_wav(24000, channels=2), "voice")
        ).status_code
        == 422
    )
    assert dispatched == []
    content = pcm_wav(24000 * 60)
    upload = submission(content, "voice")
    result = client.post(QA + "/runs", json=upload)
    assert result.status_code == 200
    view = result.json()
    analysis = view["analysis"]
    assert view["reserved_usd"] == 0.00305 and view["actual_usd"] == 0.003
    assert analysis["transcriptStatus"] == "received"
    assert analysis["commercialExtractionStatus"] == "reported"
    assert analysis["fields"] == {
        "code": "MK-1042",
        "quantity": "120",
        "unit": "adet",
        "stock": "available",
        "unitPrice": "175.25",
        "currency": "TRY",
        "paymentDays": 30,
    }
    assert analysis["voiceTerms"] == {
        "stockQuantity": "200",
        "stockUnit": "adet",
        "deliveryDays": 5,
        "deliveryDayType": "business",
    }
    assert client.get(f"{QA}/runs/{upload['id']}/source").content == content
    assert len(dispatched) == 1


def test_long_voice_reserve_respects_remaining_budget(sandbox):
    client, dispatched, state = sandbox
    # A QA-only test limit below the one-minute reserve must deny even a short WAV.
    target = dsn(local_config(), state.name, owner=True)
    with psycopg.connect(target.render_as_string(hide_password=False)) as owner:
        owner.execute("UPDATE model_gate.limits SET usd=0.0029 WHERE scope='project'")
    response = client.post(QA + "/runs", json=submission(pcm_wav(24000), "voice"))
    assert response.status_code == 200 and response.json()["dispatch"] == "denied"
    assert response.json()["ledger_status"] is None and dispatched == []


def test_corrected_version_is_a_separately_approved_source(sandbox):
    client, dispatched, _ = sandbox
    inbound = submission(pcm_wav(24000), "voice")
    first = client.post(QA + "/runs", json=inbound)
    assert first.status_code == 200
    url = QA + "/runs/" + inbound["id"]
    raw = first.json()["analysis"]["transcript"]
    version = client.post(
        url + "/transcripts",
        json={"correction": "Vade kırk beş gün. Ürün kodu 6205-2RS J3."},
    ).json()
    assert len(dispatched) == 1 and version["kind"] == "corrected"
    request = {
        "id": str(uuid4()),
        "operation": "text",
        "transcript_id": version["id"],
        "sha256": version["sha256"],
        "fictionalOnly": True,
        "providerConsent": False,
    }
    assert client.post(QA + "/runs", json=request).status_code == 422
    request["providerConsent"] = True
    assert (
        client.post(QA + "/runs", json={**request, "sha256": "0" * 64}).status_code
        == 409
    )
    second = client.post(QA + "/runs", json=request)
    assert second.status_code == 200, second.json()
    assert second.json()["analysis"]["citedFields"] == {
        "paymentDays": {"value": "45", "source": "Vade kırk beş gün"},
        "code": {"value": "6205-2RS", "source": "Ürün kodu 6205-2RS J3"},
        "codeQualifier": {"value": "J3", "source": "Ürün kodu 6205-2RS J3"},
    }
    assert second.json()["catalog_match"] == "rul"
    assert second.json()["catalog_technical_review"] == "qualifier_conflict"
    assert second.json()["reserved_usd"] == 0.05 and len(dispatched) == 2
    assert client.get(url).json()["analysis"]["transcript"] == raw


def test_whisper_uses_same_source_and_its_own_consent_and_budget(sandbox):
    client, dispatched, state = sandbox
    audio = pcm_wav(24000)
    muse = submission(audio, "voice")
    first = client.post(QA + "/runs", json=muse).json()
    whisper = submission(audio, "voice", stt_model="openai/whisper-large-v3")
    assert (
        client.post(
            QA + "/runs", json={**whisper, "providerConsent": False}
        ).status_code
        == 422
    )
    assert len(dispatched) == 1
    second = client.post(QA + "/runs", json=whisper).json()
    assert first["source_sha256"] == second["source_sha256"]
    assert first["review_required"] and second["review_required"]
    assert (
        second["analysis"]["model"] == second["stt_model"] == "openai/whisper-large-v3"
    )
    assert second["reserved_usd"] == 0.001891 and second["actual_usd"] == 0.000008
    assert dispatched[0]["input_audio"] == dispatched[1]["input_audio"]
    assert (
        client.post(
            QA + "/runs",
            json={**whisper, "stt_model": "meta/muse-voice-transcribe-1.0"},
        ).status_code
        == 409
    )
    assert len(dispatched) == 2
    target = dsn(local_config(), state.name, owner=True)
    with psycopg.connect(target.render_as_string(hide_password=False)) as owner:
        assert (
            owner.execute(
                "SELECT count(*) FROM industrial.ai_usage WHERE model='openai/whisper-large-v3'"
            ).fetchone()[0]
            == 1
        )
