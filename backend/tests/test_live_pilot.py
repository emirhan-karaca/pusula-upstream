import json
import os
from datetime import date, timedelta
from pathlib import Path

import httpx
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
from sqlalchemy import create_engine, text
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


def seed_review_mail(owner_url, org, excerpt):
    """Install one fictional received offer with the existing synthetic audio fixture."""
    engine = create_engine(owner_url, hide_parameters=True)
    thread, message, attachment = (str(uuid4()) for _ in range(3))
    audio = (Path(__file__).parent / "fixtures/model_eval/terms.wav").read_bytes()
    try:
        with engine.begin() as conn:
            args = {"o": org, "thread": thread, "msg": message, "file": attachment, "excerpt": excerpt,
                    "audio": audio, "external": f"<{message}@supplier.example.invalid>"}
            conn.execute(text("""
                INSERT INTO industrial.live_mail_threads
                  (organization_id,id,campaign_id,supplier_id,recipient,approved_by,deadline,status,updated_at)
                SELECT c.organization_id,:thread,c.id,cs.supplier_id,'supplier@example.invalid',m.user_id,r.deadline,'review',now()
                FROM industrial.rfq_campaigns c
                JOIN industrial.purchase_requests r ON (r.organization_id,r.id)=(c.organization_id,c.request_id)
                JOIN industrial.campaign_suppliers cs ON (cs.organization_id,cs.campaign_id)=(c.organization_id,c.id)
                JOIN industrial.memberships m ON m.organization_id=c.organization_id
                WHERE c.organization_id=:o AND c.lane='search' LIMIT 1
            """), args)
            conn.execute(text("""
                INSERT INTO industrial.live_mail_messages
                  (organization_id,id,thread_id,sender,state,message_id,body,subject,run_after,created_at,updated_at)
                VALUES(:o,:msg,:thread,'supplier','received',:external,:excerpt,'Sentetik teklif',now(),now(),now())
            """), args)
            conn.execute(text("""
                INSERT INTO industrial.live_mail_attachments(organization_id,id,message_id,filename,media_type,content)
                VALUES(:o,:file,:msg,'terms.wav','audio/wav',:audio)
            """), args)
    finally:
        engine.dispose()
    return thread, message, attachment


@pytest.mark.skipif(os.getenv("PUSULA_PG_TESTS") != "1", reason="requires PostgreSQL")
def test_live_model_review_requires_live_session_and_confirmation(pg, monkeypatch):
    pilot, org = fixture_account(pg, "model-review")
    excerpt = "MK-1042, 100 adet, birim fiyat 19.20 TRY"
    thread, message, attachment = seed_review_mail(database_url(pg[0], owner=True, db=pg[1]), org, excerpt)
    sent = []

    def provider(source, secret, body, transport):
        sent.append(body)
        assert secret.get_secret_value() == "test-key"
        if source.model == model_io.VOICE:
            assert body["language"] == "tr"
            return 200, json.dumps({"model": source.model, "text": "Vade kırk beş gün.",
                                    "usage": {"cost": 0.0001}}).encode()
        assert source.model == model_io.GLIMMER
        arguments = {"code": "MK-1042", "quantity": 100, "unitPrice": "19.20", "currency": "TRY",
                     "action": "extract_quote", "missingField": None}
        if source.message.startswith("voice2:"):
            assert body["messages"][1]["content"] == "Vade kırk beş gün."
            arguments = {"observations": [
                {"field": "paymentDays", "value": "45", "evidence": "Vade kırk beş gün."},
            ], "uncertain": []}
        response = {"usage": {"cost": 0.0005, "prompt_tokens": 99, "completion_tokens": 51},
                    "choices": [{"message": {"tool_calls": [{
            "type": "function", "function": {"name": "record_supplier_quote", "arguments": json.dumps(arguments)},
        }]}}]}
        return 200, json.dumps(response).encode()

    monkeypatch.setattr(model_io, "post", provider)
    settings = config_for(pg, industrial_model_review=True, openrouter_api_key="test-key",
                          industrial_model_daily_usd="0.02")
    with TestClient(create_app(settings), base_url=ORIGIN) as client:
        endpoint = API + "/model-review"
        thread_route = f"{endpoint}/threads/{thread}"
        message_route = f"{thread_route}/message/{message}"
        audio_route = f"{thread_route}/attachment/{attachment}"
        assert client.post(message_route, json={"confirmed": True}).status_code == 401
        sign_in(client, pilot)
        assert client.get(endpoint).json() == {"enabled": True}
        assert client.post(message_route, json={"confirmed": False}).status_code == 422
        client.cookies.set("pusula_view", "demo")
        assert client.post(audio_route, json={"confirmed": True}).status_code == 403
        assert not sent
        client.cookies.delete("pusula_view")
        result = client.post(message_route, json={"confirmed": True})
        assert result.status_code == 200, result.json()
        assert result.json()["terms"]["unitPrice"] == "19.20"
        assert "action" not in result.json()["terms"]
        audio = client.post(audio_route, json={"confirmed": True, "language": "tr"})
        assert audio.status_code == 200, audio.json()
        assert audio.json()["terms"]["paymentDays"] == 45
        assert audio.json()["analysisModel"] == model_io.GLIMMER
        assert audio.json()["citedFields"]["paymentDays"]["source"] == "Vade kırk beş gün"
        assert audio.json()["actualUsd"] == 0.0006
        assert client.post(audio_route, json={"confirmed": True}).json() == audio.json()
        assert len(client.get(thread_route).json()) == 2
        assert client.post(endpoint, json={"excerpt": excerpt, "confirmed": True}).status_code == 429
        assert len(sent) == 3


