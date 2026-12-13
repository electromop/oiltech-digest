"""Строки книг Excel из данных людей остаются текстом и не становятся формулами."""

from io import BytesIO

from openpyxl import Workbook, load_workbook

from oiltech_digest.xlsx_text import append_text_row


def test_text_that_looks_like_a_formula_stays_text():
    book = Workbook()
    append_text_row(book.active, ["=HYPERLINK(\"https://evil.example\",\"x\")", "=1+1", 5])
    buffer = BytesIO()
    book.save(buffer)

    row = list(load_workbook(BytesIO(buffer.getvalue())).active.iter_rows())[0]

    assert [cell.data_type for cell in row[:2]] == ["s", "s"]
    assert row[1].value == "=1+1" and row[2].value == 5
