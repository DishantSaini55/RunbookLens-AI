"""Citation and grounding steps shared by the baseline and the agent."""

from __future__ import annotations

from collections.abc import Sequence

from app.agents import claims as c
from app.agents import prompts
from app.agents.guard import neutralize
from app.agents.state import CitationData, ClaimVerdict
from app.llm.provider import LLMClient
from app.retrieval.types import RetrievedChunk

ATTACH_SUPPORT = 0.6  # lexical overlap needed to attach a citation the model forgot
QUOTE_SUPPORT = 0.8  # share of a quote's words that must occur in one source
OVERRULE_SUPPORT = 0.6  # overlap at which text evidence outweighs the model's judgement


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


def source_title(chunk: RetrievedChunk) -> str:
    place = [chunk.document_name]
    if chunk.section:
        place.append(chunk.section)
    if chunk.page:
        place.append(f"page {chunk.page}")
    return neutralize(" | ".join(place).replace('"', "'").replace("\n", " "))[0]


def render_context(texts: Sequence[str], chunks: Sequence[RetrievedChunk]) -> str:
    return "\n\n".join(
        f'<source id="{number}" title="{source_title(chunk)}">\n{text}\n</source>'
        for number, (text, chunk) in enumerate(zip(texts, chunks, strict=True), start=1)
    )


def titled_sources(texts: Sequence[str], chunks: Sequence[RetrievedChunk]) -> list[str]:
    """What the model saw of each source. Titles hold facts too, such as an incident number."""
    return [f"{source_title(c)}\n{text}" for text, c in zip(texts, chunks, strict=True)]


def confirm_claim(claim: str, sources: Sequence[str], llm: LLMClient) -> bool:
    """Ask about one claim alone. Small models judge this far better than a list of claims."""
    text, _ = c.remove_unknown_markers("\n\n".join(sources), ())
    verdict = llm.structured(
        [
            ("system", prompts.CLAIM_CHECK),
            ("human", f"<source>\n{text}\n</source>\n\nClaim: {claim}"),
        ],
        ClaimVerdict,
    )
    return verdict.verdict == "supported"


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
