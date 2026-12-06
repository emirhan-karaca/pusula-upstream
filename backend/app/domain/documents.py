import re
from collections.abc import Iterable
from decimal import Decimal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.domain.invoice_fields import (
    invoice_date,
    invoice_number,
    invoice_number_value,
    normalize_currency,
    normalize_unit,
    safe_label,
)
from app.domain.invoice_privacy import PreparedInvoice
from app.domain.pricing import decimal, money, normalized_price, tr_number
from app.schemas.domain import (
    ConfirmedInvoice,
    ConfirmedInvoiceLine,
    Identifier,
    InvoiceIssue,
    InvoiceLine,
    InvoiceRecord,
    NonEmpty,
    PositiveAmount,
    Schema,
)

_SOURCE_NUMBER = re.compile(r"(?<![\w.,%-])[0-9]+(?:[.,][0-9]+)*(?![0-9]|[.,][0-9])")
_SOURCE_UNIT = re.compile(r"\s*([^\W\d_]+(?:²)?)\b")
_SOURCE_CURRENCY = re.compile(r"(?i)(?:₺|(?<![^\W\d_])(?:TL|TRY|EUR|USD|GBP)(?![^\W\d_]))")
_AMOUNT_SUFFIX = re.compile(r"\s*(?:₺|(?:tl|try|eur|usd|gbp)\b)")
_RANGE = re.compile(r"\d+(?:[.,]\d+)?\s*[-–—/]\s*\d+(?:[.,]\d+)?")
_AMOUNT_LABELS = {
    "subtotal": re.compile(r"^(?:ara\s*toplam|mal\s*(?:[/&]\s*)?h[ilı]zmet\s*toplam|vergiler\s*hariç\s*toplam)\b"),
    "discountTotal": re.compile(r"^(?:(?:toplam\s*)?(?:iskonto|indirim)(?:\s*tutar[ıi])?)\b"),
    "taxTotal": re.compile(r"^(?:(?:toplam|hesaplanan)\s+)?kdv\b"),
    "total": re.compile(
        r"^(?:genel\s*toplam|vergiler\s*dahil\s*toplam|fatura\s*toplam[ıi]|"
        r"toplam(?!\s*(?:kdv|vergi|iskonto|indirim)\b))\b"
    ),
}
_PAYABLE = re.compile(r"^[öo]denecek\s*tutar\b")
_PERCENTAGE = re.compile(r"%\s*\d+(?:[.,]\d+)?|\d+(?:[.,]\d+)?\s*%")


def _source_text(value: str) -> str:
    return " ".join(value.translate(str.maketrans("Iİ", "ıi")).casefold().split())


def _source_number(token: re.Match[str]) -> float | None:
    return invoice_number_value(token.group(), precision=6, positive=True)


