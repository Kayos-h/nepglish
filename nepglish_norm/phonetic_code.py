"""Phonetic variant codes for Romanized and Devanagari Nepali words.

Stage 4 of the normalization pipeline and the heart of variant matching.
Ordered rules turn any spelling variant into a short uppercase consonant code.
The code is the key used to look up canonical Devanagari forms in the Phonetic
Variant Dictionary. Two documented rule additions (``v -> b`` merge and
``x -> chh``) are recorded in DECISIONS.md D5.
"""

from __future__ import annotations

MAX_CODE_LENGTH = 6
"""Maximum number of symbols in a phonetic code (first 4 + last 2 if longer)."""


def phonetic_code(word: str) -> str:
    """Return the phonetic variant code for a single word.

    Rules, applied in order: lowercase (with a lossless Devanagari-to-Roman
    transliteration used only for code generation); normalize digraphs and
    trigraphs (``chh/ch -> C``, ``x -> C``, ``kh -> K``, ``gh -> G``,
    ``bh/vh -> B``, ``ph -> F``, ``th -> T``, ``dh -> D``, ``sh/ss -> S``,
    ``aa -> A``, ``ee/ii -> I``, ``oo/uu -> U``, ``au/ou -> O``, ``ai -> E``);
    merge consonants (aspirated/unaspirated pairs, and ``v -> b`` into ``B``);
    drop word-internal vowels while keeping the first and last symbols; collapse
    consecutive repeats; cap at six symbols (first 4 + last 2); return
    uppercase. An empty input returns ``""``.

    Args:
        word: A single Latin or Devanagari word (no whitespace).

    Returns:
        The uppercase phonetic code, or ``""`` for empty input.
    """
    raise NotImplementedError
