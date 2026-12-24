"""Script-aware tokenizer for mixed NepGlish text.

Stage 3 of the normalization pipeline. Produces tokens with exact source
offsets so the orchestrator can rebuild the sentence while preserving original
whitespace and punctuation.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Script = Literal["devanagari", "latin", "digit", "mixed", "other"]
"""Script/category label assigned to a token.

``"mixed"`` is reserved for API completeness; the tokenizer splits mixed
digit+word runs into ``"digit"`` and ``"latin"`` tokens instead of emitting it.
"""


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


def tokenize(text: str) -> list[Token]:
    """Split ``text`` into script-tagged tokens with preserved offsets.

    Devanagari runs (letters, matras, virama) stay together; Latin words stay
    together; Arabic and Devanagari digits are ``"digit"`` tokens; mixed
    digit+word runs such as ``"5000ko"`` are split into a digit token and a
    Latin token; emoji, symbols, URLs, and e-mail addresses are ``"other"``;
    remaining punctuation is ``"punct"``. Tokens are contiguous, ordered, and
    their offsets map back into the original string.

    Args:
        text: Input text in Unicode.

    Returns:
        A list of :class:`Token` objects covering every non-whitespace
        character of ``text``.
    """
    raise NotImplementedError
