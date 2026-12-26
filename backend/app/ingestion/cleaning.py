"""Text normalisation that keeps commands, codes and indentation intact."""

from __future__ import annotations

import re
import unicodedata

_INVISIBLE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff\u00ad]")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def clean_text(text: str) -> str:
    # NFC, not NFKC: compatibility folding would rewrite characters inside commands.
    text = unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u00a0", " ")
    # Invisible characters are a common way to hide injected instructions.
    text = _CONTROL.sub("", _INVISIBLE.sub("", text))
    text = re.sub(r"[ \t]+$", "", text, flags=re.MULTILINE)
    return re.sub(r"\n{3,}", "\n\n", text).strip("\n")


def clean_pdf_text(text: str) -> str:
    """PDF extraction also breaks words across lines; join those."""
    return clean_text(re.sub(r"([a-z])-\n([a-z])", r"\1\2", text))
