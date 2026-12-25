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

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from pathlib import Path

from nepglish_norm.bigram_context import BigramModel, choose_bigram_candidate, load_bigram_model
from nepglish_norm.phonetic_code import phonetic_code
from nepglish_norm.preeti_convert import is_preeti, preeti_to_unicode
from nepglish_norm.surface_lexicon import SurfaceLexicon, load_surface_lexicon
from nepglish_norm.tokenizer import Token, tokenize
from nepglish_norm.unicode_repair import repair_unicode
from nepglish_norm.variant_dictionary import DEFAULT_SEED_PATH, VariantDictionary

DEFAULT_PVD_PATH = Path(__file__).resolve().parent / "data" / "pvd_v4.json"

CONFIDENCE_THRESHOLD = 0.70
"""Minimum top-candidate weight required to replace a Latin token.

Documented in DECISIONS.md with rationale and tuning guidance.
"""

RULE_PVD = "pvd"
RULE_ENGLISH = "english_wordlist"
RULE_BELOW = "below_threshold"
RULE_MISS = "pvd_miss"
RULE_CONTEXT = "context"
RULE_CORPUS_CONTEXT = "corpus_context"

LONG_TEXT_THRESHOLD = 50_000
"""Inputs longer than this many characters are processed in chunks (D16)."""

CHUNK_SIZE = 10_000
"""Maximum characters per chunk for long inputs (split at whitespace)."""

_WORDLIST_COMMENT_PREFIX = "#"
_POSSESSIVE_RE = re.compile(r"^[A-Za-z]+['\u2019]s$")
_DEVA_WORD_RE = re.compile(r"^[\u0900-\u097f]+$")
_SINGLE_UPPER_ABBREVIATIONS = frozenset({"K", "M", "B", "T"})
"""Single uppercase suffix letters (e.g. 137K, 1M) kept as Latin, not ``k``→के."""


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
    """Return True when ``token`` is protected by the English guard.

    Curly apostrophes are normalized to straight apostrophes for wordlist
    lookup so ``don’t`` matches ``don't``. Latin possessive tokens matching
    ``<letters>'s`` / ``<letters>’s`` (e.g. ``Ram's``, ``account’s``) are
    protected regardless of the stem (D27).
    """
    normalized = token.lower().replace("\u2019", "'")
    if token in _SINGLE_UPPER_ABBREVIATIONS:
        return True
    if normalized in _load_english_wordlist():
        return True
    return bool(_POSSESSIVE_RE.fullmatch(token))


@lru_cache(maxsize=1)
def _load_default_pvd() -> VariantDictionary:
    """Load the shipped default (calibrated real-corpus v4) PVD once."""
    path = DEFAULT_PVD_PATH if DEFAULT_PVD_PATH.exists() else DEFAULT_SEED_PATH
    return VariantDictionary.load(path)


@dataclass(frozen=True)
class _BigramCue:
    """One hand-curated context cue rule (D22)."""

    candidate: str
    prev_any: frozenset[str]
    next_any: frozenset[str]


@dataclass(frozen=True)
class _ContextCues:
    """Loaded synthetic context cues (surface preferences + bigram rules)."""

    surface_preferences: Mapping[str, Mapping[str, str]]
    bigram_cues: Mapping[str, tuple[_BigramCue, ...]]


