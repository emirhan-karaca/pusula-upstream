from base64 import b64encode
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

_FIXTURE_PATH = Path(__file__).resolve().parents[1] / "data" / "synthetic-invoice.png"
_FIXTURE_SHA256 = "61f6beed1a847c8aa0ed5f9fd5fcf7a4a0e85ee0a4244f774d333e90ebeabb6f"


class SyntheticInvoiceError(ValueError):
    pass


@dataclass(frozen=True)
class ApprovedSyntheticInvoice:
    content: bytes

    def __post_init__(self) -> None:
        if not isinstance(self.content, bytes) or sha256(self.content).hexdigest() != _FIXTURE_SHA256:
            raise SyntheticInvoiceError("Sentetik fatura görseli onaylı örnekle eşleşmiyor.")

    def image_url(self) -> str:
        return "data:image/png;base64," + b64encode(self.content).decode("ascii")


def load_synthetic_invoice() -> ApprovedSyntheticInvoice:
    try:
        return ApprovedSyntheticInvoice(_FIXTURE_PATH.read_bytes())
    except OSError:
        raise SyntheticInvoiceError("Onaylı sentetik fatura görseli okunamadı.") from None
