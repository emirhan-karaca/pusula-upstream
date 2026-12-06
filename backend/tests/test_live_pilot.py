import json
import os
from datetime import date, timedelta

import pytest
from app.config import Settings
from app.industrial import model_io
from app.industrial.communication import DeliveryFailure, InboxPage, Inbound, Outbound
from app.industrial.data_gateway import RestErpConnector, Snapshot
from app.industrial.erp_contract import ERPBatch
from app.industrial.live_onboarding import Pilot, onboard
from app.industrial.local import database_url, passwords
from app.industrial.smtp_imap import Mailbox, SmtpImapProvider
from app.main import create_app
from fastapi.testclient import TestClient
from uuid import uuid4

API = "/api/v2/industrial"
ORIGIN = "https://pilot.example"
PASSWORD = "test-only passphrase for a disposable account"


def fixture_account(pg, suffix, **source):
    config, database, _ = pg
    today = date.today()
    request = {"material_id": "MAT", "quantity": 20, "deadline": today + timedelta(days=14),
               "destination": "Bursa", "certificate": "ISO 9001", "supplier_ids": ["T1"]}
    pilot = Pilot.model_validate({
        "slug": "pilot-" + suffix, "name": "Pilot atölye " + suffix, "location": "Bursa",
        "username": "planner-" + suffix, "display_name": "Yerel planlamacı",
        "request": request,
        "opportunity": {**request, "supplier_ids": ["T1", "T2"]} if suffix == "data" else None,
        "verified_supplier_emails": {"T1": "allowed@pilot.example", "T2": "second@pilot.example"},
    })
    batch = ERPBatch.model_validate({
        "suppliers": [{"id": "T1", "name": "Pilot kayıtlı tedarikçi", "city": "Bursa", "category": "Rulman"},
                      {"id": "T2", "name": "Pilot alternatif", "city": "Bursa", "category": "Rulman"}],
        "materials": [{"id": "MAT", "sku": "MAT-101", "name": "Rulman", "category": "Rulman", "unit": "adet",
                       "specification": "6205 2RS", "production_line": "Hat 1", "supplier_id": "T1",
                       "lead_days": 2, "safety": 10, "target_days": 12, "minimum_order": 1, "pack_size": 1}],
        "inventory": [{"id": "MAT", "as_of": today, "on_hand": 100}],
        "purchase_records": [{"id": "PO1", "material_id": "MAT", "supplier_id": "T1",
                              "date": today - timedelta(days=1), "quantity": 25, "unit_price": "16.10"}],
    })
    org = onboard(database_url(config, owner=True, db=database), pilot, batch, PASSWORD, **source)
    return pilot, org


def config_for(pg, **extra):
    return Settings(_env_file=None, industrial_live=True, industrial_secure_cookie=True,
                    industrial_database_url=database_url(pg[0], db=pg[1]), cors_origins=[ORIGIN], **extra)


def sign_in(client, pilot):
    response = client.post(API + "/session", json={"username": pilot.username, "password": PASSWORD})
    assert response.status_code == 204
    assert "secure" in response.headers["set-cookie"].lower()


@pytest.mark.skipif(os.getenv("PUSULA_PG_TESTS") != "1", reason="requires PostgreSQL")
def test_live_model_review_requires_live_session_and_confirmation(pg, monkeypatch):
    pilot, _ = fixture_account(pg, "model-review")
    sent = []

    def provider(source, secret, body, transport):
        sent.append(body)
        assert source.model == model_io.GLIMMER and secret.get_secret_value() == "test-key"
        arguments = {"code": "MK-1042", "quantity": 100, "unitPrice": "19.20", "currency": "TRY",
                     "action": "extract_quote", "missingField": None}
        response = {"choices": [{"message": {"tool_calls": [{
            "type": "function", "function": {"name": "record_supplier_quote", "arguments": json.dumps(arguments)},
        }]}}]}
        return 200, json.dumps(response).encode()

    monkeypatch.setattr(model_io, "post", provider)
    settings = config_for(pg, industrial_model_review=True, openrouter_api_key="test-key")
    with TestClient(create_app(settings), base_url=ORIGIN) as client:
        endpoint = API + "/model-review"
        excerpt = "MK-1042, 100 adet, birim fiyat 19.20 TRY"
        assert client.post(endpoint, json={"excerpt": excerpt, "confirmed": True}).status_code == 401
        sign_in(client, pilot)
        assert client.get(endpoint).json() == {"enabled": True}
        assert client.post(endpoint, json={"excerpt": excerpt, "confirmed": False}).status_code == 422
        client.cookies.set("pusula_view", "demo")
        assert client.post(endpoint, json={"excerpt": excerpt, "confirmed": True}).status_code == 403
        assert not sent
        client.cookies.delete("pusula_view")
        result = client.post(endpoint, json={"excerpt": excerpt, "confirmed": True})
        assert result.status_code == 200, result.json()
        assert result.json()["terms"]["unitPrice"] == "19.20"
        assert "action" not in result.json()["terms"]
        assert len(sent) == 1


