import csv
import re
from datetime import date
from io import StringIO

HEADER = ["transaction_id", "date", "category", "amount_huf"]
MAX_AMOUNT = 2**63 - 1
ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
INTEGER = re.compile(r"[0-9]+")
CONTROL_CHAR = re.compile(r"[\x00-\x1f\x7f]")


class InvalidCSV(ValueError):
    def __init__(self, line: int, message: str):
        super().__init__(message)
        self.line = line


def parse_csv(content: bytes) -> list[tuple[str, date, str, int]]:
    try:
        text = content.removeprefix(b"\xef\xbb\xbf").decode("utf-8")
    except UnicodeDecodeError as error:
        prefix = error.object[:error.start]
        line = 1 + prefix.count(b"\n") + prefix.count(b"\r") - prefix.count(b"\r\n")
        raise InvalidCSV(line, "A fájl kódolása legyen UTF-8.") from error

    reader = csv.reader(StringIO(text, newline=""), strict=True)
    rows = []
    line = 1
    try:
        if next(reader, None) != HEADER:
            raise InvalidCSV(line, f"Elvárt fejléc: {','.join(HEADER)}.")

        while True:
            line = reader.line_num + 1
            row = next(reader, None)
            if row is None:
                break
            rows.append(parse_row(row, line))
    except csv.Error as error:
        raise InvalidCSV(line, "Hibás CSV-formátum vagy túl hosszú mező.") from error

    if not rows:
        raise InvalidCSV(line, "A fájl legalább egy adatsort tartalmazzon.")
    return rows


def parse_row(row: list[str], line: int) -> tuple[str, date, str, int]:
    if len(row) != 4:
        raise InvalidCSV(line, "Az adatsor pontosan négy mezőt tartalmazzon.")

    transaction_id, date_text, category, amount_text = (value.strip() for value in row)
    if not 1 <= len(transaction_id) <= 64 or CONTROL_CHAR.search(transaction_id):
        raise InvalidCSV(line, "A tranzakcióazonosító 1–64 nyomtatható karakter legyen.")
    if not 1 <= len(category) <= 100 or CONTROL_CHAR.search(category):
        raise InvalidCSV(line, "A kategória 1–100 nyomtatható karakter legyen.")

    try:
        if not ISO_DATE.fullmatch(date_text):
            raise ValueError
        occurred_on = date.fromisoformat(date_text)
    except ValueError as error:
        raise InvalidCSV(line, "A dátum érvényes ÉÉÉÉ-HH-NN alakú dátum legyen.") from error

    digits = amount_text.lstrip("0")
    if not INTEGER.fullmatch(amount_text) or not 1 <= len(digits) <= 19:
        raise InvalidCSV(line, "Az összeg pozitív egész forint legyen a megengedett tartományban.")
    amount = int(digits)
    if amount > MAX_AMOUNT:
        raise InvalidCSV(line, "Az összeg legfeljebb 9223372036854775807 Ft lehet.")

    return transaction_id, occurred_on, category, amount
