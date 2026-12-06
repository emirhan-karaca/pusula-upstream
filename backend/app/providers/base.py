from dataclasses import dataclass
from typing import Literal, Protocol

from app.domain.documents import InvoiceDraft
from app.domain.invoice_privacy import PreparedInvoice
from app.domain.synthetic_invoice import ApprovedSyntheticInvoice
from app.schemas.domain import OfferDraft

ExpertIntent = Literal["market", "offers", "savings", "scope"]
InvoiceInput = PreparedInvoice | ApprovedSyntheticInvoice | None


@dataclass(frozen=True)
class Upload:
    content: bytes
    content_type: str


class ProviderError(Exception):
    """A provider error whose message can be displayed to the user."""


class ModelProvider(Protocol):
    label: str

    async def extract_invoice(self, document: InvoiceInput) -> InvoiceDraft: ...

    async def extract_voice_offer(
        self, audio: Upload | None, opportunity_id: str, unit: str
    ) -> OfferDraft: ...

    async def choose_expert_tool(self, question: str) -> ExpertIntent: ...
