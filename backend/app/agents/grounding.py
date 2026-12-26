"""Citation and grounding steps shared by the baseline and the agent."""

from __future__ import annotations

from collections.abc import Sequence

from app.agents import claims as c
from app.agents.guard import neutralize
from app.agents.state import CitationData
from app.retrieval.types import RetrievedChunk

ATTACH_SUPPORT = 0.6  # lexical overlap needed to attach a citation the model forgot
OVERRULE_SUPPORT = 0.75  # overlap at which text evidence outweighs the model's judgement


def build_context(
    chunks: Sequence[RetrievedChunk], max_chars: int
) -> tuple[list[str], list[RetrievedChunk], int]:
    """Number the chunks and stop at the budget. Returns texts, chunks, removed sentences."""
    texts: list[str] = []
    used: list[RetrievedChunk] = []
    removed_total = 0
    remaining = max_chars
    for chunk in chunks:
        text, removed = neutralize(chunk.text)
        if len(text) > remaining:
            if used:
                continue  # a shorter chunk further down may still fit
            text = text[:remaining]
        texts.append(text)
        used.append(chunk)
        removed_total += removed
        remaining -= len(text)
    return texts, used, removed_total


def render_context(texts: Sequence[str], chunks: Sequence[RetrievedChunk]) -> str:
    blocks = []
    for number, (text, chunk) in enumerate(zip(texts, chunks, strict=True), start=1):
        place = [chunk.document_name]
        if chunk.section:
            place.append(chunk.section)
        if chunk.page:
            place.append(f"page {chunk.page}")
        title, _ = neutralize(" | ".join(place).replace('"', "'").replace("\n", " "))
        blocks.append(f'<source id="{number}" title="{title}">\n{text}\n</source>')
    return "\n\n".join(blocks)


def repair_citations(answer: str, texts: Sequence[str]) -> tuple[str, list[int], int]:
    """Remove markers without a source and cite claims whose words clearly match one source."""
    answer, unknown = c.remove_unknown_markers(answer, range(1, len(texts) + 1))
    claims = c.split_claims(answer)
    additions: dict[int, int] = {}
    for claim in claims:
        if claim.markers:
            continue
        score, source = max(
            ((c.lexical_support(claim.text, text), -i) for i, text in enumerate(texts, 1)),
            default=(0.0, 0),
        )
        if score >= ATTACH_SUPPORT:
            additions[claim.index] = -source
    return c.attach_markers(answer, additions, claims), unknown, len(additions)


def finalize_citations(
    answer: str, chunks: Sequence[RetrievedChunk], texts: Sequence[str]
) -> tuple[str, list[CitationData]]:
    """Renumber markers in reading order and attach the supporting excerpt of each source."""
    order: list[int] = []
    for marker in c.markers_in(answer):
        if 1 <= marker <= len(chunks) and marker not in order:
            order.append(marker)
    renumber = {old: new for new, old in enumerate(order, start=1)}
    answer, _ = c.remove_unknown_markers(answer, renumber)
    claims = c.split_claims(answer)
    answer = c.MARKER.sub(lambda m: f"[{renumber[int(m[1])]}]", answer)
    citations = []
    for old, new in renumber.items():
        chunk = chunks[old - 1]
        citing = [claim.text for claim in claims if old in claim.markers]
        citations.append(
            CitationData(
                marker=new,
                document_id=chunk.document_id,
                document_name=chunk.document_name,
                chunk_id=chunk.id,
                page=chunk.page,
                section=chunk.section,
                excerpt=c.best_excerpt(texts[old - 1], citing),
            )
        )
    return answer, citations


def is_abstention(answer: str) -> bool:
    return c.INSUFFICIENT.replace("_", "") in answer.upper().replace("_", "").replace(" ", "")