def test_live_requires_secure_configuration():
    with pytest.raises(ValueError, match="HTTPS"):
        Settings(_env_file=None, industrial_live=True)


def test_test_mail_rejects_other_tenant_and_other_address_before_network():
    org = uuid4()

    def no_token():
        pytest.fail("Unapproved address reached OAuth")

    provider = SmtpImapProvider(Mailbox(
        org, "buyer@pilot.example", "smtp.pilot.example", "imap.pilot.example",
        "test", allowed_test_addresses=frozenset({"allowed@pilot.example"}),
    ), no_token)
    for owner, address in [(uuid4(), "allowed@pilot.example"), (org, "external@pilot.example")]:
        with pytest.raises(DeliveryFailure, match="rejected"):
            provider.send(Outbound(owner, address, "<msg@pilot.example>", "Teklif", "Talep"))


@pytest.mark.skipif(os.getenv("PUSULA_PG_TESTS") != "1", reason="requires PostgreSQL")
def test_real_account_preview_then_commit_without_demo(pg):
    pilot, _ = fixture_account(pg, "data")
    other, _ = fixture_account(pg, "other")
    with TestClient(create_app(config_for(pg)), base_url=ORIGIN) as first, TestClient(
        create_app(config_for(pg)), base_url=ORIGIN
    ) as second:
        assert first.get("/api/v1/invoices").status_code == 404
        assert first.post(API + "/session", json={"username": "demirtas", "password": passwords(pg[0])["demirtas"]}).status_code == 401
        sign_in(first, pilot)
        sign_in(second, other)
        before = first.get(API + "/workspace").json()["workspace"]
        assert before["foundation"]["dataset"] == "live"
        assert before["purchases"][0]["total"] == 40250
        assert all(row["id"] != "synthetic" for row in before["foundation"]["connections"])
        blob = f"type,id,as_of,my_balance\nstock,MAT,{date.today()},80\n"
        response = first.post(API + "/data/preview", params={"format": "csv", "mapping": '{"my_balance":"on_hand"}'},
                              content=blob, headers={"Content-Type": "text/csv"})
        assert response.status_code == 200, response.json()
        plan = response.json()
        assert first.get(API + "/workspace").json()["workspace"]["materials"][0]["stock"]["onHand"] == 100
        commit_path = API + "/data/plans/" + plan["plan_id"] + "/commit"
        assert second.post(commit_path).status_code == 404
        for _ in range(2):
            committed = first.post(commit_path)
            assert committed.status_code == 200, committed.json()
            assert committed.json()["workspace"]["materials"][0]["stock"]["onHand"] == 80
        campaign = before["rfq"]["id"]
        lanes = {row["lane"]: row for row in first.get(API + "/mail/requests").json()}
        assert lanes["search"]["id"] == campaign
        alternatives = first.get(API + "/mail/campaigns/" + lanes["opportunity"]["id"]).json()["candidates"]
        assert {a["id"] for a in alternatives} == {"T1", "T2"}
        assert first.post(API + "/campaigns/" + campaign + "/commands", json={}).status_code == 404
        assert first.get(API + "/mail/campaigns/" + campaign).json()["enabled"] is False
        actual = f"type,id,material_id,supplier_id,date,quantity,unit_price\npurchase,PO2,MAT,T2,{date.today()},20,14.10\n"
        staged = first.post(API + "/data/preview", params={"format": "csv"}, content=actual,
                            headers={"Content-Type": "text/csv"}).json()["plan_id"]
        assert first.post(API + "/data/plans/" + staged + "/commit").status_code == 200
        for _ in range(2):
            comparison = first.post(API + "/purchase-savings", json={
                "baseline": "PO1", "purchase": "PO2", "freight": "3.00", "confirmed": True,
            })
            assert comparison.status_code == 200, comparison.json()
            assert len(comparison.json()) == 1 and float(comparison.json()[0]["difference"]) == 37


