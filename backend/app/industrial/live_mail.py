"""Persisted polling and authorization for live supplier email."""

import csv
import io
import re
from datetime import timedelta
from typing import Annotated, Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Header, HTTPException, Request, Response
from pydantic import Field
from sqlalchemy import text

from app.config import Settings
from app.industrial.communication import CommunicationProvider, DeliveryFailure, Inbound, Outbound
from app.industrial.erp_contract import Input, Key
from app.industrial.live_onboarding import Request as PilotRequest, save_request
from app.industrial.smtp_imap import Mailbox, OAuthRefresh, SmtpImapProvider
from app.industrial.store import digest, now

LOCAL_ZONE = ZoneInfo("Europe/Istanbul")
QUESTIONS = {
    "stok": "Talep edilen miktar için mevcut stoğunuzu teyit eder misiniz?",
    "birim fiyat": "KDV hariç birim fiyatı ve para birimini paylaşabilir misiniz?",
    "teslim": "En erken teslim tarihini paylaşabilir misiniz?",
    "vade": "Ödeme vadesini paylaşabilir misiniz?",
}
LABELS = re.compile(r"(?im)^\s*(stok|birim fiyat|teslim|vade)\s*:\s*([^\r\n]+)")
REVIEW = re.compile(r"gizlilik|\bnda\b|taahh[üu]t|m[üu]nhas[ıi]r|peşin|pe[sş]inat|çizim|rakip|b[üu]tçe", re.I)
DECLINE = re.compile(r"paylaşam|paylaşm[ıi]yoruz|verem|sağlayam|yoktur|mevcut değil|teklifimiz yok|istemiyoruz|yanıt verem", re.I)


class Approval(Input):
    supplier_ids: Annotated[list[Key], Field(min_length=1, max_length=30)]
    confirmed: Literal[True]


class Handoff(Input):
    decision: Literal["taken_over", "closed"]


def mail_provider(settings: Settings, org) -> CommunicationProvider | None:
    if settings.industrial_mail_mode == "disabled" or settings.industrial_mail_tenant != org:
        return None
    mailbox = Mailbox(org, settings.industrial_mailbox, settings.industrial_smtp_host, settings.industrial_imap_host,
                      settings.industrial_mail_mode, settings.industrial_smtp_port, settings.industrial_mail_allowlist)
    return SmtpImapProvider(mailbox, OAuthRefresh(
        settings.industrial_mail_oauth_url, settings.industrial_mail_oauth_client_id,
        settings.industrial_mail_oauth_client_secret.get_secret_value(),
        settings.industrial_mail_oauth_refresh_token.get_secret_value(),
    ))


def extract_fields(body: str) -> dict[str, str]:
    fields = {}
    for key, value in LABELS.findall(body[:16000]):
        if key.lower() in fields:
            return {}
        fields[key.lower()] = value.strip()[:120]
    return fields


def supplied_terms(body: str, files) -> dict[str, str | None]:
    values: dict[str, set[str]] = {}
    parts = [extract_fields(body)]
    for file in files:
        if len(file["content"]) > 64 * 1024:
            continue
        if file["media_type"] not in ("text/plain", "text/csv"):
            continue
        try:
            content = bytes(file["content"]).decode("utf-8-sig")
            if file["media_type"] == "text/csv":
                parsed = csv.reader(io.StringIO(content))
                content = "\n".join(f"{row[0]}: {row[1]}" for row in parsed if len(row) == 2)
            parts.append(extract_fields(content))
        except (UnicodeError, csv.Error):
            continue
    for fields in parts:
        for key, value in fields.items():
            values.setdefault(key, set()).add(value)
    return {key: next(iter(items)) if len(items) == 1 else None for key, items in values.items()}


def next_question(reply: Inbound, previous: str, asked: list[str], confirmed=False) -> tuple[str | None, str]:
    if REVIEW.search(reply.body):
        return None, "Ticari şart veya belge paylaşımı için karar gerekiyor."
    if DECLINE.search(reply.body):
        return None, "Tedarikçinin olumsuz yanıtı kaydedildi."
    if "<html" in reply.body.lower() or (not reply.body.strip() and not reply.attachments):
        return None, "Yanıtı inceleyin."
    if reply.attachments:
        return None, "Teklif eki inceleme bekliyor."
    fields = extract_fields(reply.body)
    known = fields | extract_fields(previous)
    missing = set(QUESTIONS) - known.keys()
    if len(missing) == 1 and len(fields) >= 1 and confirmed:
        key = missing.pop()
        if key not in asked:
            return key, ""
    return None, "Teklif koşulları ve kaynak mesaj inceleme bekliyor."


