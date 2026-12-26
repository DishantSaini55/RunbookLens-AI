"""One parser per file type. Each returns segments that keep their page and section."""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Callable, Iterable

from docx import Document as open_docx
from docx.table import Table
from docx.text.paragraph import Paragraph
from openpyxl import load_workbook
from pypdf import PdfReader

from app.core.errors import AppError, CorruptDocumentError, FileTooLargeError
from app.ingestion.cleaning import clean_pdf_text, clean_text
from app.ingestion.types import ParsedDocument, Segment

ROWS_PER_SEGMENT = 20
_NUMBERED_HEADING = re.compile(r"^\d{1,2}(?:\.\d{1,2}){0,3}\.?\s+[A-Z][^.!?:;]{2,80}$")
_MD_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*$")
_FENCE = re.compile(r"^\s*(```|~~~)")


def parse_document(data: bytes, file_type: str, *, max_pages: int = 2000) -> ParsedDocument:
    try:
        parsed = _parse_pdf(data, max_pages) if file_type == "pdf" else _PARSERS[file_type](data)
    except AppError:
        raise
    except Exception as error:  # parser libraries raise many unrelated types on bad input
        raise CorruptDocumentError(
            f"The .{file_type} file could not be read. It may be damaged."
        ) from error
    parsed.segments = [segment for segment in parsed.segments if segment.text.strip()]
    if not parsed.segments:
        hint = " It may be a scan, which needs OCR first." if file_type == "pdf" else ""
        raise CorruptDocumentError(f"No readable text was found in the document.{hint}")
    return parsed


def _parse_pdf(data: bytes, max_pages: int) -> ParsedDocument:
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted and not reader.decrypt(""):
        raise CorruptDocumentError("The PDF is password protected.")
    if len(reader.pages) > max_pages:
        raise FileTooLargeError(f"The PDF has more than {max_pages} pages.")
    segments: list[Segment] = []
    section: str | None = None
    for number, page in enumerate(reader.pages, start=1):
        buffer: list[str] = []
        for line in clean_pdf_text(page.extract_text() or "").split("\n"):
            if _NUMBERED_HEADING.match(line.strip()):
                segments.append(Segment("\n".join(buffer), number, section))
                buffer, section = [], line.strip()
            else:
                buffer.append(line)
        segments.append(Segment("\n".join(buffer), number, section))
    return ParsedDocument(segments, page_count=len(reader.pages))


def _parse_docx(data: bytes) -> ParsedDocument:
    document = open_docx(io.BytesIO(data))
    segments: list[Segment] = []
    path: list[tuple[int, str]] = []
    buffer: list[str] = []

    def flush() -> None:
        segments.append(Segment(clean_text("\n".join(buffer)), None, _section(path)))
        buffer.clear()

    for block in document.iter_inner_content():
        if isinstance(block, Table):
            rows = [[cell.text.strip() for cell in row.cells] for row in block.rows]
            if rows:
                buffer.append(_rows_to_text(rows[0], rows[1:]))
        elif isinstance(block, Paragraph):
            style = (block.style.name or "") if block.style else ""
            heading = re.match(r"Heading (\d)", style)
            if (heading or style == "Title") and block.text.strip():
                flush()
                _push(path, int(heading[1]) if heading else 0, block.text.strip())
            else:
                prefix = "- " if style.startswith("List") else ""
                buffer.append(prefix + block.text)
    flush()
    return ParsedDocument(segments)


def _parse_markdown(data: bytes) -> ParsedDocument:
    segments: list[Segment] = []
    path: list[tuple[int, str]] = []
    buffer: list[str] = []
    fenced = False
    for line in clean_text(_decode(data)).split("\n"):
        if _FENCE.match(line):
            fenced = not fenced
        heading = None if fenced else _MD_HEADING.match(line)
        if heading:
            segments.append(Segment("\n".join(buffer).strip("\n"), None, _section(path)))
            buffer = []
            _push(path, len(heading[1]), heading[2])
        else:
            buffer.append(line)
    segments.append(Segment("\n".join(buffer).strip("\n"), None, _section(path)))
    return ParsedDocument(segments)


def _parse_text(data: bytes) -> ParsedDocument:
    segments: list[Segment] = []
    section: str | None = None
    buffer: list[str] = []
    for line in clean_text(_decode(data)).split("\n"):
        if _NUMBERED_HEADING.match(line.strip()):
            segments.append(Segment("\n".join(buffer).strip("\n"), None, section))
            buffer, section = [], line.strip()
        else:
            buffer.append(line)
    segments.append(Segment("\n".join(buffer).strip("\n"), None, section))
    return ParsedDocument(segments)


def _parse_csv(data: bytes) -> ParsedDocument:
    text = _decode(data)
    try:
        dialect: type[csv.Dialect] | csv.Dialect = csv.Sniffer().sniff(text[:4096], ",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = [row for row in csv.reader(io.StringIO(text), dialect) if any(c.strip() for c in row)]
    return ParsedDocument(_table_segments(rows, None))


def _parse_xlsx(data: bytes) -> ParsedDocument:
    workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    segments: list[Segment] = []
    try:
        for sheet in workbook.worksheets:
            rows = [
                ["" if value is None else str(value) for value in row]
                for row in sheet.iter_rows(values_only=True)
            ]
            rows = [row for row in rows if any(cell.strip() for cell in row)]
            segments.extend(_table_segments(rows, sheet.title))
    finally:
        workbook.close()
    return ParsedDocument(segments)


def _table_segments(rows: list[list[str]], sheet: str | None) -> list[Segment]:
    """Repeat the header with every row so that a chunk is readable on its own."""
    if not rows:
        return []
    header, body = rows[0], rows[1:]
    if not body:
        return [Segment(clean_text(" | ".join(header)), None, sheet)]
    segments = []
    for start in range(0, len(body), ROWS_PER_SEGMENT):
        block = body[start : start + ROWS_PER_SEGMENT]
        label = f"rows {start + 1}-{start + len(block)}"
        segments.append(
            Segment(
                clean_text(_rows_to_text(header, block)),
                None,
                f"{sheet} > {label}" if sheet else label,
            )
        )
    return segments


def _rows_to_text(header: list[str], rows: Iterable[list[str]]) -> str:
    lines = []
    for row in rows:
        cells = [
            f"{(header[i].strip() if i < len(header) else '') or f'column {i + 1}'}: {cell.strip()}"
            for i, cell in enumerate(row)
            if cell.strip()
        ]
        lines.append(" | ".join(cells))
    return "\n".join(lines) or " | ".join(header)


def _decode(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def _push(path: list[tuple[int, str]], level: int, title: str) -> None:
    while path and path[-1][0] >= level:
        path.pop()
    path.append((level, title))


def _section(path: list[tuple[int, str]]) -> str | None:
    return " > ".join(title for _, title in path)[:500] or None


_PARSERS: dict[str, Callable[[bytes], ParsedDocument]] = {
    "docx": _parse_docx,
    "md": _parse_markdown,
    "txt": _parse_text,
    "csv": _parse_csv,
    "xlsx": _parse_xlsx,
}
