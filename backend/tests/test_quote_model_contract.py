from base64 import b64encode

import pytest
from app.industrial.outreach_contracts import (
    OfflineQuoteModel,
    ReceivedEvidence,
    ReceivedMedia,
)
from pydantic import ValidationError


def test_fake_extractor_only_accepts_delivered_media_and_allowlisted_fields():
    adapter = OfflineQuoteModel()
    source = ReceivedEvidence(
        message="delivery-1",
        facts={"unitPrice": "152.90"},
        signal="offer",
        medium="image",
        attachmentFields=["unitPrice"],
        body="Sentetik görsel teklif",
    )
    with pytest.raises(ValueError, match="synthetic image"):
        adapter.extract(source)
    malformed = ReceivedMedia(
        mime="image/png", data=b64encode(b"incorrect media"), transcript=None
    )
    with pytest.raises(ValueError, match="synthetic image"):
        adapter.extract(source, malformed)
    assert adapter.propose_followup("paymentDays").model_dump() == {
        "tool": "request_missing_information",
        "field": "paymentDays",
    }
    with pytest.raises(ValidationError):
        ReceivedEvidence.model_validate(
            {**source.model_dump(), "facts": {"budget": "100"}}
        )
