"""Preeti legacy-font detection and conversion to Unicode Devanagari.

Stage 2 of the normalization pipeline. Detection uses a curated set of 24
Preeti glyph signatures plus an English-word-ratio guard; conversion delegates
to the ``shuddha`` package, imported lazily so detection works without it.
Thresholds and the signature list are documented in DECISIONS.md (D14).
"""

from __future__ import annotations

import re

from nepglish_norm.unicode_repair import repair_unicode

MIN_SIGNATURE_HITS_PER_100_CHARS = 2.0
MAX_ENGLISH_WORD_RATIO = 0.5
WEAK_SIGNATURES = frozenset({"lz", "ef", "sf", "df", "zf", "vf", "xf"})
"""Alpha-pair signatures that can occur in English/Romanized chat (e.g. plz, before)."""

# 24 curated Preeti glyph signatures: combinations of Preeti glyph letters and
# Preeti-only marks (matras ] } f, virama \, reph {, ra |, and the special
# glyphs « ¿ ÷ ¡). They are frequent in Preeti text and essentially absent from
# ordinary English and Romanized Nepali. `ef` can occur in English words like
# "before"; the English-word-ratio guard rejects those texts.
PREETI_SIGNATURES: tuple[str, ...] = (
    "g]",
    "sf",
    "cf",
    "df",
    "vf",
    "ef",
    "zf",
    "xf",
    "k|",
    "lz",
    "dG",
    "qfno",
    "0f",
    "7f",
    "8f",
    "]",
    "}",
    "\\",
    "{",
    "|",
    "\u00ab",
    "\u00bf",
    "\u00f7",
    "\u00a1",
)

_LATIN_WORD_RE = re.compile(r"[A-Za-z]+")


def _english_word_ratio(text: str) -> float:
    """Return the share of Latin-letter tokens that are English wordlist words."""
    words = _LATIN_WORD_RE.findall(text)
    if not words:
        return 0.0
    # Lazy import avoids a module-level cycle: normalize imports this module.
    from nepglish_norm.normalize import _load_english_wordlist

    wordlist = _load_english_wordlist()
    english = sum(1 for word in words if word.lower() in wordlist)
    return english / len(words)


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
    if not text:
        return False
    matched = [signature for signature in PREETI_SIGNATURES if signature in text]
    # Guard against repeated single-substring false positives in Romanized or
    # English chat (e.g. repeated "plz" matching only the weak "lz" signature).
    # A lone weak alpha-pair signature is not enough; structural marks (], }, {,
    # \, |, «, ¿, ÷, ¡) and non-weak pairs like "cf" still count on their own.
    if not matched:
        return False
    if len(matched) == 1 and matched[0] in WEAK_SIGNATURES:
        return False
    hits = sum(text.count(signature) for signature in matched)
    if hits == 0:
        return False
    hits_per_100_chars = hits * 100.0 / max(len(text), 1)
    if hits_per_100_chars < MIN_SIGNATURE_HITS_PER_100_CHARS:
        return False
    return _english_word_ratio(text) < MAX_ENGLISH_WORD_RATIO


def preeti_to_unicode(text: str) -> str:
    """Convert Preeti-encoded text to Unicode Devanagari.

    Delegates to ``shuddha`` behind this stable wrapper. The returned text is
    cleaned via :func:`repair_unicode` so a second normalization pass is a
    no-op.

    Args:
        text: Preeti-encoded text (typically detected with :func:`is_preeti`).

    Returns:
        Unicode Devanagari text.

    Raises:
        ImportError: If the ``shuddha`` dependency is unavailable.
        ValueError: If ``shuddha`` fails while converting the input.
    """
    if not text:
        return ""
    try:
        import shuddha
    except ImportError as exc:  # pragma: no cover - exercised via monkeypatch in tests
        raise ImportError(
            "shuddha is required for Preeti conversion; install shuddha==0.1.1"
        ) from exc
    try:
        converted = shuddha.preeti_to_unicode(text)
    except Exception as exc:
        raise ValueError(f"shuddha failed to convert Preeti text: {exc}") from exc
    cleaned, _events = repair_unicode(converted)
    return cleaned
