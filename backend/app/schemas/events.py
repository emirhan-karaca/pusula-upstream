import json
from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from pydantic import Field

from app.schemas.domain import ActivityStatus, ExpertAnswer, InvoiceRecord, OfferDraft, Schema

EventName = Literal[
    "stream.started",
    "progress",
    "agent.message",
    "review.required",
    "firewall.verdict",
    "stream.completed",
    "stream.error",
]


class ActivityData(Schema):
    message: str | None = None
    actor: str | None = None
    tool: str | None = None
    model: str | None = None
    progress: int | None = Field(default=None, ge=0, le=100)
    status: ActivityStatus | None = None


class StartedData(ActivityData):
    jobId: str | None = None


class MessageData(ActivityData):
    answer: ExpertAnswer | None = None


class ReviewData(ActivityData):
    invoice: InvoiceRecord | None = None
    offer: OfferDraft | None = None


class VerdictData(MessageData):
    allowed: bool | None = None


PAYLOAD_TYPES: dict[EventName, type[ActivityData]] = {
    "stream.started": StartedData,
    "progress": ActivityData,
    "agent.message": MessageData,
    "review.required": ReviewData,
    "firewall.verdict": VerdictData,
    "stream.completed": ActivityData,
    "stream.error": ActivityData,
}


def encode_event(identifier: str, event: str, json_payload: str) -> str:
    return f"id: {identifier}\nevent: {event}\ndata: {json_payload}\n\n"


class EventStream:
    def __init__(self) -> None:
        self.id = uuid4().hex
        self.sequence = 0

    def emit(self, event: EventName, **data: object) -> str:
        payload = PAYLOAD_TYPES[event].model_validate(data)
        timed = payload.model_dump(exclude_none=True)
        timed["timestamp"] = datetime.now(UTC).isoformat()
        self.sequence += 1
        # Keep the wire envelope compatible with the existing mock encoder.
        return encode_event(f"{self.id}-{self.sequence}", event, json.dumps(timed, ensure_ascii=False))
