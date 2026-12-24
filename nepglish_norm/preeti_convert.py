"""Preeti legacy-font detection and conversion to Unicode Devanagari.

Stage 2 of the normalization pipeline. Detection uses a curated set of Preeti
glyph signatures plus an English-word-ratio guard; conversion delegates to the
``shuddha`` package, imported lazily so detection works without it.
"""

from __future__ import annotations


def is_preeti(text: str) -> bool:
    """Return ``True`` when ``text`` appears to be Preeti-encoded.

    Tuned against public Preeti samples, ordinary English, Romanized Nepali,
    and clean Devanagari: requires at least two curated Preeti signature hits
    per 100 characters and a low ratio of normal English words.

    Args:
        text: Input text to classify.

    Returns:
        ``True`` if ``text`` looks like Preeti-encoded legacy font text,
        otherwise ``False``.
    """
    raise NotImplementedError


def preeti_to_unicode(text: str) -> str:
    """Convert Preeti-encoded text to Unicode Devanagari.

    Delegates to ``shuddha`` behind this stable wrapper. The returned text is
    cleaned/normalized so a second normalization pass is a no-op.

    Args:
        text: Preeti-encoded text (typically detected with :func:`is_preeti`).

    Returns:
        Unicode Devanagari text.

    Raises:
        ImportError: If the ``shuddha`` dependency is unavailable.
        ValueError: If ``shuddha`` fails while converting the input.
    """
    raise NotImplementedError
