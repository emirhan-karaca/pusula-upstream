"""Offline Glimmer responses for the live-mode Playwright tests."""

import json
import re
from base64 import b64decode

import httpx

from app.config import Settings
from app.domain.synthetic_invoice import load_synthetic_invoice
from app.main import create_app

VISUAL_ARGUMENTS = {
    "invoiceNumber": "SYN000017",
    "supplier": "Örnek Atölye",
    "date": "04.12.2026",
    "currency": "TRY",
    "subtotal": 405,
    "taxTotal": 81,
    "total": 486,
    "lines": [
        {"name": "Cam bardak", "quantity": 6, "unit": "adet", "unitPrice": "27,50", "lineTotal": 165},
        {"name": "Kahve", "quantity": 750, "unit": "g", "unitPrice": "0,32", "lineTotal": 240},
    ],
}


def invoice_tool_response(arguments: dict) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"tool_calls": [{
        "type": "function",
        "function": {"name": "extract_invoice", "arguments": json.dumps(arguments)},
    }]}}]})


def assert_synthetic_request(request: httpx.Request) -> None:
    assert str(request.url) == "https://openrouter.ai/api/v1/chat/completions"
    assert request.method == "POST"
    body = json.loads(request.content)
    parts = body["messages"][-1]["content"]
    assert parts[0] == {"type": "text", "text": "Extract the printed fields from this invoice image."}
    assert len(parts) == 2 and parts[1]["type"] == "image_url"
    prefix, encoded = parts[1]["image_url"]["url"].split(",", maxsplit=1)
    assert prefix == "data:image/png;base64"
    assert b64decode(encoded, validate=True) == load_synthetic_invoice().content
    assert body["provider"] == {"allow_fallbacks": False, "require_parameters": True}
    assert body["tool_choice"] == "auto"
    function = body["tools"][0]["function"]
    assert function["name"] == "extract_invoice"
    assert {"taxTotal", "subtotal", "total"} <= set(function["parameters"]["properties"])
    assert "Cam bardak" not in str(body)


def create_invoice_test_app():
    settings = Settings(
        _env_file=None,
        model_provider="openrouter",
        openrouter_api_key="not-a-real-key",
        database_url="sqlite:///:memory:",
        cors_origins=["http://127.0.0.1:3100"],
    )

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "openrouter.ai" and request.url.path == "/api/v1/chat/completions"
        body = json.loads(request.content)
        text = body["messages"][-1]["content"]
        assert isinstance(text, str) and "data:image/" not in str(body)
        assert "meyve" in text.casefold()
        assert not re.search(r"(?<![A-Z0-9])[0-9]{10,11}(?![A-Z0-9])", text)
        assert body["tools"][0]["function"]["name"] == "extract_invoice"
        # Simulate the actual one-line receipt, where the unit has not been printed.
        arguments = {
            "currency": "TRY",
            "lines": [{
                "name": "Meyve suyu", "quantity": 15, "unit": None,
                "unitPrice": 20, "lineTotal": 300,
            }],
        }
        return invoice_tool_response(arguments)

    return create_app(settings, transport=httpx.MockTransport(respond))


def create_synthetic_invoice_test_app():
    settings = Settings(
        _env_file=None, model_provider="openrouter", invoice_mode="synthetic",
        openrouter_api_key="not-a-real-key", synthetic_database_url="sqlite:///:memory:",
        cors_origins=["http://127.0.0.1:3100"],
    )

    def respond(request: httpx.Request) -> httpx.Response:
        assert_synthetic_request(request)
        return invoice_tool_response(VISUAL_ARGUMENTS)

    return create_app(settings, transport=httpx.MockTransport(respond))