def audit(conn, actor, action: str, outcome: str, thread: str):
    conn.execute(text("""
        INSERT INTO industrial.audit_logs(organization_id,id,actor_id,action,outcome,occurred_at,summary)
        VALUES (:o,:id,:actor,:action,:outcome,now(),jsonb_build_object('thread',CAST(:thread AS text)))
        """), {"o": actor.organization_id, "id": str(uuid4()), "actor": actor.user_id,
               "action": action, "outcome": outcome, "thread": thread})


def queue(conn, org, thread: str, subject: str, body: str, domain: str,
          question: str, parent: str | None = None):
    identifier = str(uuid4())
    conn.execute(text("""
        INSERT INTO industrial.live_mail_messages
         (organization_id,id,thread_id,sender,state,message_id,parent_id,question,body,subject,run_after,created_at,updated_at)
        VALUES (:o,:id,:thread,'buyer','queued',:message,:parent,:question,:body,:subject,now(),now(),now())
        """), {"o": org, "id": identifier, "thread": thread, "message": f"<pusula.{identifier}@{domain}>",
               "parent": parent, "question": question, "body": body, "subject": subject})


def set_thread(conn, org, thread, status: str, reason: str | None = None):
    conn.execute(text("""
        UPDATE industrial.live_mail_threads SET status=:status,reason=:reason,updated_at=now()
        WHERE organization_id=:o AND id=:t
        """), {"status": status, "reason": reason, "o": org, "t": thread})


def read_threads(conn, org, campaign: str):
    args = {"o": org, "campaign": campaign}
    rows = conn.execute(text("""
        SELECT t.id,t.status,t.reason,t.supplier_id,s.name
        FROM industrial.live_mail_threads t JOIN industrial.suppliers s
          ON (s.organization_id,s.id)=(t.organization_id,t.supplier_id)
        WHERE t.organization_id=:o AND t.campaign_id=:campaign ORDER BY s.name
        """), args).mappings().all()
    result = []
    for row in rows:
        messages = conn.execute(text("""
            SELECT m.id,m.sender,m.state,m.body,m.created_at FROM industrial.live_mail_messages m
            WHERE m.organization_id=:o AND m.thread_id=:t ORDER BY m.created_at,m.id
            """), {"o": org, "t": row["id"]}).mappings().all()
        files = conn.execute(text("""
            SELECT a.id,a.message_id,a.filename,a.media_type FROM industrial.live_mail_attachments a
            JOIN industrial.live_mail_messages m ON (m.organization_id,m.id)=(a.organization_id,a.message_id)
            WHERE m.organization_id=:o AND m.thread_id=:t ORDER BY a.filename
            """), {"o": org, "t": row["id"]}).mappings().all()
        text_files = conn.execute(text("""
            SELECT a.media_type,a.content FROM industrial.live_mail_attachments a
            JOIN industrial.live_mail_messages m ON (m.organization_id,m.id)=(a.organization_id,a.message_id)
            WHERE m.organization_id=:o AND m.thread_id=:t AND a.media_type IN ('text/plain','text/csv')
              AND octet_length(a.content)<=65536 ORDER BY a.id LIMIT 6
            """), {"o": org, "t": row["id"]}).mappings().all()
        terms: dict[str, str | None] = {}
        for msg in messages:
            if msg["sender"] != "supplier":
                continue
            for key, value in supplied_terms(msg["body"], ()).items():
                terms[key] = value if key not in terms or terms[key] == value else None
        for key, value in supplied_terms("", text_files).items():
            terms[key] = value if key not in terms or terms[key] == value else None
        result.append(dict(row, messages=[dict(msg) for msg in messages],
                           attachments=[dict(a) for a in files], terms=terms))
    return result


