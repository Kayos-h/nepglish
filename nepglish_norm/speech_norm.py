"""Speech/voice normalization bridge (v0.3.0, D29).

Two opt-in modes built on the core :func:`nepglish_norm.normalize` pipeline:

- ``pre_tts_normalize``: Romanized/code-mixed Nepali -> speakable Devanagari +
  preserved English words; converts times/digits to Devanagari digits, expands
  ``₹`` to ``रुपैयाँ``, strips Unicode symbol categories ``So``/``Sk``/``Sm``/
  ``Sc`` (emoji, modifiers, math symbols such as ``+``/``=``, other currency
  symbols) plus variation selectors, and collapses whitespace. This is a
  deliberate category-based policy for TTS input; punctuation such as ``%``
  (category ``Po``) is retained. English contractions are kept as protected
  single English tokens.
- ``post_asr_normalize``: cleans raw ASR transcript spacing and Unicode /
  punctuation quirks (extra spaces, tabs/newlines, spaces before ASCII
  punctuation, fullwidth punctuation), and runs the core normalization pipeline.
  A single space before the Devanagari danda ``।`` is intentionally preserved.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Literal

from nepglish_norm.normalize import (
    CONFIDENCE_THRESHOLD,
    NormalizationResult,
    normalize,
)
from nepglish_norm.variant_dictionary import VariantDictionary

SpeechMode = Literal["pre_tts", "post_asr"]

SPEECH_SYMBOL_CATEGORIES = frozenset({"So", "Sk", "Sm", "Sc"})
"""Unicode categories stripped by pre_tts after ₹ is expanded to रुपैयाँ."""

_ASCII_TO_DEVA_DIGITS = str.maketrans("0123456789", "०१२३४५६७८९")
_DEVA_TO_ASCII_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_FULLWIDTH_PUNCT = str.maketrans(
    {"，": ",", "。": "।", "！": "!", "？": "?", "；": ";", "：": ":", "｡": "।"}
)
_TIME_RE = re.compile(
    r"(?<![\d:])(\d{1,2}):(\d{2})(?![\d:])(?:\s*(?:बजे|baje))?",
    re.IGNORECASE,
)
_SPACE_BEFORE_ASCII_PUNCT_RE = re.compile(r"\s+([,.!?;:])")


def _replace_time(match: re.Match[str]) -> str:
    """Convert an ASCII/digit time match to speakable Devanagari time."""
    hour = match.group(1).translate(_ASCII_TO_DEVA_DIGITS)
    minute_ascii = match.group(2)
    if minute_ascii == "00":
        return f"{hour} बजे"
    minute = minute_ascii.translate(_ASCII_TO_DEVA_DIGITS)
    return f"{hour} बजे {minute} मिनेट"


def _strip_non_speech_symbols(text: str) -> str:
    """Replace emoji/symbol/math/currency/modifier chars and variation selectors."""
    out: list[str] = []
    for ch in text:
        category = unicodedata.category(ch)
        codepoint = ord(ch)
        if category in SPEECH_SYMBOL_CATEGORIES or 0xFE00 <= codepoint <= 0xFE0F:
            out.append(" ")
        else:
            out.append(ch)
    return "".join(out)


def _collapse_spaces(text: str) -> str:
    """Collapse all whitespace runs to single spaces and strip ends."""
    return re.sub(r"\s+", " ", text).strip()


def apply_speech_postprocessing(text: str, *, mode: SpeechMode) -> str:
    """Apply speech-specific text rewrites to already core-normalized text.

    Extracted so callers that build an equivalent core result (for example the
    UI inspector applying a targeted deterministic context cue) can reuse the
    exact ``pre_tts``/``post_asr`` text rewrites without duplicating them.
    """
    if mode == "pre_tts":
        working = text.translate(_DEVA_TO_ASCII_DIGITS)
        working = _TIME_RE.sub(_replace_time, working)
        working = working.translate(_ASCII_TO_DEVA_DIGITS)
        working = working.replace("₹", " रुपैयाँ ")
        working = _strip_non_speech_symbols(working)
        return _collapse_spaces(working)
    if mode == "post_asr":
        working = text.translate(_FULLWIDTH_PUNCT)
        working = _collapse_spaces(working)
        return _SPACE_BEFORE_ASCII_PUNCT_RE.sub(r"\1", working)
    raise ValueError(f"unsupported speech mode: {mode!r}")


def pre_tts_normalize(
    text: str,
    *,
    pvd: VariantDictionary | None = None,
    confidence_threshold: float = CONFIDENCE_THRESHOLD,
    context_disambiguate: bool = False,
    corpus_context: bool = False,
    use_surface_lexicon: bool | None = None,
) -> NormalizationResult:
    """Normalize mixed NepGlish text into clean, speakable TTS input.

    Runs the core pipeline (Unicode repair, Preeti conversion, tokenizer, PVD,
    English guard), then converts times (``10:30`` / ``10:30 baje``) and all
    Arabic digits to Devanagari digits, expands ``₹`` to ``रुपैयाँ``, strips
    emoji/symbols, and collapses whitespace. English words and contractions are
    preserved as protected Latin tokens.

    Args:
        text: Raw input text.
        pvd: Optional variant dictionary (defaults to shipped seed PVD).
        confidence_threshold: PVD replacement threshold.
        context_disambiguate: Enable curated cue tie-breaker.
        corpus_context: Enable real-corpus bigram/surface scorer.
        use_surface_lexicon: Optional override forwarded to :func:`normalize`.

    Returns:
        A :class:`NormalizationResult` whose ``text`` is speakable TTS input;
        ``replacements``/``unresolved``/``stats`` come from the core pipeline.
    """
    base = normalize(
        text,
        pvd=pvd,
        confidence_threshold=confidence_threshold,
        context_disambiguate=context_disambiguate,
        corpus_context=corpus_context,
        use_surface_lexicon=use_surface_lexicon,
    )
    working = apply_speech_postprocessing(base.text, mode="pre_tts")
    return NormalizationResult(
        text=working,
        replacements=base.replacements,
        unresolved=base.unresolved,
        stats=dict(base.stats),
    )


def post_asr_normalize(
    text: str,
    *,
    pvd: VariantDictionary | None = None,
    confidence_threshold: float = CONFIDENCE_THRESHOLD,
    context_disambiguate: bool = False,
    corpus_context: bool = False,
    use_surface_lexicon: bool | None = None,
) -> NormalizationResult:
    """Clean a raw ASR transcript and normalize its text.

    Runs the core pipeline (Unicode repair, Preeti detection, PVD mapping,
    English guard), normalizes fullwidth CJK punctuation to ASCII/Devanagari
    equivalents, converts tabs/newlines to spaces, collapses whitespace runs,
    and removes spaces before ASCII punctuation. ``।`` is left as-is.

    Args:
        text: Raw ASR transcript text.
        pvd: Optional variant dictionary.
        confidence_threshold: PVD replacement threshold.
        context_disambiguate: Enable curated cue tie-breaker.
        corpus_context: Enable real-corpus bigram/surface scorer.
        use_surface_lexicon: Optional override forwarded to :func:`normalize`.

    Returns:
        A :class:`NormalizationResult` with cleaned ``text``; normalization
        records and stats come from the core pipeline.
    """
    base = normalize(
        text,
        pvd=pvd,
        confidence_threshold=confidence_threshold,
        context_disambiguate=context_disambiguate,
        corpus_context=corpus_context,
        use_surface_lexicon=use_surface_lexicon,
    )
    working = apply_speech_postprocessing(base.text, mode="post_asr")
    return NormalizationResult(
        text=working,
        replacements=base.replacements,
        unresolved=base.unresolved,
        stats=dict(base.stats),
    )


def normalize_for_speech(
    text: str,
    *,
    mode: SpeechMode,
    pvd: VariantDictionary | None = None,
    confidence_threshold: float = CONFIDENCE_THRESHOLD,
    context_disambiguate: bool = False,
    corpus_context: bool = False,
    use_surface_lexicon: bool | None = None,
) -> NormalizationResult:
    """Dispatch to :func:`pre_tts_normalize` or :func:`post_asr_normalize`."""
    if mode == "pre_tts":
        return pre_tts_normalize(
            text,
            pvd=pvd,
            confidence_threshold=confidence_threshold,
            context_disambiguate=context_disambiguate,
            corpus_context=corpus_context,
            use_surface_lexicon=use_surface_lexicon,
        )
    if mode == "post_asr":
        return post_asr_normalize(
            text,
            pvd=pvd,
            confidence_threshold=confidence_threshold,
            context_disambiguate=context_disambiguate,
            corpus_context=corpus_context,
            use_surface_lexicon=use_surface_lexicon,
        )
    raise ValueError(f"unsupported speech mode: {mode!r}")
