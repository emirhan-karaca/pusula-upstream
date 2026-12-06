"""Tenant-bound transport contracts for procurement correspondence."""

from dataclasses import dataclass, field
from typing import Literal, Protocol
from uuid import UUID

Channel = Literal["smtp_imap", "simulation", "microsoft_graph", "gmail", "whatsapp", "voice"]


@dataclass(frozen=True)
class Outbound:
    tenant_id: UUID
    recipient: str
    message_id: str
    subject: str
    body: str
    in_reply_to: str | None = None


@dataclass(frozen=True)
class Attachment:
    name: str
    media_type: str
    content: bytes = field(repr=False)


@dataclass(frozen=True)
class Inbound:
    external_id: str
    message_id: str
    sender: str
    references: tuple[str, ...]
    body: str
    attachments: tuple[Attachment, ...] = ()


@dataclass(frozen=True)
class InboxPage:
    messages: tuple[Inbound, ...]
    cursor: str


class DeliveryFailure(RuntimeError):
    """Network failures during submission can leave delivery uncertain."""

    def __init__(self, kind: Literal["retry", "unknown", "rejected"]):
        super().__init__(kind)
        self.kind = kind


class CommunicationProvider(Protocol):
    channel: Channel
    tenant_id: UUID

    def check(self) -> None: ...
    def send(self, message: Outbound) -> None: ...
    def receive(self, cursor: str | None) -> InboxPage: ...


class SimulationProvider:
    """Explicit in-memory transport for repeatable tests."""

    channel: Literal["simulation"] = "simulation"

    def __init__(self, tenant_id: UUID):
        self.tenant_id = tenant_id
        self.sent: dict[str, Outbound] = {}
        self.inbox: list[Inbound] = []

    def check(self) -> None:
        pass

    def send(self, message: Outbound) -> None:
        if message.tenant_id != self.tenant_id:
            raise DeliveryFailure("rejected")
        previous = self.sent.setdefault(message.message_id, message)
        if previous != message:
            raise DeliveryFailure("rejected")

    def receive(self, cursor: str | None) -> InboxPage:
        start = int(cursor or "0")
        return InboxPage(tuple(self.inbox[start:]), str(len(self.inbox)))