@lru_cache(maxsize=1)
def _load_context_cues() -> _ContextCues:
    """Load the opt-in context cue table from package data (D22)."""
    resource = (
        resources.files("nepglish_norm").joinpath("data").joinpath("context_cues.json")
    )
    payload = json.loads(resource.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("context_cues.json root must be a JSON object")
    surface_raw = payload.get("surface_preferences", {})
    bigram_raw = payload.get("bigram_cues", {})
    if not isinstance(surface_raw, dict) or not isinstance(bigram_raw, dict):
        raise ValueError("context cues sections must be objects")
    surface: dict[str, dict[str, str]] = {}
    for code_key, mapping in surface_raw.items():
        if not isinstance(code_key, str) or not isinstance(mapping, dict):
            raise ValueError("invalid surface_preferences entry")
        clean_mapping: dict[str, str] = {}
        for token_key, word in mapping.items():
            if not isinstance(token_key, str) or not isinstance(word, str):
                raise ValueError("surface_preferences keys/values must be strings")
            clean_mapping[token_key.lower()] = word
        surface[code_key.strip().upper()] = clean_mapping
    cues: dict[str, tuple[_BigramCue, ...]] = {}
    for code_key, rules in bigram_raw.items():
        if not isinstance(code_key, str) or not isinstance(rules, list):
            raise ValueError("invalid bigram_cues entry")
        parsed: list[_BigramCue] = []
        for rule in rules:
            if not isinstance(rule, dict):
                raise ValueError("bigram cue rule must be an object")
            candidate = rule.get("candidate")
            prev_any = rule.get("prev_any", [])
            next_any = rule.get("next_any", [])
            if not isinstance(candidate, str) or not isinstance(prev_any, list):
                raise ValueError("invalid bigram cue rule fields")
            if not isinstance(next_any, list) or not all(
                isinstance(item, str) for item in [*prev_any, *next_any]
            ):
                raise ValueError("bigram cue context lists must contain strings")
            parsed.append(
                _BigramCue(
                    candidate=candidate,
                    prev_any=frozenset(item.lower() for item in prev_any),
                    next_any=frozenset(item.lower() for item in next_any),
                )
            )
        cues[code_key.strip().upper()] = tuple(parsed)
    return _ContextCues(surface_preferences=surface, bigram_cues=cues)


def _context_choice(
    code: str,
    token_text: str,
    prev_text: str | None,
    next_text: str | None,
    candidates: list[tuple[str, float]],
) -> str | None:
    """Return a PVD candidate chosen by opt-in context cues, or None (D22)."""
    candidate_words = {word for word, _ in candidates}
    if not candidate_words:
        return None
    cue_data = _load_context_cues()
    scores: dict[str, float] = {}
    surface = cue_data.surface_preferences.get(code, {})
    surface_word = surface.get(token_text.lower().replace("\u2019", "'"))
    if surface_word in candidate_words:
        scores[surface_word] = scores.get(surface_word, 0.0) + 2.0
    prev_key = prev_text.lower() if prev_text is not None else None
    next_key = next_text.lower() if next_text is not None else None
    for cue in cue_data.bigram_cues.get(code, ()):
        if cue.candidate not in candidate_words:
            continue
        if prev_key is not None and prev_key in cue.prev_any:
            scores[cue.candidate] = scores.get(cue.candidate, 0.0) + 1.0
        if next_key is not None and next_key in cue.next_any:
            scores[cue.candidate] = scores.get(cue.candidate, 0.0) + 1.0
    if not scores:
        return None
    best_score = max(scores.values())
    if best_score <= 0.0:
        return None
    leaders = [word for word, score in scores.items() if score == best_score]
    if len(leaders) != 1:
        return None
    return leaders[0]


@dataclass
class Replacement:
    """Decision record for one Latin token considered by :func:`normalize`.

    Attributes:
        original: Original Latin token text.
        chosen: Replaced Devanagari form, or ``None`` when the token was kept.
        candidates: Weighted PVD candidates for the token's phonetic code.
        confidence: Weight of the top candidate (``0.0`` when none).
        rule: Which rule decided the outcome: ``"pvd"``,
            ``"english_wordlist"``, ``"below_threshold"``, ``"pvd_miss"``,
            ``"context"`` (opt-in curated cues, D22), or ``"corpus_context"``
            (opt-in real-corpus bigram/surface scorer, D28).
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


def _context_devanagari(text: str, pvd: VariantDictionary) -> str | None:
    """Map a neighbouring token to a Devanagari context key for the corpus scorer.

    Devanagari tokens are returned as-is; English-wordlisted and non-alphabetic
    tokens return ``None``; Latin tokens use the active PVD at threshold, and
    fall back to shuddha's Roman-to-Devanagari conversion when single-token valid.
    """
    stripped = text.strip()
    if not stripped:
        return None
    if _DEVA_WORD_RE.fullmatch(stripped):
        return stripped
    if not (stripped.isascii() and stripped.isalpha()):
        return None
    if _is_english_word(stripped):
        return None
    code = phonetic_code(stripped)
    candidates = pvd.lookup(code)
    if candidates and candidates[0][1] >= CONFIDENCE_THRESHOLD:
        return candidates[0][0]
    try:
        import shuddha

        converted = shuddha.roman_to_unicode(stripped).strip()
    except Exception:
        return None
    return converted if _DEVA_WORD_RE.fullmatch(converted) else None


def _decide_latin(
    token: Token,
    pvd: VariantDictionary,
    confidence_threshold: float,
    *,
    context_disambiguate: bool = False,
    corpus_context: bool = False,
    bigram_model: BigramModel | None = None,
    surface_lexicon: SurfaceLexicon | None = None,
    prev_text: str | None = None,
    next_text: str | None = None,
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
    # Numeric unit suffix: 137K, 2k79, 1M -> keep the single-letter suffix Latin.
    if (
        len(token.text) == 1
        and token.text.isalpha()
        and prev_text is not None
        and prev_text.strip().isdigit()
    ):
        replacement = Replacement(
            original=token.text,
            chosen=None,
            candidates=[],
            confidence=0.0,
            rule=RULE_ENGLISH,
        )
        return token.text, replacement, False

    code = phonetic_code(token.text)
    surface_candidates = (
        surface_lexicon.lookup(token.text) if surface_lexicon is not None else []
    )
    candidates = surface_candidates if surface_candidates else pvd.lookup(code)
    confidence = candidates[0][1] if candidates else 0.0
    if candidates and corpus_context and bigram_model is not None:
        prev_dev = _context_devanagari(prev_text, pvd) if prev_text is not None else None
        next_dev = _context_devanagari(next_text, pvd) if next_text is not None else None
        chosen_context = choose_bigram_candidate(
            bigram_model,
            code=code,
            token_text=token.text,
            candidates=candidates,
            prev_dev=prev_dev,
            next_dev=next_dev,
        )
        if chosen_context is not None:
            selected_weight = dict(candidates).get(chosen_context, 0.0)
            replacement = Replacement(
                original=token.text,
                chosen=chosen_context,
                candidates=candidates,
                confidence=selected_weight,
                rule=RULE_CORPUS_CONTEXT,
            )
            return chosen_context, replacement, False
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
    if candidates and context_disambiguate:
        context_chosen = _context_choice(
            code, token.text, prev_text, next_text, candidates
        )
        if context_chosen is not None:
            selected_weight = dict(candidates).get(context_chosen, 0.0)
            replacement = Replacement(
                original=token.text,
                chosen=context_chosen,
                candidates=candidates,
                confidence=selected_weight,
                rule=RULE_CONTEXT,
            )
            return context_chosen, replacement, False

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
    text: str,
    pvd: VariantDictionary,
    confidence_threshold: float,
    *,
    context_disambiguate: bool = False,
    corpus_context: bool = False,
    surface_lexicon: SurfaceLexicon | None = None,
) -> NormalizationResult:
    """Normalize already-repaired/Preeti-converted text."""
    tokens = tokenize(text)
    if not tokens:
        return _empty_result(text)
    bigram_model = load_bigram_model() if corpus_context else None
    pieces: list[str] = []
    replacements: list[Replacement] = []
    unresolved: list[str] = []
    cursor = 0
    for index, token in enumerate(tokens):
        pieces.append(text[cursor : token.start])
        cursor = token.end
        if token.script != "latin":
            pieces.append(token.text)
            continue
        output, replacement, is_unresolved = _decide_latin(
            token,
            pvd,
            confidence_threshold,
            context_disambiguate=context_disambiguate,
            corpus_context=corpus_context,
            bigram_model=bigram_model,
            surface_lexicon=surface_lexicon,
            prev_text=tokens[index - 1].text if index > 0 else None,
            next_text=tokens[index + 1].text if index + 1 < len(tokens) else None,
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
    context_disambiguate: bool = False,
    corpus_context: bool = False,
    use_surface_lexicon: bool | None = None,
) -> NormalizationResult:
    """Normalize mixed NepGlish text into canonical Devanagari + English.

    Pipeline: repair Unicode; if Preeti, convert via ``shuddha``; tokenize;
    keep Devanagari/digit/punct/other tokens; for each Latin token: keep it if
    it is in the English wordlist, otherwise check the exact-spelling surface
    lexicon (v4 default) and fall back to ``phonetic_code`` + PVD lookup, then
    replace only when the top candidate's weight is at least
    ``confidence_threshold`` (otherwise keep the original and record it as
    unresolved with its candidates). With ``context_disambiguate=True`` (opt-in,
    default off), below-threshold tokens may be resolved by the hand-curated
    surface/bigram cues in ``data/context_cues.json`` (rule ``"context"``).
    With ``corpus_context=True`` (opt-in, default off), the real-corpus-trained
    bigram/surface model in ``data/context_bigrams_v3.json`` may resolve D20
    collision codes (rule ``"corpus_context"``) before the threshold check.
    Reconstruct the text with original spacing and punctuation. The default
    path is idempotent on its own output.

    Args:
        text: Input NepGlish text.
        pvd: Variant dictionary to use; defaults to the shipped calibrated
            real-corpus v4 PVD (``pvd_v4.json``). Passing an explicit PVD
            disables the surface lexicon unless ``use_surface_lexicon=True``.
        confidence_threshold: Minimum top-candidate weight to replace a token.
        context_disambiguate: Opt-in curated context tie-breaker (default ``False``).
        corpus_context: Opt-in real-corpus bigram/surface scorer (default ``False``).
        use_surface_lexicon: Optional override; default is ``True`` for the
            default PVD and ``False`` for an explicitly supplied PVD.

    Returns:
        A :class:`NormalizationResult`.
    """
    if not text:
        return _empty_result("")
    resolved_pvd = pvd if pvd is not None else _load_default_pvd()
    if use_surface_lexicon is None:
        resolved_surface: SurfaceLexicon | None = (
            load_surface_lexicon() if pvd is None else None
        )
    elif use_surface_lexicon:
        resolved_surface = load_surface_lexicon()
    else:
        resolved_surface = None
    repaired, _events = repair_unicode(text)
    if is_preeti(repaired):
        repaired = preeti_to_unicode(repaired)
    if len(repaired) <= LONG_TEXT_THRESHOLD:
        return _normalize_prepared(
            repaired,
            resolved_pvd,
            confidence_threshold,
            context_disambiguate=context_disambiguate,
            corpus_context=corpus_context,
            surface_lexicon=resolved_surface,
        )

    # D16: long inputs are chunked after whole-text repair/Preeti conversion.
    chunks = _split_chunks(repaired)
    text_parts: list[str] = []
    replacements: list[Replacement] = []
    unresolved: list[str] = []
    tokens_total = 0
    replaced_total = 0
    for chunk in chunks:
        result = _normalize_prepared(
            chunk,
            resolved_pvd,
            confidence_threshold,
            context_disambiguate=context_disambiguate,
            corpus_context=corpus_context,
            surface_lexicon=resolved_surface,
        )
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
