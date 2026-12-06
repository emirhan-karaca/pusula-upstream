import json

from app.industrial.voice_pipeline import extract, normalize


def payload(*items):
    return {
        "choices": [
            {
                "message": {
                    "tool_calls": [
                        {
                            "type": "function",
                            "function": {
                                "name": "record_supplier_quote",
                                "arguments": json.dumps(
                                    {
                                        "observations": [
                                            {
                                                "field": key,
                                                "value": value,
                                                "evidence": evidence,
                                            }
                                            for key, value, evidence in items
                                        ]
                                    }
                                ),
                            },
                        }
                    ]
                }
            }
        ]
    }


def test_explicit_code_groups_do_not_correct_a_qualifier():
    spoken = "ürün kodu altmış iki sıfır beş tire iki RS J3. vade otuz gün."
    normalized = normalize(spoken)
    assert normalized == "ürün kodu 6205-2RS J3. vade 30 gün."
    assert normalize(normalized) == normalized
    found = extract(
        payload(
            ("code", "6205-2RS", "ürün kodu 6205-2RS J3"),
            ("codeQualifier", "C3", "ürün kodu 6205-2RS J3"),
        ),
        normalized,
    )
    assert found["citedFields"]["code"]["value"] == "6205-2RS"
    assert found["uncertainFields"] == ["codeQualifier"]


def test_negation_future_quantity_and_corrected_price_stay_independent():
    raw = "Stokta yok. Teslim edilebilir miktar beş bin adet. Birim fiyat 41 TL. Pardon, birim fiyat 42,50 TL."
    future = "Teslim edilebilir miktar beş bin adet"
    corrected = "Pardon, birim fiyat 42,50 TL"
    result = extract(
        payload(
            ("stock", "available", "Stokta yok"),
            ("futureQuantity", "5000", future),
            ("stockQuantity", "5000", future),
            ("unitPrice", "42.50", corrected),
        ),
        raw,
    )
    assert result["citedFields"] == {
        "futureQuantity": {"value": "5000", "source": future},
        "unitPrice": {"value": "42.50", "source": corrected},
    }
    assert result["uncertainFields"] == ["stock", "stockQuantity"]