def test_unrecognized_live_voice_keeps_transcript_without_commercial_terms():
    from app.industrial.live_model_review import decode_result, make_source

    audio = (Path(__file__).parent / "fixtures/model_eval/terms.wav").read_bytes()
    source = make_source("voice", "test-source", audio)
    view = decode_result(source, {"model": model_io.VOICE, "text": "Mabekőkmeskyön."})
    assert view["transcript"] == "Mabekőkmeskyön."
    assert view["check"] == "no_terms" and view["terms"] == {}


@pytest.mark.skipif(os.getenv("PUSULA_PG_TESTS") != "1", reason="requires PostgreSQL")
def test_uncertain_spend_is_not_retried_and_unexpected_cost_halts(pg, monkeypatch):
    pilot, _ = fixture_account(pg, "model-failure")
    sent = []

    def provider(source, secret, body, transport):
        sent.append(source)
        if len(sent) == 1:
            raise httpx.ReadTimeout("provider diagnostic with private data")
        usage = {"cost": 0.03, "prompt_tokens": 99, "completion_tokens": 51}
        return 200, json.dumps({"usage": usage}).encode()

    monkeypatch.setattr(model_io, "post", provider)
    with TestClient(create_app(config_for(pg, industrial_model_review=True, openrouter_api_key="test-key",
                                         industrial_model_daily_usd="0.10")), base_url=ORIGIN) as client:
        sign_in(client, pilot)
        endpoint = API + "/model-review"
        first = {"excerpt": "Sentetik metin birinci teklif", "confirmed": True}
        response = client.post(endpoint, json=first)
        assert response.status_code == 200
        assert response.json()["state"] == "failed" and response.json()["actualUsd"] is None
        assert "private data" not in response.text
        assert client.post(endpoint, json=first).json() == response.json()
        exceeded = client.post(endpoint, json={"excerpt": "Sentetik metin ikinci teklif", "confirmed": True})
        assert exceeded.json()["state"] == "failed" and exceeded.json()["actualUsd"] == 0.03
        stopped = client.post(endpoint, json={"excerpt": "Sentetik metin üçüncü teklif", "confirmed": True})
        assert stopped.status_code == 429
        assert "harcama sınırı" in stopped.json()["detail"]
        assert len(sent) == 2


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
