import re
from dataclasses import dataclass
from functools import lru_cache
from io import BytesIO
from statistics import median
from threading import Lock
from typing import TYPE_CHECKING

from PIL import Image, ImageOps
from pypdf import PdfReader
from pypdf.errors import PyPdfError
if TYPE_CHECKING:
    from rapidocr_onnxruntime import RapidOCR

_ID_TOKEN = r"[A-Za-z0-9][A-Za-z0-9./_-]{0,39}"
INVOICE_NUMBER = re.compile(rf"^{_ID_TOKEN}$", re.ASCII)
_INVOICE_LABEL = re.compile(
    rf"\b(?:e[- ]?(?:arşiv\s+)?fatura\s+(?:no(?:su)?\.?|numarası)|"
    rf"fatura\s+(?:no(?:su)?\.?|numarası)|invoice\s+(?:no\.?|number))\s*[:#]?\s*({_ID_TOKEN})(?![\w./_-])",
    re.IGNORECASE,
)
_LABELS = {
    "VKN": r"\b(?:V\s*\.?\s*K\s*\.?\s*N|vergi\s*(?:kimlik\s*)?(?:numarası|no\.?))(?=\b|\d)",
    "TCKN": r"\b(?:T\s*\.?\s*C\s*\.?\s*K\s*\.?\s*N|T\.?\s*C\.?\s*(?:kimlik\s*)?(?:numarası|no\.?))(?=\b|\d)",
    "IBAN": r"\bI\s*B\s*A\s*N(?=\b|TR|\d)",
    "Telefon": r"\b(?:tel(?:efon)?\.?|gsm|fax|faks)(?=\s*[:+(\d])",
    "ETTN": r"\bE\s*T\s*T\s*N(?=\b|\d)",
    "Adres": r"\b(?:adres|alıcı\s+adres[iİ])\s*:",
}
_IDENTIFIER_LABELS = {name: re.compile(pattern, re.IGNORECASE) for name, pattern in _LABELS.items()}
_IBAN = re.compile(r"\bT[ \t]*R(?:[\s.-]*[0-9]){24}\b", re.IGNORECASE)
_PHONE = re.compile(r"(?<!\w)(?:\+?90[\s.-]*|0[\s.-]*)?\(?[2-5][0-9]{2}\)?[\s.-]+[0-9]{3}[\s.-]*[0-9]{2}[\s.-]*[0-9]{2}(?!\w)")
_EMAIL = re.compile(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b")
# A bare identifier is ambiguous. Never relabel it VKN or TCKN from its length alone.
_LONG_NUMBER = re.compile(r"(?<![\d.,])(?:[0-9][ \t-]?){9,}[0-9](?!\d|[.,][0-9])")
_CONTINUATION = re.compile(r"^\s*(?:TR\s*)?[+()\d][\d\s().-]{7,}\s*$", re.IGNORECASE)
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\u202a-\u202e\u2066-\u2069]")
_MAX_TEXT = 45_000
_MAX_PAGES = 20
_OCR_LOCK = Lock()


@dataclass(frozen=True)
class PreparedInvoice:
    text: str
    masked_fields: tuple[str, ...]
    invoice_number: str | None = None


class InvoicePreparationError(ValueError):
    pass


def redact_text(text: str) -> tuple[str, list[str]]:
    """Redact identifiers from text before it leaves the local process."""
    text, iban_count = _IBAN.subn("[IBAN maskelendi]", text)
    masked: list[str] = ["IBAN"] if iban_count else []
    lines: list[str] = []
    waiting_for_value = False
    for line in _CONTROL.sub("", text).splitlines():
        labels = [name for name, pattern in _IDENTIFIER_LABELS.items() if pattern.search(line)]
        if labels:
            masked.extend(labels)
            # OCR may put the value on a new line. Keep neither that value nor this line.
            waiting_for_value = not re.search(r"\d{3}", line)
            continue
        if waiting_for_value and (not line.strip() or _CONTINUATION.fullmatch(line)):
            continue
        waiting_for_value = False
        # Preserve an explicitly labelled invoice number exactly as printed.
        # It is not inferred from unlabelled numeric tokens.
        number = _INVOICE_LABEL.search(line)
        candidate = line
        if number:
            candidate = line[:number.start(1)] + "{INVOICE_NUMBER}" + line[number.end(1):]
        for field, pattern in (
            ("Telefon", _PHONE), ("E-posta", _EMAIL), ("Sayısal tanımlayıcı", _LONG_NUMBER),
        ):
            candidate, count = pattern.subn(f"[{field} maskelendi]", candidate)
            if count:
                masked.append(field)
        if number:
            candidate = candidate.replace("{INVOICE_NUMBER}", number.group(1), 1)
        lines.append(candidate)
    return "\n".join(lines).strip(), list(dict.fromkeys(masked))