def ingest(conn, actor, reply: Inbound, domain: str, *, mailbox_verified: bool):
    org = actor.organization_id
    matches = conn.execute(text("""
        SELECT DISTINCT t.id,t.status,t.deadline FROM industrial.live_mail_threads t
        JOIN industrial.live_mail_messages m ON (m.organization_id,m.thread_id)=(t.organization_id,t.id)
        WHERE t.organization_id=:o AND t.recipient=:sender AND m.sender='buyer'
          AND m.state IN ('sent','sending','unknown') AND m.message_id=ANY(:refs)
        """), {"o": org, "sender": reply.sender, "refs": list(reply.references)}).mappings().all()
    if len(matches) != 1:
        return False
    thread = matches[0]
    identifier = str(uuid4())
    created = conn.scalar(text("""
        INSERT INTO industrial.live_mail_messages
          (organization_id,id,thread_id,sender,state,message_id,body,subject,run_after,created_at,updated_at)
        VALUES(:o,:id,:t,'supplier','received',:message,:body,'Tedarikçi yanıtı',now(),now(),now())
        ON CONFLICT (organization_id,message_id) DO NOTHING RETURNING id
        """), {"o": org, "t": thread["id"], "id": identifier, "message": reply.message_id, "body": reply.body})
    if not created:
        return False
    for attachment in reply.attachments:
        conn.execute(text("""
            INSERT INTO industrial.live_mail_attachments(organization_id,id,message_id,filename,media_type,content)
            VALUES(:o,:id,:m,:filename,:kind,:body)
            """), {"o": org, "id": str(uuid4()), "m": created, "filename": attachment.name,
                   "kind": attachment.media_type, "body": attachment.content})
    audit(conn, actor, "mail_inbound", "success", thread["id"])
    if thread["status"] == "queued":
        cancelled = conn.scalar(text("""
            UPDATE industrial.live_mail_messages SET state='rejected',updated_at=now()
            WHERE organization_id=:o AND thread_id=:t AND sender='buyer'
              AND state='queued' AND question<>'rfq' RETURNING id
            """), {"o": org, "t": thread["id"]})
        if cancelled:
            set_thread(conn, org, thread["id"], "review", "Yeni yanıt geldi. Bekleyen ek soru gönderilmedi.")
            audit(conn, actor, "mail_followup", "superseded", thread["id"])
        return True
    if thread["status"] != "waiting":
        return True
    if thread["deadline"] < now().astimezone(LOCAL_ZONE).date():
        set_thread(conn, org, thread["id"], "review", "Termin sonrası yanıt geldi.")
        return True
    history = conn.execute(text("""
        SELECT sender,question,body FROM industrial.live_mail_messages
        WHERE organization_id=:o AND thread_id=:t AND id<>:id
        ORDER BY created_at,id
        """), {"o": org, "t": thread["id"], "id": created}).mappings().all()
    previous = "\n".join(item["body"] for item in history if item["sender"] == "supplier")
    asked = [row["question"] for row in history if row["question"] and row["question"] != "rfq"]
    question, reason = next_question(reply, previous, asked, confirmed=mailbox_verified)
    # One follow-up at most for the pilot. Ambiguous and repeated requests stay with a planner.
    if question and not asked:
        queue(conn, org, thread["id"], "Teklif için ek bilgi", QUESTIONS[question], domain, question, reply.message_id)
        set_thread(conn, org, thread["id"], "queued")
    else:
        set_thread(conn, org, thread["id"], "review", reason or "Ek bilgi için karar gerekiyor.")
    return True


