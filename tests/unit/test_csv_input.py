from datetime import date

import pytest

from kiadasor.csv_input import InvalidCSV, parse_csv


HEADER = b"transaction_id,date,category,amount_huf"
VALID_ROW = b"before,2026-12-01,food,1"


def csv_content(*rows: bytes, newline: bytes = b"\n") -> bytes:
    return newline.join((HEADER, *rows))


def test_parses_bom_crlf_quoted_category_and_field_whitespace():
    row = ' id-1 , 2028-02-29 ,"étel, ital", 0001200 '.encode("utf-8")
    content = b"\xef\xbb\xbf" + csv_content(row, newline=b"\r\n") + b"\r\n"

    assert parse_csv(content) == [("id-1", date(2028, 2, 29), "étel, ital", 1200)]


def test_accepts_maximum_lengths_and_bigint_amount():
    transaction_id = "i" * 64
    category = "á" * 100
    row = f"{transaction_id},2026-12-31,{category},9223372036854775807".encode("utf-8")

    assert parse_csv(csv_content(row)) == [
        (transaction_id, date(2026, 12, 31), category, 9223372036854775807)
    ]


@pytest.mark.parametrize(
    ("row", "message"),
    [
        pytest.param(b"bad,2026-12-01,food", "pontosan négy", id="missing-field"),
        pytest.param(b"bad,2026-12-01,food,1,extra", "pontosan négy", id="extra-field"),
        pytest.param(b",2026-12-01,food,1", "tranzakcióazonosító", id="empty-id"),
        pytest.param(b"i" * 65 + b",2026-12-01,food,1", "tranzakcióazonosító", id="long-id"),
        pytest.param(b"bad\x00id,2026-12-01,food,1", "tranzakcióazonosító", id="control-in-id"),
        pytest.param(b"bad,2026-12-01,  ,1", "kategória", id="empty-category"),
        pytest.param(b"bad,2026-12-01," + b"c" * 101 + b",1", "kategória", id="long-category"),
        pytest.param(b'bad,2026-12-01,"two\nlines",1', "kategória", id="multiline-category"),
        pytest.param(b"bad,2027-02-29,food,1", "dátum", id="impossible-date"),
        pytest.param(b"bad,2026-12-1,food,1", "dátum", id="non-iso-date"),
        pytest.param(b"bad,2026-12-01,food,0", "pozitív egész", id="zero-amount"),
        pytest.param(b"bad,2026-12-01,food,-1", "pozitív egész", id="negative-amount"),
        pytest.param(b"bad,2026-12-01,food,1.5", "pozitív egész", id="fractional-amount"),
        pytest.param(
            b"bad,2026-12-01,food,9223372036854775808", "legfeljebb", id="bigint-overflow"
        ),
    ],
)
def test_rejects_invalid_second_data_row(row, message):
    with pytest.raises(InvalidCSV, match=message) as error:
        parse_csv(csv_content(VALID_ROW, row))

    assert error.value.line == 3


@pytest.mark.parametrize(
    ("content", "line", "message"),
    [
        pytest.param(b"", 1, "fejléc", id="empty-file"),
        pytest.param(b"category,date,transaction_id,amount_huf", 1, "fejléc", id="wrong-header"),
        pytest.param(HEADER + b"\n", 2, "legalább egy adatsort", id="header-only"),
        pytest.param(csv_content(b'"unclosed'), 2, "Hibás CSV", id="broken-quoting"),
    ],
)
def test_reports_invalid_file(content, line, message):
    with pytest.raises(InvalidCSV, match=message) as error:
        parse_csv(content)

    assert error.value.line == line


@pytest.mark.parametrize("newline", [b"\n", b"\r\n", b"\r"], ids=["lf", "crlf", "cr"])
def test_reports_physical_line_of_invalid_utf8(newline):
    content = csv_content(VALID_ROW, b"bad,2026-12-02,\xff,1", newline=newline)

    with pytest.raises(InvalidCSV, match="UTF-8") as error:
        parse_csv(content)

    assert error.value.line == 3
