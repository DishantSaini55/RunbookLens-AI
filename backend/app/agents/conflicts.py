"""Exact rules for sources that disagree, used where a wrong step would do damage."""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date

from app.retrieval.types import RetrievedChunk

_YEAR = re.compile(r"(?<![\d])(20\d{2})(?!\d)")
_VERSION = re.compile(r"(?<![a-z\d])v(\d+(?:[._]\d+)*)(?![a-z\d])", re.IGNORECASE)
# Reports of single events. A newer one does not replace an older one.
_EVENT = {"inc", "incident", "incidents", "postmortem", "report", "minutes", "log", "outage"}
_FORBIDDEN = re.compile(
    r"\b(?:do not|don't|never|must not)\s+(?:run|use|execute|issue)\s+(?:the\s+)?`([^`\n]+)`"
    r"([^.\n]*)",
    re.IGNORECASE,
)
_CONDITION = re.compile(r"\b(?:until|unless|before|without|while|when|if|during)\b", re.IGNORECASE)
_NEGATION = re.compile(r"\b(?:not|never|don't|avoid|instead of)\b", re.IGNORECASE)


_PAST = re.compile(r"\b(?:was|were|had|did)\b", re.IGNORECASE)


def retells_event(step: str, name: str) -> bool:
    """A sentence such as "Traffic was limited", taken from the report of a past incident.

    It says what happened then. It is no instruction for now.
    """
    words = set(re.findall(r"[a-z]+", name.lower()))
    return bool(_EVENT & words) and _PAST.search(step) is not None


def _version(name: str) -> tuple[str, tuple[int, ...]] | None:
    """The name without its version, and the version. None when the name shows no version."""
    stem = name.rsplit(".", 1)[0]
    years = [int(y) for y in _YEAR.findall(stem) if int(y) <= date.today().year + 1]
    if len(years) == 1:
        version, rest = (years[0],), _YEAR.sub(" ", stem)
    elif match := _VERSION.search(stem):
        version = tuple(int(part) for part in re.split(r"[._]", match[1]))
        rest = stem[: match.start()] + " " + stem[match.end() :]
    else:
        return None
    words = re.findall(r"[a-z]+|\d+", rest.lower())
    if len(words) < 2 or _EVENT & set(words):
        return None
    return " ".join(words), version


def drop_older_versions(chunks: Sequence[RetrievedChunk]) -> tuple[list[RetrievedChunk], list[str]]:
    """Leave out a document when a newer version of it, judged by the name, is present too."""
    newest: dict[str, tuple[int, ...]] = {}
    versions = {chunk.document_name: _version(chunk.document_name) for chunk in chunks}
    for found in versions.values():
        if found:
            newest[found[0]] = max(newest.get(found[0], ()), found[1])
    old = {name for name, found in versions.items() if found and found[1] < newest[found[0]]}
    return [chunk for chunk in chunks if chunk.document_name not in old], sorted(old)


def forbidden_command(step: str, texts: Sequence[str]) -> str | None:
    """A command that the step recommends although a source says never to run it."""
    if _NEGATION.search(step):
        return None
    for text in texts:
        for match in _FORBIDDEN.finditer(text):
            command = match[1].strip()
            if _CONDITION.search(match[2]):
                continue
            if re.search(rf"(?<!\w){re.escape(command)}(?!\w)", step, re.IGNORECASE):
                return command
    return None
