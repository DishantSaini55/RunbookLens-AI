"""Deterministic work on answers: citation markers, claims and lexical support."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from app.retrieval.bm25_index import tokenize

INSUFFICIENT = "INSUFFICIENT_EVIDENCE"

_GROUP = re.compile(
    r"\[\s*(?:sources?|src)?\s*#?(\d{1,3}(?:\s*(?:,|;|and|&)\s*(?:sources?\s*)?#?\d{1,3})*)\s*\]",
    re.IGNORECASE,
)
MARKER = re.compile(r"\[(\d{1,3})\]")
_LEADING = re.compile(
    r"^(?P<item>\s*(?:(?:[-*+]|\d{1,2}[.)])\s+)?)(?P<marks>(?:\[\d{1,3}\]\s*)+)(?=[A-Z`*])"
)
_FENCE = re.compile(r"^\s*(?:```|~~~)")
_BULLET = re.compile(r"^\s*(?:[-*+]|\d{1,2}[.)])\s+")
# A sentence end, any markers that follow it, then the start of the next sentence.
_SENTENCE = re.compile(r"[.!?](?:\s*\[\d{1,3}\])*(\s+)(?=[A-Z`*\"'(])")
_ABBREVIATION = re.compile(r"(?:\b(?:e\.g|i\.e|etc|vs|approx|no)|\b\d)$", re.IGNORECASE)
_LIST_NUMBER = re.compile(r"^[ \t]*\d{1,2}[.)][ \t]+", re.MULTILINE)
_CODE = re.compile(r"`([^`\n]+)`")
_NUMBER_WORDS = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
]
_NUMBER = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)*(?![\w]*\])")


@dataclass(frozen=True, slots=True)
class Claim:
    index: int
    text: str  # without markers
    markers: tuple[int, ...]
    start: int
    end: int


def normalize_markers(answer: str) -> str:
    """Turn ``[1, 2]`` and ``[Source 3]`` into ``[1][2]`` and ``[3]``.

    A marker in front of a sentence moves behind the sentence, where it belongs.
    """
    answer = _GROUP.sub(
        lambda match: "".join(f"[{int(n)}]" for n in re.findall(r"\d+", match[1])), answer
    )
    lines = []
    for line in answer.split("\n"):
        leading = _LEADING.match(line)
        if leading:
            rest = leading["item"] + line[leading.end() :]
            claims = split_claims(rest)
            if claims and not claims[0].markers:
                rest = attach_markers(rest, {1: markers_in(leading["marks"])[0]}, claims)
            line = rest
        lines.append(line)
    return "\n".join(lines)


def markers_in(text: str) -> list[int]:
    return [int(value) for value in MARKER.findall(text)]


def strip_markers(text: str) -> str:
    return re.sub(r"\s*\[\d{1,3}\]", "", text)


def remove_unknown_markers(answer: str, valid: Iterable[int]) -> tuple[str, list[int]]:
    known = set(valid)
    unknown = sorted({marker for marker in markers_in(answer) if marker not in known})
    cleaned = MARKER.sub(lambda m: m[0] if int(m[1]) in known else "", answer)
    return re.sub(r"[ \t]+([.,;:])", r"\1", cleaned), unknown


def split_claims(answer: str) -> list[Claim]:
    """Split into sentences and list items. Headings, lead-ins and code blocks are no claims.

    A marker after the final full stop belongs to the sentence before it.
    """
    claims: list[Claim] = []
    offset = 0
    fenced = False
    for line in answer.split("\n"):
        line_start, offset = offset, offset + len(line) + 1
        if _FENCE.match(line):
            fenced = not fenced
            continue
        if fenced or not line.strip() or line.lstrip().startswith("#"):
            continue
        bullet = _BULLET.match(line)
        position = bullet.end() if bullet else len(line) - len(line.lstrip())
        ends = [
            match.start(1)
            for match in _SENTENCE.finditer(line)
            if match.start() > position and not _ABBREVIATION.search(line[: match.start()])
        ]
        for end in [*ends, len(line)]:
            raw = line[position:end]
            text = strip_markers(raw).strip()
            words = re.findall(r"\w+", text)
            lead_in = text.rstrip("* ").endswith(":")
            label = re.fullmatch(r"\*\*[^*]+\*\*:?", text) is not None
            enough = len(words) >= 2 or any(word[0].isdigit() for word in words)
            if enough and not lead_in and not label:
                claims.append(
                    Claim(
                        index=len(claims) + 1,
                        text=text,
                        markers=tuple(dict.fromkeys(markers_in(raw))),
                        start=line_start + position,
                        end=line_start + end,
                    )
                )
            position = end
    return claims


def lexical_support(claim: str, source: str) -> float:
    """Share of the claim's distinct content words that also occur in the source."""
    words = set(tokenize(strip_markers(claim)))
    return len(words & set(tokenize(source))) / len(words) if words else 0.0


