"""Read-only inspection layer for the local web playground (v0.4.0).

This module does not alter normalization behavior. It re-runs the exact public
pipeline (Unicode repair -> Preeti conversion -> tokenizer -> per-token
decisions) and records per-token provenance so the local UI can explain every
decision: surface-lexicon hit, phonetic-code PVD, English guard, unresolved
reason, or context tie-breaker.
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import nepglish_norm
from nepglish_norm.bigram_context import BigramModel, load_bigram_model
from nepglish_norm.colloquial_context import ColloquialCue, colloquial_cue
from nepglish_norm.normalize import (
    CONFIDENCE_THRESHOLD,
    DEFAULT_PVD_PATH,
    LONG_TEXT_THRESHOLD,
    RULE_BELOW,
    RULE_CONTEXT,
    RULE_CORPUS_CONTEXT,
    RULE_ENGLISH,
    RULE_MISS,
    RULE_PVD,
    NormalizationResult,
    _decide_latin,
    _load_default_pvd,
    _split_chunks,
    normalize,
)
from nepglish_norm.phonetic_code import phonetic_code
from nepglish_norm.preeti_convert import is_preeti, preeti_to_unicode
from nepglish_norm.speech_norm import apply_speech_postprocessing, normalize_for_speech
from nepglish_norm.surface_lexicon import SurfaceLexicon, load_surface_lexicon
from nepglish_norm.tokenizer import Token, tokenize
from nepglish_norm.translate import translate_text
from nepglish_norm.typo_correction import TypoCorrection, correct_typo
from nepglish_norm.unicode_repair import RepairEvent, repair_unicode
from nepglish_norm.variant_dictionary import DEFAULT_SEED_PATH, VariantDictionary
from nepglish_norm.water_context import water_context_reason

Mode = Literal["standard", "pre_tts", "post_asr"]
PvdChoice = Literal["v4_default", "v4_no_surface", "seed_legacy", "corpus_v3_legacy"]
_WATER_CUE_STATUS = "Context-disambiguated (water cue)"

ENGINE_LABELS: dict[str, str] = {
    "v4_default": "v4 default (surface_lexicon on)",
    "v4_no_surface": "v4 without surface_lexicon",
    "seed_legacy": "seed legacy",
    "corpus_v3_legacy": "corpus v3 legacy",
}

ENGINE_DESCRIPTIONS: dict[str, str] = {
    "v4_default": (
        "Shipped v0.4.0 default: calibrated corpus PVD v4 + exact-spelling surface lexicon."
    ),
    "v4_no_surface": (
        "Calibrated corpus PVD v4 with the surface lexicon disabled "
        "(phonetic-code lookup only)."
    ),
    "seed_legacy": (
        "Synthetic seed PVD (866 entries), surface lexicon off — v1/v2 baseline behavior."
    ),
    "corpus_v3_legacy": (
        "Real-corpus PVD v3 (uncalibrated, 9,685 codes), surface lexicon off — "
        "legacy evaluation path."
    ),
}

MODE_LABELS: dict[str, str] = {
    "standard": "Standard",
    "pre_tts": "--speech-mode pre_tts",
    "post_asr": "--speech-mode post_asr",
}

PRESETS: list[dict[str, str | None]] = [
    {
        "id": "mixed_chat",
        "label": "Mixed chat",
        "text": "bhai k bhane chai? mero account ko balance kati cha. pani ko bottle",
        "mode": "standard",
    },
    {
        "id": "english_heavy",
        "label": "English-heavy",
        "text": (
            "Please check the meeting notes, upload the updated playlist on Facebook, "
            "and share the link in the comments."
        ),
        "mode": "standard",
    },
    {
        "id": "preeti",
        "label": "Preeti",
        "text": "d]/f] vftfsf] Aofn]G; slt 5<",
        "mode": "standard",
    },
    {
        "id": "broken_unicode",
        "label": "Broken Unicode / ZWJ",
        "text": "गर्\u200dयो \u00e0\u00a4\u2022\u00e0\u00a4\u00be\u00e0\u00a4\u00ae",
        "mode": "standard",
    },
    {
        "id": "speech_symbols",
        "label": "Speech 10:30 / ₹250 / emoji",
        "text": "aaja 10:30 baje meeting cha, mero balance ₹250 cha 😊",
        "mode": "pre_tts",
    },
]

_CORPUS_V3_PATH = Path(__file__).resolve().parent.parent / "data" / "pvd_corpus_v3.json"


@dataclass(frozen=True)
class EngineSelection:
    """Resolved engine selection for the playground."""

    choice: str
    label: str
    description: str
    pvd: VariantDictionary | None
    use_surface_lexicon: bool
    pvd_file: str


@dataclass(frozen=True)
class _TokenContext:
    """Per-call state shared by token inspection."""

    pvd: VariantDictionary
    surface: SurfaceLexicon | None
    confidence_threshold: float
    context_disambiguate: bool
    corpus_context: bool
    bigram_model: BigramModel | None
    preeti_applied: bool
    typo_recovery: bool


@lru_cache(maxsize=8)
def _load_pvd_file(path_text: str) -> VariantDictionary:
    """Load and cache a PVD JSON file by absolute path."""
    return VariantDictionary.load(Path(path_text))


@lru_cache(maxsize=2)
def _surface_lexicon() -> SurfaceLexicon:
    """Load the shipped surface lexicon lazily."""
    return load_surface_lexicon()


def _validate_mode(mode: str) -> Mode:
    """Validate and narrow a mode string to the UI ``Mode`` literal."""
    if mode == "standard":
        return "standard"
    if mode == "pre_tts":
        return "pre_tts"
    if mode == "post_asr":
        return "post_asr"
    raise ValueError(f"unsupported mode: {mode!r} (expected standard, pre_tts, or post_asr)")


def resolve_engine(choice: str) -> EngineSelection:
    """Resolve a UI PVD/lexicon selector into a concrete engine configuration."""
    if choice == "v4_default":
        return EngineSelection(
            choice=choice,
            label=ENGINE_LABELS[choice],
            description=ENGINE_DESCRIPTIONS[choice],
            pvd=None,
            use_surface_lexicon=True,
            pvd_file=DEFAULT_PVD_PATH.name,
        )
    if choice == "v4_no_surface":
        return EngineSelection(
            choice=choice,
            label=ENGINE_LABELS[choice],
            description=ENGINE_DESCRIPTIONS[choice],
            pvd=None,
            use_surface_lexicon=False,
            pvd_file=DEFAULT_PVD_PATH.name,
        )
    if choice == "seed_legacy":
        return EngineSelection(
            choice=choice,
            label=ENGINE_LABELS[choice],
            description=ENGINE_DESCRIPTIONS[choice],
            pvd=_load_pvd_file(str(DEFAULT_SEED_PATH)),
            use_surface_lexicon=False,
            pvd_file=DEFAULT_SEED_PATH.name,
        )
    if choice == "corpus_v3_legacy":
        if not _CORPUS_V3_PATH.exists():
            raise FileNotFoundError(
                f"corpus v3 legacy PVD not found: {_CORPUS_V3_PATH}. "
                "Run the local UI from the repository root checkout."
            )
        return EngineSelection(
            choice=choice,
            label=ENGINE_LABELS[choice],
            description=ENGINE_DESCRIPTIONS[choice],
            pvd=_load_pvd_file(str(_CORPUS_V3_PATH)),
            use_surface_lexicon=False,
            pvd_file=_CORPUS_V3_PATH.name,
        )
    raise ValueError(
        f"unsupported pvd_choice: {choice!r} "
        "(expected v4_default, v4_no_surface, seed_legacy, or corpus_v3_legacy)"
    )


def run_engine(
    text: str,
    *,
    mode: Mode,
    selection: EngineSelection,
    confidence_threshold: float,
    context_disambiguate: bool,
    corpus_context: bool,
) -> NormalizationResult:
    """Run the selected public pipeline and return its ``NormalizationResult``."""
    if mode == "standard":
        return normalize(
            text,
            pvd=selection.pvd,
            confidence_threshold=confidence_threshold,
            context_disambiguate=context_disambiguate,
            corpus_context=corpus_context,
            use_surface_lexicon=selection.use_surface_lexicon,
        )
    if mode == "pre_tts":
        return normalize_for_speech(
            text,
            mode="pre_tts",
            pvd=selection.pvd,
            confidence_threshold=confidence_threshold,
            context_disambiguate=context_disambiguate,
            corpus_context=corpus_context,
            use_surface_lexicon=selection.use_surface_lexicon,
        )
    return normalize_for_speech(
        text,
        mode="post_asr",
        pvd=selection.pvd,
        confidence_threshold=confidence_threshold,
        context_disambiguate=context_disambiguate,
        corpus_context=corpus_context,
        use_surface_lexicon=selection.use_surface_lexicon,
    )


def _event_dict(event: RepairEvent) -> dict[str, Any]:
    """Serialize one Unicode repair event."""
    return {
        "rule": event.rule,
        "original": event.original,
        "repaired": event.repaired,
        "offset": event.offset,
    }


def _surface_candidates(token_text: str, surface: SurfaceLexicon | None) -> list[tuple[str, float]]:
    """Return exact surface-lexicon candidates for a token, or an empty list."""
    if surface is None:
        return []
    return surface.lookup(token_text)


def _non_latin_entry(
    token: Token,
    index: int,
    *,
    preeti_applied: bool,
    unicode_repaired: bool,
    threshold: float,
) -> dict[str, Any]:
    """Build an inspection entry for a non-Latin token."""
    if token.script == "devanagari" and preeti_applied:
        rule = "preeti"
        category = "preeti"
        status = "Resolved (Preeti conversion)"
        reason = (
            "Input was detected as Preeti; shuddha converted it to Unicode before "
            "tokenization, producing this Devanagari token."
        )
    elif unicode_repaired:
        rule = "unicode_repair"
        category = "unicode_repair"
        status = "Resolved (Unicode repair)"
        reason = (
            "Unicode repair changed this token before tokenization; see the "
            "preprocessing events for the exact rule and before/after text."
        )
    elif token.script == "devanagari":
        rule = "devanagari"
        category = "preserved"
        status = "Preserved (Devanagari)"
        reason = "Already Devanagari; the core pipeline preserves it unchanged."
    else:
        rule = token.script
        category = "preserved"
        labels = {
            "digit": "digit",
            "punct": "punctuation",
            "other": "URL/email/symbol",
        }
        label = labels.get(token.script, token.script)
        status = f"Preserved ({label})"
        reason = (
            f"Non-Latin {label} token is passed through unchanged by the core pipeline "
            "(speech pre_tts may rewrite digits/symbols later)."
        )
    return {
        "index": index,
        "input": token.text,
        "output": token.text,
        "script": token.script,
        "category": category,
        "status": status,
        "rule": rule,
        "reason": reason,
        "changed": False,
        "chosen": None,
        "confidence": 0.0,
        "phonetic_code": None,
        "candidates": [],
        "surface_hit": False,
        "candidate_source": None,
        "preeti": bool(preeti_applied and token.script == "devanagari"),
        "unicode_repaired": unicode_repaired,
        "threshold": threshold,
        "typo_corrected": None,
    }


def _latin_entry(
    token: Token,
    index: int,
    prev_text: str | None,
    next_text: str | None,
    ctx: _TokenContext,
    *,
    unicode_repaired: bool,
    water_cue_reason: str | None = None,
) -> dict[str, Any]:
    """Decide and describe one Latin token using the real core decision path."""
    typo_correction: TypoCorrection | None = None
    decision_token = token
    if ctx.typo_recovery:
        typo_correction = correct_typo(token.text)
        if typo_correction is not None:
            decision_token = Token(
                text=typo_correction.corrected,
                script=token.script,
                start=token.start,
                end=token.end,
            )
    code = phonetic_code(decision_token.text)
    surface_candidates = _surface_candidates(decision_token.text, ctx.surface)
    numeric_prefix = (
        prev_text.strip()
        if prev_text is not None and prev_text.strip().isdigit()
        else ""
    )
    is_numeric_suffix = (
        len(decision_token.text) == 1
        and decision_token.text.isalpha()
        and bool(numeric_prefix)
    )
    output, replacement, _is_unresolved = _decide_latin(
        decision_token,
        ctx.pvd,
        ctx.confidence_threshold,
        context_disambiguate=ctx.context_disambiguate,
        corpus_context=ctx.corpus_context,
        bigram_model=ctx.bigram_model,
        surface_lexicon=ctx.surface,
        prev_text=prev_text,
        next_text=next_text,
    )
    candidates = [
        {"word": word, "weight": weight} for word, weight in replacement.candidates
    ]
    top_word = replacement.candidates[0][0] if replacement.candidates else None
    top_weight = replacement.candidates[0][1] if replacement.candidates else 0.0
    source = "surface_lexicon" if surface_candidates else "pvd"
    water_override = water_cue_reason is not None and output != "पानी"

    if water_override:
        output = "पानी"
        rule = "context"
        category = "context"
        status = _WATER_CUE_STATUS
        chosen_value: str | None = "पानी"
        confidence_value = dict(replacement.candidates).get("पानी", 0.0)
        reason = (
            f"Resolved by deterministic water-context cue ({water_cue_reason}): "
            f"'{token.text}' → 'पानी' overrides the ambiguous unigram decision; "
            "bare 'pani' without context stays unresolved by default."
        )
    elif replacement.rule == RULE_ENGLISH:
        if is_numeric_suffix:
            rule = "numeric_suffix"
            category = "english"
            status = "Preserved (numeric unit suffix)"
            reason = (
                f"Kept Latin — single-letter unit suffix after the number "
                f"{numeric_prefix!r}; it is not treated as Nepali 'k' → के."
            )
        else:
            rule = "english_wordlist"
            category = "english"
            status = "Preserved English"
            reason = (
                f"Kept Latin — '{decision_token.text}' is protected by the English guard "
                "(wordlist / possessive / single uppercase unit suffix), which runs "
                "before PVD lookup; no candidates were evaluated."
            )
    elif replacement.rule == RULE_CONTEXT:
        rule = "context"
        category = "context"
        status = "Context-disambiguated (curated)"
        reason = (
            f"Resolved by the opt-in curated context cues (--context) using "
            f"neighbouring tokens: phonetic code {code} → '{replacement.chosen}' "
            f"(chosen candidate weight {replacement.confidence:.3f})."
        )
    elif replacement.rule == RULE_CORPUS_CONTEXT:
        rule = "corpus_context"
        category = "context"
        status = "Context-disambiguated (corpus)"
        reason = (
            f"Resolved by the opt-in real-corpus bigram/surface scorer "
            f"(corpus_context) using neighbouring tokens: phonetic code {code} → "
            f"'{replacement.chosen}' (chosen candidate weight "
            f"{replacement.confidence:.3f})."
        )
    elif replacement.rule == RULE_PVD:
        if surface_candidates:
            rule = "surface_lexicon"
            category = "resolved"
            status = "Resolved (surface lexicon)"
            reason = (
                f"Exact spelling '{decision_token.text}' matched the surface lexicon; top "
                f"candidate '{replacement.chosen}' has weight "
                f"{replacement.confidence:.3f} ≥ threshold "
                f"{ctx.confidence_threshold:.2f}."
            )
        else:
            rule = "pvd"
            category = "resolved"
            status = "Resolved (PVD)"
            reason = (
                f"No surface-lexicon entry for '{decision_token.text}'; phonetic code {code} "
                f"→ '{replacement.chosen}' with top weight "
                f"{replacement.confidence:.3f} ≥ threshold "
                f"{ctx.confidence_threshold:.2f}."
            )
    elif replacement.rule == RULE_BELOW:
        rule = "below_threshold"
        category = "unresolved"
        status = "Unresolved (below threshold)"
        reason = (
            f"Kept Latin — phonetic code {code} has top candidate '{top_word}' at "
            f"weight {top_weight:.3f}, below threshold "
            f"{ctx.confidence_threshold:.2f}; no context rule changed it."
        )
    elif replacement.rule == RULE_MISS:
        rule = "pvd_miss"
        category = "unresolved"
        status = "Unresolved (PVD miss)"
        reason = (
            f"Kept Latin — no surface-lexicon entry and no PVD candidates for "
            f"phonetic code {code}; the token has no known Devanagari mapping."
        )
    else:  # pragma: no cover - defensive for future rules
        rule = replacement.rule
        category = "unresolved" if replacement.chosen is None else "resolved"
        status = "Kept" if replacement.chosen is None else "Resolved"
        reason = f"Decision rule {replacement.rule!r} produced '{output}'."

    if not water_override:
        chosen_value = replacement.chosen
        confidence_value = replacement.confidence
    typo_payload: dict[str, str] | None = None
    if typo_correction is not None:
        typo_payload = {
            "input": typo_correction.input,
            "corrected": typo_correction.corrected,
            "kind": typo_correction.kind,
            "edit_kind": typo_correction.edit_kind,
            "source": typo_correction.source,
        }
        reason = (
            f"Typo-corrected '{typo_correction.input}' → "
            f"'{typo_correction.corrected}' (unique edit-distance-1 "
            f"{typo_correction.edit_kind} match in {typo_correction.source}). {reason}"
        )
        if rule == "english_wordlist":
            status = "Preserved English (typo-corrected)"
        elif rule == "surface_lexicon":
            status = "Resolved (surface lexicon, typo-corrected)"
        elif rule == "pvd":
            status = "Resolved (PVD, typo-corrected)"
    guard_kept = rule in {"english_wordlist", "numeric_suffix"}
    return {
        "index": index,
        "input": token.text,
        "output": output,
        "script": token.script,
        "category": category,
        "status": status,
        "rule": rule,
        "reason": reason,
        "changed": output != token.text,
        "chosen": chosen_value,
        "confidence": confidence_value,
        "phonetic_code": code,
        "candidates": candidates,
        "surface_hit": bool(surface_candidates) and not guard_kept,
        "candidate_source": None if guard_kept else source,
        "preeti": False,
        "unicode_repaired": unicode_repaired,
        "threshold": ctx.confidence_threshold,
        "typo_corrected": typo_payload,
    }


def _inspect_token(
    token: Token,
    index: int,
    prev_text: str | None,
    next_text: str | None,
    ctx: _TokenContext,
    *,
    unicode_repaired: bool,
    water_cue_reason: str | None = None,
) -> dict[str, Any]:
    """Build the inspection entry for one token."""
    if token.script != "latin":
        return _non_latin_entry(
            token,
            index,
            preeti_applied=ctx.preeti_applied,
            unicode_repaired=unicode_repaired,
            threshold=ctx.confidence_threshold,
        )
    return _latin_entry(
        token,
        index,
        prev_text,
        next_text,
        ctx,
        unicode_repaired=unicode_repaired,
        water_cue_reason=water_cue_reason,
    )


def _count_categories(entries: list[dict[str, Any]]) -> dict[str, int]:
    """Count tokens into the UI legend categories."""
    counts = {
        "resolved_surface": 0,
        "resolved_pvd": 0,
        "context": 0,
        "english": 0,
        "unresolved_below": 0,
        "unresolved_miss": 0,
        "preeti": 0,
        "unicode_repair": 0,
        "preserved": 0,
    }
    for entry in entries:
        rule = str(entry["rule"])
        if rule in {"surface_lexicon", "colloquial_surface", "colloquial_phrase"}:
            counts["resolved_surface"] += 1
        elif rule == "pvd":
            counts["resolved_pvd"] += 1
        elif rule in {"context", "corpus_context"}:
            counts["context"] += 1
        elif rule in {"english_wordlist", "numeric_suffix"}:
            counts["english"] += 1
        elif rule == "below_threshold":
            counts["unresolved_below"] += 1
        elif rule == "pvd_miss":
            counts["unresolved_miss"] += 1
        elif rule == "preeti":
            counts["preeti"] += 1
        elif rule == "unicode_repair":
            counts["unicode_repair"] += 1
        else:
            counts["preserved"] += 1
    return counts


def _changed_token_indices(original: str, prepared: str, events: list[RepairEvent]) -> set[int]:
    """Identify prepared-token indices changed by Unicode repair.

    Uses token-sequence matching so repair rules that merge or split tokens
    (e.g. cp1252 mojibake transformed into Devanagari clusters) still attribute
    the change to the resulting prepared tokens.
    """
    if not events:
        return set()
    before_tokens = [token.text for token in tokenize(original)]
    after_tokens = [token.text for token in tokenize(prepared)]
    unchanged: set[int] = set()
    matcher = difflib.SequenceMatcher(a=before_tokens, b=after_tokens, autojunk=False)
    for block in matcher.get_matching_blocks():
        for offset in range(block.size):
            unchanged.add(block.b + offset)
    return set(range(len(after_tokens))) - unchanged


def _colloquial_entry(
    token: Token,
    index: int,
    cue: ColloquialCue,
    *,
    input_text: str,
    unicode_repaired: bool,
    threshold: float,
) -> dict[str, Any]:
    """Build an inspection entry for a targeted colloquial surface/phrase cue."""
    return {
        "index": index,
        "input": input_text,
        "output": cue.output,
        "script": token.script,
        "category": "resolved",
        "status": cue.status,
        "rule": cue.rule,
        "reason": cue.reason,
        "changed": cue.output != input_text,
        "chosen": cue.output,
        "confidence": 1.0,
        "phonetic_code": phonetic_code(token.text),
        "candidates": [{"word": cue.output, "weight": 1.0}],
        "surface_hit": True,
        "candidate_source": "colloquial_surface",
        "preeti": False,
        "unicode_repaired": unicode_repaired,
        "threshold": threshold,
        "typo_corrected": None,
    }


def inspect_text(
    text: str,
    *,
    mode: str = "standard",
    pvd_choice: str = "v4_default",
    confidence_threshold: float = CONFIDENCE_THRESHOLD,
    context_disambiguate: bool = False,
    corpus_context: bool = False,
    typo_recovery: bool = True,
) -> dict[str, Any]:
    """Normalize ``text`` and return output plus per-token provenance.

    ``output`` follows the public normalization function the library/CLI use,
    with targeted deterministic UI cues layered on top: ambiguous Latin
    ``pani`` resolves to ``पानी`` in clear water contexts, and explicit
    colloquial surface/phrase cues resolve ``tiye``, verb-followed ``ka``,
    location/account ``mani``, and ``gai/gayi sakyo``. Bare/unsignaled forms
    keep core behavior, so core ``normalize()`` defaults and benchmarks are
    unchanged. With ``typo_recovery`` (default on for the UI), bounded
    Damerau-Levenshtein-1 correction runs per unknown Latin token before the
    decision; corrections are reported in ``typo_corrections``. ``english_output``
    goes through the local offline NLLB translator when available, with the
    fixed deterministic gloss mapper as fallback.
    """
    resolved_mode = _validate_mode(mode)
    if not (0.0 < confidence_threshold <= 1.0):
        raise ValueError("confidence_threshold must be in (0, 1]")
    selection = resolve_engine(pvd_choice)
    result = run_engine(
        text,
        mode=resolved_mode,
        selection=selection,
        confidence_threshold=confidence_threshold,
        context_disambiguate=context_disambiguate,
        corpus_context=corpus_context,
    )

    repaired, repair_events = repair_unicode(text)
    preeti_applied = is_preeti(repaired)
    prepared = preeti_to_unicode(repaired) if preeti_applied else repaired
    changed_indices = (
        set() if preeti_applied else _changed_token_indices(text, prepared, repair_events)
    )

    pvd = selection.pvd if selection.pvd is not None else _load_default_pvd()
    surface = _surface_lexicon() if selection.use_surface_lexicon else None
    ctx = _TokenContext(
        pvd=pvd,
        surface=surface,
        confidence_threshold=confidence_threshold,
        context_disambiguate=context_disambiguate,
        corpus_context=corpus_context,
        bigram_model=load_bigram_model() if corpus_context else None,
        preeti_applied=preeti_applied,
        typo_recovery=typo_recovery,
    )

    entries: list[dict[str, Any]] = []
    core_pieces: list[str] = []
    if prepared:
        chunks = (
            _split_chunks(prepared)
            if len(prepared) > LONG_TEXT_THRESHOLD
            else [prepared]
        )
        global_index = 0
        for chunk in chunks:
            chunk_tokens = tokenize(chunk)
            cursor = 0
            local_index = 0
            while local_index < len(chunk_tokens):
                token = chunk_tokens[local_index]
                colloquial = colloquial_cue(chunk_tokens, local_index)
                if colloquial is not None:
                    last_index = local_index + colloquial.consume - 1
                    consumed_last = chunk_tokens[last_index]
                    core_pieces.append(chunk[cursor : token.start])
                    entry = _colloquial_entry(
                        token,
                        global_index,
                        colloquial,
                        input_text=chunk[token.start : consumed_last.end],
                        unicode_repaired=global_index in changed_indices,
                        threshold=ctx.confidence_threshold,
                    )
                    entries.append(entry)
                    core_pieces.append(colloquial.output)
                    cursor = consumed_last.end
                    global_index += 1
                    local_index += colloquial.consume
                    continue
                core_pieces.append(chunk[cursor : token.start])
                cursor = token.end
                prev_text = chunk_tokens[local_index - 1].text if local_index > 0 else None
                next_text = (
                    chunk_tokens[local_index + 1].text
                    if local_index + 1 < len(chunk_tokens)
                    else None
                )
                entry = _inspect_token(
                    token,
                    global_index,
                    prev_text,
                    next_text,
                    ctx,
                    unicode_repaired=global_index in changed_indices,
                    water_cue_reason=water_context_reason(chunk_tokens, local_index),
                )
                entries.append(entry)
                core_pieces.append(str(entry["output"]))
                global_index += 1
                local_index += 1
            core_pieces.append(chunk[cursor:])
    ui_core_text = "".join(core_pieces)

    if resolved_mode == "standard":
        ui_output = ui_core_text
    elif resolved_mode == "pre_tts":
        ui_output = apply_speech_postprocessing(ui_core_text, mode="pre_tts")
    else:
        ui_output = apply_speech_postprocessing(ui_core_text, mode="post_asr")

    overridden_entries = [
        entry
        for entry in entries
        if entry["status"] == _WATER_CUE_STATUS
        or entry["rule"] in {"colloquial_surface", "colloquial_phrase"}
        or entry.get("typo_corrected") is not None
    ]
    unresolved_out = list(result.unresolved)
    for entry in overridden_entries:
        try:
            unresolved_out.remove(str(entry["input"]))
        except ValueError:
            pass
    stats_out = dict(result.stats)
    stats_out["tokens"] = len(entries)
    stats_out["replaced"] = sum(1 for entry in entries if entry["chosen"] is not None)
    stats_out["unresolved"] = len(unresolved_out)

    notes: list[str] = []
    if resolved_mode != "standard":
        notes.append(
            f"Speech post-processing ({resolved_mode}) runs after the token "
            "decisions; final output may rewrite digits, times, ₹, symbols, "
            "punctuation, or whitespace."
        )
        if ui_output != ui_core_text:
            notes.append(
                "Final speech output differs from the core token output; compare "
                "core_output with output."
            )

    typo_corrections: list[dict[str, str]] = []
    seen_typos: set[tuple[str, str, str]] = set()
    for entry in entries:
        payload = entry.get("typo_corrected")
        if not isinstance(payload, dict):
            continue
        key = (str(payload["input"]), str(payload["corrected"]), str(payload["kind"]))
        if key in seen_typos:
            continue
        seen_typos.add(key)
        typo_corrections.append(
            {
                "input": str(payload["input"]),
                "original": str(payload["input"]),
                "corrected": str(payload["corrected"]),
                "kind": str(payload["kind"]),
                "edit_kind": str(payload["edit_kind"]),
                "source": str(payload["source"]),
                "display": f"{payload['input']} → {payload['corrected']}",
            }
        )

    translation = translate_text(ui_output)
    english_output = {
        "text": translation.text,
        "unmapped": list(translation.unmapped),
        "unmapped_count": translation.unmapped_count,
        "translated_words": translation.translated_words,
        "english_words": translation.english_words,
        "backend": translation.backend,
        "mode": translation.mode,
        "status": translation.status,
        "model": translation.model,
        "badge": translation.badge,
        "reason": translation.reason,
    }
    return {
        "input": text,
        "prepared_text": prepared,
        "core_output": ui_core_text,
        "output": ui_output,
        "english_output": english_output,
        "mode": resolved_mode,
        "engine": {
            "choice": selection.choice,
            "label": selection.label,
            "description": selection.description,
            "pvd_file": selection.pvd_file,
            "surface_lexicon": selection.use_surface_lexicon,
            "confidence_threshold": confidence_threshold,
            "context_disambiguate": context_disambiguate,
            "corpus_context": corpus_context,
            "typo_recovery": typo_recovery,
        },
        "unicode_repaired": bool(repair_events),
        "typo_recovery": typo_recovery,
        "typo_corrections": typo_corrections,
        "preprocessing": [_event_dict(event) for event in repair_events],
        "preeti": {
            "detected": preeti_applied,
            "input": repaired if preeti_applied else None,
            "converted": prepared if preeti_applied else None,
        },
        "speech_transformed": ui_output != ui_core_text,
        "notes": notes,
        "tokens": entries,
        "counts": _count_categories(entries),
        "unresolved": unresolved_out,
        "stats": stats_out,
    }


def build_options() -> dict[str, Any]:
    """Return UI metadata: version, modes, engines, defaults, and presets."""
    return {
        "package_version": nepglish_norm.__version__,
        "modes": [
            {"id": mode_id, "label": MODE_LABELS[mode_id]}
            for mode_id in ("standard", "pre_tts", "post_asr")
        ],
        "engines": [
            {
                "id": engine_id,
                "label": ENGINE_LABELS[engine_id],
                "description": ENGINE_DESCRIPTIONS[engine_id],
                "pvd_file": (
                    DEFAULT_PVD_PATH.name
                    if engine_id in {"v4_default", "v4_no_surface"}
                    else DEFAULT_SEED_PATH.name
                    if engine_id == "seed_legacy"
                    else _CORPUS_V3_PATH.name
                ),
                "surface_lexicon": engine_id == "v4_default",
            }
            for engine_id in ("v4_default", "v4_no_surface", "seed_legacy", "corpus_v3_legacy")
        ],
        "defaults": {
            "mode": "standard",
            "pvd_choice": "v4_default",
            "confidence_threshold": CONFIDENCE_THRESHOLD,
            "context_disambiguate": False,
            "corpus_context": False,
            "typo_recovery": True,
        },
        "typo_recovery": {
            "default": True,
            "engine": "deterministic_damerau_levenshtein_1",
            "min_length": 5,
            "english_source": "english_wordlist.txt",
            "romanized_source": "surface_lexicon_v4.json",
        },
        "threshold": {"min": 0.5, "max": 0.9, "step": 0.01, "default": CONFIDENCE_THRESHOLD},
        "presets": PRESETS,
    }
