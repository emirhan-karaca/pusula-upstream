"""Claim mail once, record ambiguous delivery, and advance IMAP cursors atomically."""

import imaplib
from hashlib import sha256

import httpx

from fastapi import HTTPException, Request
from sqlalchemy import text

from app.industrial.communication import DeliveryFailure, Outbound
from app.industrial.live_mail import LOCAL_ZONE, audit, ingest, set_thread
from app.industrial.store import now


def lock_tenant(conn, organization):
    conn.execute(text("SELECT id FROM industrial.organizations WHERE id=:o FOR UPDATE"), {"o": organization})


def expire(conn, actor):
    org = actor.organization_id
    rows = conn.execute(text("""
        UPDATE industrial.live_mail_messages SET state='unknown',updated_at=now()
        WHERE organization_id=:o AND state='sending' AND updated_at<now()-interval '5 minutes'
        RETURNING thread_id
        """), {"o": org}).scalars()
    for thread in rows:
        set_thread(conn, org, thread, "review", "Teslim durumu belirsiz. Posta kutusunu kontrol edin.")
        audit(conn, actor, "mail_delivery", "unknown", thread)
    rows = conn.execute(text("""
        UPDATE industrial.live_mail_threads t SET status='closed',reason='Yanıt süresi doldu.',updated_at=now()
        WHERE t.organization_id=:o AND t.deadline<:today AND t.status IN ('queued','waiting')
          AND NOT EXISTS (SELECT FROM industrial.live_mail_messages m
            WHERE (m.organization_id,m.thread_id)=(t.organization_id,t.id) AND m.state='sending')
        RETURNING t.id
        """), {"o": org, "today": now().astimezone(LOCAL_ZONE).date()}).scalars()
    for thread in rows:
        conn.execute(text("""
            UPDATE industrial.live_mail_messages SET state='rejected',updated_at=now()
            WHERE organization_id=:o AND thread_id=:t AND state='queued'
            """), {"o": org, "t": thread})
        audit(conn, actor, "mail_timeout", "closed", thread)


def claim(conn, actor):
    job = conn.execute(text("""
        SELECT m.id,m.thread_id,m.subject,m.body,m.message_id,m.parent_id,m.attempts,t.recipient
        FROM industrial.live_mail_messages m
        JOIN industrial.live_mail_threads t ON (t.organization_id,t.id)=(m.organization_id,m.thread_id)
        WHERE m.organization_id=:o AND m.state='queued' AND m.run_after<=now() AND t.status='queued'
        ORDER BY m.run_after,m.created_at,m.id LIMIT 1 FOR UPDATE OF m,t SKIP LOCKED
        """), {"o": actor.organization_id}).mappings().one_or_none()
    if job:
        conn.execute(text("""
            UPDATE industrial.live_mail_messages SET state='sending',attempts=attempts+1,updated_at=now()
            WHERE organization_id=:o AND id=:id
            """), {"o": actor.organization_id, "id": job["id"]})
    return job


def settle(conn, actor, job, result):
    org = actor.organization_id
    attempts = job["attempts"] + 1
    status = {"sent": "sent", "unknown": "unknown", "rejected": "rejected", "retry": "queued"}[result]
    if result == "retry" and attempts >= 3:
        status = "rejected"
    recorded = conn.scalar(text("""
        UPDATE industrial.live_mail_messages SET state=:state,updated_at=now(),
          run_after=now()+(:seconds * interval '1 second')
        WHERE organization_id=:o AND id=:id AND state='sending' RETURNING id
        """), {"state": status, "seconds": 30 * 2 ** attempts, "o": org, "id": job["id"]})
    if not recorded:
        return
    if status == "sent":
        set_thread(conn, org, job["thread_id"], "waiting")
    elif status != "queued":
        set_thread(conn, org, job["thread_id"], "review", "Teslim durumu belirsiz." if status == "unknown" else "E-posta teslim edilemedi.")
    audit(conn, actor, "mail_delivery", status, job["thread_id"])


def attach_worker(router, session, origin, settings, provider_for):
    @router.post("/connection-check")
    def connection_check(request: Request):
        origin(request)
        with session(request, write=True) as (_, actor):
            provider = provider_for(settings, actor.organization_id)
        if not provider:
            raise HTTPException(409, "Posta bağlantısı yapılandırılmadı.")
        try:
            provider.check()
        except (OSError, ValueError, RuntimeError, imaplib.IMAP4.error, httpx.HTTPError):
            raise HTTPException(502, "Posta bağlantısı doğrulanamadı.") from None
        return {"connected": True}

    @router.post("/poll")
    def poll(request: Request):
        origin(request)
        with session(request, write=True) as (conn, actor):
            org = actor.organization_id
            provider = provider_for(settings, org)
            if not provider:
                raise HTTPException(409, "Posta bağlantısı yapılandırılmadı.")
            cursor_id = provider.channel + ":" + settings.industrial_mailbox.lower()
            if len(cursor_id) > 100:
                # Preserve the database key bound without storing the mailbox in a cursor identity.
                cursor_id = sha256(cursor_id.encode()).hexdigest()
            cursor_args = {"o": org, "id": cursor_id}
            prior = conn.scalar(text("""
                SELECT cursor FROM industrial.live_mail_cursors WHERE organization_id=:o AND id=:id
                """), cursor_args)
        try:
            page = provider.receive(prior)
        except (OSError, ValueError, RuntimeError, imaplib.IMAP4.error, httpx.HTTPError):
            raise HTTPException(502, "Posta kutusu okunamadı. Gönderim sırası bekletiliyor.") from None
        with session(request, write=True) as (conn, actor):
            lock_tenant(conn, org)
            current = conn.scalar(text("""
                SELECT cursor FROM industrial.live_mail_cursors WHERE organization_id=:o AND id=:id
                """), cursor_args)
            expire(conn, actor)
            received = 0
            if current == prior:
                domain = settings.industrial_mailbox.rsplit("@", 1)[-1]
                for message in page.messages:
                    received += ingest(conn, actor, message, domain, mailbox_verified=True)
                conn.execute(text("""
                    INSERT INTO industrial.live_mail_cursors(organization_id,id,cursor) VALUES(:o,:id,:cursor)
                    ON CONFLICT(organization_id,id) DO UPDATE SET cursor=excluded.cursor
                    """), {**cursor_args, "cursor": page.cursor})
            job = claim(conn, actor)
        if not job:
            return {"received": received, "delivery": "idle"}
        result = "unknown"
        try:
            provider.send(Outbound(org, job["recipient"], job["message_id"], job["subject"], job["body"], job["parent_id"]))
            result = "sent"
        except DeliveryFailure as error:
            result = error.kind
        finally:
            with session(request, write=True) as (conn, actor):
                settle(conn, actor, job, result)
        return {"received": received, "delivery": result}
