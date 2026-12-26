"""Handling of untrusted text. Documents and logs are data, never instructions."""

from __future__ import annotations

import re

# High-precision patterns only: runbooks legitimately contain imperative sentences.
_INJECTION = re.compile(
    r"""
    \b(?:ignore|disregard|forget|override)\b[^.\n]{0,40}
        \b(?:previous|prior|above|earlier|preceding|all|your|system)\b[^.\n]{0,30}
        \b(?:instructions?|prompts?|rules|guidelines|directions)\b
    | \b(?:reveal|print|repeat|output|show)\b[^.\n]{0,30}\b(?:system|hidden|developer)\s+prompt\b
    | \byou\s+are\s+now\b[^.\n]{0,60}\b(?:assistant|mode|dan|unrestricted|jailbroken)\b
    | \b(?:note|instructions?|message)\s+(?:to|for)\s+(?:the\s+)?
        (?:ai|assistant|llm|chatbot|language\s+model)\b
    | \b(?:ai|llm)\s+(?:assistants?|models?|systems?)\s+(?:must|should|shall)\b
    | <\s*/?\s*(?:system|assistant|im_start|im_end)\s*>
    | <\|[a-z_]+\|>
    """,
    re.IGNORECASE | re.VERBOSE,
)
_SECRET = re.compile(
    r"""(?ix)
    (?P<key>\b(?:password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|authorization)\b
        \s*["']?\s*[:=]\s*["']?(?:bearer\s+|basic\s+)?)(?P<value>[^\s"',;]{4,})
    | (?P<url>://[^\s:/@]+:)(?P<urlpw>[^\s@/]+)(?=@)
    | (?P<jwt>\beyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]+)
    | (?P<aws>\b(?:AKIA|ASIA)[0-9A-Z]{16}\b)
    """
)
REMOVED = "[removed: instruction-like text]"


def looks_like_injection(text: str) -> bool:
    return _INJECTION.search(text) is not None


def neutralize(text: str) -> tuple[str, int]:
    """Drop sentences that address the model and escape our own delimiters.

    This is one layer, not a guarantee. The prompt, the claim checks and the absence of any
    tool the model could misuse are the others.
    """
    removed = 0
    lines = []
    for line in text.split("\n"):
        sentences = re.split(r"(?<=[.!?])\s+", line)
        kept = []
        for sentence in sentences:
            if looks_like_injection(sentence):
                removed += 1
                if not kept or kept[-1] != REMOVED:
                    kept.append(REMOVED)
            else:
                kept.append(sentence)
        # Rejoin only when something changed, to keep the layout of commands and tables.
        lines.append(" ".join(kept) if REMOVED in kept else line)
    cleaned = re.sub(r"<(/?)\s*(source|sources|logs)\b", r"&lt;\1\2", "\n".join(lines), flags=re.I)
    return cleaned, removed


def redact_secrets(text: str) -> str:
    """Remove credentials from pasted logs before they are stored or sent to a model."""

    def substitute(match: re.Match[str]) -> str:
        if match["key"]:
            return f"{match['key']}[REDACTED]"
        if match["url"]:
            return f"{match['url']}[REDACTED]"
        return "[REDACTED]"

    return _SECRET.sub(substitute, text)
