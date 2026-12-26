# Nepglish Editor — full backend (deterministic engine + local NLLB + optional Whisper)
# Target: Oracle Cloud Always Free A1 (ARM64, 4 OCPU / 24 GB, Ubuntu 24.04) or any Docker host.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/root/.cache/huggingface

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates && \
    rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md ./
COPY nepglish_norm ./nepglish_norm
COPY tests/fixtures/heldout_real_v3.jsonl tests/fixtures/heldout_real_v3.metadata.json ./tests/fixtures/
COPY site ./site

# Core engine + server. Torch/transformers power the local NLLB Stage-2 model
# mounted at /app/models/nllb-ne-en-ft (see docker-compose.yml).
RUN pip install --upgrade pip && \
    pip install -e . \
        "fastapi==0.136.3" "uvicorn[standard]==0.49.0" \
        torch "transformers>=4.48" sentencepiece

# Optional local Whisper mic transcription (uncomment to bake it in):
# RUN pip install faster-whisper

EXPOSE 8000

# Single worker on purpose: local models are cached per process.
CMD ["uvicorn", "nepglish_norm.ui_app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
