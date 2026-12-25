"""NepGlish text normalization and script disambiguation.

Public package interface for ``nepglish_norm``. See README.md for the full
pipeline overview, DECISIONS.md for rule-level rationale, and LIMITATIONS.md
for what the package does not solve.
"""

from nepglish_norm.normalize import NormalizationResult, Replacement, normalize
from nepglish_norm.phonetic_code import phonetic_code
from nepglish_norm.preeti_convert import is_preeti, preeti_to_unicode
from nepglish_norm.speech_norm import (
    normalize_for_speech,
    post_asr_normalize,
    pre_tts_normalize,
)
from nepglish_norm.tokenizer import Token, tokenize
from nepglish_norm.unicode_repair import RepairEvent, repair_unicode
from nepglish_norm.variant_dictionary import VariantDictionary, expand_from_corpus

__version__ = "0.4.0"

__all__ = [
    "NormalizationResult",
    "Replacement",
    "RepairEvent",
    "Token",
    "VariantDictionary",
    "__version__",
    "expand_from_corpus",
    "is_preeti",
    "normalize",
    "normalize_for_speech",
    "phonetic_code",
    "post_asr_normalize",
    "pre_tts_normalize",
    "preeti_to_unicode",
    "repair_unicode",
    "tokenize",
]
