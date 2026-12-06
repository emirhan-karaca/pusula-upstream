"""SMTP submission and read-only IMAP using verified TLS and OAuth2."""

import imaplib
import re
import smtplib
import ssl
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

import httpx

from app.industrial.communication import Attachment, DeliveryFailure, InboxPage, Inbound, Outbound

MAX_MESSAGE_BYTES = 3 * 1024 * 1024
MAX_INBOX_PAGE = 30
EMAIL = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+\Z")
MESSAGE_ID = re.compile(r"<[^<>\s]{1,250}>")


@dataclass(frozen=True)
class Mailbox:
    tenant_id: UUID
    address: str
    smtp_host: str
    imap_host: str
    mode: Literal["disabled", "test", "live"] = "disabled"
    smtp_port: Literal[465, 587] = 587
    allowed_test_addresses: frozenset[str] = field(default_factory=frozenset)

    def __post_init__(self):
        if not EMAIL.fullmatch(self.address) or not self.smtp_host or not self.imap_host:
            raise ValueError("Invalid mailbox configuration")
        if self.smtp_port not in (465, 587) or self.mode not in ("disabled", "test", "live"):
            raise ValueError("Invalid mailbox policy")
        if self.mode == "test" and (not self.allowed_test_addresses or any(
            not EMAIL.fullmatch(address) for address in self.allowed_test_addresses
        )):
            raise ValueError("Test mail requires exact allowlisted addresses")


@dataclass(frozen=True)
class OAuthRefresh:
    token_url: str
    client_id: str
    client_secret: str = field(repr=False)
    refresh_token: str = field(repr=False)

    def __call__(self) -> str:
        url = urlsplit(self.token_url)
        if url.scheme != "https" or not url.hostname or url.username or url.password or url.fragment:
            raise ValueError("OAuth token endpoint must use HTTPS")
        with httpx.Client(timeout=12, follow_redirects=False, trust_env=False) as client:
            response = client.post(
                self.token_url,
                data={"grant_type": "refresh_token", "client_id": self.client_id,
                      "client_secret": self.client_secret, "refresh_token": self.refresh_token},
            )
            if response.status_code != 200:
                raise RuntimeError("OAuth token unavailable")
            token = response.json().get("access_token")
            if not isinstance(token, str) or not token.isascii() or not token or any(ch.isspace() for ch in token):
                raise RuntimeError("Invalid OAuth response")
            return token


def decode_mail(raw: bytes, external_id: str) -> Inbound | None:
    if len(raw) > MAX_MESSAGE_BYTES:
        return None
    message = BytesParser(policy=policy.default).parsebytes(raw)
    if message.get("Auto-Submitted", "no").lower() != "no" or message.get("List-Id"):
        return None
    sender = message.get("From")
    addresses = getattr(sender, "addresses", ())
    identifier = str(message.get("Message-ID", "")).strip()
    if len(addresses) != 1 or not EMAIL.fullmatch(addresses[0].addr_spec) or not MESSAGE_ID.fullmatch(identifier):
        return None
    refs = tuple(dict.fromkeys(MESSAGE_ID.findall(
        str(message.get("In-Reply-To", "")) + " " + str(message.get("References", ""))
    )))
    if not refs or len(refs) > 80:
        return None
    text = message.get_body(preferencelist=("plain",))
    body = text.get_content() if text else ""
    attachments = []
    for part in tuple(message.iter_attachments())[:6]:
        content = part.get_payload(decode=True)
        if content:
            attachments.append(Attachment(
                (part.get_filename() or "ek").replace("\x00", "")[:160],
                part.get_content_type(), content,
            ))
    return Inbound(external_id, identifier, addresses[0].addr_spec.lower(), refs, body[:16000], tuple(attachments))


