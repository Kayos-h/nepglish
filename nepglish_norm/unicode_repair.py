"""Unicode repair for Nepali Devanagari and mixed NepGlish text.

Stage 1 of the normalization pipeline. Applies six ordered, idempotent and
conservative rules (precision over recall): NFC normalization, curated mojibake
fixes, collapsing repeated combining marks, ZWNJ/ZWJ normalization, misplaced
matra reordering, and boundary zero-width/BOM trimming.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RepairEvent:
    """One recorded repair performed by :func:`repair_unicode`.

    Attributes:
        original: Substring before the repair.
        repaired: Substring after the repair.
        rule: Human-readable rule name (e.g. ``"nfc_normalize"``).
        offset: Character offset in the input where the change occurred.
    """

    original: str
    repaired: str
    rule: str
    offset: int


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
    raise NotImplementedError
