"""Unicode repair for Nepali Devanagari and mixed NepGlish text.

Stage 1 of the normalization pipeline. Applies six ordered, idempotent and
conservative rules (precision over recall): NFC normalization, curated mojibake
fixes, collapsing repeated combining marks, ZWNJ/ZWJ normalization, misplaced
matra reordering, and boundary zero-width/BOM trimming.

Rule order and interpretations are documented in DECISIONS.md (D13).
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass

VIRAMA = "\u094d"
NUKTA = "\u093c"
ZWNJ = "\u200c"
ZWJ = "\u200d"
BOM = "\ufeff"
ZWSP = "\u200b"

BOUNDARY_ZERO_WIDTH = frozenset({BOM, ZWSP, ZWNJ, ZWJ})
MOJIBAKE_KEY_LENGTH = 3


@dataclass(frozen=True)
class RepairEvent:
    """One recorded repair performed by :func:`repair_unicode`.

    Attributes:
        original: Substring before the repair.
        repaired: Substring after the repair.
        rule: Human-readable rule name (e.g. ``"nfc_normalize"``).
        offset: Character offset in the text on which the rule ran (after any
            earlier rules in the same call).
    """

    original: str
    repaired: str
    rule: str
    offset: int


# Curated mojibake table: UTF-8 bytes of Devanagari characters decoded as
# Windows-1252 (cp1252), e.g. "अ" (E0 A4 85) -> "à¤…". Each entry maps the
# three-character mojibake sequence to its Devanagari character. Characters
# whose UTF-8 bytes hit cp1252-undefined bytes (ए, ऐ, झ, ु, ँ, ्) are
# intentionally omitted because the replacement character makes them ambiguous
# (precision over recall). Every entry is listed in DECISIONS.md D13.
_MOJIBAKE_MAP: dict[str, str] = {
    "\xe0\xa4\u2026": "\u0905",
    "\xe0\xa4\u2020": "\u0906",
    "\xe0\xa4\u2021": "\u0907",
    "\xe0\xa4\u02c6": "\u0908",
    "\xe0\xa4\u2030": "\u0909",
    "\xe0\xa4\u0160": "\u090a",
    "\xe0\xa4\u2039": "\u090b",
    "\xe0\xa4\u201c": "\u0913",
    "\xe0\xa4\u201d": "\u0914",
    "\xe0\xa4\u2022": "\u0915",
    "\xe0\xa4\u2013": "\u0916",
    "\xe0\xa4\u2014": "\u0917",
    "\xe0\xa4\u02dc": "\u0918",
    "\xe0\xa4\u2122": "\u0919",
    "\xe0\xa4\u0161": "\u091a",
    "\xe0\xa4\u203a": "\u091b",
    "\xe0\xa4\u0153": "\u091c",
    "\xe0\xa4\u017e": "\u091e",
    "\xe0\xa4\u0178": "\u091f",
    "\xe0\xa4\xa0": "\u0920",
    "\xe0\xa4\xa1": "\u0921",
    "\xe0\xa4\xa2": "\u0922",
    "\xe0\xa4\xa3": "\u0923",
    "\xe0\xa4\xa4": "\u0924",
    "\xe0\xa4\xa5": "\u0925",
    "\xe0\xa4\xa6": "\u0926",
    "\xe0\xa4\xa7": "\u0927",
    "\xe0\xa4\xa8": "\u0928",
    "\xe0\xa4\xaa": "\u092a",
    "\xe0\xa4\xab": "\u092b",
    "\xe0\xa4\xac": "\u092c",
    "\xe0\xa4\xad": "\u092d",
    "\xe0\xa4\xae": "\u092e",
    "\xe0\xa4\xaf": "\u092f",
    "\xe0\xa4\xb0": "\u0930",
    "\xe0\xa4\xb2": "\u0932",
    "\xe0\xa4\xb5": "\u0935",
    "\xe0\xa4\xb6": "\u0936",
    "\xe0\xa4\xb7": "\u0937",
    "\xe0\xa4\xb8": "\u0938",
    "\xe0\xa4\xb9": "\u0939",
    "\xe0\xa4\xbe": "\u093e",
    "\xe0\xa4\xbf": "\u093f",
    "\xe0\xa5\u20ac": "\u0940",
    "\xe0\xa5\u201a": "\u0942",
    "\xe0\xa5\u0192": "\u0943",
    "\xe0\xa5\u2021": "\u0947",
    "\xe0\xa5\u02c6": "\u0948",
    "\xe0\xa5\u2039": "\u094b",
    "\xe0\xa5\u0152": "\u094c",
    "\xe0\xa4\u201a": "\u0902",
    "\xe0\xa4\u0192": "\u0903",
    "\xe0\xa4\xbc": "\u093c",
    "\xe0\xa5\xa4": "\u0964",
    "\xe0\xa5\xa6": "\u0966",
    "\xe0\xa5\xa7": "\u0967",
    "\xe0\xa5\xa8": "\u0968",
    "\xe0\xa5\xa9": "\u0969",
    "\xe0\xa5\xaa": "\u096a",
    "\xe0\xa5\xab": "\u096b",
    "\xe0\xa5\xac": "\u096c",
    "\xe0\xa5\xad": "\u096d",
    "\xe0\xa5\xae": "\u096e",
    "\xe0\xa5\xaf": "\u096f",
}


def _is_devanagari(ch: str) -> bool:
    """Return True for characters in the Devanagari Unicode block."""
    return "\u0900" <= ch <= "\u097f"


def _is_devanagari_letter(ch: str) -> bool:
    """Return True for Devanagari letters (category L*)."""
    return _is_devanagari(ch) and unicodedata.category(ch).startswith("L")


def _is_devanagari_consonant(ch: str) -> bool:
    """Return True for Devanagari consonants (including precomposed nukta)."""
    code = ord(ch)
    return 0x0915 <= code <= 0x0939 or 0x0958 <= code <= 0x095F


def _is_devanagari_combining_mark(ch: str) -> bool:
    """Return True for Devanagari nonspacing/spacing combining marks."""
    return _is_devanagari(ch) and unicodedata.category(ch) in {"Mn", "Mc"}


def _is_vowel_sign(ch: str) -> bool:
    """Return True for dependent Devanagari vowel signs (matras)."""
    return "\u093e" <= ch <= "\u094c"


def _has_attached_base(text: str, index: int) -> bool:
    """Return True if the matra at ``index`` follows its consonant base."""
    if index <= 0:
        return False
    previous = text[index - 1]
    if _is_devanagari_consonant(previous):
        return True
    if previous == NUKTA and index >= 2 and _is_devanagari_consonant(text[index - 2]):
        return True
    return False


def _cluster_end(text: str, consonant_index: int) -> int:
    """Return the exclusive end offset of the consonant cluster at ``index``."""
    length = len(text)
    end = consonant_index + 1
    if end < length and text[end] == NUKTA:
        end += 1
    while end < length and text[end] == VIRAMA:
        next_index = end + 1
        if next_index < length and text[next_index] in {ZWNJ, ZWJ}:
            next_index += 1
        if next_index < length and _is_devanagari_consonant(text[next_index]):
            end = next_index + 1
            if end < length and text[end] == NUKTA:
                end += 1
        else:
            break
    return end


def _apply_nfc(text: str, events: list[RepairEvent]) -> str:
    """Rule 1: NFC-normalize the whole string (event spans whole input)."""
    normalized = unicodedata.normalize("NFC", text)
    if normalized != text:
        events.append(
            RepairEvent(original=text, repaired=normalized, rule="nfc_normalize", offset=0)
        )
    return normalized


def _apply_mojibake(text: str, events: list[RepairEvent]) -> str:
    """Rule 2: replace curated cp1252 mojibake sequences with Devanagari."""
    out: list[str] = []
    i = 0
    length = len(text)
    while i < length:
        chunk = text[i : i + MOJIBAKE_KEY_LENGTH]
        replacement = _MOJIBAKE_MAP.get(chunk)
        if replacement is not None:
            events.append(
                RepairEvent(
                    original=chunk,
                    repaired=replacement,
                    rule="mojibake_fix",
                    offset=i,
                )
            )
            out.append(replacement)
            i += MOJIBAKE_KEY_LENGTH
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def _collapse_combining_marks(text: str, events: list[RepairEvent]) -> str:
    """Rule 3: collapse consecutive identical Devanagari combining marks."""
    out: list[str] = []
    i = 0
    length = len(text)
    while i < length:
        ch = text[i]
        if _is_devanagari_combining_mark(ch):
            j = i + 1
            while j < length and text[j] == ch:
                j += 1
            if j - i > 1:
                events.append(
                    RepairEvent(
                        original=text[i:j],
                        repaired=ch,
                        rule="collapse_combining_marks",
                        offset=i,
                    )
                )
            out.append(ch)
            i = j
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _remove_zwj(text: str, events: list[RepairEvent]) -> str:
    """Rule 4a: remove ZWJ entirely (Nepali does not use it meaningfully)."""
    out: list[str] = []
    i = 0
    length = len(text)
    while i < length:
        if text[i] == ZWJ:
            j = i + 1
            while j < length and text[j] == ZWJ:
                j += 1
            events.append(
                RepairEvent(original=text[i:j], repaired="", rule="zwj_remove", offset=i)
            )
            i = j
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def _normalize_zwnj(text: str, events: list[RepairEvent]) -> str:
    """Rule 4b: keep ZWNJ only after a virama before a letter; remove between letters."""
    out: list[str] = []
    i = 0
    length = len(text)
    while i < length:
        if text[i] != ZWNJ:
            out.append(text[i])
            i += 1
            continue
        j = i + 1
        while j < length and text[j] == ZWNJ:
            j += 1
        run = text[i:j]
        previous = text[i - 1] if i > 0 else ""
        following = text[j] if j < length else ""
        if previous == VIRAMA and _is_devanagari_letter(following):
            # Legitimate ZWNJ after a conjunct/virama: keep one.
            out.append(ZWNJ)
            if len(run) > 1:
                events.append(
                    RepairEvent(original=run, repaired=ZWNJ, rule="zwnj_remove", offset=i)
                )
        elif _is_devanagari_letter(previous) and _is_devanagari_letter(following):
            events.append(RepairEvent(original=run, repaired="", rule="zwnj_remove", offset=i))
        else:
            # Not between two Devanagari letters and not after a virama: leave as-is.
            out.append(run)
        i = j
    return "".join(out)


def _reorder_misplaced_matras(text: str, events: list[RepairEvent]) -> str:
    """Rule 5: move misplaced vowel signs after their following consonant cluster."""
    out: list[str] = []
    i = 0
    length = len(text)
    while i < length:
        ch = text[i]
        if (
            _is_vowel_sign(ch)
            and not _has_attached_base(text, i)
            and i + 1 < length
            and _is_devanagari_consonant(text[i + 1])
        ):
            end = _cluster_end(text, i + 1)
            cluster = text[i + 1 : end]
            out.append(cluster)
            out.append(ch)
            events.append(
                RepairEvent(
                    original=text[i:end],
                    repaired=cluster + ch,
                    rule="matra_reorder",
                    offset=i,
                )
            )
            i = end
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _trim_boundary_zero_width(text: str, events: list[RepairEvent]) -> str:
    """Rule 6: trim zero-width characters and BOM at string boundaries."""
    length = len(text)
    start = 0
    while start < length and text[start] in BOUNDARY_ZERO_WIDTH:
        start += 1
    end = length
    while end > start and text[end - 1] in BOUNDARY_ZERO_WIDTH:
        end -= 1
    if start > 0:
        events.append(
            RepairEvent(
                original=text[:start],
                repaired="",
                rule="trim_boundary_zero_width",
                offset=0,
            )
        )
    if end < length:
        events.append(
            RepairEvent(
                original=text[end:],
                repaired="",
                rule="trim_boundary_zero_width",
                offset=end,
            )
        )
    return text[start:end]


def repair_unicode(text: str) -> tuple[str, list[RepairEvent]]:
    """Repair broken Unicode in ``text`` and record every change.

    Applies, in order: NFC normalization; curated mojibake replacements;
    collapsing repeated combining marks; ZWNJ removal (unless it follows a
    virama) and full ZWJ removal; swapping misplaced vowel signs (matras) that
    appear before their consonant; and trimming zero-width characters/BOM at
    string boundaries. Valid Devanagari, ASCII, and Latin text are untouched.

    Args:
        text: Input text in Unicode.

    Returns:
        ``(repaired_text, events)`` where ``events`` records each change in
        application order. Calling the function on its own output returns the
        same text with no events.
    """
    events: list[RepairEvent] = []
    current = _apply_nfc(text, events)
    current = _apply_mojibake(current, events)
    current = _collapse_combining_marks(current, events)
    current = _remove_zwj(current, events)
    current = _normalize_zwnj(current, events)
    while True:
        events_before = len(events)
        current = _reorder_misplaced_matras(current, events)
        current = _collapse_combining_marks(current, events)
        if len(events) == events_before:
            break
    current = _trim_boundary_zero_width(current, events)
    return current, events
