"""Upload validation: name, size, type and archive safety. Content decides, not just names."""

from __future__ import annotations

import io
import re
import unicodedata
import zipfile
from pathlib import PurePosixPath

from app.core.errors import CorruptDocumentError, FileTooLargeError, UnsupportedFileError

SUPPORTED_TYPES: dict[str, str] = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".txt": "txt",
    ".md": "md",
    ".markdown": "md",
    ".csv": "csv",
    ".xlsx": "xlsx",
}
_ZIP_MEMBER = {"docx": "word/document.xml", "xlsx": "xl/workbook.xml"}


def sanitize_filename(raw: str | None) -> str:
    """Reduce a client-supplied name to a safe display name.

    The result is only ever shown to people. Files are stored under generated names, so a
    traversal attempt cannot reach the file system even if this function had a bug.
    """
    name = unicodedata.normalize("NFC", raw or "").replace("\\", "/")
    name = PurePosixPath(name).name
    name = re.sub(r'[\x00-\x1f\x7f<>:"|?*]', "", name).strip(" .")
    if not name:
        raise UnsupportedFileError("The file has no usable name.")
    if len(name) > 200:
        stem, dot, extension = name.rpartition(".")
        name = f"{stem[: 199 - len(extension)]}{dot}{extension}"
    return name


def detect_type(filename: str) -> str:
    extension = PurePosixPath(filename.lower()).suffix
    if extension not in SUPPORTED_TYPES:
        supported = ", ".join(sorted({f".{kind}" for kind in SUPPORTED_TYPES.values()}))
        raise UnsupportedFileError(
            f"'{extension or filename}' files are not supported. Supported types: {supported}."
        )
    return SUPPORTED_TYPES[extension]


def validate_content(
    data: bytes, file_type: str, *, max_bytes: int, max_uncompressed_bytes: int
) -> None:
    if not data:
        raise CorruptDocumentError("The file is empty.")
    if len(data) > max_bytes:
        raise FileTooLargeError(f"The file is larger than the {max_bytes // 1024**2} MB limit.")
    if file_type == "pdf":
        if b"%PDF-" not in data[:1024]:
            raise CorruptDocumentError("The file is named .pdf but is not a PDF document.")
    elif file_type in _ZIP_MEMBER:
        _validate_office_archive(data, file_type, max_uncompressed_bytes)
    elif b"\x00" in data and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise CorruptDocumentError("The file contains binary data and is not a text document.")


def _validate_office_archive(data: bytes, file_type: str, max_uncompressed_bytes: int) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            members = archive.infolist()
    except (zipfile.BadZipFile, ValueError, OSError) as error:
        raise CorruptDocumentError(f"The file is not a valid .{file_type} document.") from error
    if _ZIP_MEMBER[file_type] not in {member.filename for member in members}:
        raise CorruptDocumentError(f"The file is not a valid .{file_type} document.")
    if len(members) > 10_000 or sum(m.file_size for m in members) > max_uncompressed_bytes:
        raise FileTooLargeError("The document expands to more data than is allowed.")
