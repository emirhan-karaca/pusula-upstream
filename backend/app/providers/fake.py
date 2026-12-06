import re

from app.catalog import normalize_name
from app.domain.documents import InvoiceDraft, UnitScale, line_subtotal, update_line
from app.providers.base import ExpertIntent, InvoiceInput, ProviderError, Upload
from app.schemas.domain import InvoiceRecord, Offer, OfferDraft, OfferInput

VOICE_DEMO_TEXT = (
    "Anadolu Çiftlik litresi 11 liradan, en az 100 litre, "
    "nakliye dahil, 30 gün vade teklif etti."
)


class FakeProvider:
    label = "Muse Glimmer · demo"

    def __init__(self, invoice: InvoiceRecord, voice_offer: Offer) -> None:
        self.invoice = invoice
        self.voice_offer = voice_offer

    async def extract_invoice(self, document: InvoiceInput) -> InvoiceDraft:
        scales = {
            line.id: (
                UnitScale(purchaseUnit="koli", normalizedUnit="L", unitsPerPackage=12)
                if line.id == "milk"
                else UnitScale(purchaseUnit=line.unit, normalizedUnit=line.unit, unitsPerPackage=1)
            )
            for line in self.invoice.lines
        }
        lines = [update_line(line, scales[line.id]) for line in self.invoice.lines]
        return InvoiceDraft(
            invoice=InvoiceRecord.model_validate(self.invoice.model_dump() | {
                "lines": lines, "currency": "TRY", "computedSubtotal": line_subtotal(lines),
            }),
            scales=scales,
        )

    async def extract_voice_offer(
        self, audio: Upload | None, opportunity_id: str, unit: str
    ) -> OfferDraft:
        if opportunity_id != "sut":
            raise ProviderError("Sesli örnek yalnızca süt fırsatı için hazır.")
        return OfferDraft(
            id=self.voice_offer.id,
            transcript=VOICE_DEMO_TEXT,
            offer=OfferInput.model_validate(
                self.voice_offer.model_dump(include=set(OfferInput.model_fields))
            ),
        )

    async def choose_expert_tool(self, question: str) -> ExpertIntent:
        value = normalize_name(question)
        if re.search(r"tasarruf|ne kadar kazan", value):
            return "savings"
        if re.search(r"teklif|avantaj", value):
            return "offers"
        if re.search(r"neden|arttı|artış|yüksel|sapma|endeks", value):
            return "market"
        return "scope"
