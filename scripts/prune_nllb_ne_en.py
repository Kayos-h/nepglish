"""Prune facebook/nllb-200-distilled-600M to a Nepali + English vocabulary.

Keeps only:
  * special tokens (<s>, <pad>, </s>, <unk>, <mask>)
  * language tags npi_Deva and eng_Latn
  * token IDs observed in the local Nepali/English corpus
    (Boredoom17 slice, SLR54, English wordlist, Real53, gold_eval_v2)
  * ASCII/Devanagari base characters + digits (plus the small set of
    intermediate BPE merge/character tokens required to keep the tokenizer
    functional and reproduce the unpruned model's greedy output)

It remaps the tokenizer to contiguous IDs, slices the shared/encoder/decoder
embeddings and lm_head (preserving weight tying), writes metadata with the
CC-BY-NC license notice, and verifies that the pruned model reproduces the
unpruned model's greedy translation on 10 Nepali sentences.

Run:
    python scripts/prune_nllb_ne_en.py
    python scripts/prune_nllb_ne_en.py --output models/nllb-ne-en-pruned
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import torch
from huggingface_hub import hf_hub_download
from transformers import AutoModelForSeq2SeqLM, AutoTokenizer
from transformers.models.m2m_100.modeling_m2m_100 import M2M100ScaledWordEmbedding

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_BASE_MODEL = "facebook/nllb-200-distilled-600M"
DEFAULT_OUTPUT = ROOT / "models" / "nllb-ne-en-pruned"

SPECIAL_TOKENS = ("<s>", "<pad>", "</s>", "<unk>", "<mask>")
LANGUAGE_TOKENS = ("npi_Deva", "eng_Latn")
SOURCE_LANG = "npi_Deva"
TARGET_LANG = "eng_Latn"
BATCH_SIZE = 25_000
MAX_NEW_TOKENS = 64

LICENSE_NOTICE = (
    "CC-BY-NC 4.0 — facebook/nllb-200-distilled-600M is licensed under "
    "Creative Commons Attribution-NonCommercial 4.0 International "
    "(CC-BY-NC-4.0); this pruned derivative model, tokenizer, and any "
    "fine-tuned derivative remain subject to CC-BY-NC-4.0 (non-commercial use "
    "only; attribution to Meta AI / the NLLB team). Model weights are local "
    "only and gitignored."
)

VERIFY_SENTENCES: tuple[str, ...] = (
    "मेरो नाम राम हो।",
    "मेरो account को balance कति छ?",
    "पानी को bottle कहाँ छ?",
    "आज मौसम राम्रो छ।",
    "मलाई पुस्तक पढ्न मन पर्छ।",
    "उनी बजार गए।",
    "यो किताब धेरै राम्रो छ।",
    "हामी भोलि काठमाडौं जान्छौं।",
    "तपाईंको नाम के हो?",
    "भोलि बिहान मिटिङ छ।",
)

CORPUS_FILES: dict[str, Path] = {
    "boredoom17": ROOT / "data" / "raw" / "corpus" / "nepali_corpus_sample.jsonl",
    "slr54": ROOT / "data" / "raw" / "corpus" / "slr54_utt_spk_text.tsv",
    "english_wordlist": ROOT / "nepglish_norm" / "data" / "english_wordlist.txt",
    "real53": ROOT / "tests" / "fixtures" / "heldout_real_v3.jsonl",
    "gold_eval_v2": ROOT / "tests" / "fixtures" / "gold_eval_v2.jsonl",
}


def _iter_boredoom(path: Path) -> Iterator[str]:
    """Yield text fields from the Boredoom JSONL slice."""
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            payload = json.loads(line)
            text = payload.get("text") if isinstance(payload, dict) else None
            if isinstance(text, str) and text:
                yield text


def _iter_slr54(path: Path) -> Iterator[str]:
    """Yield transcript text (last TSV column) from SLR54."""
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            stripped = line.rstrip("\r\n")
            if not stripped:
                continue
            parts = stripped.split("\t")
            text = parts[-1] if parts else ""
            if text:
                yield text


def _iter_wordlist(path: Path) -> Iterator[str]:
    """Yield English wordlist entries (ignoring comments/blank lines)."""
    for line in path.read_text(encoding="utf-8").splitlines():
        word = line.strip()
        if word and not word.startswith("#"):
            yield word


def _iter_fixture(path: Path) -> Iterator[str]:
    """Yield input/expected/text string fields from a JSONL fixture."""
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        payload = json.loads(line)
        if not isinstance(payload, dict):
            continue
        for key in ("input", "expected", "text"):
            value = payload.get(key)
            if isinstance(value, str) and value:
                yield value


def _tokenize_ids(tokenizer: Any, texts: list[str]) -> set[int]:
    """Tokenize texts without special tokens and return the set of token IDs."""
    if not texts:
        return set()
    encoded = tokenizer(texts, add_special_tokens=False, truncation=False)
    rows = encoded["input_ids"]
    ids: set[int] = set()
    for row in rows:
        ids.update(int(token_id) for token_id in row)
    return ids


def _collect_stream_ids(
    tokenizer: Any, texts: Iterator[str], stats: dict[str, int]
) -> set[int]:
    """Collect token IDs from a stream of texts in batches."""
    ids: set[int] = set()
    batch: list[str] = []
    count = 0
    for text in texts:
        batch.append(text)
        count += 1
        if len(batch) >= BATCH_SIZE:
            ids |= _tokenize_ids(tokenizer, batch)
            batch = []
    if batch:
        ids |= _tokenize_ids(tokenizer, batch)
    stats["texts"] = count
    return ids


def _base_character_strings() -> list[str]:
    """ASCII printable/whitespace + Devanagari base characters and digits."""
    characters: list[str] = [chr(cp) for cp in range(32, 127)]
    characters.extend(["\t", "\n", "\r"])
    characters.extend(chr(cp) for cp in range(0x0900, 0x0980))
    strings: list[str] = []
    for char in characters:
        strings.extend([char, "a" + char, char + "a", "क" + char, char + "क"])
    return strings


def _special_token_ids(tokenizer: Any) -> set[int]:
    """Return IDs for the allowed special tokens and the two language tags."""
    vocab: dict[str, int] = tokenizer.get_vocab()
    required = (*SPECIAL_TOKENS, *LANGUAGE_TOKENS)
    missing = [token for token in required if token not in vocab]
    if missing:
        raise ValueError(f"tokenizer is missing required tokens: {missing}")
    return {int(vocab[token]) for token in required}


def _single_token_id(tokenizer: Any, token: str) -> int:
    """Return a single token ID as int, rejecting list/unknown results."""
    value = tokenizer.convert_tokens_to_ids(token)
    if not isinstance(value, int):
        raise ValueError(f"token {token!r} did not resolve to a single ID: {value!r}")
    return int(value)


def _merge_pair(merge: Any) -> tuple[str, str]:
    """Return the (left, right) token pair from a tokenizer merge entry."""
    if isinstance(merge, str):
        parts = merge.split(" ")
        if len(parts) != 2:
            raise ValueError(f"unexpected merge entry: {merge!r}")
        return parts[0], parts[1]
    left, right = merge
    return str(left), str(right)


def _needed_merge_tokens(token_text: str, rank: dict[tuple[str, str], int]) -> set[str]:
    """Trace BPE merges for one token string and return characters/intermediates."""
    symbols = list(token_text)
    needed = set(symbols)
    while len(symbols) > 1:
        best_index = -1
        best_rank = len(rank) + 1
        for index in range(len(symbols) - 1):
            merge_rank = rank.get((symbols[index], symbols[index + 1]))
            if merge_rank is not None and merge_rank < best_rank:
                best_rank = merge_rank
                best_index = index
        if best_index < 0:
            break
        merged = symbols[best_index] + symbols[best_index + 1]
        needed.add(merged)
        symbols = [*symbols[:best_index], merged, *symbols[best_index + 2 :]]
    return needed


def _build_pruned_tokenizer_payload(
    tokenizer_json: dict[str, Any], seed_ids: set[int], special_ids: set[int]
) -> tuple[list[int], dict[str, Any], dict[str, int]]:
    """Compute kept IDs (with BPE closure) and the filtered tokenizer JSON."""
    model_json = tokenizer_json["model"]
    vocab: dict[str, int] = model_json["vocab"]
    merges: list[Any] = model_json["merges"]
    id_to_token = {int(index): token for token, index in vocab.items()}
    rank: dict[tuple[str, str], int] = {}
    for merge_index, merge in enumerate(merges):
        left, right = _merge_pair(merge)
        rank[(left, right)] = merge_index

    special_contents = set(SPECIAL_TOKENS) | set(LANGUAGE_TOKENS)
    keep: set[int] = set(seed_ids)
    closure_added = 0
    changed = True
    while changed:
        changed = False
        for token_id in list(keep):
            token_text = id_to_token.get(token_id)
            if token_text is None or token_text in special_contents:
                continue
            for needed_text in _needed_merge_tokens(token_text, rank):
                needed_id = vocab.get(needed_text)
                if needed_id is not None and needed_id not in keep:
                    keep.add(needed_id)
                    closure_added += 1
                    changed = True

    kept_sorted = sorted(keep)
    new_vocab = {id_to_token[old_id]: new_index for new_index, old_id in enumerate(kept_sorted)}
    kept_tokens = set(new_vocab)
    new_merges: list[Any] = []
    for merge in merges:
        left, right = _merge_pair(merge)
        if left in kept_tokens and right in kept_tokens and (left + right) in kept_tokens:
            new_merges.append(merge if isinstance(merge, str) else [left, right])

    new_json = copy.deepcopy(tokenizer_json)
    new_json["model"]["vocab"] = new_vocab
    new_json["model"]["merges"] = new_merges
    new_added: list[dict[str, Any]] = []
    for added in tokenizer_json.get("added_tokens", []):
        content = added.get("content")
        if isinstance(content, str) and content in new_vocab:
            updated = copy.deepcopy(added)
            updated["id"] = new_vocab[content]
            new_added.append(updated)
    new_json["added_tokens"] = new_added

    stats = {
        "original_vocab_size": len(vocab),
        "kept_vocab_size": len(kept_sorted),
        "closure_tokens_added": closure_added,
        "original_merges": len(merges),
        "kept_merges": len(new_merges),
        "special_token_count": len(special_ids),
    }
    return kept_sorted, new_json, stats


def _write_pruned_tokenizer(
    tokenizer: Any,
    pruned_json: dict[str, Any],
    new_vocab: dict[str, int],
    output_dir: Path,
) -> dict[str, int]:
    """Save tokenizer files with the pruned tokenizer.json and config."""
    tokenizer.save_pretrained(output_dir)
    (output_dir / "tokenizer.json").write_text(
        json.dumps(pruned_json, ensure_ascii=False), encoding="utf-8"
    )
    config_path = output_dir / "tokenizer_config.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    config["extra_special_tokens"] = [TARGET_LANG, SOURCE_LANG]
    config["src_lang"] = SOURCE_LANG
    config["tgt_lang"] = TARGET_LANG
    config_path.write_text(
        json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return {
        "src_lang_token_id": int(new_vocab[SOURCE_LANG]),
        "tgt_lang_token_id": int(new_vocab[TARGET_LANG]),
        "bos_token_id": int(new_vocab["<s>"]),
        "pad_token_id": int(new_vocab["<pad>"]),
        "eos_token_id": int(new_vocab["</s>"]),
        "unk_token_id": int(new_vocab["<unk>"]),
        "mask_token_id": int(new_vocab["<mask>"]),
    }


def _prune_model(
    base_model: Any, tokenizer: Any, base_model_id: str, output_dir: Path, kept_sorted: list[int]
) -> tuple[int, int]:
    """Slice embeddings/lm_head, preserve weight tying, and save the checkpoint."""
    original_param_count = sum(parameter.numel() for parameter in base_model.parameters())
    old_embedding = base_model.model.shared
    new_vocab_size = len(kept_sorted)
    new_embedding = M2M100ScaledWordEmbedding(
        num_embeddings=new_vocab_size,
        embedding_dim=int(old_embedding.embedding_dim),
        padding_idx=int(old_embedding.padding_idx),
        embed_scale=float(old_embedding.embed_scale),
    )
    new_embedding.to(dtype=old_embedding.weight.dtype, device=old_embedding.weight.device)
    with torch.no_grad():
        index = torch.tensor(kept_sorted, dtype=torch.long, device=old_embedding.weight.device)
        new_embedding.weight.copy_(old_embedding.weight.index_select(0, index))
    base_model.model.shared = new_embedding
    base_model.model.encoder.embed_tokens = new_embedding
    base_model.model.decoder.embed_tokens = new_embedding
    old_lm_head = base_model.lm_head
    new_lm_head = torch.nn.Linear(
        int(old_lm_head.in_features), new_vocab_size, bias=False
    )
    new_lm_head.to(dtype=old_lm_head.weight.dtype, device=old_lm_head.weight.device)
    new_lm_head.weight = new_embedding.weight
    base_model.lm_head = new_lm_head
    base_model.config.vocab_size = new_vocab_size
    base_model.config.tie_word_embeddings = True
    base_model.tie_weights()
    if base_model.lm_head.weight is not base_model.model.shared.weight:
        raise RuntimeError("weight tying was not preserved after pruning")
    pruned_param_count = sum(parameter.numel() for parameter in base_model.parameters())
    tokenizer.save_pretrained(output_dir)
    base_model.save_pretrained(output_dir)
    return original_param_count, pruned_param_count


def _greedy_translation(
    model: Any, tokenizer: Any, text: str, device: torch.device, forced_bos_token_id: int
) -> str:
    """Run fixed greedy decoding (do_sample=False, num_beams=1)."""
    encoded = tokenizer(text, return_tensors="pt", truncation=True, max_length=256)
    input_ids = encoded["input_ids"].to(device)
    attention_mask = encoded["attention_mask"].to(device)
    with torch.inference_mode():
        generated = model.generate(
            input_ids=input_ids,
            attention_mask=attention_mask,
            forced_bos_token_id=forced_bos_token_id,
            do_sample=False,
            num_beams=1,
            max_new_tokens=MAX_NEW_TOKENS,
        )
    decoded: str = tokenizer.batch_decode(generated, skip_special_tokens=True)[0]
    return decoded.strip()


def _verify_pruned_equivalence(
    base_model_id: str,
    pruned_dir: Path,
    new_src_id: int,
    new_tgt_id: int,
) -> tuple[str, list[dict[str, str]]]:
    """Verify pruned greedy output equals unpruned greedy output on 10 sentences."""
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    dtype = torch.float16 if device.type == "cuda" else torch.float32
    base_tokenizer = AutoTokenizer.from_pretrained(
        base_model_id, src_lang=SOURCE_LANG, tgt_lang=TARGET_LANG
    )
    base_forced_bos = _single_token_id(base_tokenizer, TARGET_LANG)
    base_model = AutoModelForSeq2SeqLM.from_pretrained(base_model_id, dtype=dtype)
    base_model.to(device).eval()
    pruned_tokenizer = AutoTokenizer.from_pretrained(
        pruned_dir, local_files_only=True, src_lang=SOURCE_LANG, tgt_lang=TARGET_LANG
    )
    pruned_forced_bos = _single_token_id(pruned_tokenizer, TARGET_LANG)
    if pruned_forced_bos != new_tgt_id:
        raise RuntimeError(
            f"pruned forced_bos_token_id mismatch: {pruned_forced_bos} != {new_tgt_id}"
        )
    if _single_token_id(pruned_tokenizer, SOURCE_LANG) != new_src_id:
        raise RuntimeError("pruned source language token ID mismatch")
    pruned_model = AutoModelForSeq2SeqLM.from_pretrained(
        pruned_dir, local_files_only=True, dtype=dtype
    )
    pruned_model.to(device).eval()
    results: list[dict[str, str]] = []
    for sentence in VERIFY_SENTENCES:
        base_out = _greedy_translation(
            base_model, base_tokenizer, sentence, device, base_forced_bos
        )
        pruned_out = _greedy_translation(
            pruned_model, pruned_tokenizer, sentence, device, pruned_forced_bos
        )
        if base_out != pruned_out:
            raise RuntimeError(
                f"pruned model greedy mismatch on {sentence!r}: "
                f"{pruned_out!r} != {base_out!r}"
            )
        results.append({"sentence": sentence, "greedy_translation": base_out})
    del base_model, pruned_model
    if device.type == "cuda":
        torch.cuda.empty_cache()
    return str(device), results


def _collect_corpus_token_ids(tokenizer: Any) -> tuple[set[int], dict[str, int]]:
    """Collect token IDs from all required corpus sources."""
    all_ids: set[int] = set()
    source_stats: dict[str, int] = {}
    iterators: dict[str, Iterator[str]] = {
        "boredoom17": _iter_boredoom(CORPUS_FILES["boredoom17"]),
        "slr54": _iter_slr54(CORPUS_FILES["slr54"]),
        "english_wordlist": _iter_wordlist(CORPUS_FILES["english_wordlist"]),
        "real53": _iter_fixture(CORPUS_FILES["real53"]),
        "gold_eval_v2": _iter_fixture(CORPUS_FILES["gold_eval_v2"]),
    }
    for name, iterator in iterators.items():
        stats: dict[str, int] = {}
        source_ids = _collect_stream_ids(tokenizer, iterator, stats)
        all_ids |= source_ids
        source_stats[name] = int(stats.get("texts", 0))
    return all_ids, source_stats


def prune_nllb(
    *,
    base_model: str = DEFAULT_BASE_MODEL,
    output_dir: Path = DEFAULT_OUTPUT,
    verify: bool = True,
) -> dict[str, Any]:
    """Run pruning + tokenizer remap + weight slice + greedy equivalence check."""
    started = time.time()
    missing_files = [str(path) for path in CORPUS_FILES.values() if not path.exists()]
    if missing_files:
        raise FileNotFoundError(
            "required local corpus files are missing (run corpus intake first): "
            + ", ".join(missing_files)
        )
    output_dir.mkdir(parents=True, exist_ok=True)
    tokenizer = AutoTokenizer.from_pretrained(
        base_model, src_lang=SOURCE_LANG, tgt_lang=TARGET_LANG
    )
    original_vocab_size = len(tokenizer.get_vocab())
    special_ids = _special_token_ids(tokenizer)
    corpus_ids, source_stats = _collect_corpus_token_ids(tokenizer)
    base_strings = _base_character_strings()
    base_ids = _tokenize_ids(tokenizer, base_strings)
    seed_ids = corpus_ids | base_ids | special_ids
    tokenizer_json_path = Path(hf_hub_download(base_model, "tokenizer.json"))
    tokenizer_json = json.loads(tokenizer_json_path.read_text(encoding="utf-8"))
    kept_sorted, pruned_json, tokenizer_stats = _build_pruned_tokenizer_payload(
        tokenizer_json, seed_ids, special_ids
    )
    new_vocab = pruned_json["model"]["vocab"]
    tokenizer_info = _write_pruned_tokenizer(tokenizer, pruned_json, new_vocab, output_dir)

    base = AutoModelForSeq2SeqLM.from_pretrained(base_model, dtype=torch.float32)
    original_params = sum(parameter.numel() for parameter in base.parameters())
    base.eval()
    original_model_vocab = int(base.config.vocab_size)
    original_params, pruned_params = _prune_model(
        base, tokenizer, base_model, output_dir, kept_sorted
    )
    del base
    # Re-save config/tokenizer after model save to ensure exact pruned files.
    _write_pruned_tokenizer(tokenizer, pruned_json, new_vocab, output_dir)
    new_token_config = json.loads(
        (output_dir / "tokenizer_config.json").read_text(encoding="utf-8")
    )
    loaded = AutoTokenizer.from_pretrained(output_dir, local_files_only=True)
    if len(loaded.get_vocab()) != len(kept_sorted):
        raise RuntimeError(
            f"pruned tokenizer vocab mismatch: {len(loaded.get_vocab())} != {len(kept_sorted)}"
        )
    if _single_token_id(loaded, TARGET_LANG) != tokenizer_info["tgt_lang_token_id"]:
        raise RuntimeError("pruned tokenizer eng_Latn ID mismatch")

    verification_device: str | None = None
    verification_results: list[dict[str, str]] = []
    if verify:
        verification_device, verification_results = _verify_pruned_equivalence(
            base_model,
            output_dir,
            tokenizer_info["src_lang_token_id"],
            tokenizer_info["tgt_lang_token_id"],
        )

    metadata: dict[str, Any] = {
        "model": "nllb-ne-en-pruned",
        "base_model": base_model,
        "license": "CC-BY-NC-4.0",
        "license_notice": LICENSE_NOTICE,
        "original_param_count": int(original_params),
        "pruned_param_count": int(pruned_params),
        "original_vocab_size": int(original_vocab_size),
        "pruned_vocab_size": len(kept_sorted),
        "original_model_vocab_size": original_model_vocab,
        "pruned_model_vocab_size": int(new_token_config.get("vocab_size", len(kept_sorted))),
        "tokenizer_stats": tokenizer_stats,
        "tokenizer_token_counts": {
            "corpus_token_ids": len(corpus_ids),
            "base_char_token_ids": len(base_ids),
            "special_token_ids": len(special_ids),
            "seed_union": len(seed_ids),
            "closure_tokens_added": len(kept_sorted) - len(seed_ids),
        },
        "token_ids": tokenizer_info,
        "allowed_special_tokens": list(SPECIAL_TOKENS),
        "allowed_language_tokens": list(LANGUAGE_TOKENS),
        "corpus_sources": source_stats,
        "verification": {
            "performed": verify,
            "device": verification_device,
            "decode": "greedy (do_sample=False, num_beams=1)",
            "sentences_checked": len(verification_results),
            "exact_match_to_unpruned": bool(verify),
            "results": verification_results,
        },
        "elapsed_seconds": round(time.time() - started, 2),
        "note": (
            "Vocab keeps corpus token IDs + ASCII/Devanagari base chars/digits + "
            "small BPE closure required for tokenizer/tokenization fidelity; "
            "model embeddings and lm_head sliced with weight tying preserved."
        ),
    }
    (output_dir / "prune_metadata.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return metadata


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="prune_nllb_ne_en.py",
        description="Prune NLLB-200-distilled-600M vocabulary to Nepali + English.",
    )
    parser.add_argument(
        "--base-model", default=DEFAULT_BASE_MODEL, help="base NLLB model id/path"
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help="output directory (default: models/nllb-ne-en-pruned)",
    )
    parser.add_argument(
        "--skip-verify",
        action="store_true",
        help="skip the unpruned-vs-pruned greedy equivalence check (not recommended)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    args = _build_parser().parse_args(argv)
    metadata = prune_nllb(
        base_model=str(args.base_model),
        output_dir=Path(args.output),
        verify=not bool(args.skip_verify),
    )
    sys.stdout.write(
        "pruned model saved to "
        f"{args.output}\n"
        f"params: {metadata['original_param_count']:,} -> {metadata['pruned_param_count']:,}\n"
        f"vocab: {metadata['original_vocab_size']:,} -> {metadata['pruned_vocab_size']:,}\n"
        f"greedy verification: {metadata['verification']['sentences_checked']} sentences "
        f"on {metadata['verification']['device']}\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
