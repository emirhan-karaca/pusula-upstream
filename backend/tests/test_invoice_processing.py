import json
from copy import deepcopy
from secrets import token_urlsafe

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.domain.documents import ExtractedInvoice, build_invoice_draft, confirm_invoice
from app.domain.invoice_privacy import PreparedInvoice, prepare_invoice, redact_text
from app.main import create_app
from app.workspace import WORKSPACE_COOKIE


DESCRIPTION = (
    "Fatura No: 00001234\nMeyve suyu 15 adet 20,00 TL\n"
    "Kablo 1,5 m 10,00 TL\nTemizlik ürünü 500 ml 0,12 TL\nDöviz etiketi: USD"
)
JUICE = {"name": "Meyve suyu", "quantity": 15, "unit": "adet", "unitPrice": 20, "lineTotal": 300}


def draft_for(payload, *, source=DESCRIPTION):
    return build_invoice_draft(
        ExtractedInvoice.model_validate(payload),
        PreparedInvoice(source, (), "00001234"),
    )


def invoice_result(response):
    assert response.status_code == 200
    frames = response.text.strip().split("\n\n")
    metadata = [
        (next(line[7:] for line in frame.splitlines() if line.startswith("event: ")),
         json.loads(next(line[6:] for line in frame.splitlines() if line.startswith("data: "))))
        for frame in frames
    ]
    return metadata


def test_numeric_vkn_and_other_identifiers_are_not_schema_fields():
    model = ExtractedInvoice.model_validate({
        "vkn": 1234567890,
        "TCKN": "12345678901",
        "iban": "TR" + "1" * 24,
        "telefon": "05001234567",
        "currency": "TL",
        "lines": [JUICE],
    })
    assert not {"vkn", "tckn", "iban", "telefon", "phone"} & set(ExtractedInvoice.model_json_schema()["properties"])
    assert "1234567890" not in model.model_dump_json()
    assert model.lines[0].name == "Meyve suyu"


def test_missing_or_invalid_optional_headers_remain_editable():
    draft = draft_for({"supplier": 123, "date": "31.02.2026", "currency": "TL", "lines": [JUICE]})
    assert draft.invoice.supplier is None and draft.invoice.date is None and draft.invoice.invoiceNumber is None
    assert {"supplier", "date", "invoiceNumber"} <= {issue.field for issue in draft.invoice.issues}
    assert not any(issue.blocking for issue in draft.invoice.issues)
    saved = confirm_invoice(draft, draft.invoice)
    assert saved.computedSubtotal == 300
    assert saved.date is None


@pytest.mark.parametrize("number", [1234, "1234", "0001234"])
def test_lost_leading_zero_is_flagged_without_coercion(number):
    draft = draft_for({"invoiceNumber": number, "currency": "TRY", "lines": [JUICE]})
    assert draft.invoice.invoiceNumber is None
    assert any(issue.field == "invoiceNumber" for issue in draft.invoice.issues)
    exact = draft_for({"invoiceNumber": "00001234", "currency": "TRY", "lines": [JUICE]})
    assert exact.invoice.invoiceNumber == "00001234"


@pytest.mark.parametrize(("field", "invalid"), [
    ("quantity", "1.200"),
    ("quantity", "15–20"),
    ("quantity", True),
    ("unitPrice", "-20"),
    ("unitPrice", "NaN"),
    ("unit", "belirsiz"),
    ("unit", None),
    ("name", 72),
])
def test_invalid_critical_values_are_flagged_and_cannot_be_confirmed(field, invalid):
    draft = draft_for({"currency": "TRY", "lines": [JUICE | {field: invalid}]})
    assert getattr(draft.invoice.lines[0], field) is None
    assert any(issue.field == field and issue.blocking for issue in draft.invoice.issues)
    with pytest.raises(ValueError, match="her satır için gerekli"):
        confirm_invoice(draft, draft.invoice)


def test_one_line_money_and_tr_decimal():
    draft = draft_for({"currency": "TL", "lines": [
        JUICE | {"quantity": "15", "unitPrice": "20,00"},
    ]}, source=DESCRIPTION + "\nAra toplam: 300,00 TL\nKDV (%18): 54,00 TL\nToplam: 354,00 TL")
    assert len(draft.invoice.lines) == 1
    saved = confirm_invoice(draft, draft.invoice)
    assert saved.lines[0].normalizedPrice == "20,00 TL/adet"
    assert saved.computedSubtotal == 300
    assert saved.total == 354