def evidence_for_line(
    item: "ExtractedInvoiceLine", rows: list[str], used_rows: set[int]
) -> tuple[str | None, float | None, str | None, float | None]:
    """Accept critical values only when the product's own OCR row supports them."""
    labels = {_source_text(name): name for name in (item.rawName, item.name) if name}
    ordered_labels = sorted(labels, key=len, reverse=True)
    candidates = []
    for index, row in enumerate(rows):
        if index in used_rows:
            continue
        match = next((
            hit for label in ordered_labels
            if (hit := re.search(rf"(?<!\w){re.escape(label)}(?!\w)", row))
        ), None)
        if match is None:
            continue
        tail = _PERCENTAGE.sub(" ", row[match.end():])
        ranges = list(_RANGE.finditer(tail))
        numbers = []
        for token in _SOURCE_NUMBER.finditer(tail):
            suffix = tail[token.end():]
            unit = _SOURCE_UNIT.match(suffix)
            numbers.append((
                _source_number(token), normalize_unit(unit.group(1)) if unit else None,
                bool(_AMOUNT_SUFFIX.match(suffix)) or tail[:token.start()].rstrip().endswith("₺"),
                any(span.start() <= token.start() < span.end() for span in ranges),
            ))
        cash_positions = [position for position, (_, _, cash, _) in enumerate(numbers) if cash]
        quantity_positions = [
            position for position, (value, unit, cash, ambiguous) in enumerate(numbers)
            if value is not None and value == item.quantity and not cash and not ambiguous
            and (unit is not None or not cash_positions or position < cash_positions[0])
        ]
        # Separate purchase quantity from other numbers on the row, including the extended total.
        position = next((pos for pos in quantity_positions if numbers[pos][1]), None)
        if position is None and len(quantity_positions) == 1:
            position = quantity_positions[0]
        price_positions = (
            cash_positions if cash_positions else [
                pos for pos, (_, unit, _, ambiguous) in enumerate(numbers)
                if position is not None and pos > position and not unit and not ambiguous
            ]
        )
        first_price = next((pos for pos in price_positions if position is None or pos > position), None)
        has_price = item.unitPrice is not None and first_price is not None and numbers[first_price][0] == item.unitPrice
        has_unit = position is not None and item.unit is not None and numbers[position][1] == item.unit
        candidates.append((index, labels[match.group()], position is not None, has_price, has_unit))
    if not candidates:
        return None, None, None, None
    index, name, quantity, price, unit = max(candidates, key=lambda row: sum(row[2:]))
    used_rows.add(index)
    return name, item.quantity if quantity else None, item.unit if unit else None, item.unitPrice if price else None


def printed_amounts(rows: list[str]) -> tuple[dict[str, float | None], list[InvoiceIssue]]:
    amounts: dict[str, float | None] = {}
    issues = []
    for field, pattern in _AMOUNT_LABELS.items():
        matching_rows = [row for row in rows if pattern.search(row)]
        if field == "total" and not matching_rows:
            matching_rows = [row for row in rows if _PAYABLE.search(row)]
        candidates = set()
        for row in matching_rows:
            tokens = list(_SOURCE_NUMBER.finditer(_PERCENTAGE.sub(" ", row)))
            if len(tokens) == 1:
                candidates.add(invoice_number_value(tokens[0].group(), precision=2))
        candidates.discard(None)
        value = next(iter(candidates)) if len(candidates) == 1 else None
        if matching_rows and value is None:
            issues.append(InvoiceIssue(
                field=field, message="Belgedeki tutar kesin okunamadı. Tutarı belgeyle doğrulayın.", blocking=True,
            ))
        amounts[field] = value
    return amounts, issues


class UnitScale(Schema):
    purchaseUnit: NonEmpty
    normalizedUnit: NonEmpty
    unitsPerPackage: PositiveAmount


class InvoiceDraft(Schema):
    invoice: InvoiceRecord
    scales: dict[Identifier, UnitScale]
    workspace: str | None = None


class ExtractedInvoiceLine(BaseModel):
    model_config = ConfigDict(extra="ignore")

    rawName: str | None = None
    name: str | None = None
    quantity: float | None = None
    unit: str | None = None
    unitPrice: float | None = None
    lineTotal: float | None = None
    confidence: int | None = None
    needsReview: bool = False

    @field_validator("rawName", "name", mode="before")
    @classmethod
    def parse_label(cls, value):
        return safe_label(value)

    @field_validator("unit", mode="before")
    @classmethod
    def parse_unit(cls, value):
        return normalize_unit(value)

    @field_validator("quantity", "unitPrice", mode="before")
    @classmethod
    def parse_critical(cls, value):
        return invoice_number_value(value, precision=6, positive=True)

    @field_validator("lineTotal", mode="before")
    @classmethod
    def parse_line_total(cls, value):
        return invoice_number_value(value, precision=2)

    @field_validator("confidence", mode="before")
    @classmethod
    def parse_confidence(cls, value):
        return value if type(value) is int and 0 <= value <= 100 else None

    @field_validator("needsReview", mode="before")
    @classmethod
    def parse_review_flag(cls, value):
        return value if isinstance(value, bool) else True


