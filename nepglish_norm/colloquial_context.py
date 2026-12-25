"""Targeted UI-side colloquial Nepali surface/phrase cues.

Core ``normalize()`` and the shipped v4 surface lexicon/benchmarks stay
unchanged. The local UI applies these explicit, deterministic mappings for
common colloquial spellings that the core lexicon does not cover:

* ``tiye`` -> ``थिएँ``
* ``ka`` before a verb (``gayo``/``gaye``/``cha``/``x`` ...) -> ``कहाँ``
  (otherwise core ``का`` stays as-is)
* ``mani`` after an account/location word (e.g. ``khata mani``) -> ``मा नि``
* phrase ``gai sakyo`` / ``gayi sakyo`` -> ``गइसक्यो``
"""

from __future__ import annotations

from dataclasses import dataclass

from nepglish_norm.tokenizer import Token


@dataclass(frozen=True)
class ColloquialCue:
    """One deterministic colloquial surface/phrase override."""

    output: str
    rule: str
    status: str
    reason: str
    consume: int = 1


KA_NEXT_VERBS = frozenset(
    {
        "gayo",
        "gaye",
        "gai",
        "gaya",
        "cha",
        "chha",
        "x",
        "xa",
        "xaina",
        "chhaina",
        "bhayo",
        "paryo",
        "hola",
        "huncha",
        "hunchha",
        "jancha",
        "jaancha",
        "aaucha",
        "aayo",
    }
)

MANI_PREV_LOCATION_CUES = frozenset(
    {
        "khata",
        "account",
        "ghar",
        "bank",
        "bazar",
        "kathmandu",
        "desh",
        "gaun",
        "sahar",
        "office",
        "school",
        "college",
        "bato",
        "sadak",
        "mobile",
        "email",
        "phone",
        "card",
        "bag",
        "bottle",
        "pasal",
        "galli",
        "town",
        "city",
        "village",
        "खाता",
        "घर",
        "बैंक",
        "बजार",
        "काठमाडौं",
        "देश",
        "गाउँ",
        "शहर",
        "अफिस",
        "स्कुल",
        "कलेज",
        "बाटो",
        "सडक",
        "मोबाइल",
        "इमेल",
        "फोन",
        "कार्ड",
        "झोला",
        "बोतल",
        "पसल",
        "गल्ली",
    }
)

GAI_PREFIXES = frozenset({"gai", "gayi"})


def _lower(token: Token) -> str:
    """Lowercase/strip a token for cue matching."""
    return token.text.strip().lower()


def colloquial_cue(tokens: list[Token], index: int) -> ColloquialCue | None:
    """Return a deterministic colloquial cue for ``tokens[index]`` if one applies."""
    if index < 0 or index >= len(tokens):
        return None
    token = tokens[index]
    if token.script != "latin":
        return None
    word = _lower(token)
    next_word = _lower(tokens[index + 1]) if index + 1 < len(tokens) else ""
    prev_word = _lower(tokens[index - 1]) if index > 0 else ""

    if word == "tiye":
        return ColloquialCue(
            output="थिएँ",
            rule="colloquial_surface",
            status="Resolved (colloquial surface)",
            reason="Exact colloquial surface mapping: 'tiye' → 'थिएँ'.",
        )
    if word == "ka" and next_word in KA_NEXT_VERBS:
        return ColloquialCue(
            output="कहाँ",
            rule="colloquial_surface",
            status="Resolved (colloquial surface)",
            reason=(
                f"Colloquial context mapping: 'ka' before verb '{next_word}' "
                "→ 'कहाँ' (not core 'का')."
            ),
        )
    if word == "mani" and prev_word in MANI_PREV_LOCATION_CUES:
        return ColloquialCue(
            output="मा नि",
            rule="colloquial_surface",
            status="Resolved (colloquial surface)",
            reason=(
                f"Colloquial location/account mapping: '{prev_word} mani' "
                "→ '... मा नि'."
            ),
        )
    if word in GAI_PREFIXES and next_word == "sakyo":
        return ColloquialCue(
            output="गइसक्यो",
            rule="colloquial_phrase",
            status="Resolved (colloquial phrase)",
            reason=f"Colloquial phrase mapping: '{word} sakyo' → 'गइसक्यो'.",
            consume=2,
        )
    return None
