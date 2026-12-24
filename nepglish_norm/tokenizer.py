"""Script-aware tokenizer for mixed NepGlish text.

Stage 3 of the normalization pipeline. Produces tokens with exact source
offsets so the orchestrator can rebuild the sentence while preserving original
whitespace and punctuation.

Decisions (DECISIONS.md D10): mixed digit+Latin runs are split into ``digit``
and ``latin`` tokens; URLs and e-mail addresses are single ``other`` tokens;
the ``"mixed"`` script label is reserved and never emitted.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

Script = Literal["devanagari", "latin", "digit", "punct", "mixed", "other"]
"""Script/category label assigned to a token.

``"mixed"`` is reserved for API completeness; the tokenizer splits mixed
digit+word runs into ``"digit"`` and ``"latin"`` tokens instead of emitting it.
"""

ZWNJ = "\u200c"
ZWJ = "\u200d"
APOSTROPHES = frozenset({"'", "\u2019"})

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_URL_RE = re.compile(r"(?:https?://|www\.)[^\s<>\"']+", re.IGNORECASE)
_URL_TRAILING_PUNCTUATION = ".,;:!?)]}"


@dataclass(frozen=True)
class Token:
    """A single token with its script class and source offsets.

    Attributes:
        text: Exact token text as it appears in the input.
        script: Script/category of the token.
        start: Inclusive start character offset in the input string.
        end: Exclusive end character offset in the input string.
    """

    text: str
    script: Script
    start: int
    end: int


def _is_latin_letter(ch: str) -> bool:
    """Return True for Latin script letters (ASCII or extended)."""
    if not ch.isalpha():
        return False
    if ch.isascii():
        return True
    return "LATIN" in unicodedata.name(ch, "")


def _classify(ch: str) -> Script | None:
    """Classify one character; return None for whitespace."""
    category = unicodedata.category(ch)
    if category == "Zs" or ch.isspace():
        return None
    if category == "Nd":
        return "digit"
    if "\u0900" <= ch <= "\u097f":
        if category.startswith("L") or category in {"Mn", "Mc"}:
            return "devanagari"
        if category.startswith("P"):
            return "punct"
        return "other"
    if _is_latin_letter(ch):
        return "latin"
    if category.startswith("P"):
        return "punct"
    return "other"


def _make_token(text: str, kind: Script, start: int, end: int) -> Token:
    """Build a Token from an already-classified span."""
    return Token(text=text[start:end], script=kind, start=start, end=end)


def tokenize(text: str) -> list[Token]:
    """Split ``text`` into script-tagged tokens with preserved offsets.

    Devanagari runs (letters, matras, virama, and internal ZWNJ/ZWJ) stay
    together; Latin words stay together, including internal straight or curly
    apostrophes between Latin letters (``don't``, ``don’t``); Latin runs
    without Latin letters on both sides of an apostrophe split (``'pani'`` is
    punct + latin + punct); Arabic and Devanagari digits are ``"digit"``
    tokens; mixed digit+word runs such as ``"5000ko"`` are split into a digit
    token and a Latin token; emoji, symbols, URLs, and e-mail addresses are
    ``"other"``; remaining punctuation is ``"punct"``. Tokens are contiguous,
    ordered, and their offsets map back into the original string.

    Args:
        text: Input text in Unicode.

    Returns:
        A list of :class:`Token` objects covering every non-whitespace
        character of ``text``.
    """
    tokens: list[Token] = []
    i = 0
    length = len(text)
    while i < length:
        ch = text[i]
        if ch.isspace():
            i += 1
            continue

        email_match = _EMAIL_RE.match(text, i)
        if email_match is not None:
            end = email_match.end()
            tokens.append(_make_token(text, "other", i, end))
            i = end
            continue

        url_match = _URL_RE.match(text, i)
        if url_match is not None:
            end = url_match.end()
            while end > i and text[end - 1] in _URL_TRAILING_PUNCTUATION:
                end -= 1
            if end > i:
                tokens.append(_make_token(text, "other", i, end))
                i = end
                continue

        kind = _classify(ch)
        if kind is None:  # defensive: whitespace already handled above
            i += 1
            continue
        start = i
        i += 1
        if kind == "devanagari":
            while i < length:
                next_kind = _classify(text[i])
                if next_kind == "devanagari":
                    i += 1
                    continue
                if text[i] in {ZWNJ, ZWJ} and i + 1 < length:
                    if _classify(text[i + 1]) == "devanagari":
                        i += 1
                        continue
                break
        elif kind == "latin":
            while i < length:
                if _classify(text[i]) == "latin":
                    i += 1
                    continue
                # D25: keep apostrophe-internal contractions as one Latin token
                # when a Latin letter follows; quotes wrapping a token split.
                if (
                    text[i] in APOSTROPHES
                    and i + 1 < length
                    and _classify(text[i + 1]) == "latin"
                ):
                    i += 1
                    continue
                break
        elif kind in {"digit", "punct"}:
            while i < length and _classify(text[i]) == kind:
                i += 1
        else:  # "other"
            while i < length and _classify(text[i]) == "other":
                i += 1
        tokens.append(_make_token(text, kind, start, i))
    return tokens