class ExtractedInvoice(BaseModel):
    # Surplus model fields (including identifiers) never enter the application model.
    model_config = ConfigDict(extra="ignore")

    invoiceNumber: str | None = None
    supplier: str | None = None
    date: str | None = None
    currency: str | None = None
    lines: list[ExtractedInvoiceLine] = Field(min_length=1, max_length=300)

    @field_validator("invoiceNumber", "supplier", "date", "currency", mode="before")
    @classmethod
    def parse_header(cls, value, info):
        return {
            "invoiceNumber": invoice_number, "supplier": safe_label,
            "date": invoice_date, "currency": normalize_currency,
        }[info.field_name](value)


class VisualInvoiceExtraction(ExtractedInvoice):
    subtotal: float | None = None
    taxTotal: float | None = None
    discountTotal: float | None = None
    total: float | None = None

    @field_validator("subtotal", "taxTotal", "discountTotal", "total", mode="before")
    @classmethod
    def parse_amount(cls, value):
        return invoice_number_value(value, precision=2)


def standard_scale(unit: str) -> UnitScale:
    metric = {"g": ("kg", 0.001), "mL": ("L", 0.001)}
    normalized_unit, factor = metric.get(unit, (unit, 1))
    return UnitScale(purchaseUnit=unit, normalizedUnit=normalized_unit, unitsPerPackage=factor)


def update_line(line: InvoiceLine, scale: UnitScale | None, currency: str | None = "TRY") -> InvoiceLine:
    label = "TL" if currency == "TRY" else currency
    total = (
        float(money(decimal(line.quantity) * decimal(line.unitPrice)))
        if line.quantity is not None and line.unitPrice is not None
        else None
    )
    unit_price = (
        normalized_price(line.unitPrice, scale.unitsPerPackage)
        if line.unitPrice is not None and scale is not None and label
        else None
    )
    return line.model_copy(
        update={
            "normalizedPrice": (
                f"{tr_number(unit_price)} {label}/{scale.normalizedUnit}"
                if unit_price is not None and scale is not None
                else None
            ),
            "quantityLabel": f"{line.quantity:g} {scale.purchaseUnit}" if line.quantity and scale else None,
            "total": total,
        }
    )


def line_subtotal(lines: list[InvoiceLine]) -> float | None:
    if any(line.total is None for line in lines):
        return None
    return float(sum((decimal(line.total) for line in lines if line.total is not None), Decimal(0)))


def total_issues(invoice: InvoiceRecord) -> list[InvoiceIssue]:
    computed = invoice.computedSubtotal
    if computed is None:
        return []
    issues = []
    if invoice.subtotal is not None and decimal(invoice.subtotal) != decimal(computed):
        issues.append(InvoiceIssue(
            field="subtotal", message="Belgedeki ara toplam, hesaplanan satır toplamıyla uyuşmuyor.", blocking=True,
        ))
    net = decimal(computed) - decimal(invoice.discountTotal or 0)
    if net < 0:
        issues.append(InvoiceIssue(
            field="discountTotal", message="İskonto, hesaplanan satır toplamını aşamaz.", blocking=True,
        ))
    if invoice.total is not None:
        expected = net + decimal(invoice.taxTotal or 0)
        if decimal(invoice.total) != expected:
            issues.append(InvoiceIssue(
                field="total",
                message="Fatura toplamı satır, vergi ve iskonto tutarlarıyla doğrulanamadı.",
                blocking=True,
            ))
    return issues