@pytest.mark.skipif(os.getenv("PUSULA_PG_TESTS") != "1", reason="requires PostgreSQL")
@pytest.mark.parametrize("decline_before_followup", [False, True])
def test_durable_mail_and_single_followup(pg, monkeypatch, decline_before_followup):
    pilot, org = fixture_account(pg, "early-decline" if decline_before_followup else "mail")
    sent = []
    inbox = []
    monkeypatch.setattr(SmtpImapProvider, "send", lambda self, msg: sent.append(msg))
    monkeypatch.setattr(SmtpImapProvider, "receive", lambda self, cursor: InboxPage(tuple(inbox), str(len(inbox))))
    settings = config_for(pg, industrial_mail_tenant=org, industrial_mailbox="buyer@pilot.example",
                          industrial_mail_mode="test", industrial_smtp_host="smtp.pilot.example",
                          industrial_imap_host="imap.pilot.example", industrial_mail_oauth_url=ORIGIN + "/token",
                          industrial_mail_oauth_client_id="pilot", industrial_mail_oauth_client_secret="fixture",
                          industrial_mail_oauth_refresh_token="fixture", industrial_mail_allowlist={"allowed@pilot.example"})
    with TestClient(create_app(settings), base_url=ORIGIN) as client:
        sign_in(client, pilot)
        campaign = client.get(API + "/workspace").json()["workspace"]["rfq"]["id"]
        base = API + "/mail/campaigns/" + campaign
        for _ in range(2):
            response = client.post(base + "/authorize", json={"supplier_ids": ["T1"], "confirmed": True})
            assert response.status_code == 200, response.json()
        assert not sent
        assert client.post(API + "/mail/poll").json()["delivery"] == "sent"
        assert client.post(API + "/mail/poll").json()["delivery"] == "idle"
        assert len(sent) == 1 and sent[0].tenant_id == org
        inbox.append(Inbound("1", "<initial@pilot.example>", "allowed@pilot.example", (sent[0].message_id,),
                             "stok: 100\nbirim fiyat: 15 TRY\nteslim: 2026-12-10"))
        if not decline_before_followup:
            assert client.post(API + "/mail/poll").json()["delivery"] == "sent"
            assert len(sent) == 2 and sent[1].in_reply_to == "<initial@pilot.example>"
        inbox.append(Inbound("2", "<decline@pilot.example>", "allowed@pilot.example", (sent[-1].message_id,),
                             "Vade bilgisini paylaşamıyoruz."))
        for _ in range(2):
            assert client.post(API + "/mail/poll").json()["delivery"] == "idle"
        thread = client.get(base).json()["threads"][0]
        assert thread["status"] == "review"
        assert len(sent) == (1 if decline_before_followup else 2)
        assert client.post(API + "/mail/threads/" + thread["id"] + "/handoff",
                           json={"decision": "taken_over"}).status_code == 200


@pytest.mark.skipif(os.getenv("PUSULA_PG_TESTS") != "1", reason="requires PostgreSQL")
@pytest.mark.parametrize("initial_cursor", [None, "initial-erp-snapshot"])
def test_erp_checkpoint_and_source_conflict(pg, monkeypatch, initial_cursor):
    if initial_cursor:
        pilot, org = fixture_account(pg, "erp-first", source="erp_live", cursor=initial_cursor)
    else:
        pilot, org = fixture_account(pg, "erp")
    observed = []

    def fetch(connector, cursor):
        observed.append(cursor)
        return Snapshot(batch=ERPBatch.model_validate({
            "purchase_records": [{"id": "ERP-PO", "material_id": "MAT", "supplier_id": "T1",
                                  "date": date.today(), "quantity": 4, "unit_price": "15.10"}],
        }), next_cursor="2026-12-06T00:00:00Z")

    monkeypatch.setattr(RestErpConnector, "fetch", fetch)
    with TestClient(create_app(config_for(pg, industrial_erp_tenant=org,
                    industrial_erp_url=ORIGIN + "/erp", industrial_erp_token="fixture")), base_url=ORIGIN) as client:
        sign_in(client, pilot)
        first = client.post(API + "/data/erp/preview").json()["plan_id"]
        assert client.post(API + "/data/erp/preview").status_code == 200
        assert observed == [initial_cursor, initial_cursor]
        assert client.post(API + "/data/plans/" + first + "/commit").status_code == 200
        assert client.post(API + "/data/erp/preview").status_code == 200
        assert observed[-1] == "2026-12-06T00:00:00Z"
        blob = f"type,id,material_id,supplier_id,date,quantity,unit_price\npurchase,ERP-PO,MAT,T1,{date.today()},4,14.10\n"
        conflict = client.post(API + "/data/preview", params={"format": "csv"}, content=blob,
                               headers={"Content-Type": "text/csv"})
        assert conflict.status_code == 422
        assert conflict.json()["detail"]["issues"][0]["code"] == "source_conflict"