class SmtpImapProvider:
    channel: Literal["smtp_imap"] = "smtp_imap"

    def __init__(self, mailbox: Mailbox, access_token: Callable[[], str]):
        self.mailbox = mailbox
        self.tenant_id = mailbox.tenant_id
        self.access_token = access_token
        self.tls = ssl.create_default_context()
        self.tls.minimum_version = ssl.TLSVersion.TLSv1_2

    def _oauth(self) -> str:
        return f"user={self.mailbox.address}\x01auth=Bearer {self.access_token()}\x01\x01"

    @contextmanager
    def _smtp(self) -> Iterator[smtplib.SMTP]:
        box = self.mailbox
        server = (
            smtplib.SMTP_SSL(box.smtp_host, 465, timeout=15, context=self.tls)
            if box.smtp_port == 465 else smtplib.SMTP(box.smtp_host, 587, timeout=15)
        )
        try:
            if box.smtp_port == 587:
                server.ehlo()
                server.starttls(context=self.tls)
            server.ehlo()
            oauth = self._oauth()
            server.auth("XOAUTH2", lambda challenge=None: oauth if challenge is None else "")
            yield server
        finally:
            with suppress(OSError, smtplib.SMTPException):
                server.quit()
            server.close()

    @contextmanager
    def _imap(self) -> Iterator[imaplib.IMAP4_SSL]:
        with imaplib.IMAP4_SSL(self.mailbox.imap_host, 993, timeout=15, ssl_context=self.tls) as server:
            oauth = self._oauth().encode("ascii")
            server.authenticate("XOAUTH2", lambda challenge: oauth if not challenge else b"")
            if server.select("INBOX", readonly=True)[0] != "OK":
                raise RuntimeError("Mailbox unavailable")
            yield server

    def check(self) -> None:
        with self._smtp(), self._imap():
            pass

    def send(self, message: Outbound) -> None:
        address = message.recipient.lower()
        if (self.mailbox.mode == "disabled" or message.tenant_id != self.tenant_id
            or not EMAIL.fullmatch(address) or not MESSAGE_ID.fullmatch(message.message_id)
            or (self.mailbox.mode == "test" and address not in {a.lower() for a in self.mailbox.allowed_test_addresses})):
            raise DeliveryFailure("rejected")
        outgoing = EmailMessage(policy=policy.SMTP)
        outgoing["From"] = self.mailbox.address
        outgoing["To"] = address
        outgoing["Subject"] = message.subject
        outgoing["Message-ID"] = message.message_id
        if message.in_reply_to:
            if not MESSAGE_ID.fullmatch(message.in_reply_to):
                raise DeliveryFailure("rejected")
            outgoing["In-Reply-To"] = outgoing["References"] = message.in_reply_to
        outgoing.set_content(message.body)
        transmitting = False
        try:
            with self._smtp() as server:
                transmitting = True
                server.send_message(outgoing)
        except smtplib.SMTPRecipientsRefused as error:
            transient = all(400 <= code < 500 for code, _ in error.recipients.values())
            raise DeliveryFailure("retry" if transient else "rejected") from None
        except smtplib.SMTPResponseException as error:
            raise DeliveryFailure("retry" if 400 <= error.smtp_code < 500 else "rejected") from None
        except (OSError, smtplib.SMTPException, RuntimeError, httpx.HTTPError, ValueError):
            raise DeliveryFailure("unknown" if transmitting else "retry") from None

    def receive(self, cursor: str | None) -> InboxPage:
        with self._imap() as inbox:
            uid_validity = inbox.response("UIDVALIDITY")[1][0]
            if not uid_validity or not uid_validity.isdigit():
                raise RuntimeError("Mailbox UIDVALIDITY missing")
            generation = uid_validity.decode()
            last = 0
            if cursor:
                previous_generation, uid = cursor.split(":", 1)
                if previous_generation != generation:
                    raise RuntimeError("Mailbox generation changed; reconcile before resuming")
                last = int(uid)
            status, rows = inbox.uid("search", None, "UID", f"{last + 1}:*")
            if status != "OK":
                raise RuntimeError("IMAP search failed")
            uids = sorted(int(uid) for uid in rows[0].split() if int(uid) > last)[:MAX_INBOX_PAGE]
            messages = []
            for uid in uids:
                status, sizes = inbox.uid("fetch", str(uid), "(RFC822.SIZE)")
                match = re.search(rb"RFC822\.SIZE (\d+)", sizes[0] or b"") if sizes else None
                if status != "OK" or not match:
                    raise RuntimeError("IMAP size unavailable")
                if int(match[1]) <= MAX_MESSAGE_BYTES:
                    status, parts = inbox.uid("fetch", str(uid), f"(BODY.PEEK[]<0.{MAX_MESSAGE_BYTES + 1}>)")
                    if status != "OK":
                        raise RuntimeError("IMAP message unavailable")
                    raw = next((part[1] for part in parts if isinstance(part, tuple)), None)
                    if raw is None:
                        raise RuntimeError("IMAP message missing")
                    message = decode_mail(raw, f"{generation}:{uid}")
                    if message is not None:
                        messages.append(message)
                last = uid
            return InboxPage(tuple(messages), f"{generation}:{last}")
