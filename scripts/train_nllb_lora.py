"""Fine-tune pruned NLLB-200-distilled-600M with LoRA for Nepali+English -> English.

8 GB VRAM oriented configuration:
  * peft LoRA r=16, lora_alpha=32, target q_proj/k_proj/v_proj/out_proj
  * fp16=True, gradient_checkpointing=True
  * max_length=128, per_device_train_batch_size=4, gradient_accumulation_steps=4
  * fixed seed=42

Data: data/derived/translation_train.tsv (OPUS-100 en-ne bounded splits +
curated banking/chat/shop-ledger domain pairs; Real53 and gold_eval_v2 are
excluded from training by scripts/prepare_translation_data.py).

Outputs:
  * models/nllb-ne-en-ft/ (merged fp16 model + tokenizer + train_metadata.json)
  * models/nllb-ne-en-ft/lora_adapter/ (PEFT adapter)

Run:
    python scripts/prepare_translation_data.py
    python scripts/train_nllb_lora.py
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
import time
from functools import partial
from pathlib import Path
from typing import Any

import torch
from peft import LoraConfig, get_peft_model
from torch.utils.data import Dataset
from transformers import (
    AutoModelForSeq2SeqLM,
    AutoTokenizer,
    Seq2SeqTrainer,
    Seq2SeqTrainingArguments,
)

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PRUNED_MODEL = ROOT / "models" / "nllb-ne-en-pruned"
DEFAULT_FALLBACK_MODEL = "facebook/nllb-200-distilled-600M"
DEFAULT_TRAIN_FILE = ROOT / "data" / "derived" / "translation_train.tsv"
DEFAULT_OUTPUT_DIR = ROOT / "models" / "nllb-ne-en-ft"
SOURCE_LANG = "npi_Deva"
TARGET_LANG = "eng_Latn"

SEED = 42
MAX_LENGTH = 128
PER_DEVICE_TRAIN_BATCH_SIZE = 4
GRADIENT_ACCUMULATION_STEPS = 4
LORA_R = 16
LORA_ALPHA = 32
LORA_DROPOUT = 0.05
TARGET_MODULES = ("q_proj", "k_proj", "v_proj", "out_proj")
DEFAULT_EPOCHS = 4
DEFAULT_LEARNING_RATE = 3e-4
DEFAULT_MAX_PAIRS = 500
DEFAULT_DOMAIN_REPEAT = 4
LOGGING_STEPS = 20
MAX_NEW_TOKENS = 128

REFERENCE_SENTENCES = (
    "भाइ के भने चाहिँ? मेरो account को balance कति छ. पानी को bottle",
    (
        "मेरो account को पैसा कहाँ गयो , मैले transaction गरेको थिएँ "
        "उसको खाता मा नि आएको छैन मेरो बाट गइसक्यो"
    ),
)


class _TranslationDataset(Dataset[dict[str, list[int]]]):
    """Tiny map-style dataset holding pre-tokenized source/label ID lists."""

    def __init__(self, rows: list[dict[str, list[int]]]) -> None:
        self._rows = rows

    def __len__(self) -> int:
        return len(self._rows)

    def __getitem__(self, index: int) -> dict[str, list[int]]:
        return self._rows[index]


def _collate_batch(
    batch: list[dict[str, list[int]]], pad_token_id: int
) -> dict[str, torch.Tensor]:
    """Pad input_ids/attention_mask and labels (pad labels masked to -100)."""
    batch_size = len(batch)
    max_input = max(len(item["input_ids"]) for item in batch)
    max_label = max(len(item["labels"]) for item in batch)
    input_ids = torch.full((batch_size, max_input), pad_token_id, dtype=torch.long)
    attention_mask = torch.zeros((batch_size, max_input), dtype=torch.long)
    labels = torch.full((batch_size, max_label), -100, dtype=torch.long)
    for row_index, item in enumerate(batch):
        ids = torch.tensor(item["input_ids"], dtype=torch.long)
        mask = torch.tensor(item["attention_mask"], dtype=torch.long)
        labs = torch.tensor(item["labels"], dtype=torch.long)
        input_ids[row_index, : len(ids)] = ids
        attention_mask[row_index, : len(mask)] = mask
        labels[row_index, : len(labs)] = labs
    return {"input_ids": input_ids, "attention_mask": attention_mask, "labels": labels}


def _single_token_id(tokenizer: Any, token: str) -> int:
    """Return a single token ID as int, rejecting list/unknown results."""
    value = tokenizer.convert_tokens_to_ids(token)
    if not isinstance(value, int):
        raise ValueError(f"token {token!r} did not resolve to a single ID: {value!r}")
    return int(value)


def _load_pairs(path: Path) -> list[tuple[str, str, str]]:
    """Read source/target/origin rows from the prepared training TSV."""
    pairs: list[tuple[str, str, str]] = []
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines:
        raise ValueError(f"empty training file: {path}")
    header = lines[0].split("\t")
    if header[:2] != ["source", "target"]:
        raise ValueError(f"unexpected training TSV header: {header!r}")
    for line_number, line in enumerate(lines[1:], start=2):
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) < 2:
            raise ValueError(f"invalid training row on line {line_number}")
        source, target = parts[0].strip(), parts[1].strip()
        origin = parts[2].strip() if len(parts) > 2 else "unknown"
        if source and target:
            pairs.append((source, target, origin))
    return pairs


def _encode_rows(
    tokenizer: Any, pairs: list[tuple[str, str, str]]
) -> list[dict[str, list[int]]]:
    """Tokenize source/target pairs to model inputs and labels (max_length=128)."""
    rows: list[dict[str, list[int]]] = []
    for source, target, _origin in pairs:
        encoded_source = tokenizer(
            source,
            max_length=MAX_LENGTH,
            truncation=True,
            add_special_tokens=True,
        )
        encoded_target = tokenizer(
            text_target=target,
            max_length=MAX_LENGTH,
            truncation=True,
            add_special_tokens=True,
        )
        input_ids = [int(token_id) for token_id in encoded_source["input_ids"]]
        attention_mask = [int(value) for value in encoded_source["attention_mask"]]
        labels = [int(token_id) for token_id in encoded_target["input_ids"]]
        if len(input_ids) < 2 or len(labels) < 2:
            continue
        rows.append(
            {
                "input_ids": input_ids,
                "attention_mask": attention_mask,
                "labels": labels,
            }
        )
    return rows


def _resolve_base_model(requested: Path | None) -> tuple[str, bool]:
    """Return (base model path/id, used_unpruned_fallback)."""
    if requested is not None:
        if not requested.exists() and "/" not in str(requested) and "\\" not in str(requested):
            raise FileNotFoundError(f"base model path not found: {requested}")
        return str(requested), False
    if DEFAULT_PRUNED_MODEL.exists():
        return str(DEFAULT_PRUNED_MODEL), False
    return DEFAULT_FALLBACK_MODEL, True


def _configure_model_for_training(model: Any) -> Any:
    """Apply gradient checkpointing + input grads requirement for LoRA training."""
    model.config.use_cache = False
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    if hasattr(model, "enable_input_require_grads"):
        model.enable_input_require_grads()
    return model


def _generate_reference_checks(
    model: Any, tokenizer: Any, device: torch.device, dtype: torch.dtype
) -> list[dict[str, str]]:
    """Run fixed deterministic generation on the two UI reference sentences."""
    model.eval()
    model.to(device=device, dtype=dtype)
    forced_bos = _single_token_id(tokenizer, TARGET_LANG)
    outputs: list[dict[str, str]] = []
    for sentence in REFERENCE_SENTENCES:
        encoded = tokenizer(
            sentence,
            return_tensors="pt",
            max_length=256,
            truncation=True,
        )
        input_ids = encoded["input_ids"].to(device)
        attention_mask = encoded["attention_mask"].to(device)
        with torch.inference_mode():
            generated = model.generate(
                input_ids=input_ids,
                attention_mask=attention_mask,
                forced_bos_token_id=forced_bos,
                do_sample=False,
                num_beams=4,
                max_new_tokens=MAX_NEW_TOKENS,
            )
        text = tokenizer.batch_decode(generated, skip_special_tokens=True)[0].strip()
        outputs.append({"source": sentence, "translation": text})
    model.to(device="cpu")
    if device.type == "cuda":
        torch.cuda.empty_cache()
    return outputs


def train_lora(
    *,
    base_model: Path | None = None,
    train_file: Path = DEFAULT_TRAIN_FILE,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    epochs: int = DEFAULT_EPOCHS,
    learning_rate: float = DEFAULT_LEARNING_RATE,
    max_pairs: int = DEFAULT_MAX_PAIRS,
    domain_repeat: int = DEFAULT_DOMAIN_REPEAT,
) -> dict[str, Any]:
    """Fine-tune LoRA, merge fp16 weights, save model/tokenizer/metadata."""
    started = time.time()
    if not train_file.exists():
        raise FileNotFoundError(
            f"training file not found: {train_file}; run scripts/prepare_translation_data.py first"
        )
    random.seed(SEED)
    torch.manual_seed(SEED)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(SEED)
    torch.backends.cudnn.deterministic = True
    torch.backends.cudnn.benchmark = False

    base_path, used_fallback = _resolve_base_model(base_model)
    is_local_base = Path(base_path).exists()
    tokenizer = AutoTokenizer.from_pretrained(
        base_path,
        src_lang=SOURCE_LANG,
        tgt_lang=TARGET_LANG,
        local_files_only=is_local_base,
    )
    tokenizer.src_lang = SOURCE_LANG
    tokenizer.tgt_lang = TARGET_LANG
    if TARGET_LANG not in tokenizer.get_vocab() or SOURCE_LANG not in tokenizer.get_vocab():
        raise ValueError(f"tokenizer missing required language tags: {TARGET_LANG}/{SOURCE_LANG}")

    pairs = _load_pairs(train_file)
    if max_pairs > 0:
        pairs = pairs[:max_pairs]
    base_pair_count = len(pairs)
    if domain_repeat > 1:
        domain_pairs = [pair for pair in pairs if pair[2] == "domain_curated"]
        other_pairs = [pair for pair in pairs if pair[2] != "domain_curated"]
        pairs = domain_pairs * domain_repeat + other_pairs
    encoded_rows = _encode_rows(tokenizer, pairs)
    if not encoded_rows:
        raise ValueError("no usable training pairs after tokenization")
    dataset = _TranslationDataset(encoded_rows)

    base = AutoModelForSeq2SeqLM.from_pretrained(base_path, dtype=torch.float32)
    lora_config = LoraConfig(
        r=LORA_R,
        lora_alpha=LORA_ALPHA,
        lora_dropout=LORA_DROPOUT,
        target_modules=list(TARGET_MODULES),
        bias="none",
        task_type="SEQ_2_SEQ_LM",
    )
    model = get_peft_model(base, lora_config)
    model = _configure_model_for_training(model)
    trainable_params = sum(
        parameter.numel() for parameter in model.parameters() if parameter.requires_grad
    )
    total_params = sum(parameter.numel() for parameter in model.parameters())

    use_cuda = torch.cuda.is_available()
    checkpoint_dir = output_dir / "checkpoints"
    training_args = Seq2SeqTrainingArguments(
        output_dir=str(checkpoint_dir),
        per_device_train_batch_size=PER_DEVICE_TRAIN_BATCH_SIZE,
        gradient_accumulation_steps=GRADIENT_ACCUMULATION_STEPS,
        num_train_epochs=float(epochs),
        learning_rate=learning_rate,
        warmup_steps=20,
        logging_steps=LOGGING_STEPS,
        save_strategy="no",
        report_to="none",
        fp16=use_cuda,
        gradient_checkpointing=True,
        gradient_checkpointing_kwargs={"use_reentrant": False},
        seed=SEED,
        data_seed=SEED,
        remove_unused_columns=False,
        dataloader_num_workers=0,
        dataloader_pin_memory=use_cuda,
        optim="adamw_torch",
        max_grad_norm=1.0,
    )
    pad_token_id = int(tokenizer.pad_token_id if tokenizer.pad_token_id is not None else 1)
    trainer = Seq2SeqTrainer(
        model=model,
        args=training_args,
        train_dataset=dataset,
        data_collator=partial(_collate_batch, pad_token_id=pad_token_id),
        processing_class=tokenizer,
    )
    train_output = trainer.train()
    train_loss = getattr(train_output, "training_loss", None)

    output_dir.mkdir(parents=True, exist_ok=True)
    adapter_dir = output_dir / "lora_adapter"
    model.save_pretrained(str(adapter_dir))
    merged = model.merge_and_unload()
    merged = merged.to(device="cpu", dtype=torch.float16)
    merged.config.use_cache = True
    merged.eval()
    merged.save_pretrained(str(output_dir), safe_serialization=True)
    tokenizer.save_pretrained(str(output_dir))

    # Ensure pruned tokenizer config still exposes only the two language tags.
    tok_config_path = output_dir / "tokenizer_config.json"
    if tok_config_path.exists():
        tok_config = json.loads(tok_config_path.read_text(encoding="utf-8"))
        tok_config["extra_special_tokens"] = [TARGET_LANG, SOURCE_LANG]
        tok_config["src_lang"] = SOURCE_LANG
        tok_config["tgt_lang"] = TARGET_LANG
        tok_config_path.write_text(
            json.dumps(tok_config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    reloaded_tokenizer = AutoTokenizer.from_pretrained(output_dir, local_files_only=True)
    if len(reloaded_tokenizer.get_vocab()) != int(merged.config.vocab_size):
        raise RuntimeError(
            f"tokenizer/model vocab mismatch: {len(reloaded_tokenizer.get_vocab())} "
            f"!= {merged.config.vocab_size}"
        )
    forced_bos = _single_token_id(reloaded_tokenizer, TARGET_LANG)
    check_device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    check_dtype = torch.float16 if check_device.type == "cuda" else torch.float32
    reference_checks = _generate_reference_checks(
        merged, reloaded_tokenizer, check_device, check_dtype
    )

    origin_counts: dict[str, int] = {}
    for _source, _target, origin in pairs:
        origin_counts[origin] = origin_counts.get(origin, 0) + 1
    prune_metadata_path = DEFAULT_PRUNED_MODEL / "prune_metadata.json"
    prune_metadata: dict[str, Any] = {}
    if prune_metadata_path.exists():
        prune_metadata = json.loads(prune_metadata_path.read_text(encoding="utf-8"))

    metadata: dict[str, Any] = {
        "model": "nllb-ne-en-ft",
        "base_model": base_path,
        "used_unpruned_fallback": used_fallback,
        "license": "CC-BY-NC-4.0",
        "license_notice": prune_metadata.get(
            "license_notice",
            "Base model facebook/nllb-200-distilled-600M and this derivative are "
            "CC-BY-NC-4.0 (non-commercial use only; attribution to Meta AI/NLLB).",
        ),
        "training_data": {
            "path": str(train_file.relative_to(ROOT)),
            "sha256": hashlib.sha256(train_file.read_bytes()).hexdigest(),
            "pairs_used": len(encoded_rows),
            "origin_counts": origin_counts,
            "heldout": "Real53 and gold_eval_v2 excluded by data preparation script",
            "opus100_license_note": "OPUS-100 dataset card lists license 'unknown' (OPUS-derived)",
            "domain_pairs_license": "MIT/CC0 authored for this project",
        },
        "lora": {
            "r": LORA_R,
            "lora_alpha": LORA_ALPHA,
            "lora_dropout": LORA_DROPOUT,
            "target_modules": list(TARGET_MODULES),
            "task_type": "SEQ_2_SEQ_LM",
            "trainable_params": int(trainable_params),
            "total_params": int(total_params),
        },
        "training": {
            "fp16": use_cuda,
            "gradient_checkpointing": True,
            "max_length": MAX_LENGTH,
            "per_device_train_batch_size": PER_DEVICE_TRAIN_BATCH_SIZE,
            "gradient_accumulation_steps": GRADIENT_ACCUMULATION_STEPS,
            "seed": SEED,
            "epochs": epochs,
            "learning_rate": learning_rate,
            "domain_repeat": domain_repeat,
            "base_pairs_before_repeat": base_pair_count,
            "warmup_steps": 20,
            "optim": "adamw_torch",
            "max_grad_norm": 1.0,
            "device": "cuda" if use_cuda else "cpu",
            "training_loss": float(train_loss) if train_loss is not None else None,
        },
        "merged_fp16": True,
        "vocab_size": int(merged.config.vocab_size),
        "forced_bos_token_id": forced_bos,
        "reference_checks": reference_checks,
        "elapsed_seconds": round(time.time() - started, 2),
    }
    (output_dir / "train_metadata.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return metadata


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="train_nllb_lora.py",
        description="LoRA fine-tune pruned NLLB-200 for Nepali+English -> English.",
    )
    parser.add_argument(
        "--base-model",
        type=Path,
        default=None,
        help="base model path/id (default: models/nllb-ne-en-pruned, else unpruned fallback)",
    )
    parser.add_argument("--train-file", type=Path, default=DEFAULT_TRAIN_FILE)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--epochs", type=int, default=DEFAULT_EPOCHS)
    parser.add_argument("--learning-rate", type=float, default=DEFAULT_LEARNING_RATE)
    parser.add_argument(
        "--max-pairs",
        type=int,
        default=DEFAULT_MAX_PAIRS,
        help=f"limit source pairs before domain repeat (default {DEFAULT_MAX_PAIRS}; 0 = all)",
    )
    parser.add_argument(
        "--domain-repeat",
        type=int,
        default=DEFAULT_DOMAIN_REPEAT,
        help=(
            "repeat curated domain pairs N times before training "
            f"(default {DEFAULT_DOMAIN_REPEAT}; 1 = no repeat)"
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    args = _build_parser().parse_args(argv)
    metadata = train_lora(
        base_model=Path(args.base_model) if args.base_model is not None else None,
        train_file=Path(args.train_file),
        output_dir=Path(args.output_dir),
        epochs=int(args.epochs),
        learning_rate=float(args.learning_rate),
        max_pairs=int(args.max_pairs),
        domain_repeat=int(args.domain_repeat),
    )
    sys.stdout.write(
        f"model saved to {args.output_dir}\n"
        f"pairs used: {metadata['training_data']['pairs_used']}\n"
        f"trainable params: {metadata['lora']['trainable_params']:,} / "
        f"{metadata['lora']['total_params']:,}\n"
        f"training loss: {metadata['training']['training_loss']}\n"
    )
    for check in metadata["reference_checks"]:
        sys.stdout.write(f"  {check['source']} -> {check['translation']}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
