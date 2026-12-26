from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class Segment:
    """A run of text that shares one page and one section heading."""

    text: str
    page: int | None = None
    section: str | None = None


@dataclass(slots=True)
class ParsedDocument:
    segments: list[Segment] = field(default_factory=list)
    page_count: int | None = None


@dataclass(frozen=True, slots=True)
class ChunkRecord:
    id: str
    document_id: str
    ordinal: int
    text: str
    page: int | None
    section: str | None