def build_invoice_draft(extraction: ExtractedInvoice, document: PreparedInvoice) -> InvoiceDraft:
    # Only the locally observed, explicitly labelled token can verify leading zeroes.
    document_number = extraction.invoiceNumber if extraction.invoiceNumber == document.invoice_number else None
    source_rows = [_source_text(row) for row in document.text.splitlines()]
    source_text = " ".join(source_rows)
    supplier = extraction.supplier if extraction.supplier and _source_text(extraction.supplier) in source_text else None
    dates = re.findall(r"\b(?:\d{1,2}[./-]\d{1,2}[./-]\d{4}|\d{4}-\d{2}-\d{2})\b", document.text)
    date = extraction.date if extraction.date in {invoice_date(value) for value in dates} else None
    observed_currencies = {normalize_currency(token) for token in _SOURCE_CURRENCY.findall(document.text)}
    currency = extraction.currency if extraction.currency in observed_currencies else None
    amounts, amount_issues = printed_amounts(source_rows)
    used_rows: set[int] = set()
    return _assemble_invoice_draft(
        extraction,
        (evidence_for_line(item, source_rows, used_rows) for item in extraction.lines),
        {
            "invoiceNumber": document_number, "supplier": supplier, "date": date, "currency": currency,
            **amounts,
        },
        amount_issues,
        document.masked_fields,
    )


def build_visual_invoice_draft(extraction: VisualInvoiceExtraction) -> InvoiceDraft:
    amount_issues = [
        InvoiceIssue(field=field, message=message, blocking=True)
        for field, message in (
            ("subtotal", "Görseldeki ara toplamı doğrulayın."),
            ("taxTotal", "Görseldeki KDV tutarını doğrulayın."),
            ("total", "Görseldeki genel toplamı doğrulayın."),
        )
        if getattr(extraction, field) is None
    ]
    return _assemble_invoice_draft(
        extraction,
        ((item.name or item.rawName, item.quantity, item.unit, item.unitPrice) for item in extraction.lines),
        extraction.model_dump(exclude={"lines"}),
        amount_issues,
    )


def _assemble_invoice_draft(
    extraction: ExtractedInvoice,
    line_values: Iterable[tuple[str | None, float | None, str | None, float | None]],
    header: dict[str, str | float | None],
    amount_issues: list[InvoiceIssue],
    masked_fields: tuple[str, ...] = (),
) -> InvoiceDraft:
    currency = header["currency"]
    issues = amount_issues + [
        InvoiceIssue(field=field, message=message)
        for field, message in (
            ("invoiceNumber", "Fatura numarasını belgeyle karşılaştırın veya boş bırakın."),
            ("supplier", "Tedarikçi okunamadı. Varsa ekleyebilirsiniz."),
            ("date", "Tarih okunamadı. Dönem analizi için ekleyebilirsiniz."),
            ("total", "Belgedeki toplam okunamadı. Satır tutarları ayrı hesaplanır."),
        )
        if header[field] is None and not any(issue.field == field for issue in amount_issues)
    ]
    if currency != "TRY":
        issues.append(InvoiceIssue(
            field="currency", message="Para birimini kontrol edin. Satın alma kaydı TL ile yapılabilir.", blocking=True,
        ))
    scales: dict[str, UnitScale] = {}
    lines = []
    for index, (item, values) in enumerate(zip(extraction.lines, line_values, strict=True), start=1):
        line_id = f"line-{index}"
        name, quantity, unit, unit_price = values
        scale = standard_scale(unit) if unit else None
        if scale:
            scales[line_id] = scale
        line = update_line(
            InvoiceLine(
                id=line_id, rawName=name if item.rawName and name else None, name=name, quantity=quantity,
                unit=unit, unitPrice=unit_price, confidence=item.confidence,
                needsReview=item.needsReview or (item.confidence is not None and item.confidence < 90),
            ),
            scale,
            currency,
        )
        for field, value, message in (
            ("name", line.name, "Ürün adını girin."),
            ("quantity", line.quantity, "Miktar eksik veya belirsiz. Belgeden kontrol edin."),
            ("unit", line.unit, "Satın alma birimi okunamadı. Birim seçin."),
            ("unitPrice", line.unitPrice, "Pozitif bir birim fiyat girin."),
        ):
            if value is None:
                issues.append(InvoiceIssue(field=field, lineId=line_id, message=message, blocking=True))
        if (
            item.lineTotal is not None and line.total is not None
            and decimal(item.lineTotal) != decimal(line.total)
        ):
            issues.append(InvoiceIssue(
                field="lineTotal", lineId=line_id, blocking=True,
                message="Belgedeki satır tutarı, miktar ve birim fiyatla uyuşmuyor. Satırı kontrol edip onaylayın.",
            ))
            line = line.model_copy(update={"needsReview": True})
        lines.append(line)

    invoice = InvoiceRecord(
        id=f"invoice-{uuid4().hex}", **header,
        computedSubtotal=line_subtotal(lines), issues=issues, maskedFields=list(masked_fields),
        lines=lines,
    )
    return InvoiceDraft(invoice=invoice.model_copy(update={"issues": [*issues, *total_issues(invoice)]}), scales=scales)


