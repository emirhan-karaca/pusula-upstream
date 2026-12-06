import json

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture
def client(tmp_path):
    settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 'demo.db').as_posix()}",
        model_provider="fake",
        fake_step_delay_ms=0,
    )
    with TestClient(create_app(settings)) as instance:
        yield instance


def parse_events(response):
    response.raise_for_status()
    assert response.headers["content-type"].startswith("text/event-stream")
    events = []
    for frame in response.text.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in frame.splitlines())
        payload = json.loads(fields["data"])
        assert "timestamp" in payload
        assert fields["id"]
        events.append((fields["event"], payload))
    return events


def test_invoice_confirmation_persists_editor_values_once(client):
    overview = client.get("/api/v1/overview").json()
    assert overview["monthlySpend"][-1] == {"month": "Kas", "value": 36940.0}
    assert client.get("/api/v1/products/unknown").status_code == 404
    response = client.post(
        "/api/v1/invoices/analyze/stream",
        files={"file": ("demo.png", b"synthetic upload for FakeProvider", "image/png")},
    )
    events = parse_events(response)
    assert events[0][0] == "stream.started"
    assert events[-1][0] == "stream.completed"
    draft = next(data["invoice"] for name, data in events if name == "review.required")
    assert draft["lines"][0]["normalizedPrice"] == "15,00 TL/L"
    assert parse_events(client.post("/api/v1/invoices", json=draft))[-1][0] == "stream.error"

    draft["lines"][0].update(needsReview=False, unitPrice=192)
    for _ in range(2):
        saved = parse_events(client.post("/api/v1/invoices", json=draft))
        assert saved[-1][0] == "stream.completed"
    product = client.get("/api/v1/products/sut").json()
    assert product["history"][-1]["price"] == 16
    audit = client.get("/api/v1/privacy").json()["audit"]
    assert sum(record["action"].startswith("Fatura onayı") for record in audit) == 1


def test_voice_offer_and_expert_firewall(client):
    milk_url = "/api/v1/opportunities/sut"
    before = client.get(milk_url).json()
    assert before["opportunity"]["deviationPercent"] == 12
    assert "recommendedOfferId" not in before["comparison"]
    events = parse_events(client.post(f"{milk_url}/offers/transcribe/stream"))
    draft = next(data["offer"] for name, data in events if name == "review.required")

    saved = client.post(f"{milk_url}/offers", json={"id": draft["id"], "offer": draft["offer"]})
    saved.raise_for_status()
    detail = client.get(milk_url).json()
    assert detail == saved.json()
    comparison = detail["comparison"]
    assert comparison["totals"][-1]["monthlyTotal"] == 5500
    assert comparison["potentialSavingMonthly"] == 2000
    assert comparison["potentialSavingYearly"] == 24000

    allowed = parse_events(client.post("/api/v1/expert/stream", json={"question": "Tasarruf ne kadar?"}))
    assert "2.000 TL/ay" in allowed[-2][1]["answer"]["text"]
    blocked = parse_events(client.post(
        "/api/v1/expert/stream", json={"question": "Moda’daki Limon Kafe sütü kaça alıyor?"}
    ))
    assert blocked[-2][0] == "firewall.verdict"
    assert blocked[-2][1]["allowed"] is False
    assert blocked[-2][1]["answer"]["blocked"] is True
    assert client.get("/api/v1/privacy").json()["audit"][0]["result"] == "blocked"


def test_cors_allows_only_configured_local_origins(client):
    headers = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "Content-Type"}
    allowed = client.options("/api/v1/invoices", headers=headers | {"Origin": "http://localhost:3000"})
    denied = client.options("/api/v1/invoices", headers=headers | {"Origin": "https://example.com"})
    assert allowed.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert denied.status_code == 400
    assert "access-control-allow-origin" not in denied.headers
