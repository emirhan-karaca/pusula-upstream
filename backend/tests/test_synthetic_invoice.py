from io import BytesIO

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.config import Settings
from app.domain.synthetic_invoice import load_synthetic_invoice
from app.main import create_app
from app.workspace import WORKSPACE_COOKIE
from local_invoice_app import VISUAL_ARGUMENTS, assert_synthetic_request, invoice_tool_response
from test_invoice_processing import invoice_result

ANALYZE = "/api/v1/invoices/synthetic/analyze/stream"
UPLOAD = "/api/v1/invoices/analyze/stream"
INVOICES = "/api/v1/invoices"


def test_synthetic_fixture_is_a_single_rgb_png_without_metadata():
    with Image.open(BytesIO(load_synthetic_invoice().content)) as image:
        assert image.format == "PNG" and image.mode == "RGB" and image.n_frames == 1
        assert image.info == {}
        image.verify()


@pytest.fixture
def synthetic_app(monkeypatch):
    requests = []
    arguments = VISUAL_ARGUMENTS.copy()

    def unexpected_ocr(*_, **__):
        pytest.fail("Synthetic analysis must never run OCR or prepare user uploads")

    monkeypatch.setattr("app.api.prepare_invoice", unexpected_ocr)
    monkeypatch.setattr("app.domain.invoice_privacy._ocr", unexpected_ocr)

    def respond(request):
        requests.append(request)
        assert_synthetic_request(request)
        return invoice_tool_response(arguments)

    def open_app(*, database_url="sqlite:///:memory:", mode="synthetic"):
        settings = Settings(
            _env_file=None, model_provider="openrouter", invoice_mode=mode,
            openrouter_api_key="fake-key", database_url=database_url, synthetic_database_url=database_url,
        )
        return TestClient(create_app(settings, transport=httpx.MockTransport(respond)))

    return open_app, requests, arguments


def test_synthetic_image_extraction_uses_model_values_and_requires_approval(synthetic_app):
    open_app, requests, _ = synthetic_app
    with open_app() as client:
        assert client.get("/health").json()["mode"] == "synthetic"
        events = invoice_result(client.post(ANALYZE))
        assert events[-1][0] == "stream.completed"
        invoice = next(event["invoice"] for name, event in events if name == "review.required")
        assert [line["name"] for line in invoice["lines"]] == ["Cam bardak", "Kahve"]
        assert [line["total"] for line in invoice["lines"]] == [165, 240]
        assert invoice["lines"][1]["normalizedPrice"] == "320,00 TL/kg"
        assert [invoice[field] for field in ("computedSubtotal", "subtotal", "taxTotal", "total")] == [405, 405, 81, 486]
        assert invoice["maskedFields"] == [] and invoice["issues"] == []
        assert "OCR" not in str(events) and "pre_authorize" not in str(events)
        assert client.get(INVOICES).json() == []
        assert client.get("/api/v1/overview").json()["invoiceCount"] == 0
        assert invoice_result(client.post(INVOICES, json=invoice))[-1][0] == "stream.completed"
        assert client.get(INVOICES).json()[0]["id"] == invoice["id"]
        assert len(requests) == 1


def test_synthetic_mode_rejects_uploads_client_flags_and_expert_content(synthetic_app):
    open_app, requests, _ = synthetic_app
    files = {"file": ("synthetic-invoice.png", b"unapproved-content", "image/png")}
    with open_app() as client:
        assert client.post(UPLOAD + "?synthetic=true", files=files).status_code == 404
        assert client.post(ANALYZE, files=files).status_code == 422
        assert client.post(ANALYZE, json={"synthetic": True, "image": "raw data"}).status_code == 422
        assert client.post(ANALYZE + "?fixture=custom.png").status_code == 422
        assert client.post("/api/v1/expert/stream", json={"question": "Özel bilgilere bak"}).status_code == 403
        assert not requests


def test_production_has_no_synthetic_route_and_cannot_read_synthetic_records(synthetic_app, tmp_path):
    open_app, requests, _ = synthetic_app
    database = f"sqlite:///{(tmp_path / 'workspaces.db').as_posix()}"
    with open_app(database_url=database) as synthetic:
        invoice = next(
            event["invoice"] for name, event in invoice_result(synthetic.post(ANALYZE))
            if name == "review.required"
        )
        assert invoice_result(synthetic.post(INVOICES, json=invoice))[-1][0] == "stream.completed"
        token = synthetic.cookies[WORKSPACE_COOKIE]
    with open_app(database_url=database, mode="private") as private:
        private.cookies[WORKSPACE_COOKIE] = token
        assert private.get("/health").json()["mode"] == "live"
        assert private.post(ANALYZE).status_code == 404
        assert private.get(INVOICES).json() == []
        assert invoice_result(private.post(INVOICES, json=invoice))[-1][0] == "stream.error"
        assert len(requests) == 1


@pytest.mark.parametrize(("field", "bad_value"), [("taxTotal", "unreadable"), ("total", 487)])
def test_invalid_visual_amount_requires_correction(synthetic_app, field, bad_value):
    open_app, requests, arguments = synthetic_app
    arguments[field] = bad_value
    with open_app() as client:
        invoice = next(
            event["invoice"] for name, event in invoice_result(client.post(ANALYZE))
            if name == "review.required"
        )
        assert any(issue["field"] == field and issue["blocking"] for issue in invoice["issues"])
        assert invoice_result(client.post(INVOICES, json=invoice))[-1][0] == "stream.error"
        assert client.get(INVOICES).json() == [] and len(requests) == 1


def test_modified_fixture_or_invalid_tool_response_ends_in_error(synthetic_app, monkeypatch, tmp_path):
    open_app, requests, arguments = synthetic_app
    with open_app() as client:
        arguments["lines"] = []
        events = invoice_result(client.post(ANALYZE))
        assert events[-1][0] == "stream.error"
        assert {name for name, _ in events}.isdisjoint({"review.required", "stream.completed"})
        assert len(requests) == 1

        fixture = tmp_path / "synthetic-invoice.png"
        fixture.write_bytes(load_synthetic_invoice().content + b"changed")
        monkeypatch.setattr("app.domain.synthetic_invoice._FIXTURE_PATH", fixture)
        events = invoice_result(client.post(ANALYZE))
        assert events[-1][0] == "stream.error" and "onaylı örnekle" in events[-1][1]["message"]
        assert len(requests) == 1
