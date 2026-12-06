import httpx
import pytest
from app.config import Settings
from app.main import create_app
from fastapi.testclient import TestClient


class NoNetwork(httpx.AsyncBaseTransport):
    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        pytest.fail("Disabled provider gate reached the transport")


@pytest.mark.parametrize(
    ("enabled", "peer", "headers", "status"),
    [
        (False, "127.0.0.1", {}, 503),
        (True, "192.0.2.25", {}, 403),
        (True, "127.0.0.1", {"Forwarded": "for=192.0.2.25"}, 403),
    ],
)
def test_paid_legacy_routes_require_explicit_local_access(
    enabled, peer, headers, status
):
    settings = Settings(
        _env_file=None,
        model_provider="openrouter",
        invoice_mode="synthetic",
        synthetic_database_url="sqlite:///:memory:",
        local_model_access=enabled,
    )
    app = create_app(settings, transport=NoNetwork())
    with TestClient(
        app, client=(peer, 45678), base_url="http://127.0.0.1:8000"
    ) as client:
        assert (
            client.post(
                "/api/v1/invoices/synthetic/analyze/stream", headers=headers
            ).status_code
            == status
        )
        assert client.get("/health").status_code == 200