def confirm_invoice(draft: InvoiceDraft, edited: InvoiceRecord) -> ConfirmedInvoice:
    original = draft.invoice
    ids = {line.id for line in original.lines}
    if {line.id for line in edited.lines} != ids or len(edited.lines) != len(original.lines):
        raise ValueError("Fatura satırları taslakla eşleşmiyor.")
    is_demo = draft.workspace == "demo"
    currency = edited.currency or (original.currency if is_demo else None)
    if currency != "TRY":
        raise ValueError("Onaydan önce TL para birimini doğrulayın.")
    if not is_demo:
        for field in _AMOUNT_LABELS:
            needs_value = getattr(original, field) is not None or any(
                issue.field == field and issue.blocking for issue in original.issues
            )
            if needs_value and getattr(edited, field) is None:
                raise ValueError("Belgede görülen tutarları kayıttan önce doğrulayın.")
    edits = {line.id: line for line in edited.lines}
    confirmed: list[ConfirmedInvoiceLine] = []
    for original_line in original.lines:
        edit = edits[original_line.id]
        if edit.needsReview is not False and (original_line.needsReview or edit.needsReview):
            raise ValueError("İşaretli alanları kayıttan önce onaylayın.")
        name = safe_label(edit.name)
        unit = normalize_unit(edit.unit)
        scale = draft.scales.get(edit.id)
        if scale and edit.unit == original_line.unit:
            # Older demo rows use a presentation unit such as "koli (12’li)".
            unit = scale.purchaseUnit
        if not name or not unit or edit.quantity is None or edit.unitPrice is None:
            raise ValueError("Ürün adı, miktar, birim ve birim fiyat her satır için gerekli.")
        if scale is None or scale.purchaseUnit != unit:
            scale = standard_scale(unit)
        line = original_line.model_copy(update={
            "name": name, "unit": unit, "quantity": edit.quantity, "unitPrice": edit.unitPrice,
            "needsReview": False,
        })
        printed_mismatch = any(
            issue.field == "lineTotal" and issue.lineId == edit.id for issue in original.issues
        )
        if printed_mismatch and edit.needsReview is not False:
            raise ValueError("Uyuşmayan satır tutarını kontrol edip onaylayın.")
        confirmed.append(ConfirmedInvoiceLine.model_validate(update_line(line, scale, currency).model_dump()))
    record = ConfirmedInvoice(
        id=original.id, invoiceNumber=edited.invoiceNumber, supplier=edited.supplier, date=edited.date,
        currency=currency, total=edited.total, subtotal=edited.subtotal, taxTotal=edited.taxTotal,
        discountTotal=edited.discountTotal, computedSubtotal=line_subtotal(confirmed),
        maskedFields=original.maskedFields, lines=confirmed,
    )
    issues = [] if is_demo else total_issues(record)
    if issues:
        raise ValueError(issues[0].message)
    return record