def _read_pdf(content: bytes) -> str:
    try:
        pdf = PdfReader(BytesIO(content))
        if pdf.is_encrypted:
            raise InvoicePreparationError("Şifreli PDF yerelde okunamadı.")
        if len(pdf.pages) > _MAX_PAGES:
            raise InvoicePreparationError("En fazla 20 sayfalık fatura yükleyin.")
        return "\n".join(page.extract_text(extraction_mode="layout") or "" for page in pdf.pages)
    except (PyPdfError, ValueError, OSError) as error:
        if isinstance(error, InvoicePreparationError):
            raise
        raise InvoicePreparationError("PDF yerelde okunamadı.") from None


@lru_cache(maxsize=1)
def _ocr() -> "RapidOCR":
    # The detector and recognizer are bundled ONNX weights. Inference is CPU-local.
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)


def _read_image(content: bytes) -> str:
    try:
        with Image.open(BytesIO(content)) as source:
            if source.width * source.height > 24_000_000:
                raise InvoicePreparationError("Fatura görseli çözünürlük sınırını geçiyor.")
            pixels = ImageOps.exif_transpose(source).convert("RGB")
            scale = min(2.0, 2200 / max(pixels.size))
            if scale != 1.0:
                pixels = pixels.resize(
                    (max(1, round(pixels.width * scale)), max(1, round(pixels.height * scale))),
                    Image.Resampling.LANCZOS,
                )
            encoded = BytesIO()
            pixels.save(encoded, format="PNG")
        with _OCR_LOCK:
            hits, _ = _ocr()(encoded.getvalue())
    except InvoicePreparationError:
        raise
    except Exception:
        # The decoder and OCR exception may include document text or binary details.
        raise InvoicePreparationError("Görsel yerel OCR ile güvenli biçimde okunamadı.") from None
    if not hits:
        return ""
    blocks = []
    for box, text, _score in hits:
        ys = [point[1] for point in box]
        blocks.append(((max(ys) + min(ys)) / 2, min(point[0] for point in box), max(ys) - min(ys), text))
    tolerance = max(3.0, median(box[2] for box in blocks) * 0.55)
    rows: list[list[tuple[float, float, float, str]]] = []
    for block in sorted(blocks):
        if not rows or block[0] - rows[-1][0][0] > tolerance:
            rows.append([])
        rows[-1].append(block)
    return "\n".join(
        "  ".join(block[3] for block in sorted(row, key=lambda block: block[1])) for row in rows
    )


def prepare_invoice(content: bytes, media_type: str) -> PreparedInvoice:
    if media_type == "application/pdf":
        if not content.startswith(b"%PDF-"):
            raise InvoicePreparationError("Dosya geçerli bir PDF değil.")
        text = _read_pdf(content)
    else:
        valid_image = (
            (media_type == "image/jpeg" and content.startswith(b"\xff\xd8\xff"))
            or (media_type == "image/png" and content.startswith(b"\x89PNG\r\n\x1a\n"))
            or (media_type == "image/webp" and content.startswith(b"RIFF") and content[8:12] == b"WEBP")
        )
        if not valid_image:
            raise InvoicePreparationError("Dosyanın içeriği seçilen görsel türüyle eşleşmiyor.")
        text = _read_image(content)

    # Redact the entire OCR result before applying the provider's prompt size limit.
    sanitized, masked = redact_text(text)
    sanitized = sanitized[:_MAX_TEXT].strip()
    if not re.search(r"[^\W\d_]", sanitized) or not re.search(r"\d", sanitized):
        raise InvoicePreparationError("Belgeden okunabilir satın alma bilgisi çıkarılamadı.")
    numbers = set(_INVOICE_LABEL.findall(sanitized))
    return PreparedInvoice(sanitized, tuple(masked), next(iter(numbers)) if len(numbers) == 1 else None)
