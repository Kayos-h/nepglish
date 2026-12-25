"""Targeted deterministic water-context cues for ambiguous Latin ``pani``.

``pani`` is ambiguous between Nepali ``पनि`` ("also") and ``पानी`` ("water").
Core ``normalize()`` deliberately leaves it unresolved without opt-in context
so the default behavior and v1-v4 benchmarks stay unchanged. The local UI and
the deterministic English helper use these narrow, curated cues to resolve
``pani`` to ``पानी``/``water`` only when the surrounding tokens clearly signal
water (``pani ko bottle``, ``pani ko glass``, ``pani khanu``, ``pani paryo``,
``tato pani``, etc.); bare ``pani`` and non-water contexts stay unresolved.
"""

from __future__ import annotations

from nepglish_norm.tokenizer import Token

WATER_PRONUNCIATIONS = frozenset({"pani", "paani"})

WATER_CONTAINER_NOUNS = frozenset(
    {
        "bottle",
        "glass",
        "cup",
        "mug",
        "jug",
        "jar",
        "pot",
        "bucket",
        "can",
        "tank",
        "flask",
        "tumbler",
        "kettle",
        "packet",
        "pouch",
        "बोतल",
        "गिलास",
        "कप",
        "मग",
        "जग",
        "बाल्टिन",
        "बट्टा",
        "ट्याङ्की",
        "भाँडो",
        "प्याकेट",
    }
)

WATER_NEXT_CUES = frozenset(
    {
        "khanu",
        "khau",
        "khane",
        "khayo",
        "khayera",
        "piu",
        "piuna",
        "piun",
        "piune",
        "piyo",
        "piyera",
        "paryo",
        "parcha",
        "parchha",
        "chahiyo",
        "chahincha",
        "chahinchha",
        "aayo",
        "aauchha",
        "aaucha",
        "lagnu",
        "lagyo",
        "lagcha",
        "laga",
        "tato",
        "sital",
        "sito",
        "sasto",
        "mahango",
        "puri",
        "kharcha",
        "bhayo",
        "bhanne",
        "boknu",
        "bokyo",
        "halnu",
        "halyo",
        "खानु",
        "खाऊ",
        "खाने",
        "खायो",
        "पिउनु",
        "पिउने",
        "पियो",
        "पर्‍यो",
        "पर्छ",
        "चाहियो",
        "चाहिन्छ",
        "आयो",
        "आउँछ",
        "तातो",
        "सितल",
        "सस्तो",
        "महँगो",
        "पुरी",
        "खर्च",
        "भयो",
        "बोक्नु",
        "हाल्नु",
    }
)

WATER_PREV_CUES = frozenset(
    {
        "tato",
        "sital",
        "sito",
        "sasto",
        "mahango",
        "khane",
        "piune",
        "bottle",
        "glass",
        "cup",
        "तातो",
        "सितल",
        "सस्तो",
        "महँगो",
        "खाने",
        "पिउने",
        "बोतल",
        "गिलास",
    }
)


def _lower(text: str) -> str:
    """Lowercase and strip a token for cue matching."""
    return text.strip().lower()


def is_latin_water_token(token: Token) -> bool:
    """Return True when the token is a Latin spelling of ambiguous ``pani``."""
    return token.script == "latin" and _lower(token.text) in WATER_PRONUNCIATIONS


def water_context_reason(tokens: list[Token], index: int) -> str | None:
    """Return a short cue description when ``tokens[index]`` is water-context pani.

    Cues (all deterministic and narrow):
      * ``pani ko <container/object>`` (e.g. bottle, glass, cup, बोतल)
      * ``pani <water verb/state/container>`` (e.g. khanu, paryo, bottle)
      * ``<temperature/container cue> pani`` (e.g. tato pani)
    """
    if index < 0 or index >= len(tokens):
        return None
    token = tokens[index]
    if not is_latin_water_token(token):
        return None
    next_text = _lower(tokens[index + 1].text) if index + 1 < len(tokens) else ""
    next2_text = _lower(tokens[index + 2].text) if index + 2 < len(tokens) else ""
    prev_text = _lower(tokens[index - 1].text) if index > 0 else ""
    if next_text in {"ko", "को"} and next2_text in WATER_CONTAINER_NOUNS:
        return f"pani + {next_text} + {next2_text} container"
    if next_text in WATER_NEXT_CUES or next_text in WATER_CONTAINER_NOUNS:
        return f"pani + {next_text} drink/container cue"
    if prev_text in WATER_PREV_CUES:
        return f"{prev_text} + pani temperature/container cue"
    return None