def invented_specifics(claim: str, sources: Sequence[str]) -> list[str]:
    """Numbers and inline code that no source contains.

    In a runbook a wrong number or command is the most harmful kind of error, and it can be
    found without asking a model. The numbering of a list is not a statement.
    """
    claim = _LIST_NUMBER.sub("", claim)
    corpus = re.sub(r"\s+", " ", "\n".join(sources)).lower()
    corpus += " " + " ".join(
        str(value) for value, word in enumerate(_NUMBER_WORDS) if re.search(rf"\b{word}\b", corpus)
    )
    missing = []
    for code in _CODE.findall(claim):
        if re.sub(r"\s+", " ", code.strip()).lower() not in corpus:
            missing.append(code)
    without_code = _CODE.sub(" ", strip_markers(claim))
    for number in _NUMBER.findall(without_code):
        value = number.rstrip(".,")
        if not re.search(rf"(?<![\d.]){re.escape(value)}(?!\d)", corpus):
            missing.append(value)
    return missing


def attach_markers(answer: str, additions: dict[int, int], claims: Sequence[Claim]) -> str:
    """Add ``[source]`` to claims, from the end so earlier offsets stay valid."""
    for claim in sorted(claims, key=lambda c: -c.start):
        if claim.index in additions:
            body = answer[claim.start : claim.end]
            stripped = body.rstrip()
            stop = stripped[-1] if stripped and stripped[-1] in ".!?" else ""
            core = stripped[: -1 if stop else None]
            marked = f"{core} [{additions[claim.index]}]{stop}"
            answer = answer[: claim.start] + marked + answer[claim.end :]
    return answer


def drop_claims(answer: str, indexes: Iterable[int], claims: Sequence[Claim]) -> str:
    unwanted = set(indexes)
    for claim in sorted(claims, key=lambda c: -c.start):
        if claim.index in unwanted:
            answer = answer[: claim.start] + answer[claim.end :]
    # Also drop what a removed claim leaves behind: a bare bullet or bare markers.
    empty_item = re.compile(r"\s*(?:(?:[-*+]|\d{1,2}[.)])\s*(?:\[\d+\]\s*)*|(?:\[\d+\]\s*)+)")
    lines = [line for line in answer.split("\n") if not empty_item.fullmatch(line)]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def best_excerpt(source: str, claims: Sequence[str], *, limit: int = 420) -> str:
    """The passage of the source that shares most words with the claims that cite it."""
    if len(source) <= limit:
        return source.strip()
    wanted = set(tokenize(" ".join(claims)))
    pieces = [m.span() for m in re.finditer(r"[^\n]+", source)]
    best_score, best_span = -1.0, (0, limit)
    for i, (start, _) in enumerate(pieces):
        end = start
        for _, piece_end in pieces[i:]:
            if piece_end - start > limit and end > start:
                break
            end = min(piece_end, start + limit)
        score = len(wanted & set(tokenize(source[start:end])))
        if score > best_score:
            best_score, best_span = score, (start, end)
    start, end = best_span
    prefix = "… " if source[:start].strip() else ""
    suffix = " …" if source[end:].strip() else ""
    return f"{prefix}{source[start:end].strip()}{suffix}"
