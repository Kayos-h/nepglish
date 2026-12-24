"""Normalization pipeline orchestrator for NepGlish text.

Runs: Unicode repair -> Preeti detection/conversion -> tokenization -> per-token
lookup (Devanagari/digit/punct/other kept; Latin protected by the English
wordlist, else ``phonetic_code`` + PVD lookup, replaced only at or above the
confidence threshold) -> reconstruction preserving original spacing and
punctuation.

Decisions: D6 (English wordlist guard runs before phonetic coding), D7
(coverage rules), D10 (mixed token splitting), D16 (chunking for long inputs).
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from importlib import resources

from nepglish_norm.phonetic_code import phonetic_code
from nepglish_norm.preeti_convert import is_preeti, preeti_to_unicode
from nepglish_norm.tokenizer import Token, tokenize
from nepglish_norm.unicode_repair import repair_unicode
from nepglish_norm.variant_dictionary import DEFAULT_SEED_PATH, VariantDictionary

CONFIDENCE_THRESHOLD = 0.70
"""Minimum top-candidate weight required to replace a Latin token.

Documented in DECISIONS.md with rationale and tuning guidance.
"""

RULE_PVD = "pvd"
RULE_ENGLISH = "english_wordlist"
RULE_BELOW = "below_threshold"
RULE_MISS = "pvd_miss"

LONG_TEXT_THRESHOLD = 50_000
"""Inputs longer than this many characters are processed in chunks (D16)."""

CHUNK_SIZE = 10_000
"""Maximum characters per chunk for long inputs (split at whitespace)."""

_WORDLIST_COMMENT_PREFIX = "#"


@lru_cache(maxsize=1)
def _load_english_wordlist() -> frozenset[str]:
    """Load the shipped English wordlist as a lowercase immutable set."""
    resource = resources.files("nepglish_norm").joinpath("data").joinpath("english_wordlist.txt")
    text = resource.read_text(encoding="utf-8")
    words: set[str] = set()
    for line in text.splitlines():
        word = line.strip().lower()
        if not word or word.startswith(_WORDLIST_COMMENT_PREFIX):
            continue
        words.add(word)
    return frozenset(words)


def _is_english_word(token: str) -> bool:
    """Return True when ``token`` is in the shipped English wordlist.

    Curly apostrophes are normalized to straight apostrophes for lookup so
    ``don’t`` matches the wordlist entry ``don't``.
    """
    return token.lower().replace("\u2019", "'") in _load_english_wordlist()


@lru_cache(maxsize=1)
def _load_default_pvd() -> VariantDictionary:
    """Load the shipped seed PVD once; callers treat it as read-only."""
    return VariantDictionary.load(DEFAULT_SEED_PATH)


@dataclass
class Replacement:
    """Decision record for one Latin token considered by :func:`normalize`.

    Attributes:
        original: Original Latin token text.
        chosen: Replaced Devanagari form, or ``None`` when the token was kept.
        candidates: Weighted PVD candidates for the token's phonetic code.
        confidence: Weight of the top candidate (``0.0`` when none).
        rule: Which rule decided the outcome: ``"pvd"``,
            ``"english_wordlist"``, ``"below_threshold"``, or ``"pvd_miss"``.
    """

    original: str
    chosen: str | None
    candidates: list[tuple[str, float]]
    confidence: float
    rule: str


@dataclass
class NormalizationResult:
    """Result of normalizing a single input string.

    Attributes:
        text: Normalized text with original spacing and punctuation preserved.
        replacements: One :class:`Replacement` per Latin token considered.
        unresolved: Original token texts kept without a confident replacement.
        stats: Counts with keys ``"tokens"``, ``"replaced"``, ``"unresolved"``.
    """

    text: str
    replacements: list[Replacement]
    unresolved: list[str]
    stats: dict[str, int]


def _empty_result(text: str) -> NormalizationResult:
    """Return a no-op result for inputs without tokens."""
    return NormalizationResult(
        text=text,
        replacements=[],
        unresolved=[],
        stats={"tokens": 0, "replaced": 0, "unresolved": 0},
    )


def _decide_latin(
    token: Token, pvd: VariantDictionary, confidence_threshold: float
) -> tuple[str, Replacement, bool]:
    """Decide one Latin token; return (output_text, Replacement, is_unresolved)."""
    # D6: English wordlist guard runs before phonetic coding / PVD lookup.
    if _is_english_word(token.text):
        replacement = Replacement(
            original=token.text,
            chosen=None,
            candidates=[],
            confidence=0.0,
            rule=RULE_ENGLISH,
        )
        return token.text, replacement, False

    code = phonetic_code(token.text)
    candidates = pvd.lookup(code)
    confidence = candidates[0][1] if candidates else 0.0
    if candidates and confidence >= confidence_threshold:
        chosen = candidates[0][0]
        replacement = Replacement(
            original=token.text,
            chosen=chosen,
            candidates=candidates,
            confidence=confidence,
            rule=RULE_PVD,
        )
        return chosen, replacement, False

    rule = RULE_BELOW if candidates else RULE_MISS
    replacement = Replacement(
        original=token.text,
        chosen=None,
        candidates=candidates,
        confidence=confidence,
        rule=rule,
    )
    return token.text, replacement, True


def _normalize_prepared(
    text: str, pvd: VariantDictionary, confidence_threshold: float
) -> NormalizationResult:
    """Normalize already-repaired/Preeti-converted text."""
    tokens = tokenize(text)
    if not tokens:
        return _empty_result(text)
    pieces: list[str] = []
    replacements: list[Replacement] = []
    unresolved: list[str] = []
    cursor = 0
    for token in tokens:
        pieces.append(text[cursor : token.start])
        cursor = token.end
        if token.script != "latin":
            pieces.append(token.text)
            continue
        output, replacement, is_unresolved = _decide_latin(
            token, pvd, confidence_threshold
        )
        replacements.append(replacement)
        if is_unresolved:
            unresolved.append(token.text)
        pieces.append(output)
    pieces.append(text[cursor:])
    return NormalizationResult(
        text="".join(pieces),
        replacements=replacements,
        unresolved=unresolved,
        stats={
            "tokens": len(tokens),
            "replaced": sum(1 for r in replacements if r.chosen is not None),
            "unresolved": len(unresolved),
        },
    )


def _split_chunks(text: str, chunk_size: int = CHUNK_SIZE) -> list[str]:
    """Split long text into chunks ending at whitespace boundaries (D16)."""
    chunks: list[str] = []
    start = 0
    length = len(text)
    while start < length:
        end = min(start + chunk_size, length)
        if end < length:
            split = -1
            for index in range(end, start, -1):
                if text[index - 1].isspace():
                    split = index
                    break
            if split > start:
                end = split
        chunks.append(text[start:end])
        start = end
    return chunks


def normalize(
    text: str,
    *,
    pvd: VariantDictionary | None = None,
    confidence_threshold: float = CONFIDENCE_THRESHOLD,
) -> NormalizationResult:
    """Normalize mixed NepGlish text into canonical Devanagari + English.

    Pipeline: repair Unicode; if Preeti, convert via ``shuddha``; tokenize;
    keep Devanagari/digit/punct/other tokens; for each Latin token: keep it if
    it is in the English wordlist, otherwise compute its phonetic code, look up
    candidates, and replace only when the top candidate's weight is at least
    ``confidence_threshold`` (otherwise keep the original and record it as
    unresolved with its candidates). Reconstruct the text with original spacing
    and punctuation. The function is idempotent on its own output.

    Args:
        text: Input NepGlish text.
        pvd: Variant dictionary to use; defaults to the shipped seed PVD.
        confidence_threshold: Minimum top-candidate weight to replace a token.

    Returns:
        A :class:`NormalizationResult`.
    """
    if not text:
        return _empty_result("")
    resolved_pvd = pvd if pvd is not None else _load_default_pvd()
    repaired, _events = repair_unicode(text)
    if is_preeti(repaired):
        repaired = preeti_to_unicode(repaired)
    if len(repaired) <= LONG_TEXT_THRESHOLD:
        return _normalize_prepared(repaired, resolved_pvd, confidence_threshold)

    # D16: long inputs are chunked after whole-text repair/Preeti conversion.
    chunks = _split_chunks(repaired)
    text_parts: list[str] = []
    replacements: list[Replacement] = []
    unresolved: list[str] = []
    tokens_total = 0
    replaced_total = 0
    for chunk in chunks:
        result = _normalize_prepared(chunk, resolved_pvd, confidence_threshold)
        text_parts.append(result.text)
        replacements.extend(result.replacements)
        unresolved.extend(result.unresolved)
        tokens_total += result.stats["tokens"]
        replaced_total += result.stats["replaced"]
    return NormalizationResult(
        text="".join(text_parts),
        replacements=replacements,
        unresolved=unresolved,
        stats={
            "tokens": tokens_total,
            "replaced": replaced_total,
            "unresolved": len(unresolved),
        },
    )
