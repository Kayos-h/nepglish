"""Local, offline, zero-API-key Nepali+English -> English NLLB translator.

Stage 2 of the UI pipeline: the deterministic Stage 1 ``nepglish_norm`` output
(normalized Devanagari + preserved English) is translated to natural English
by the locally fine-tuned, vocabulary-pruned ``models/nllb-ne-en-ft/`` model.

Properties:
  * Lazily loaded (importing this module does not load model weights).
  * GPU (fp16) when CUDA is available, otherwise CPU (fp32).
  * Zero network/cloud calls: ``local_files_only=True`` for model/tokenizer.
  * Deterministic decoding: ``do_sample=False``, fixed ``num_beams=4`` (or 1),
    fixed ``forced_bos_token_id`` for ``eng_Latn``; no temperature/top_p/top_k.
  * Loaded model instances are cached per (resolved model directory, num_beams).

If model weights are not present on disk, :func:`local_model_available` and
:func:`get_local_translator` return False/None so the caller can fall back to
the deterministic ``to_english`` gloss mapper.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MODEL_DIR = ROOT / "models" / "nllb-ne-en-ft"
MODEL_DIR_ENV = "NEPGLISH_NLLB_MODEL_DIR"
SOURCE_LANG = "npi_Deva"
TARGET_LANG = "eng_Latn"
DO_SAMPLE = False
NUM_BEAMS = 4
MAX_SOURCE_LENGTH = 256
MAX_NEW_TOKENS = 128
MODEL_NAME = "nllb-ne-en-ft"
BACKEND_NAME = "nllb-200-distilled-600M-ft"
LICENSE_NOTICE = (
    "CC-BY-NC 4.0 — derivative of facebook/nllb-200-distilled-600M; "
    "non-commercial use only; weights are local-only and gitignored."
)

_WEIGHT_FILES = (
    "model.safetensors",
    "model.safetensors.index.json",
    "pytorch_model.bin",
    "pytorch_model.bin.index.json",
)
_TRANSLATOR_CACHE: dict[tuple[str, int], LocalNllbTranslator] = {}
_CACHE_LOCK = threading.Lock()


def resolve_model_dir(model_dir: Path | None = None) -> Path:
    """Resolve the local model directory (explicit arg > env override > default)."""
    if model_dir is not None:
        return Path(model_dir)
    env_value = os.environ.get(MODEL_DIR_ENV, "").strip()
    if env_value:
        return Path(env_value)
    return DEFAULT_MODEL_DIR


def _has_model_weights(path: Path) -> bool:
    """Return True when a directory contains config, tokenizer, and model weights."""
    if not path.is_dir():
        return False
    if not (path / "config.json").is_file():
        return False
    if not (
        (path / "tokenizer.json").is_file()
        or (path / "tokenizer_config.json").is_file()
    ):
        return False
    return any((path / filename).is_file() for filename in _WEIGHT_FILES)


def local_model_available(model_dir: Path | None = None) -> bool:
    """Return True when local fine-tuned NLLB weights are present on disk."""
    return _has_model_weights(resolve_model_dir(model_dir))


def _display_path(path: Path) -> str:
    """Return a repo-relative path when possible, otherwise the absolute string."""
    try:
        return str(path.resolve().relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        return str(path)


def _single_token_id(tokenizer: Any, token: str) -> int:
    """Return a single token ID as int, rejecting list/unknown results."""
    value = tokenizer.convert_tokens_to_ids(token)
    if not isinstance(value, int):
        raise ValueError(f"token {token!r} did not resolve to a single ID: {value!r}")
    return int(value)


class LocalNllbTranslator:
    """Lazily constructed local NLLB translator with deterministic decoding."""

    def __init__(self, model_dir: Path | None = None, *, num_beams: int = NUM_BEAMS) -> None:
        resolved_dir = resolve_model_dir(model_dir)
        if not _has_model_weights(resolved_dir):
            raise FileNotFoundError(f"local NLLB model weights not found: {resolved_dir}")
        if num_beams not in {1, 4}:
            raise ValueError("num_beams must be fixed to 1 (greedy) or 4")
        import torch
        from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

        self.model_dir = resolved_dir
        self.model_name = MODEL_NAME
        self.num_beams = num_beams
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        torch_dtype = torch.float16 if self.device == "cuda" else torch.float32
        self.dtype = "float16" if self.device == "cuda" else "float32"
        tokenizer = AutoTokenizer.from_pretrained(
            str(resolved_dir),
            local_files_only=True,
            src_lang=SOURCE_LANG,
            tgt_lang=TARGET_LANG,
        )
        tokenizer.src_lang = SOURCE_LANG
        tokenizer.tgt_lang = TARGET_LANG
        model = AutoModelForSeq2SeqLM.from_pretrained(
            str(resolved_dir),
            local_files_only=True,
            dtype=torch_dtype,
        )
        model.to(self.device)
        model.eval()
        self._torch: Any = torch
        self._tokenizer: Any = tokenizer
        self._model: Any = model
        self._forced_bos_token_id = _single_token_id(tokenizer, TARGET_LANG)

    @property
    def forced_bos_token_id(self) -> int:
        """Fixed target language token ID (eng_Latn) used for generation."""
        return self._forced_bos_token_id

    def translate(self, text: str) -> str:
        """Translate Stage 1 output to English deterministically."""
        if not text or not text.strip():
            return ""
        encoded = self._tokenizer(
            text,
            return_tensors="pt",
            truncation=True,
            max_length=MAX_SOURCE_LENGTH,
        )
        device = self._torch.device(self.device)
        input_ids = encoded["input_ids"].to(device)
        attention_mask = encoded["attention_mask"].to(device)
        with self._torch.inference_mode():
            generated = self._model.generate(
                input_ids=input_ids,
                attention_mask=attention_mask,
                forced_bos_token_id=self._forced_bos_token_id,
                do_sample=DO_SAMPLE,
                num_beams=self.num_beams,
                max_new_tokens=MAX_NEW_TOKENS,
            )
        decoded: str = self._tokenizer.batch_decode(generated, skip_special_tokens=True)[0]
        return decoded.strip()


def get_local_translator(
    model_dir: Path | None = None, *, num_beams: int = NUM_BEAMS
) -> LocalNllbTranslator | None:
    """Return the cached local translator, loading it lazily, or None if absent."""
    resolved_dir = resolve_model_dir(model_dir)
    if not _has_model_weights(resolved_dir):
        return None
    key = (str(resolved_dir.resolve()), num_beams)
    cached = _TRANSLATOR_CACHE.get(key)
    if cached is not None:
        return cached
    with _CACHE_LOCK:
        cached = _TRANSLATOR_CACHE.get(key)
        if cached is None:
            cached = LocalNllbTranslator(resolved_dir, num_beams=num_beams)
            _TRANSLATOR_CACHE[key] = cached
        return cached


def clear_local_translator_cache() -> None:
    """Drop cached translator instances (useful for tests/reconfiguration)."""
    with _CACHE_LOCK:
        _TRANSLATOR_CACHE.clear()


def local_translator_status(model_dir: Path | None = None) -> dict[str, Any]:
    """Return JSON-friendly local translator availability/config metadata."""
    resolved_dir = resolve_model_dir(model_dir)
    available = _has_model_weights(resolved_dir)
    resolved_key = str(resolved_dir.resolve())
    cached = next(
        (
            translator
            for (cached_path, _beams), translator in _TRANSLATOR_CACHE.items()
            if cached_path == resolved_key
        ),
        None,
    )
    return {
        "available": available,
        "mode": "local_nllb" if available else "gloss",
        "backend": BACKEND_NAME if available else "deterministic_lexicon_v1",
        "model": MODEL_NAME if available else None,
        "model_dir": _display_path(resolved_dir),
        "loaded": cached is not None,
        "device": cached.device if cached is not None else None,
        "dtype": cached.dtype if cached is not None else None,
        "do_sample": DO_SAMPLE,
        "num_beams": NUM_BEAMS,
        "forced_bos_token": TARGET_LANG,
        "license": "CC-BY-NC-4.0",
        "license_notice": LICENSE_NOTICE,
    }