def routes(session, origin, settings: Settings, provider_for=mail_provider):
    router = APIRouter(prefix="/mail")

    @router.get("/requests")
    def requests(request: Request):
        with session(request) as (conn, actor):
            return [dict(row) for row in conn.execute(text("""
                SELECT c.id,c.lane,m.name,m.unit,r.quantity,r.deadline
                FROM industrial.rfq_campaigns c JOIN industrial.purchase_requests r
                  ON (r.organization_id,r.id)=(c.organization_id,c.request_id)
                JOIN industrial.materials m ON (m.organization_id,m.id)=(r.organization_id,r.material_id)
                WHERE c.organization_id=:o ORDER BY c.created_at DESC,c.id LIMIT 50
                """), {"o": actor.organization_id}).mappings()]

    @router.get("/contacts")
    def contacts(request: Request):
        with session(request) as (conn, actor):
            return [dict(row) for row in conn.execute(text("""
                SELECT s.id,s.name FROM industrial.live_mail_contacts c JOIN industrial.suppliers s
                  ON (s.organization_id,s.id)=(c.organization_id,c.id)
                WHERE c.organization_id=:o ORDER BY s.name,s.id LIMIT 500
                """), {"o": actor.organization_id}).mappings()]

    @router.post("/requests", status_code=201)
    def create_search(request: Request, body: PilotRequest, key: Annotated[UUID, Header(alias="Idempotency-Key")]):
        origin(request)
        with session(request, write=True) as (conn, actor):
            org = actor.organization_id
            revision = conn.scalar(text("""
                SELECT revision FROM industrial.organizations WHERE id=:o FOR UPDATE
                """), {"o": org})
            receipt_id = "live-request:" + str(key)
            fingerprint = digest(body.model_dump_json())
            receipt = conn.execute(text("""
                SELECT r.fingerprint,a.summary->>'thread' AS campaign
                FROM industrial.command_receipts r JOIN industrial.audit_logs a
                  ON (a.organization_id,a.id)=(r.organization_id,r.id)
                WHERE r.organization_id=:o AND r.id=:receipt
                """), {"o": org, "receipt": receipt_id}).mappings().one_or_none()
            if receipt:
                if receipt["fingerprint"] != fingerprint:
                    raise HTTPException(409, "İşlem anahtarı farklı bir talep için kullanılmış.")
                return {"id": receipt["campaign"]}
            contacts = set(conn.execute(text("""
                SELECT id FROM industrial.live_mail_contacts WHERE organization_id=:o
                """), {"o": org}).scalars())
            unit = conn.scalar(text("""
                SELECT m.unit FROM industrial.materials m JOIN industrial.inventory i
                  ON (i.organization_id,i.id)=(m.organization_id,m.id)
                WHERE m.organization_id=:o AND m.id=:material
                """), {"o": org, "material": body.material_id})
            if (not unit or (unit == "adet" and body.quantity % 1)
                or body.deadline <= now().astimezone(LOCAL_ZONE).date()
                or len(set(body.supplier_ids)) != len(body.supplier_ids)
                or not set(body.supplier_ids) <= contacts):
                raise HTTPException(422, "Malzemeyi, termini ve doğrulanmış adayları kontrol edin.")
            identifier = save_request(conn, org, body)
            conn.execute(text("""
                INSERT INTO industrial.command_receipts(organization_id,id,fingerprint,revision,created_at)
                VALUES(:o,:receipt,:fingerprint,:revision,now())
                """), {"o": org, "receipt": receipt_id, "fingerprint": fingerprint, "revision": revision})
            conn.execute(text("""
                INSERT INTO industrial.audit_logs(organization_id,id,actor_id,action,outcome,occurred_at,summary)
                VALUES(:o,:id,:actor,'mail_request_created','success',now(),jsonb_build_object('thread',CAST(:campaign AS text)))
                """), {"o": org, "id": receipt_id, "actor": actor.user_id, "campaign": identifier})
            return {"id": identifier}

    @router.get("/campaigns/{campaign}")
    def listing(request: Request, campaign: Key):
        with session(request) as (conn, actor):
            org = actor.organization_id
            candidates = conn.execute(text("""
                SELECT s.id,s.name,c.email IS NOT NULL AS verified
                FROM industrial.campaign_suppliers p JOIN industrial.suppliers s
                  ON (s.organization_id,s.id)=(p.organization_id,p.supplier_id)
                LEFT JOIN industrial.live_mail_contacts c ON (c.organization_id,c.id)=(s.organization_id,s.id)
                WHERE p.organization_id=:o AND p.campaign_id=:campaign ORDER BY s.name
                """), {"o": org, "campaign": campaign}).mappings()
            enabled = provider_for(settings, org) is not None
            return {"enabled": enabled, "mode": settings.industrial_mail_mode if enabled else "disabled",
                    "can_manage": actor.access_role == "planner", "candidates": [dict(row) for row in candidates],
                    "threads": read_threads(conn, org, campaign)}

    @router.post("/campaigns/{campaign}/authorize")
    def authorize(request: Request, campaign: Key, body: Approval):
        origin(request)
        with session(request, write=True) as (conn, actor):
            org = actor.organization_id
            provider = provider_for(settings, org)
            if not provider:
                raise HTTPException(409, "Bu işletme için e-posta bağlantısı yapılandırılmadı.")
            conn.execute(text("SELECT id FROM industrial.organizations WHERE id=:o FOR UPDATE"), {"o": org})
            args = {"o": org, "c": campaign}
            scope = conn.execute(text("""
                SELECT c.lane,r.quantity,r.deadline,m.sku,m.unit,m.specification,r.required_certificate
                FROM industrial.rfq_campaigns c JOIN industrial.purchase_requests r
                  ON (r.organization_id,r.id)=(c.organization_id,c.request_id)
                JOIN industrial.materials m ON (m.organization_id,m.id)=(r.organization_id,r.material_id)
                WHERE c.organization_id=:o AND c.id=:c AND c.status='draft'
                """), args).mappings().one_or_none()
            if not scope or scope["deadline"] <= now().astimezone(LOCAL_ZONE).date():
                raise HTTPException(409, "Açık ve güncel bir talep gerekli.")
            if scope["lane"] == "opportunity" and len(body.supplier_ids) != 2:
                raise HTTPException(422, "Alım fırsatı için iki alternatif birlikte onaylanmalıdır.")
            existing = read_threads(conn, org, campaign)
            if existing:
                if {row["supplier_id"] for row in existing} == set(body.supplier_ids):
                    return existing
                raise HTTPException(409, "Bu talebin tedarikçi kapsamı zaten onaylandı.")
            addresses = conn.execute(text("""
                SELECT p.supplier_id,c.email FROM industrial.campaign_suppliers p
                JOIN industrial.live_mail_contacts c ON (c.organization_id,c.id)=(p.organization_id,p.supplier_id)
                WHERE p.organization_id=:o AND p.campaign_id=:c AND p.supplier_id=ANY(:selected)
                """), {**args, "selected": body.supplier_ids}).mappings().all()
            if len(addresses) != len(body.supplier_ids) or len({a["email"] for a in addresses}) != len(addresses):
                raise HTTPException(422, "Seçilen her tedarikçi için ayrı ve doğrulanmış adres gerekir.")
            if settings.industrial_mail_mode == "test" and any(
                row["email"] not in {a.lower() for a in settings.industrial_mail_allowlist} for row in addresses
            ):
                raise HTTPException(403, "Yalnızca izinli test adresleri seçilebilir.")
            subject = f"Teklif talebi: {scope['sku']}"[:150]
            message = (
                f"Merhaba, {scope['sku']} için {scope['quantity']:f} {scope['unit']} teklif rica ederiz.\n"
                f"Teknik özellik: {scope['specification']}. Belge: {scope['required_certificate']}.\n"
                f"En geç teslim: {scope['deadline'].isoformat()}. Yanıtınızda stok, birim fiyat, "
                "teslim ve vade bilgilerini ayrı satırlarda paylaşabilir misiniz?\n"
                "Bu mesaj teklif talebidir."
            )
            for row in addresses:
                identifier = str(uuid4())
                conn.execute(text("""
                    INSERT INTO industrial.live_mail_threads
                      (organization_id,id,campaign_id,supplier_id,recipient,approved_by,deadline,status,updated_at)
                    VALUES(:o,:id,:c,:supplier,:email,:actor,:deadline,'queued',now())
                    """), {**args, **row, "id": identifier, "supplier": row["supplier_id"],
                           "actor": actor.user_id, "deadline": scope["deadline"]})
                queue(conn, org, identifier, subject, message, settings.industrial_mailbox.rsplit("@", 1)[-1], "rfq")
                audit(conn, actor, "mail_authorized", "success", identifier)
            return read_threads(conn, org, campaign)

    @router.post("/threads/{thread}/handoff")
    def handoff(request: Request, thread: UUID, body: Handoff):
        origin(request)
        with session(request, write=True) as (conn, actor):
            args = {"o": actor.organization_id, "t": str(thread)}
            status = conn.scalar(text("""
                SELECT status FROM industrial.live_mail_threads WHERE organization_id=:o AND id=:t FOR UPDATE
                """), args)
            if status not in ("review", "waiting", "queued"):
                raise HTTPException(409, "Görüşme zaten kapalı.")
            if conn.scalar(text("""
                SELECT EXISTS(SELECT FROM industrial.live_mail_messages
                  WHERE organization_id=:o AND thread_id=:t AND state='sending')
                """), args):
                raise HTTPException(409, "Süren gönderim sonuçlandığında tekrar deneyin.")
            conn.execute(text("""
                UPDATE industrial.live_mail_messages SET state='rejected',updated_at=now()
                WHERE organization_id=:o AND thread_id=:t AND state='queued'
                """), args)
            set_thread(conn, actor.organization_id, str(thread), body.decision)
            audit(conn, actor, "mail_handoff", "success", str(thread))
        return {"status": body.decision}

    @router.get("/attachments/{identifier}")
    def attachment(request: Request, identifier: UUID):
        with session(request) as (conn, actor):
            content = conn.scalar(text("""
                SELECT content FROM industrial.live_mail_attachments WHERE organization_id=:o AND id=:id
                """), {"o": actor.organization_id, "id": str(identifier)})
            if content is None:
                raise HTTPException(404, "Ek bulunamadı.")
            return Response(content, media_type="application/octet-stream",
                            headers={"Cache-Control": "no-store", "Content-Disposition": 'attachment; filename="teklif-eki"',
                                     "X-Content-Type-Options": "nosniff"})

    from app.industrial.live_mail_worker import attach_worker
    attach_worker(router, session, origin, settings, provider_for)
    return router
