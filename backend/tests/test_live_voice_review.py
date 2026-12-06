import json

import httpx
from pydantic import SecretStr

from app.industrial import live_voice_review, model_io
from app.industrial.live_model_review import make_source, run_models


def completion(*suggestions, uncertain=()):
    arguments = {"observations": [
        {"field": field, "value": value, "evidence": evidence} for field, value, evidence in suggestions
    ], "uncertain": list(uncertain)}
    return {"choices": [{"message": {"tool_calls": [{
        "type": "function", "function": {"name": "record_supplier_quote", "arguments": json.dumps(arguments)},
    }]}}]}


def test_turkish_errors_do_not_discard_verified_payment_term():
    transcript = "Metal yüz adet. Bilim fiyat on dokuz lira yirmi kuruş. Vade kırk beş gün."
    result = live_voice_review.reconcile(transcript, completion(
        ("quantity", "100", "Metal yüz adet"),
        ("unitPrice", "19.20", "Birim fiyat on dokuz lira yirmi kuruş"),
        ("paymentDays", "45", "Vade kırk beş gün"),
    ))
    assert result["terms"] == {"paymentDays": 45}
    assert result["citedFields"]["paymentDays"]["source"] == "Vade kırk beş gün"


def test_english_range_is_never_forty_five_and_other_fields_survive():
    transcript = "Quantity 80 units Unit price 24.75 USD Payment terms four to five days. Delivery in seven business days."
    result = live_voice_review.reconcile(transcript, completion(
        ("quantity", "80", "Quantity 80 units"),
        ("unitPrice", "24.75", "Unit price 24.75 USD"),
        ("currency", "USD", "Unit price 24.75 USD"),
        ("paymentDays", "45", "Payment terms four to five days"),
        ("deliveryDays", "7", "Delivery in seven business days"),
        ("deliveryDayType", "business", "Delivery in seven business days"),
    ))
    assert result["terms"] == {"quantity": "80", "unit": "adet", "unitPrice": "24.75", "currency": "USD",
                               "deliveryDays": 7, "deliveryDayType": "business"}
    assert result["citedFields"]["unit"]["verification"] == "deterministic"
    assert result["unresolvedFields"]["paymentDays"] == "Payment terms four to five days"


def test_conflicting_and_negated_values_do_not_leak_from_partial_citations():
    result = live_voice_review.reconcile(
        "Payment terms thirty days. Payment terms 45 days. Delivery in four days is not possible. Quantity 80 units.",
        completion(("paymentDays", "45", "Payment terms 45 days"),
                   ("deliveryDays", "4", "Delivery in four days"),
                   ("quantity", "80", "Quantity 80 units")),
    )
    assert result["terms"] == {"quantity": "80", "unit": "adet"}
    assert "paymentDays" in result["unresolvedFields"]
    assert "deliveryDays" in result["unresolvedFields"]


def test_citation_does_not_escape_negation_in_unpunctuated_transcript():
    result = live_voice_review.reconcile(
        "We cannot confirm quantity 80 units. Unit price 24.75 USD Payment terms 4–5 days Delivery in seven business days.",
        completion(("quantity", "80", "quantity 80 units"), ("paymentDays", "45", "Payment terms 4–5 days")),
    )
    assert result["terms"] == {"unitPrice": "24.75", "currency": "USD", "deliveryDays": 7, "deliveryDayType": "business"}
    assert result["unresolvedFields"]["paymentDays"] == "Payment terms 4–5 days"


def test_bare_dollar_symbol_does_not_verify_currency():
    result = live_voice_review.reconcile("Unit price $19.20.", completion(
        ("unitPrice", "19.2", "Unit price $19.20"),
        ("currency", "USD", "Unit price $19.20"),
    ))
    assert result["terms"] == {"unitPrice": "19.20"}
    assert "currency" in result["unresolvedFields"]


def test_unavailable_glimmer_preserves_raw_voice_and_independent_evidence(monkeypatch):
    sent = []

    def provider(source, key, body, transport):
        sent.append(source.model)
        if source.operation == "text":
            raise httpx.ReadTimeout("private provider message")
        return 200, json.dumps({"text": "Vade 30 gün.", "usage": {"cost": 0.0001}}).encode()

    monkeypatch.setattr(model_io, "post", provider)
    source = make_source("voice", "fixture", b"offline transport fixture")
    result, actual, failure = run_models(source, SecretStr("test-only"), {}, lambda: None)
    assert sent == [model_io.VOICE, model_io.GLIMMER]
    assert failure == "voice_extraction"
    assert result["transcript"] == "Vade 30 gün." and result["voiceUsd"] == "0.0001"
    assert result["terms"] == {"paymentDays": 30}
    assert result["citedFields"]["paymentDays"] == {
        "value": 30, "source": "Vade 30 gün", "verification": "deterministic",
    }
    assert actual is None


def test_voice_stage_cost_overrun_stops_before_glimmer(monkeypatch):
    def provider(source, key, body, transport):
        assert source.model == model_io.VOICE
        return 200, json.dumps({"text": "Vade 30 gün.", "usage": {"cost": 0.005}}).encode()

    monkeypatch.setattr(model_io, "post", provider)
    result, actual, failure = run_models(
        make_source("voice", "fixture", b"offline transport fixture"),
        SecretStr("test-only"), {}, lambda: None,
    )
    assert failure == "cost" and result is None
    assert str(actual) == "0.005"
