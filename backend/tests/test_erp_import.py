from io import BytesIO
from zipfile import ZipFile

import pytest
from openpyxl import Workbook

from app.industrial.erp_contract import RejectedBatch
from app.industrial.erp_files import ExcelCSVConnector


def xlsx(*rows):
    workbook = Workbook()
    for row in rows:
        workbook.active.append(row)
    target = BytesIO()
    workbook.save(target)
    workbook.close()
    return target.getvalue()


def test_excel_and_csv_read_equivalent_normalized_records():
    columns = ["record_type", "external_id", "malzeme_id", "kind", "tarih", "miktar"]
    values = ["movement", "ERP-1", "sac", "consumption", "2026-12-04", -1.25]
    csv = (
        ";".join(columns) + "\n" + ";".join(map(str, values[:-1])) + ";-1,25\n"
    ).encode()
    from_csv = ExcelCSVConnector("csv", csv).fetch()
    assert from_csv == ExcelCSVConnector("xlsx", xlsx(columns, values)).fetch()
    assert str(from_csv.stock_movements[0].quantity) == "-1.25"


@pytest.mark.parametrize(
    ("format", "content", "code"),
    [
        ("xlsx", b"incorrect", "invalid_excel"),
        ("csv", b"type,id,id\n", "invalid_columns"),
        ("csv", b"type,id,as_of,on_hand\nstock,rul,wrong-date,840\n", "invalid_value"),
        (
            "csv",
            b"type,id,as_of,on_hand\nstock,rul,2026-12-05,840\nstock,rul,2026-12-05,840\n",
            "duplicate_in_file",
        ),
    ],
)
def test_invalid_file_or_row_has_safe_diagnostics(format, content, code):
    with pytest.raises(RejectedBatch) as error:
        ExcelCSVConnector(format, content).fetch()
    assert error.value.issues[0].code == code
    assert "wrong-date" not in error.value.issues[0].model_dump_json()


def test_formula_cells_rejected():
    contents = xlsx(
        ["type", "id", "as_of", "on_hand"], ["stock", "rul", "2026-12-05", "=400+440"]
    )
    with pytest.raises(RejectedBatch) as error:
        ExcelCSVConnector("xlsx", contents).fetch()
    assert error.value.issues[0].code == "formula_or_excel_error"
    assert error.value.issues[0].row == 2


def test_package_with_unexpected_embedded_content_rejected():
    source = xlsx(["type", "id"], ["stock", "rul"])
    target = BytesIO(source)
    with ZipFile(target, "a") as archive:
        archive.writestr("xl/embeddings/example.bin", b"not reusable workbook data")
    with pytest.raises(RejectedBatch) as error:
        ExcelCSVConnector("xlsx", target.getvalue()).fetch()
    assert error.value.issues[0].code == "unsafe_excel_package"