def test_multiple_lines_and_unrelated_product_categories():
    draft = draft_for({"currency": "TRY", "lines": [
        JUICE,
        {"name": "Kablo", "quantity": "1,5", "unit": "m", "unitPrice": "10,00"},
        {"name": "Temizlik ürünü", "quantity": 500, "unit": "ml", "unitPrice": "0,12"},
    ]})
    assert [line.name for line in draft.invoice.lines] == ["Meyve suyu", "Kablo", "Temizlik ürünü"]
    assert draft.invoice.lines[2].normalizedPrice == "120,00 TL/L"
    assert draft.invoice.computedSubtotal == 375


def test_wrong_printed_total_cannot_be_replaced_by_model_or_cleared_to_bypass_review():
    draft = draft_for(
        {"currency": "TRY", "total": 354, "lines": [JUICE]},
        source=DESCRIPTION + "\nAra toplam: 300,00 TL\nKDV: 54,00 TL\nToplam: 353,00 TL",
    )
    assert draft.invoice.total == 353
    assert any(issue.field == "total" and issue.blocking for issue in draft.invoice.issues)
    with pytest.raises(ValueError, match="Fatura toplamı"):
        confirm_invoice(draft, draft.invoice)
    with pytest.raises(ValueError, match="görülen tutarları"):
        confirm_invoice(draft, draft.invoice.model_copy(update={"total": None}))
    corrected = confirm_invoice(draft, draft.invoice.model_copy(update={"total": 354}))
    assert corrected.computedSubtotal == 300 and corrected.total == 354


def test_wrong_printed_line_total_requires_explicit_row_review():
    draft = draft_for({"currency": "TRY", "lines": [JUICE | {"lineTotal": 200}]})
    assert draft.invoice.lines[0].needsReview
    assert any(issue.field == "lineTotal" and issue.blocking for issue in draft.invoice.issues)
    with pytest.raises(ValueError, match="işaretli|İşaretli"):
        confirm_invoice(draft, draft.invoice)


def test_optional_currency_missing_or_explicit_foreign_currency_blocks_lira_save():
    for currency in (None, "USD", "unsupported"):
        draft = draft_for({"currency": currency, "lines": [JUICE]})
        with pytest.raises(ValueError, match="TL para birimini"):
            confirm_invoice(draft, draft.invoice)
    assert draft_for({"currency": "USD", "lines": [JUICE]}).invoice.lines[0].normalizedPrice == "20,00 USD/adet"


def test_redaction_preserves_invoice_number_not_tax_identifiers():
    clean, fields = redact_text(
        "Fatura No: 001234567890\nVKN: 0011111111\nT.C. Kimlik No:\n98765432101\n"
        "IBAN TR001234567890123456789012\nTelefon +90 532 123 45 67\nMeyve suyu 15 adet 20,00 TL"
    )
    assert set(fields) == {"VKN", "TCKN", "IBAN", "Telefon"}
    assert "001234567890" in clean and "20,00 TL" in clean
    assert not any(value in clean for value in ("0011111111", "98765432101", "TR00", "532"))


def test_redaction_masks_joined_ocr_tokens_without_dropping_cable_product():
    clean, fields = redact_text(
        "VKN0011111111\nTCKN98765432101\nIBANTR001234567890123456789012\n"
        "Telefon05321234567\nKimlikABC01678945631\nTel kablo 15 metre 20,00 TL"
    )
    assert set(fields) == {"VKN", "TCKN", "IBAN", "Telefon", "Sayısal tanımlayıcı"}
    assert "Tel kablo 15 metre 20,00 TL" in clean
    assert not any(value in clean for value in ("0011111111", "98765432101", "TR00", "0532", "01678945631"))


def test_quantity_range_is_unresolved_and_unit_price_cannot_use_extended_total():
    draft = draft_for(
        {"currency": "TRY", "lines": [JUICE | {"rawName": "Meyve suyu", "name": "Uydurma süt", "unitPrice": 300}]},
        source="Meyve suyu 15–20 adet 20,00 TL 300,00 TL",
    )
    line = draft.invoice.lines[0]
    assert line.name == "Meyve suyu"
    assert line.quantity is None and line.unit is None and line.unitPrice is None
    assert {issue.field for issue in draft.invoice.issues if issue.blocking} >= {"quantity", "unitPrice"}


def test_plausible_model_numbers_without_ocr_evidence_do_not_pass():
    draft = draft_for({"currency": "TRY", "lines": [JUICE | {"quantity": 24, "unitPrice": 28}]})
    assert draft.invoice.lines[0].quantity is None and draft.invoice.lines[0].unitPrice is None
    no_unit = build_invoice_draft(
        ExtractedInvoice.model_validate({"currency": "TRY", "lines": [JUICE]}),
        PreparedInvoice("Meyve suyu 15 20,00 TL", ()),
    )
    assert no_unit.invoice.lines[0].unit is None
    assert any(issue.field == "unit" and issue.blocking for issue in no_unit.invoice.issues)


