"""Model-independent tool vocabulary and offline extraction boundary."""

from typing import Annotated, Literal, Protocol
from uuid import UUID

from pydantic import AwareDatetime, Base64Bytes, BaseModel, Field, model_validator

from app.industrial.erp_contract import Input, Key

Tool = Literal[
    "discover_suppliers",
    "send_rfq",
    "read_supplier_response",
    "request_missing_information",
    "extract_quote",
    "flag_technical_mismatch",
    "request_human_review",
    "complete_conversation",
]
Share = Literal[
    "material", "quantity", "deadline", "specification", "certificate", "destination"
]
Fact = Literal[
    "code",
    "technical",
    "stock",
    "offered",
    "unitPrice",
    "currency",
    "discountPct",
    "vatPct",
    "freight",
    "minimum",
    "pack",
    "delivery",
    "partial",
    "paymentDays",
    "depositPct",
    "warranty",
    "returns",
    "validUntil",
    "declaredNet",
]


class OutreachApproval(Input):
    action: Literal["approve_outreach"]
    snapshot: Annotated[str, Field(pattern="^[0-9a-f]{64}$")]
    discoveryRevision: Annotated[int, Field(gt=0)]
    suppliers: Annotated[list[Key], Field(min_length=1, max_length=30)]
    fields: Annotated[list[Share], Field(min_length=3, max_length=6)]
    maxMessages: Annotated[int, Field(ge=1, le=120)]
    maxFollowups: Annotated[int, Field(ge=0, le=3)]
    maxTasks: Annotated[int, Field(ge=1, le=600)]
    concurrency: Annotated[int, Field(ge=1, le=4)]
    expiresAt: AwareDatetime | None = None

    @model_validator(mode="after")
    def limits(self) -> "OutreachApproval":
        count = len(self.suppliers)
        if (
            len(set(self.suppliers)) != count
            or len(set(self.fields)) != len(self.fields)
            or not {"material", "quantity", "deadline"} <= set(self.fields)
            or not count <= self.maxMessages <= count * (1 + self.maxFollowups)
            or self.maxTasks < count
        ):
            raise ValueError("inconsistent outreach scope")
        return self


class LeasedTool(BaseModel):
    task: UUID
    lease: UUID
    revision: int
    tool: Tool | Literal["synthetic.review"]


class ReviewResolution(Input):
    expectedVersion: Annotated[int, Field(gt=0)]
    resolution: Literal["closed", "new_approval", "taken_over"]


class ReceivedEvidence(Input):
    message: str
    facts: dict[Fact, str]
    signal: Literal[
        "offer",
        "nda",
        "commitment",
        "unsafe",
        "restricted_terms",
        "request_competitor",
        "alternative",
        "revision_pending",
        "revision",
    ]
    medium: Literal["text", "image", "audio"]
    attachmentFields: list[Fact]
    body: str


class Observation(Input):
    message: str
    facts: dict[Fact, str]
    signal: str


class ReceivedMedia(Input):
    mime: Literal["image/png", "audio/wav"]
    data: Base64Bytes
    transcript: str | None


class FollowUp(Input):
    tool: Literal["request_missing_information"] = "request_missing_information"
    field: Fact | Literal["revision"]


class QuoteModel(Protocol):
    def extract(
        self, evidence: ReceivedEvidence, media: ReceivedMedia | None = None
    ) -> Observation: ...
    def transcribe(self, media: ReceivedMedia) -> str: ...
    def propose_followup(self, missing: Fact | Literal["revision"]) -> FollowUp: ...


class OfflineQuoteModel:
    """Read only delivered structured declarations. Free text never becomes an executable action."""

    def transcribe(self, media: ReceivedMedia) -> str:
        if (
            media.mime != "audio/wav"
            or not media.data.startswith(b"RIFF")
            or not media.transcript
        ):
            raise ValueError("invalid synthetic audio evidence")
        return media.transcript

    def propose_followup(self, missing: Fact | Literal["revision"]) -> FollowUp:
        return FollowUp(field=missing)

    def extract(
        self, evidence: ReceivedEvidence, media: ReceivedMedia | None = None
    ) -> Observation:
        if evidence.medium == "audio":
            if media is None:
                raise ValueError("missing delivered audio")
            self.transcribe(media)
        if evidence.medium == "image" and (
            media is None
            or media.mime != "image/png"
            or not media.data.startswith(b"\x89PNG")
        ):
            raise ValueError("invalid synthetic image evidence")
        return Observation(
            message=evidence.message, facts=evidence.facts, signal=evidence.signal
        )
