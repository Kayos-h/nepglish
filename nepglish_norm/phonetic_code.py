"""Phonetic variant codes for Romanized and Devanagari Nepali words.

Stage 4 of the normalization pipeline and the heart of variant matching.
Ordered rules turn any spelling variant into a short uppercase consonant code.
The code is the key used to look up canonical Devanagari forms in the Phonetic
Variant Dictionary.

Rule rationale (WHY) is recorded in DECISIONS.md:
- D5: the ``v -> b`` merge and ``x -> chh`` convention required by the
  mandatory spelling families, and their English-wordlist guard in normalize.
- D15: full rule interpretation (Devanagari transliteration, ``f -> ph``,
  ``z -> j``, digits, vowel dropping, length cap).
- D20: word-final short-a schwa trimming aligns Devanagari inherent ``a``
  with Romanized final ``a``/``aa`` (``काम`` and ``kaam`` both code ``KM``).
"""

from __future__ import annotations

MAX_CODE_LENGTH = 6
"""Maximum number of symbols in a phonetic code (first 4 + last 2 if longer)."""

FIRST_PART_LENGTH = 4
"""Number of leading symbols kept when a code exceeds ``MAX_CODE_LENGTH``."""

LAST_PART_LENGTH = 2
"""Number of trailing symbols kept when a code exceeds ``MAX_CODE_LENGTH``."""

VIRAMA = "\u094d"
NUKTA = "\u093c"
ZWNJ = "\u200c"
ZWJ = "\u200d"

# Devanagari consonants -> Roman consonant (without inherent vowel). Includes
# precomposed nukta letters U+0958..U+095F so both forms transliterate alike.
# This transliteration exists ONLY for code generation (D15).
_DEVANAGARI_CONSONANTS: dict[str, str] = {
    "क": "k",
    "ख": "kh",
    "ग": "g",
    "घ": "gh",
    "ङ": "ng",
    "च": "ch",
    "छ": "chh",
    "ज": "j",
    "झ": "jh",
    "ञ": "ny",
    "ट": "t",
    "ठ": "th",
    "ड": "d",
    "ढ": "dh",
    "ण": "n",
    "त": "t",
    "थ": "th",
    "द": "d",
    "ध": "dh",
    "न": "n",
    "प": "p",
    "फ": "ph",
    "ब": "b",
    "भ": "bh",
    "म": "m",
    "य": "y",
    "र": "r",
    "ल": "l",
    "व": "v",
    "श": "sh",
    "ष": "sh",
    "स": "s",
    "ह": "h",
    "\u0958": "q",
    "\u0959": "kh",
    "\u095a": "g",
    "\u095b": "z",
    "\u095c": "r",
    "\u095d": "rh",
    "\u095e": "f",
    "\u095f": "y",
}

# Nukta combinations written as base consonant + U+093C (nukta).
_DEVANAGARI_NUKTA_FORMS: dict[str, str] = {
    "क": "q",
    "ख": "kh",
    "ग": "g",
    "ज": "z",
    "ड": "r",
    "ढ": "rh",
    "फ": "f",
    "य": "y",
}

_DEVANAGARI_VOWELS: dict[str, str] = {
    "अ": "a",
    "आ": "aa",
    "इ": "i",
    "ई": "ii",
    "उ": "u",
    "ऊ": "uu",
    "ऋ": "ri",
    "ए": "e",
    "ऐ": "ai",
    "ओ": "o",
    "औ": "au",
}

_DEVANAGARI_MATRAS: dict[str, str] = {
    "ा": "aa",
    "ि": "i",
    "ी": "ii",
    "ु": "u",
    "ू": "uu",
    "ृ": "ri",
    "े": "e",
    "ै": "ai",
    "ो": "o",
    "ौ": "au",
}

_DEVANAGARI_MISC: dict[str, str] = {"ं": "n", "ँ": "n", "ः": "h"}

_DEVANAGARI_DIGITS: dict[str, str] = {
    chr(0x0966 + offset): str(offset) for offset in range(10)
}

# Step 2 (D5/D15): normalize spelling digraphs/trigraphs before vowel dropping.
# Order matters: x expands first, then chh before ch, then the remaining pairs.
_DIGRAPH_REPLACEMENTS: tuple[tuple[str, str], ...] = (
    ("x", "chh"),  # informal Romanized Nepali: x stands for chh/ksh (D5)
    ("chh", "C"),
    ("ch", "C"),
    ("kh", "K"),
    ("gh", "G"),
    ("bh", "B"),
    ("vh", "B"),  # D5: bh variant
    ("ph", "F"),
    ("th", "T"),
    ("dh", "D"),
    ("sh", "S"),
    ("ss", "S"),
    ("aa", "A"),
    ("ee", "I"),
    ("ii", "I"),
    ("oo", "U"),
    ("uu", "U"),
    ("au", "O"),
    ("ou", "O"),
    ("ai", "E"),
)

