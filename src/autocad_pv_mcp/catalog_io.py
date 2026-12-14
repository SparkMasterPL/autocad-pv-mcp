"""Read bounded, trusted tabular files. File text never supplies review decisions."""

from __future__ import annotations

import csv
from datetime import date, datetime
from hashlib import sha256
from io import BytesIO, StringIO
from pathlib import Path
import re
from zipfile import ZipFile

MAX_FILE = 32_000_000
MAX_ROWS = 50_000
HEADERS = {
    "dostawca": "vendor",
    "producent": "brand",
    "kod": "sku",
    "model": "sku",
    "nr katalogowy": "article",
    "nazwa": "name",
    "j.m.": "unit",
    "jm": "unit",
    "cena netto": "net",
    "waluta": "currency",
    "od": "start",
    "do": "end",
    "rabat %": "discount",
    "min": "moq",
    "opakowanie": "pack",
    "stan": "stock",
    "transport netto": "freight",
    "rodzaj": "basis",
    "grupa": "group",
}
FIELDS = set(HEADERS.values()) | {"lead_days", "wp", "width_mm", "height_mm", "ac_w", "max_qty"}


def verified(path: Path, expected: str) -> bytes:
    if not path.is_file() or path.stat().st_size > MAX_FILE:
        raise ValueError("Check file size")
    with path.open("rb") as f:
        data = f.read(MAX_FILE + 1)
    if not data or len(data) > MAX_FILE or sha256(data).hexdigest() != expected:
        raise ValueError("Missing or changed source")
    return data


def cell(value):
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if value is None:
        return ""
    text = str(value).strip()
    if len(text) > 512 or text.startswith("=") or any(ord(c) < 32 for c in text):
        raise ValueError("Unsupported cell")
    return text


def sheet_rows(data, sheet):
    import defusedxml  # noqa: F401
    from openpyxl import load_workbook
    from openpyxl.xml import DEFUSEDXML

    if not DEFUSEDXML:
        raise ValueError("Safe XML reader required")
    with ZipFile(BytesIO(data)) as archive:
        files = archive.infolist()
        if (
            len(files) > 3000
            or sum(f.file_size for f in files) > 96_000_000
            or any(f.filename.lower().endswith("vbaproject.bin") for f in files)
        ):
            raise ValueError("Unsupported workbook")
    book = load_workbook(BytesIO(data), read_only=True, keep_links=False, data_only=False)
    try:
        if not sheet and len(book.sheetnames) != 1:
            raise ValueError("Specify a single sheet")
        tab = book[sheet or book.sheetnames[0]]
        if (tab.max_column or 0) > 64 or (tab.max_row or 0) > MAX_ROWS + 1:
            raise ValueError("Workbook limits")
        tab.reset_dimensions()
        for row in tab.iter_rows():
            if any("%" in (getattr(c, "number_format", "") or "") for c in row):
                raise ValueError("Use literal percentage points, not formatted fractions")
            if any(c.data_type in ("f", "e") for c in row):
                raise ValueError("Use literal values, no formula or error cells")
            yield [c.value for c in row]
    finally:
        book.close()


def pages(data):
    from pypdf import PdfReader

    reader = PdfReader(BytesIO(data))
    if reader.is_encrypted or not 1 <= len(reader.pages) <= 150:
        raise ValueError("Unsupported PDF")
    size = 0
    for page in reader.pages:
        text = page.extract_text()
        size += len(text)
        if not text.strip() or size > 4_000_000:
            raise ValueError("Expected bounded text PDF, review scans separately")
        yield text


def table(rows, locator):
    names = None
    emitted = 0
    for n, raw in enumerate(rows, 1):
        if n > MAX_ROWS + 1 or len(raw) > 64:
            raise ValueError("Table limits")
        values = list(map(cell, raw))
        if not any(values):
            continue
        if names is None:
            names = [HEADERS.get(key.lower(), key.lower()) for key in values]
            if len(set(names)) != len(names) or set(names) - FIELDS:
                raise ValueError("Unsupported or duplicate headers")
            continue
        if len(values) != len(names):
            raise ValueError("Unexpected column count")
        emitted += 1
        yield f"{locator}:{n}", {k: v for k, v in zip(names, values) if v}
    if not emitted:
        raise ValueError("No data")


def rows(data, suffix, sheet=None, separator=";"):
    if separator not in (";", ",", "\t", "|"):
        raise ValueError("Delimiter")
    if suffix == ".xlsx":
        yield from table(sheet_rows(data, sheet), sheet or "sheet")
    elif suffix == ".csv":
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1250")
        yield from table(
            csv.reader(StringIO(text, newline=""), delimiter=separator, strict=True), "row"
        )
    elif suffix == ".pdf":
        for i, text in enumerate(pages(data), 1):
            yield from table(
                csv.reader(text.splitlines(), delimiter=separator, strict=True), f"page{i}"
            )
    else:
        raise ValueError("Use CSV, XLSX or delimited PDF")


def evidence(data, sku, needles):
    if not needles:
        raise ValueError("Require explicit identifiers")

    def normalize(s):
        return re.sub(r"\s+", "", s.upper())

    texts = [normalize(t) for t in pages(data)]
    hits = {n: [i for i, t in enumerate(texts, 1) if normalize(n) in t] for n in needles}
    if not sku or not all(normalize(n) and page for n, page in hits.items()):
        raise ValueError("Unconfirmed datasheet reference")
    return hits
