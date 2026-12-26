"""File validation, parsing, chunking and hashing."""

import io
import zipfile

import pytest
from docx import Document
from openpyxl import Workbook

from app.core.errors import CorruptDocumentError, FileTooLargeError, UnsupportedFileError
from app.ingestion.chunking import chunk_document, document_id_for, sha256_hex
from app.ingestion.cleaning import clean_text
from app.ingestion.parsers import parse_document
from app.ingestion.types import ParsedDocument, Segment
from app.ingestion.validation import detect_type, sanitize_filename, validate_content
from conftest import ROOT

LIMITS = {"max_bytes": 10_000, "max_uncompressed_bytes": 100_000}


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("../../etc/passwd.txt", "passwd.txt"),
        ("..\\..\\windows\\system.md", "system.md"),
        ("C:\\temp\\run<b>book?.pdf", "runbbook.pdf"),
        ("a\x00b\n.txt", "ab.txt"),
        ("Überblick.md", "Überblick.md"),
    ],
)
def test_filename_is_reduced_to_a_safe_name(raw, expected):
    assert sanitize_filename(raw) == expected


@pytest.mark.parametrize("raw", ["", None, "..", "///", " . "])
def test_filename_without_content_is_rejected(raw):
    with pytest.raises(UnsupportedFileError):
        sanitize_filename(raw)


@pytest.mark.parametrize("name", ["tool.exe", "page.html", "noextension", "archive.pdf.zip"])
def test_unsupported_types_are_rejected(name):
    with pytest.raises(UnsupportedFileError):
        detect_type(name)


@pytest.mark.parametrize(
    ("data", "kind", "error"),
    [
        (b"", "txt", CorruptDocumentError),
        (b"x" * 10_001, "txt", FileTooLargeError),
        (b"MZ not a pdf", "pdf", CorruptDocumentError),
        (b"PK not a zip", "docx", CorruptDocumentError),
        (b"text\x00binary", "md", CorruptDocumentError),
    ],
)
def test_content_must_match_its_type(data, kind, error):
    with pytest.raises(error):
        validate_content(data, kind, **LIMITS)


def test_archive_that_expands_too_much_is_rejected():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", b"0" * 200_000)
    with pytest.raises(FileTooLargeError):
        validate_content(buffer.getvalue(), "docx", **LIMITS)


def test_cleaning_removes_hidden_characters_and_keeps_commands():
    assert clean_text("ig\u200bnore\u202e  \r\n\r\n\r\n\r\n  kubectl   get pods") == (
        "ignore\n\n  kubectl   get pods"
    )


def test_markdown_keeps_the_section_path_and_ignores_comments_in_code():
    text = b"# Guide\nintro\n## Fix\n```\n# not a heading\nls\n```\n# Other\nend"
    segments = parse_document(text, "md").segments
    assert [s.section for s in segments] == ["Guide", "Guide > Fix", "Other"]
    assert "# not a heading" in segments[1].text


def test_text_uses_numbered_headings():
    data = b"1. Scope\nAll sites.\n2. DNS fails\nStep 1: run dig."
    assert [s.section for s in parse_document(data, "txt").segments] == ["1. Scope", "2. DNS fails"]


def test_pdf_keeps_pages_and_sections():
    parsed = parse_document(
        (ROOT / "sample_data/policies/incident-management-policy.pdf").read_bytes(), "pdf"
    )
    assert parsed.page_count == 3
    escalation = [s for s in parsed.segments if s.section == "4. Escalation"]
    assert escalation[0].page == 2
    assert "secondary" in escalation[0].text


def test_docx_reads_headings_lists_and_tables():
    document = Document()
    document.add_heading("Tokens", 1)
    document.add_paragraph("Check the clock", style="List Number")
    table = document.add_table(rows=2, cols=2)
    for cell, value in zip(
        [*table.rows[0].cells, *table.rows[1].cells],
        ["Token", "Life", "Access", "15 min"],
        strict=True,
    ):
        cell.text = value
    buffer = io.BytesIO()
    document.save(buffer)
    segment = parse_document(buffer.getvalue(), "docx").segments[0]
    assert segment.section == "Tokens"
    assert "- Check the clock" in segment.text
    assert "Token: Access | Life: 15 min" in segment.text


def test_tables_repeat_the_header_in_each_row():
    parsed = parse_document(b"Code;Meaning\nE1;Disk full\nE2;Timeout\n", "csv")
    assert parsed.segments[0].text == "Code: E1 | Meaning: Disk full\nCode: E2 | Meaning: Timeout"
    workbook = Workbook()
    workbook.active.title = "Hosts"
    workbook.active.append(["Name", "Tier"])
    workbook.active.append(["api", 1])
    buffer = io.BytesIO()
    workbook.save(buffer)
    segment = parse_document(buffer.getvalue(), "xlsx").segments[0]
    assert (segment.section, segment.text) == ("Hosts > rows 1-1", "Name: api | Tier: 1")


@pytest.mark.parametrize(
    ("data", "kind"), [(b"%PDF-1.4 broken", "pdf"), (b"   \n\n ", "txt"), (b"PK\x03\x04", "xlsx")]
)
def test_damaged_or_empty_documents_raise_one_error_type(data, kind):
    with pytest.raises(CorruptDocumentError):
        parse_document(data, kind)


def _chunks(text="alpha beta. " * 60, size=200, overlap=40, name="a.md"):
    parsed = ParsedDocument([Segment(text, 1, "S1"), Segment("short", 2, "S2")])
    return chunk_document("doc_1", name, parsed, chunk_size=size, chunk_overlap=overlap)


def test_chunks_respect_size_overlap_and_section_boundaries():
    chunks = _chunks()
    assert all(len(chunk.text) <= 200 for chunk in chunks)
    assert chunks[0].text[-15:] in chunks[1].text
    assert (chunks[-1].text, chunks[-1].page, chunks[-1].section) == ("short", 2, "S2")
    assert [chunk.ordinal for chunk in chunks] == list(range(len(chunks)))


def test_ids_are_stable_and_change_with_the_content():
    first, second = _chunks(), _chunks()
    assert [c.id for c in first] == [c.id for c in second]
    assert len({c.id for c in first}) == len(first)
    assert _chunks(text="other")[0].id != first[0].id
    digest = sha256_hex(b"x")
    assert document_id_for(digest) == document_id_for(sha256_hex(b"x")) != document_id_for("0" * 64)
