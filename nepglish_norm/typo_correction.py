"""Deterministic bounded edit-distance-1 typo recovery (D41).

This optional UI/inspection layer recovers a small, high-confidence class of
spelling mistakes without changing the core ``normalize()`` pipeline:

- English tokens (ASCII letters, length >= 5) that are *not* exact Nepali
  surface forms and have a unique Damerau-Levenshtein-1 match in the shipped
  English wordlist are corrected to that match.
- Romanized Nepali tokens (ASCII letters, length >= 5) that are not guarded
  English words and have a unique Damerau-Levenshtein-1 match in
  ``surface_lexicon_v4.json`` are corrected before surface/PVD lookup.
- Exact matches always win. Short words (``ma``/``xa``/``ka``/``ko``/``ni``/
  ``ta`` and anything under the length floor) are never corrected. Ambiguous
  ties are left untouched.

Lookups use a precomputed single-deletion index (SymSpell-style) plus
length-bucketed word sets instead of scanning the lexicon per token, keeping
per-token work tiny and deterministic.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Literal

from nepglish_norm.normalize import _is_english_word, _load_english_wordlist
from nepglish_norm.surface_lexicon import load_surface_lexicon

MIN_TYPO_LENGTH = 5
PROTECTED_SHORT_TOKENS = frozenset({"ma", "xa", "ka", "ko", "ni", "ta"})
TypoKind = Literal["english", "romanized_nepali"]


@dataclass(frozen=True)
class TypoCorrection:
    """One deterministic typo recovery result."""

    input: str
    corrected: str
    kind: TypoKind
    edit_kind: str
    source: str


@dataclass(frozen=True)
class TypoIndex:
    """Length-bucketed dictionary words plus their single-deletion index."""

    language: str
    source: str
    min_length: int
    words: frozenset[str]
    words_by_len: dict[int, frozenset[str]]
    delete_index: dict[str, tuple[str, ...]]

    def size(self) -> int:
        """Return the number of indexed words."""
        return len(self.words)

    def lookup(self, token: str) -> tuple[str, str] | None:
        """Return ``(corrected_word, edit_kind)`` for a unique ED-1 match."""
        lowered = token.lower()
        if len(lowered) < self.min_length:
            return None
        if lowered in self.words:
            return None
        matches = self._matches(lowered)
        if len(matches) == 1:
            word, edit_kind = next(iter(matches.items()))
            return word, edit_kind
        if len(matches) > 1 and self.language == "english":
            # A unique adjacent transposition (same letter multiset) is a
            # higher-confidence typing slip than an arbitrary substitution.
            transpositions = [
                (word, kind) for word, kind in matches.items() if kind == "transposition"
            ]
            if len(transpositions) == 1 and all(
                kind == "substitution" for kind in matches.values() if kind != "transposition"
            ):
                return transpositions[0]
        return None

    def _matches(self, token: str) -> dict[str, str]:
        """Collect dictionary words at Damerau-Levenshtein distance exactly 1."""
        length = len(token)
        matches: dict[str, str] = {}
        deletions = [token[:i] + token[i + 1 :] for i in range(length)]

        # Token is one character longer than a dictionary word.
        shorter_words = self.words_by_len.get(length - 1, frozenset())
        for deleted in deletions:
            if deleted in shorter_words:
                matches[deleted] = "deletion"

        # Dictionary words one character longer than the token.
        for word in self.delete_index.get(token, ()):
            if len(word) == length + 1:
                matches[word] = "insertion"

        # Same-length substitution or adjacent transposition candidates share
        # a single-deletion key with the token.
        for deleted in deletions:
            for word in self.delete_index.get(deleted, ()):
                if len(word) != length or word == token or word in matches:
                    continue
                edit_kind = _dl1_kind(token, word)
                if edit_kind in {"substitution", "transposition"}:
                    matches[word] = edit_kind
        return matches


def _dl1_kind(source: str, target: str) -> str | None:
    """Return the edit operation if ``source`` and ``target`` are DL distance 1."""
    source_len = len(source)
    target_len = len(target)
    if abs(source_len - target_len) > 1:
        return None
    if source_len == target_len:
        diffs = [index for index in range(source_len) if source[index] != target[index]]
        if len(diffs) == 1:
            return "substitution"
        if (
            len(diffs) == 2
            and diffs[1] == diffs[0] + 1
            and source[diffs[0]] == target[diffs[1]]
            and source[diffs[1]] == target[diffs[0]]
        ):
            return "transposition"
        return None
    if source_len < target_len:
        shorter, longer, edit_kind = source, target, "insertion"
    else:
        shorter, longer, edit_kind = target, source, "deletion"
    short_index = 0
    long_index = 0
    skipped = 0
    while short_index < len(shorter) and long_index < len(longer):
        if shorter[short_index] == longer[long_index]:
            short_index += 1
            long_index += 1
        else:
            skipped += 1
            if skipped > 1:
                return None
            long_index += 1
    skipped += len(longer) - long_index
    return edit_kind if skipped == 1 else None


def _build_index(
    words: set[str],
    *,
    language: str,
    source: str,
    min_length: int,
) -> TypoIndex:
    """Build length buckets and a single-deletion index for ``words``."""
    filtered = frozenset(
        word
        for word in words
        if len(word) >= min_length and word.isascii() and word.isalpha()
    )
    by_len_map: dict[int, set[str]] = {}
    delete_map: dict[str, set[str]] = {}
    for word in filtered:
        by_len_map.setdefault(len(word), set()).add(word)
        for index in range(len(word)):
            deleted = word[:index] + word[index + 1 :]
            delete_map.setdefault(deleted, set()).add(word)
    by_len = {length: frozenset(items) for length, items in by_len_map.items()}
    delete_index = {
        deleted: tuple(sorted(items)) for deleted, items in sorted(delete_map.items())
    }
    return TypoIndex(
        language=language,
        source=source,
        min_length=min_length,
        words=filtered,
        words_by_len=by_len,
        delete_index=delete_index,
    )


@lru_cache(maxsize=1)
def load_english_typo_index() -> TypoIndex:
    """Load the cached English typo index from the guarded wordlist."""
    return _build_index(
        set(_load_english_wordlist()),
        language="english",
        source="english_wordlist.txt",
        min_length=MIN_TYPO_LENGTH,
    )


@lru_cache(maxsize=1)
def load_surface_typo_index() -> TypoIndex:
    """Load the cached Romanized Nepali typo index from surface_lexicon_v4."""
    surface = load_surface_lexicon()
    return _build_index(
        set(surface.entries),
        language="romanized_nepali",
        source="surface_lexicon_v4.json",
        min_length=MIN_TYPO_LENGTH,
    )


def _apply_case(original: str, replacement: str) -> str:
    """Mirror simple capitalization patterns from the typo onto its correction."""
    if original.isupper():
        return replacement.upper()
    if original[:1].isupper() and original[1:].islower():
        return replacement[:1].upper() + replacement[1:]
    return replacement


def correct_typo(
    token: str,
    *,
    english_index: TypoIndex | None = None,
    surface_index: TypoIndex | None = None,
) -> TypoCorrection | None:
    """Return the deterministic ED-1 correction for ``token``, if unambiguous.

    Exact guarded English words and exact surface-lexicon tokens are never
    modified. Short tokens (under ``MIN_TYPO_LENGTH`` or in
    ``PROTECTED_SHORT_TOKENS``) are never modified. English lookup runs first
    for unknown Latin tokens (with the guarded-wordlist check), then Romanized
    Nepali lookup against ``surface_lexicon_v4.json``; ambiguous ties are left
    untouched.
    """
    lowered = token.lower()
    if (
        len(token) < MIN_TYPO_LENGTH
        or lowered in PROTECTED_SHORT_TOKENS
        or not token.isascii()
        or not token.isalpha()
    ):
        return None
    if _is_english_word(token):
        return None
    surface = surface_index if surface_index is not None else load_surface_typo_index()
    if lowered in surface.words:
        return None

    english = english_index if english_index is not None else load_english_typo_index()
    english_match = english.lookup(token)
    if english_match is not None:
        corrected, edit_kind = english_match
        return TypoCorrection(
            input=token,
            corrected=_apply_case(token, corrected),
            kind="english",
            edit_kind=edit_kind,
            source=english.source,
        )

    surface_match = surface.lookup(token)
    if surface_match is not None:
        corrected, edit_kind = surface_match
        return TypoCorrection(
            input=token,
            corrected=_apply_case(token, corrected),
            kind="romanized_nepali",
            edit_kind=edit_kind,
            source=surface.source,
        )
    return None