# Step 3: merge aspirated/unaspirated pairs and spelling-equivalent letters.
# D5: v merges into b (B) so vayena/vhayena/bhayena share a code; w stays V.
# D15: f is treated as ph (F->P), z as j (J) for Romanized Nepali variants.
_CONSONANT_MAP: dict[str, str] = {
    "k": "K",
    "K": "K",
    "g": "G",
    "G": "G",
    "c": "C",
    "C": "C",
    "j": "J",
    "J": "J",
    "t": "T",
    "T": "T",
    "d": "D",
    "D": "D",
    "p": "P",
    "F": "P",
    "f": "P",
    "b": "B",
    "B": "B",
    "s": "S",
    "S": "S",
    "m": "M",
    "n": "N",
    "l": "L",
    "r": "R",
    "w": "V",
    "v": "B",
    "y": "Y",
    "h": "H",
    "z": "J",
}

_VOWELS = frozenset("aeiouAEIOU")
_FINAL_SCHWA_SYMBOLS = frozenset({"a", "A"})


def _transliterate_devanagari(text: str) -> str:
    """Losslessly Romanize Devanagari characters; leave other characters as-is."""
    out: list[str] = []
    i = 0
    length = len(text)
    while i < length:
        ch = text[i]
        consonant = _DEVANAGARI_CONSONANTS.get(ch)
        if consonant is not None:
            j = i + 1
            if j < length and text[j] == NUKTA:
                consonant = _DEVANAGARI_NUKTA_FORMS.get(ch, consonant)
                j += 1
            if j < length and text[j] == VIRAMA:
                # Virama suppresses the inherent vowel.
                out.append(consonant)
                i = j + 1
                if i < length and text[i] in {ZWNJ, ZWJ}:
                    i += 1
                continue
            matra = _DEVANAGARI_MATRAS.get(text[j]) if j < length else None
            if matra is not None:
                out.append(consonant)
                out.append(matra)
                i = j + 1
                continue
            out.append(consonant)
            out.append("a")
            i = j
            continue
        vowel = _DEVANAGARI_VOWELS.get(ch)
        if vowel is not None:
            out.append(vowel)
            i += 1
            continue
        matra = _DEVANAGARI_MATRAS.get(ch)
        if matra is not None:
            out.append(matra)
            i += 1
            continue
        misc = _DEVANAGARI_MISC.get(ch)
        if misc is not None:
            out.append(misc)
            i += 1
            continue
        digit = _DEVANAGARI_DIGITS.get(ch)
        if digit is not None:
            out.append(digit)
            i += 1
            continue
        if ch in {VIRAMA, NUKTA, ZWNJ, ZWJ}:
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def phonetic_code(word: str) -> str:
    """Return the phonetic variant code for a single word.

    Rules, applied in order: lowercase (with a lossless Devanagari-to-Roman
    transliteration used only for code generation); normalize digraphs and
    trigraphs (``chh/ch -> C``, ``x -> C``, ``kh -> K``, ``gh -> G``,
    ``bh/vh -> B``, ``ph -> F``, ``th -> T``, ``dh -> D``, ``sh/ss -> S``,
    ``aa -> A``, ``ee/ii -> I``, ``oo/uu -> U``, ``au/ou -> O``, ``ai -> E``);
    merge consonants (aspirated/unaspirated pairs, and ``v -> b`` into ``B``);
    drop word-internal vowels while keeping the first and last symbols; trim a
    final short-a schwa (``a``/``A``) when the code has more than one symbol
    and the preceding symbol is not a vowel (D20); collapse consecutive
    repeats; cap at six symbols (first 4 + last 2); return uppercase. An empty
    input returns ``""``.

    Args:
        word: A single Latin or Devanagari word (no whitespace).

    Returns:
        The uppercase phonetic code, or ``""`` for empty input.
    """
    if not word:
        return ""
    # Rule 1 (D15): Romanize Devanagari only for code generation, then lowercase.
    text = _transliterate_devanagari(word).lower()
    # Rule 2 (D5/D15): normalize digraphs/trigraphs before vowel dropping.
    for pattern, replacement in _DIGRAPH_REPLACEMENTS:
        text = text.replace(pattern, replacement)
    # Rule 3 (D5/D15): merge consonant pairs into single symbols.
    text = "".join(_CONSONANT_MAP.get(ch, ch) for ch in text)
    # Rule 4 (D15): drop word-internal vowels, keep the first and last symbols.
    last_index = len(text) - 1
    symbols = [
        ch
        for index, ch in enumerate(text)
        if not (ch in _VOWELS and 0 < index < last_index)
    ]
    # Rule 4b (D20): drop a word-final short-a schwa (inherent Devanagari 'a'
    # or typed final 'a'/'aa') when the code has >1 symbol and the preceding
    # symbol is a consonant, so काम/kaam, भएन/bhaena and नाम/naam share codes.
    # Final i/e/o/u and single-symbol codes are kept unchanged.
    if (
        len(symbols) > 1
        and symbols[-1] in _FINAL_SCHWA_SYMBOLS
        and symbols[-2] not in _VOWELS
    ):
        symbols.pop()
    # Rule 5 (D15): collapse consecutive repeated symbols.
    collapsed: list[str] = []
    for ch in symbols:
        if not collapsed or collapsed[-1] != ch:
            collapsed.append(ch)
    code = "".join(collapsed)
    # Rule 6 (D15): cap at six symbols, keeping the first 4 + last 2.
    if len(code) > MAX_CODE_LENGTH:
        code = code[:FIRST_PART_LENGTH] + code[-LAST_PART_LENGTH:]
    # Rule 7 (D15): return uppercase.
    return code.upper()