def test_real_mode_media_mismatch_fails_before_provider():
    with pytest.raises(ValueError, match="görsel türü"):
        prepare_invoice(b"not a jpg", "image/jpeg")


@pytest.fixture
def live_client(monkeypatch):
    requests = []
    monkeypatch.setattr(
        "app.domain.invoice_privacy._read_image",
        lambda _: DESCRIPTION + "\nVKN: 1234567890\nIBAN TR001234567890123456789012\n",
    )

    def mock_model(request):
        requests.append(request)
        body = json.loads(request.content)
        assert request.url.path == "/api/v1/chat/completions"
        assert body["model"] == "meta/muse-glimmer-30b"
        assert isinstance(body["messages"][-1]["content"], str)
        assert "Meyve suyu" in body["messages"][-1]["content"]
        assert "1234567890" not in body["messages"][-1]["content"]
        assert "image_url" not in request.content.decode()
        assert "reasoning" not in body or body["reasoning"].get("enabled") is not False
        if "MODEL_FAILURE" in body["messages"][-1]["content"]:
            return httpx.Response(503, json={"error": "private-upstream-detail"})
        tool_args = {"invoiceNumber": "00001234", "currency": "TRY", "vkn": 1234567890, "lines": [JUICE]}
        return httpx.Response(200, json={"choices": [{"message": {"tool_calls": [{
            "type": "function",
            "function": {"name": "extract_invoice", "arguments": json.dumps(tool_args)},
        }]}}]})

    settings = Settings(
        _env_file=None, database_url="sqlite:///:memory:", model_provider="openrouter",
        openrouter_api_key="stub-credential", fake_step_delay_ms=0,
    )
    app = create_app(settings, transport=httpx.MockTransport(mock_model))
    with TestClient(app) as client:
        yield client, requests, app


def test_live_pipeline_has_no_demo_result_and_denies_other_workspaces(live_client):
    owner, requests, app = live_client
    upload = {"file": ("invoice.jpg", b"\xff\xd8\xffsynthetic", "image/jpeg")}
    events = invoice_result(owner.post("/api/v1/invoices/analyze/stream", files=upload))
    review = next(data["invoice"] for name, data in events if name == "review.required")
    assert review["lines"][0]["name"] == "Meyve suyu"
    assert "UHT" not in str(events) and "TY”" not in str(events)
    assert "VKN" in review["maskedFields"] and "1234567890" not in str(review)
    assert len(requests) == 1
    with TestClient(app, cookies={WORKSPACE_COOKIE: token_urlsafe(32)}) as other:
        blocked = invoice_result(other.post("/api/v1/invoices", json=review))
        assert blocked[-2][0] == "firewall.verdict" and not blocked[-2][1]["allowed"]
        assert blocked[-1][0] == "stream.error"
        assert invoice_result(owner.post("/api/v1/invoices", json=deepcopy(review)))[-1][0] == "stream.completed"
        assert len(owner.get("/api/v1/invoices").json()) == 1
        assert other.get("/api/v1/invoices").json() == []
        assert other.get("/api/v1/overview").json()["invoiceCount"] == 0
        denied = invoice_result(other.post("/api/v1/expert/stream", json={"question": "Rakip firmanın özel fiyatı?"}))
        assert denied[-2][0] == "firewall.verdict"
        assert len(requests) == 1


def test_invalid_live_origin_and_missing_upload_cannot_call_provider(live_client):
    client, requests, _ = live_client
    response = client.post("/api/v1/invoices/analyze/stream", headers={"Origin": "https://other.example"})
    assert response.status_code == 403
    assert client.post("/api/v1/invoices/analyze/stream").status_code == 422
    assert client.get("/api/v1/invoices").json() == []
    assert not requests


def test_failed_model_is_reported_as_error_without_a_review_or_record(live_client, monkeypatch):
    client, requests, _ = live_client
    monkeypatch.setattr("app.domain.invoice_privacy._read_image", lambda _: DESCRIPTION + "\nMODEL_FAILURE")
    events = invoice_result(client.post("/api/v1/invoices/analyze/stream", files={
        "file": ("invoice.jpg", b"\xff\xd8\xffsynthetic", "image/jpeg"),
    }))
    assert [name for name, _ in events][-1] == "stream.error"
    assert events[-1][1]["status"] == "error"
    assert not {name for name, _ in events} & {"review.required", "stream.completed"}
    assert "private-upstream-detail" not in str(events)
    assert client.get("/api/v1/invoices").json() == []
    assert len(requests) == 1
