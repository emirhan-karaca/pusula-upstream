import csv
from datetime import datetime, time
from decimal import Decimal
from io import BytesIO, StringIO
from typing import Literal
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile

from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import fromstring
from openpyxl import load_workbook
from openpyxl.cell.read_only import ReadOnlyCell
from openpyxl.utils.exceptions import InvalidFileException
from pydantic import ValidationError

from app.industrial.erp_contract import RECORD_TYPES, ERPBatch, Issue, RejectedBatch

MAX_BYTES = 1024 * 1024
MAX_ROWS = 5000
MAX_COLUMNS = 48
MAX_ISSUES = 25

ALIASES = {
    "record_type": "type",
    "kayit_turu": "type",
    "external_id": "id",
    "dis_kayit_id": "id",
    "malzeme_id": "material_id",
    "malzeme_kodu": "sku",
    "tarih": "date",
    "miktar": "quantity",
    "stok": "on_hand",
    "rezerve": "reserved",
    "birim": "unit",
    "tedarikci_id": "supplier_id",
    "birim_fiyat": "unit_price",
    "para_birimi": "currency",
    "ad": "name",
    "sehir": "city",
}
HEADERS = {"type"} | {
    field for _, model in RECORD_TYPES.values() for field in model.model_fields
}


def refuse(code: str) -> RejectedBatch:
    return RejectedBatch(Issue(code=code))


def rows_csv(data: bytes):
    if b"\x00" in data or data.startswith(b"PK"):
        raise refuse("invalid_csv")
    content = data.decode("utf-8-sig")
    first = content.partition("\n")[0]
    delimiter = ";" if first.count(";") > first.count(",") else ","
    yield from csv.reader(
        StringIO(content, newline=""), delimiter=delimiter, strict=True
    )


def rows_excel(data: bytes):
    if not data.startswith(b"PK\x03\x04"):
        raise refuse("invalid_excel")
    with ZipFile(BytesIO(data)) as archive:
        entries = archive.infolist()
        names = {entry.filename for entry in entries}
        if (
            len(entries) > 160
            or len(entries) != len(names)
            or sum(entry.file_size for entry in entries) > 10 * MAX_BYTES
            or not {"[Content_Types].xml", "xl/workbook.xml"}.issubset(names)
        ):
            raise refuse("invalid_excel_package")
        for entry in entries:
            name = entry.filename
            if (
                entry.flag_bits & 1
                or name.startswith("/")
                or "\\" in name
                or ".." in name.split("/")
                or name.startswith(
                    ("xl/externalLinks/", "xl/embeddings/", "xl/activeX/")
                )
                or name.lower().endswith((".bin", ".vba"))
            ):
                raise refuse("unsafe_excel_package")
            if name.endswith(".rels") and any(
                (relation.get("TargetMode") or "").casefold() == "external"
                for relation in fromstring(archive.read(entry))
            ):
                raise refuse("external_excel_link")
    workbook = load_workbook(
        BytesIO(data), read_only=True, data_only=False, keep_links=False
    )
    try:
        if len(workbook.worksheets) != 1:
            raise refuse("one_sheet_required")
        sheet = workbook.worksheets[0]
        if (sheet.max_row or 0) > MAX_ROWS + 1 or (sheet.max_column or 0) > MAX_COLUMNS:
            raise refuse("table_too_large")
        # A wrong declared dimension must not hide trailing rows.
        sheet.reset_dimensions()
        for row_number, row in enumerate(sheet.rows, start=1):
            if any(
                isinstance(cell, ReadOnlyCell) and cell.data_type in {"f", "e"}
                for cell in row
            ):
                raise RejectedBatch(
                    Issue(row=row_number, code="formula_or_excel_error")
                )
            yield [cell.value for cell in row]
    finally:
        workbook.close()


def normalize(value, field: str):
    if isinstance(value, datetime):
        return value.date() if value.time() == time.min else value
    if isinstance(value, str):
        value = value.strip()
        # A single decimal separator is accepted, without thousands grouping.
        if (
            field
            in {
                "quantity",
                "safety",
                "on_hand",
                "reserved",
                "minimum_order",
                "pack_size",
                "remaining",
                "previous_price",
                "current_price",
                "unit_price",
            }
            and "," in value
            and "." not in value
        ):
            value = value.replace(",", ".")
        return value
    if isinstance(value, float):
        return Decimal(str(value))
    return value


class ExcelCSVConnector:
    source = "excel_csv"

    def __init__(self, format_: Literal["csv", "xlsx"], data: bytes, mapping: dict[str, str] | None = None):
        self.format = format_
        self.data = data
        self.mapping = mapping or {}

    def fetch(self) -> ERPBatch:
        if not self.data or len(self.data) > MAX_BYTES:
            raise refuse("file_size")
        try:
            rows = (
                rows_csv(self.data) if self.format == "csv" else rows_excel(self.data)
            )
            try:
                return self._parse(rows, self.mapping)
            finally:
                rows.close()
        except (
            UnicodeError,
            csv.Error,
            BadZipFile,
            ParseError,
            DefusedXmlException,
            InvalidFileException,
            ValueError,
            KeyError,
            OSError,
            TypeError,
            OverflowError,
        ) as error:
            raise refuse("unreadable_file") from error

    @staticmethod
    def _parse(rows, mapping: dict[str, str] | None = None) -> ERPBatch:
        header = [str(cell or "").strip().lower() for cell in next(rows, [])]
        mapping = mapping or {}
        if set(mapping) - set(header):
            raise refuse("invalid_mapping")
        header = [mapping.get(cell, ALIASES.get(cell, cell)) for cell in header]
        if (
            not 2 <= len(header) <= MAX_COLUMNS
            or "type" not in header
            or "id" not in header
            or len(header) != len(set(header))
            or not set(header).issubset(HEADERS)
        ):
            raise refuse("invalid_columns")

        batch = ERPBatch()
        issues = []
        seen: set[tuple[str, str]] = set()
        for row_number, row in enumerate(rows, start=2):
            if row_number > MAX_ROWS + 1 or len(row) > len(header):
                raise RejectedBatch(Issue(row=row_number, code="table_too_large"))
            fields = {
                key: normalize(value, key)
                for key, value in zip(header, row)
                if value not in (None, "")
            }
            if not fields:
                continue
            record_type = fields.pop("type", None)
            if not isinstance(record_type, str) or record_type not in RECORD_TYPES:
                issues.append(
                    Issue(row=row_number, field="type", code="invalid_record_type")
                )
            else:
                collection, model = RECORD_TYPES[record_type]
                try:
                    item = model.model_validate(fields)
                except ValidationError as error:
                    issues.extend(
                        Issue(
                            row=row_number,
                            field=str(detail["loc"][0]) if detail["loc"] else None,
                            code="unexpected_field"
                            if detail["type"] == "extra_forbidden"
                            else "invalid_value",
                        )
                        for detail in error.errors(include_input=False)
                    )
                else:
                    key = (record_type, item.id)
                    if key in seen:
                        issues.append(
                            Issue(row=row_number, field="id", code="duplicate_in_file")
                        )
                    else:
                        seen.add(key)
                        getattr(batch, collection).append(item)
            if len(issues) >= MAX_ISSUES:
                break

        if issues:
            raise RejectedBatch(*issues[:MAX_ISSUES])
        if not seen:
            raise refuse("no_records")
        return batch
