# nepglish_norm (v4)

## 1. Description

`nepglish_norm` is an offline, rule-based text normalization and
script-disambiguation layer for Nepali-English code-switched ("NepGlish") text
(package version **0.4.0**; v1 `99237ce`, v2 `7cbe6ff`, v3 `80c2160`/`e5e1d9c`).
It repairs broken Unicode, detects and converts legacy Preeti text via
`shuddha`, tokenizes mixed text with exact offsets, maps Romanized Nepali to
canonical Devanagari, preserves English words, and never guesses below a
confidence threshold.

**v0.4.0 makes the default model substantially stronger** (no runtime LLM,
network call, database, or UI; every rule/data source is documented):

- **Exact-spelling surface lexicon** (`surface_lexicon_v4.json`, 22,057 tokens):
  resolves spelling collisions that phonetic-code buckets cannot distinguish
  (`lai`→लाई vs `le`→ले, `ta`→त vs `tatha`→तथा, `geet`→गीत vs `ghata`,
  `tyo`→त्यो vs `thiyo`→थियो, `bhai`→भाइ, `bhane`→भने, `dai`→दाइ,
  `chai`→चाहिँ, `thik`→ठीक, `thikai`→ठीकै, `k`→के, `j`→जे, `kp`→केपी, ...)
  before falling back to phonetic-code lookup.
- **Calibrated real-corpus default PVD** (`pvd_v4.json`): 6,642 codes /
  29,169 entries derived from `pvd_corpus_v3.json` with low-evidence singleton
  codes dropped (3,043 dropped; 3,759→716 singletons) and smoothed weights
  (confident codes 6,543→3,147; honest non-singleton coverage 28.75%→36.60%).
  The synthetic `seed_pvd.json` remains available for legacy comparisons.
- **Expanded English guard** (1,313→**2,524 tokens**): 1,211 observed
  English/brand/slang tokens from the real-corpus training split, with
  per-token provenance (`data/wordlist_additions_v4.tsv`).
- **Fixes** for the reported seed lexical edges (`bhai→भाइ`, `k→के`,
  `bhane→भने`) plus `j`, `kp`, `dai`, `chai`, `thik`, `thikai`, `tara`, `tyo`,
  `thyo`, `vako`, and numeric unit suffixes (`137K`, `1M`, `2k79` stay Latin).

**Measured impact (53-row labeled real held-out subset, draft-reference labels;
`benchmarks/v4_report.json`)**: v4 default Token Accuracy **0.8827** vs legacy
seed **0.7826** (+0.1001), WER 0.1183 vs 0.2184, CER 0.0976 vs 0.1918,
honest coverage 0.7895 vs 0.4000, unresolved 80 vs 228, FNR **0.0** both; gold
fixture Token Accuracy 0.9882 vs 0.9704. `v4 + corpus_context` reaches 0.8918
real Token Accuracy and 0.9970 gold Token Accuracy. Context scoring remains
opt-in (`--corpus-context` / `--context`); the default is token-local and
runs ~0.58 ms/100 chars on the 1000-sentence benchmark.

See [DECISIONS.md](DECISIONS.md) for rule-level rationale (D1–D35) and
[LIMITATIONS.md](LIMITATIONS.md) for scope boundaries and remaining risks.

## 2. Install and quickstart

```bash
pip install -e .            # runtime (pins shuddha==0.1.1)
pip install -e ".[dev]"     # + pytest, pytest-benchmark, pytest-cov, mypy, ruff
```

```python
from nepglish_norm import normalize, pre_tts_normalize, post_asr_normalize

normalize("mero account ko balance kati cha").text
# 'मेरो account को balance कति छ'

normalize("bhai k bhane chai").text
# 'भाइ के भने चाहिँ'       (v4 lexical fixes)

normalize("thik thikai dai geet lai le ta").text
# 'ठीक ठीकै दाइ गीत लाई ले त' (exact-spelling surface layer)

normalize("pani ko bottle").text
# 'pani को bottle'           (ambiguous collision stays unresolved by default)
normalize("pani ko bottle", context_disambiguate=True).text
# 'पानी को bottle'           (opt-in context)
normalize("pani ko bottle", corpus_context=True).text
# 'पानी को bottle'           (opt-in real-corpus context scorer)

pre_tts_normalize("aaja 10:30 baje meeting cha 😊").text
# 'आज १० बजे ३० मिनेट meeting छ'
post_asr_normalize("mero naam , ram ho .").text
# 'मेरो नाम, राम हो.'
```

```bash
python -m nepglish_norm normalize "mero account ko balance kati cha"
python -m nepglish_norm normalize --context "pani ko bottle"
python -m nepglish_norm normalize --corpus-context "pani ko bottle"
python -m nepglish_norm normalize --speech-mode pre_tts "mero phone 5000 ho"
python -m nepglish_norm normalize --speech-mode post_asr "mero naam , ram ho ."
python -m nepglish_norm normalize --json "thik thikai dai k"
python -m nepglish_norm pvd stats
python scripts/benchmark_v4.py
python scripts/eval_speech_v3.py --out benchmarks/speech_v4.json
```

Exit codes: `0` success, `1` runtime error, `2` usage error. `--verbose` adds a
traceback. Passing an explicit `pvd=` disables the surface lexicon unless
`use_surface_lexicon=True` is given (keeps custom-PVD tests deterministic).

### 2.1 Local Web UI (FastAPI + HTML/JS)

A lightweight local playground for interactively testing v0.4.0 is included;
it does **not** change core normalization logic, PVDs, or any benchmark report:

```bash
pip install -e ".[ui]"     # FastAPI 0.136.3 + uvicorn 0.49.0 (already installed in dev env)
python scripts/ui_demo.py  # serves http://127.0.0.1:8000
# options: --port 8010 --host 127.0.0.1 --fixture path/to/heldout_real_v3.jsonl
```

The page is a self-contained HTML/CSS/JS file (`nepglish_norm/data/ui_demo.html`,
no CDN, no Node/npm build step; the server binds localhost by default).

- **Playground & dual outputs:** input box with quick presets (Mixed chat,
  English-heavy, Preeti, Broken Unicode / ZWJ, Speech `10:30` / `₹250` / emoji)
  and controls matching the real API: mode Standard / `--speech-mode pre_tts` /
  `--speech-mode post_asr`; PVD/lexicon selector (`v4 default` with
  surface_lexicon, `v4 without surface_lexicon`, `seed legacy`,
  `corpus v3 legacy`); confidence threshold slider 0.50–0.90 (default 0.70);
  opt-in `corpus_context` and curated context toggles (both off by default),
  plus a **Typo recovery** toggle (default on) for the bounded ED-1 layer below.
  - **Output 1 — Normalized Nepali + English (with typo recovery):** the
    existing `nepglish_norm` output (Devanagari + guarded English,
    contractions/punctuation preserved), with its own **Copy** button. The UI
    layers targeted deterministic cues only for the local inspect path (core
    `normalize()` defaults and all v1–v4 benchmarks are unchanged):
    - `nepglish_norm/typo_correction.py` (D41) adds deterministic bounded
      Damerau-Levenshtein-1 recovery via a length-bucketed single-deletion
      index (mean **0.0093 ms/100 chars**): English tokens (ASCII letters,
      length ≥ 5) not in `surface_lexicon_v4.json` with a unique ED-1 match in
      `english_wordlist.txt` are corrected (`transcation` → `transaction`,
      `balnce` → `balance`, `accout` → `account`); Romanized Nepali tokens
      (ASCII letters, length ≥ 5) with a unique ED-1 match in
      `surface_lexicon_v4.json` are corrected before lookup (e.g. `garekoo` →
      `gareko` → `गरेको`). Exact surface/English matches and ambiguous ties are
      untouched; short words (`ma`, `xa`, `ka`, `ko`, `ni`, `ta`) are never
      corrected. A unique adjacent-transposition match wins over a substitution
      tie (`transcation` → `transaction` vs `translation`). The UI shows
      `Autocorrected` chips such as `transcation → transaction` under Output 1;
      toggling the switch off restores the baseline pipeline. Output 2 consumes
      the corrected Output 1.
    - `nepglish_norm/water_context.py` resolves ambiguous Latin `pani` to
      `पानी` in clear water contexts — `pani ko bottle`, `pani ko glass`,
      `pani ko बोतल`, `pani khanu`, `pani paryo`, `tato pani` (token status
      `Context-disambiguated (water cue)`). Bare `pani` / `pani cha` /
      `ma pani` stay unresolved.
    - `nepglish_norm/colloquial_context.py` adds explicit colloquial surface
      and phrase cues: `tiye` → `थिएँ`; `ka` before a verb (`gayo`, `gaye`,
      `cha`, `x`, ...) → `कहाँ` (otherwise core `का`); `mani` after an
      account/location word (`khata mani`) → `मा नि`; and phrase `gai sakyo` /
      `gayi sakyo` → `गइसक्यो` (merged token). Examples:
      `mero account ko paisa ka gayo , maile transaction gareko tiye usko khata
      mani ako xaina mero bata gai sakyo` →
      `मेरो account को पैसा कहाँ गयो , मैले transaction गरेको थिएँ उसको खाता मा नि आएको छैन मेरो बाट गइसक्यो`.
  - **Output 2 — Pure English (local offline NLLB Stage 2):** Stage 1 output is
    translated into natural English by the locally fine-tuned, vocabulary-pruned
    NLLB model in `models/nllb-ne-en-ft/` (`nepglish_norm/local_translator.py`,
    orchestrator `nepglish_norm/translate.py`). **Zero API keys and zero cloud
    calls at runtime.**
    - `LocalNllbTranslator` loads lazily (`local_files_only=True`), uses GPU
      fp16 when CUDA is available else CPU fp32, caches the loaded model per
      resolved model directory (thread-safe), and decodes deterministically with
      `do_sample=False`, fixed `num_beams=4`, fixed `forced_bos_token_id` for
      `eng_Latn`, and no temperature/top_p/top_k sampling. `eng_Latn` is token
      `47801` in the pruned vocab (47804 tokens).
    - Built by the committed scripts:
      1. `python scripts/prune_nllb_ne_en.py` — prunes
         `facebook/nllb-200-distilled-600M` to Nepali+English: keeps special
         tokens (`<s>`, `<pad>`, `</s>`, `<unk>`, `<mask>`), `npi_Deva` +
         `eng_Latn`, all token IDs observed in the local corpus (Boredoom17
         slice 654,816 rows, SLR54 157,905 rows, English wordlist, Real53,
         gold_eval_v2) plus ASCII/Devanagari base chars/digits and the small
         BPE closure needed for tokenizer fidelity. Slices
         `model.model.shared` + `lm_head` embeddings with weight tying intact.
         Result: **params 615,073,792 → 401,670,144; vocab 256,204 → 47,804**;
         saves `models/nllb-ne-en-pruned/` + `prune_metadata.json` with the
         **CC-BY-NC-4.0** license notice and verifies exact reproduction of the
         unpruned model's greedy translation on 10 Nepali sentences (all 10
         matched on CUDA).
      2. `python scripts/prepare_translation_data.py` — downloads bounded
         OPUS-100 en-ne validation/test/train files (Helsinki-NLP/opus-100,
         pinned revision; raw files gitignored) and combines them with
         `data/translation_domain_pairs.tsv` (curated banking/chat/shop-ledger
         pairs). Real53 and gold_eval_v2 inputs/expected are excluded from
         training (4 exact overlaps dropped; verified zero training overlap).
         Writes `data/derived/translation_train.tsv` (5,530 pairs) + manifest.
      3. `python scripts/train_nllb_lora.py` — 8 GB VRAM LoRA fine-tune:
         peft `r=16`, `lora_alpha=32`, target `q_proj`/`k_proj`/`v_proj`/
         `out_proj`, `fp16=True`, `gradient_checkpointing=True`,
         `max_length=128`, `per_device_train_batch_size=4`,
         `gradient_accumulation_steps=4`, `seed=42`; defaults train on 500
         source pairs (all curated domain pairs + OPUS-100 validation),
         oversampling domain pairs 4×, for 4 epochs at `3e-4` (1,031 pairs
         after repeat; 4,718,592 trainable LoRA params; ~11 min on RTX 5060
         8 GB). Merged fp16 model + adapter + `train_metadata.json` saved to
         `models/nllb-ne-en-ft/` (gitignored; local-only).
    - **Fallback (Deterministic Gloss):** if `models/nllb-ne-en-ft/` weights
      are absent on disk (or local inference fails/returns empty), the zero-LLM
      helper (`nepglish_norm/to_english.py`, `to_english(text)`) maps Output 1
      using a curated ~640-entry lexicon, ~45 phrase entries, explicit suffix
      rules, and deterministic clause reordering. `को` genitive reordering is
      restricted strictly to safe adjacent noun pairs: substances/materials +
      container/object flip to `Y of X` (`पानी को bottle` → `bottle of water`,
      `दूध को गिलास` → `glass of milk`, `चिया को कप` → `cup of tea`), while
      other safe noun pairs keep possessive (`account को balance` →
      `account's balance`); genitives before verbs/unknowns/clauses stay a
      literal `of` and never merge across verbs. `पानी` always maps to `water`
      (never `pani`). Existing English is preserved; unknown words are kept
      verbatim and reported. In gloss mode the UI shows the subtle badge:
      `Deterministic gloss mode — local NLLB model not available`.
    - The panel has its own **Copy** button, dynamic mode badge (`local NLLB ·
      nllb-ne-en-ft` vs `deterministic gloss`), and unmapped/kept-as-is badge.
      Verified local NLLB reference outputs:
      - `भाइ के भने चाहिँ? मेरो account को balance कति छ. पानी को bottle` →
        `What did brother say? What is my account balance? A bottle of water.`
      - `मेरो account को पैसा कहाँ गयो , मैले transaction गरेको थिएँ उसको खाता मा नि आएको छैन मेरो बाट गइसक्यो`
        → `Where did my account money go? I had made a transaction. It has not arrived in his account. It has gone from my side.`
      - `to_english("मेरो account को balance कति छ?").text` →
        `"how much is my account's balance?"`; `to_english("पानी को bottle").text`
        → `"bottle of water"` (deterministic fallback examples).
- **Microphone input (button on the side of the input box):**
  - **Browser Mic (default, zero dependencies):** Web Speech API
    (`SpeechRecognition`/`webkitSpeechRecognition`) defaulting to `ne-NP`, with
    selector for `ne-NP`, `en-IN`, `en-US`. Continuous + interim streaming
    updates the input live while speaking and shows the active mic mode/state
    (`Web Speech` badge + status line). When speech ends the transcript is
    automatically routed through `nepglish_norm` in `post_asr` mode and both
    Output 1 and Output 2 refresh. Permission/network/browser errors are shown
    inline without breaking the page; a Web Speech `network` error explicitly
    says: "Web Speech API requires Google cloud access (blocked in
    Brave/some VPNs/shields). Try Chrome/Edge with shields off, or use Local
    Whisper." Note: Browser Web Speech may use the browser vendor's speech
    service (Chrome/Edge recommended); it is not an offline model.
  - **Optional Local Whisper mode (`/api/transcribe`):** a **Local Whisper**
    toggle (MediaRecorder WebM/WAV upload). It is enabled only when
    `faster-whisper` is installed on the backend
    (`pip install faster-whisper`, optional; not installed in the default
    env; the UI shows this exact command and disables the toggle when
    missing). Recording fixes (D41): the frontend explicitly requests
    `getUserMedia({audio:true})` (or the selected device), verifies a live
    audio track (`readyState === "live"`), lists microphones via
    `enumerateDevices()` in a **Microphone** dropdown, shows a live input-level
    meter (`AudioContext` + `AnalyserNode`), records with
    `MediaRecorder.start(250)`, and on Stop waits for both the final
    `ondataavailable` event and `onstop` before building/uploading the Blob.
    The status line logs exact size/type (e.g.
    `Sent 42.3 KB (43320 bytes, audio/webm;codecs=opus)`); a zero-size Blob
    shows `No audio recorded: blob.size=0 ...` immediately. The backend
    (`nepglish_norm/transcribe.py`) loads a multilingual faster-whisper model
    (default `small`; override with `NEPGLISH_WHISPER_MODEL=medium`,
    `NEPGLISH_WHISPER_DEVICE`, `NEPGLISH_WHISPER_COMPUTE_TYPE`), transcribing
    with `language=None` (auto language detection for mixed speech),
    `vad_filter=False`, `temperature=0.0`, `beam_size=5`, and a
    Nepali/English code-switching initial prompt. Device defaults are CPU +
    `int8` on Windows (no CUDA required). If `faster-whisper` is missing,
    `GET /api/options` and `POST /api/transcribe` return a clear JSON payload
    (`{"available": false, "status": "unavailable", "backend": "faster-whisper",
    "reason": "...", "text": null}`) with HTTP 200; the UI disables the toggle
    and stays on Browser Web Speech without crashing. Empty/oversized uploads
    return structured 400/413 diagnostics (`detail`, `status`, `error`,
    `blob_bytes`, `suffix`, `reason`) and decoder/model errors return
    `status="error"` with `blob_bytes`, `suffix`, `decoder_error` and the exact
    ffmpeg/decoder message (logged at WARNING). Recorded audio is transcribed,
    then automatically passed through `post_asr` to produce both outputs.
    Default max upload: 25 MB.
- **Token inspector:** color-coded per-token chips show what happened to every
  token — Resolved (surface lexicon / PVD), Context-disambiguated (curated /
  corpus), Preserved English, Unresolved (below threshold vs PVD miss),
  Preeti / Unicode repair, and plain preserved tokens. Hover or click a token
  to see its phonetic code, top candidates with weights, confidence vs
  threshold, candidate source, decision rule/reason, Preeti/Unicode flags, and
  the preprocessing events (repair rules, Preeti conversion, speech rewrite).
- **Real53 Reviewer tab:** step through the 53 labeled real Latin/mixed rows
  with side-by-side Input, v4 default output, and editable Draft expected,
  plus a word-level diff (`−` removed / `+` added). Saving writes one
  `expected` label back to `tests/fixtures/heldout_real_v3.jsonl` atomically
  (other lines preserved verbatim) and refreshes sibling metadata
  `fixture_sha256`/`fixture_bytes`; it does not alter label-status provenance.
  Use `--fixture` to point at a copy for safe experimentation.
- **Backend/API:** `nepglish_norm/ui_app.py` (FastAPI app factory
  `create_app`), `nepglish_norm/inspector.py` (read-only decision introspection
  that reuses the core decision path plus the UI cues and attaches
  `english_output`), `nepglish_norm/water_context.py` (targeted deterministic
  `pani` water-context cues), `nepglish_norm/colloquial_context.py` (UI
  colloquial surface/phrase cues), `nepglish_norm/typo_correction.py` (bounded
  deterministic ED-1 typo recovery with delete-1 index),
  `nepglish_norm/local_translator.py` (lazy,
  cached, offline NLLB translator; deterministic decoding), `nepglish_norm/translate.py`
  (local NLLB primary + deterministic gloss fallback orchestration),
  `nepglish_norm/to_english.py` (deterministic gloss helper),
  `nepglish_norm/transcribe.py` (optional faster-whisper wrapper/fallback),
  `nepglish_norm/real53_review.py` (load/atomic save helpers),
  `scripts/ui_demo.py` (runner); model build scripts:
  `scripts/prune_nllb_ne_en.py`, `scripts/prepare_translation_data.py`,
  `scripts/train_nllb_lora.py`; typo delta benchmark:
  `scripts/benchmark_typo_v4.py`. Routes: `GET /`, `GET /api/health`,
  `GET /api/options` (includes `translation` and `local_whisper` status),
  `POST /api/inspect`, `POST /api/transcribe`, `GET /api/real53`,
  `PUT /api/real53/{row_id}`.
- **Scope:** local single-user tool (no auth; core normalization defaults, PVDs,
  surface lexicon, and v1–v4 benchmark reports unchanged; `speech_norm` only
  forwards an optional `use_surface_lexicon` keyword to `normalize` and exposes
  its pure text post-processing helper for the UI inspector). **Output 2 is
  fully local/offline:** no API keys and no cloud calls at runtime; model
  weights `models/nllb-ne-en-pruned/` + `models/nllb-ne-en-ft/` and raw
  OPUS-100 files are gitignored and rebuilt with the committed scripts.
  Tests: `tests/test_inspector.py`, `tests/test_water_context.py`,
  `tests/test_colloquial_context.py`, `tests/test_typo_correction.py`,
  `tests/test_to_english.py`, `tests/test_translate.py`, `tests/test_local_translator.py`,
  `tests/test_transcribe.py`, `tests/test_real53_review.py`,
  `tests/test_ui_app.py`, `tests/test_benchmark_typo_v4.py`.

## 3. Pipeline

```
   input text
       |
       v
 [1] repair_unicode ........ NFC, curated 64-entry cp1252 mojibake,
       |                      repeated combining marks, ZWNJ after virama kept,
       |                      ZWJ removed, matra reorder/collapse fixpoint,
       |                      boundary BOM/zero-width trim
       v
 [2] preeti_convert ........ is_preeti()? -> preeti_to_unicode() via shuddha
       |                      (lone weak alpha-pair signatures like "lz" rejected)
       v
 [3] tokenize .............. devanagari / latin / digit / punct / other,
       |                      exact offsets; contractions stay one latin token;
       |                      'pani' -> punct + latin + punct; URLs/emails atomic
       v
 [4] decide per token ....... non-latin kept; latin:
       |                      (a) English guard (2,524 tokens + possessives +
       |                          single uppercase unit suffixes K/M/B/T)
       |                      (b) exact-spelling surface lexicon (v4 default)
       |                      (c) fallback phonetic_code -> calibrated PVD v4
       |                      (d) replace iff top weight >= 0.70
       |                      (e) optional context_disambiguate / corpus_context
       v
 [5] reconstruct ............ original spacing/punctuation preserved
       |
       v
   NormalizationResult(text, replacements, unresolved, stats)
```

Long inputs (> 50,000 chars) are chunked at whitespace after whole-text repair
and Preeti detection; results are concatenated and merged.

**Speech bridge (`speech_norm.py`, D29, opt-in):** `pre_tts_normalize` runs the
core pipeline, converts times (`10:30`/`10:30 baje` → `१० बजे ३० मिनेट`),
Arabic digits to Devanagari digits, `₹` → `रुपैयाँ`, strips Unicode
`So/Sk/Sm/Sc` symbols/variation selectors, and collapses whitespace.
`post_asr_normalize` maps fullwidth punctuation, collapses tabs/newlines/spaces,
and removes spaces before ASCII `[,.!?;:]`; a single space before `।` is kept.
No ASR/TTS model is bundled or invoked.

## 4. The "bhayena family" example

Input (`normalize`):

```
mero account ko balance kati cha? aaja 5000 pathako, bhayena ki bhayena bhanne confirm gardin na
```

Output:

```
मेरो account को balance कति छ? आज 5000 पठाएको, भएन कि भएन भन्ने confirm गर्दिन न
```

## 5. Default model assets (v4)

### 5.1 Calibrated real-corpus PVD (`pvd_v4.json`, default)

Derived deterministically from `data/pvd_corpus_v3.json` by
`scripts/calibrate_pvd_v4.py`: drop candidates with count < 2; drop singleton
codes with total evidence < 50; cap at 15 candidates; smooth candidate shares
toward uniform with `K=10` and renormalize.

| Stat | corpus v3 | **pvd_v4 (default)** |
|---|---:|---:|
| Codes / entries | 9,685 / 32,212 | **6,642 / 29,169** |
| Confident codes (top weight ≥ 0.70) | 6,543 (67.56%) | **3,147 (47.38%)** |
| Singleton codes | 3,759 (all confident 1.0) | **716** (evidence ≥ 50) |
| Confident excluding singletons | 2,784 (28.75%) | **2,431 (36.60%)** |

Weights are normalized frequency shares after smoothing, not calibrated
probabilities. License CC BY-SA 4.0 derived; SHA-256
`3858b1d905b0db216ef8a492a06d03b8330f961122acc6e733baa15247a750e1`.
The synthetic `seed_pvd.json` (866 entries / 735 codes, 859 curated words,
91.43% seed confident coverage) stays in the package for legacy benchmarks and
custom-PVD tests; it is no longer the default.

### 5.2 Exact-spelling surface lexicon (`surface_lexicon_v4.json`)

Built by `scripts/build_surface_lexicon_v4.py` from the non-holdout training
split (809,592 rows; 5,963,911 Devanagari tokens; 2,004,090 unguarded Romanized
tokens) with three ordered sources:

1. **18 curated overrides** (`scripts/surface_overrides_v4.tsv`, MIT):
   `k`→के, `j`→जे, `kp`→केपी, `bhai`→भाइ, `bhane`→भने, `bhanne`→भन्ने,
   `chai`/`xai`→चाहिँ, `vako`→भएको, `thik`→ठीक, `thikai`→ठीकै, `dai`→दाइ,
   `tara`→तर, `xa`→छ, `xaina`/`chaina`/`chhaina`→छैन, `thyo`→थियो.
2. **Seed variant mappings:** 950 unambiguous variants resolve at weight 1.0;
   8 ambiguous variants (`ma`, `pani`, `ki`, `jana`, ...) keep their seed
   candidate distribution below 0.70.
3. **Validated shuddha mappings:** 21,081 observed training tokens whose
   Roman→Devanagari conversion is a Brihat headword or observed ≥5 times in
   Devanagari text, canonicalized to standard seed spellings (`अरु`→`अरू`,
   `ठिक`→`ठीक`, `येस्तो`→`यस्तो`, `हरु`→`हरू`, `जत्ति`→`जति`), corrected/skipped
   when a better-attested corpus candidate dominates.

22,057 tokens; SHA-256
`31531c3b3f34a9c2e8de30863a6179e61a71dd97575d7fdba40c67b68fddae7f`;
read-only cached loader (`surface_lexicon.py`); license CC BY-SA 4.0 derived +
MIT curated/seed entries. See [DECISIONS.md](DECISIONS.md) D32.

### 5.3 Context scorer (v3, still opt-in)

`corpus_context=True` / `--corpus-context` loads
`nepglish_norm/data/context_bigrams_v3.json` (6 D20 codes, 106 surface
mappings, CC BY-SA 4.0 derived) through the deeply read-only, fingerprinted
cache in `bigram_context.py`. Scoring (D28): contextual-neighbor path with
prior + log-count bigram/attached evidence + small spelling bonus (extra for
non-top spelling candidates, margin 0.5); surface-only fallback only for
non-top candidates. `context_disambiguate=True` / `--context` adds the synthetic
curated cues. Both remain opt-in: on the 53-row real draft reference
`v4 + corpus_context` improves Token Accuracy 0.8827→0.8918 and reduces
unresolved 80→71 with FNR 0.0, and on gold it reaches 0.9970 / 98.57% EM
(v4 + curated reaches 1.0). They stay off by default to preserve the v1/v2
"never guess below threshold"/A4 contract until human-verified real labels
confirm the gain.

### 5.4 English guard (2,524 tokens)

`english_wordlist.txt` = 951 FrequencyWords base tokens (CC-BY-SA-4.0) + 314
v1/v2 curated additions + 48 v3 observed false positives + **1,211 v4 observed
English tokens** (`data/wordlist_additions_v4.tsv`, SHA-256
`56a02243...`, 70,553 bytes; `scripts/wordlist_v4_candidates.txt`). Auto rule:
lowercase ASCII alpha length 4–20, training count ≥ 10, FrequencyWords en_50k
rank ≤ 25,000, not a seed variant, not in the Nepali blocklist, and shuddha
conversion not a high-frequency Devanagari form (1,176 tokens); plus 35
curated observed English/slang/brand tokens (`plz`, `artist`, `kitchen`, `skip`,
`songs`, `uploaded`, `playlist`, `pranks`, `tiktok`, `facebook`, `positive`,
`style`, `male`, `female`, ...). Curated additions MIT; collection inherits
CC-BY-SA-4.0 via base. Possessives (`Ram's`/`Ram’s`) and single uppercase unit
suffixes (`K`, `M`, `B`, `T`) are protected. Homographs `man`/`sun` stay in the
list and are documented in LIMITATIONS.md.

## 6. Evaluation and benchmarks

Reports: v1 `benchmarks/v1_baseline.json`, v2 `benchmarks/v2_report.json`,
v3 `benchmarks/v3_report.json` (frozen legacy seed/corpus evaluation),
**v4 `benchmarks/v4_report.json`**, speech `benchmarks/speech_v4.json`
(plus frozen `speech_v3.json`).

### 6.1 v4 default vs legacy variants (threshold 0.70)

Gold = 70-row `gold_eval_v2.jsonl`; Real53 = labeled real held-out Latin/mixed
subset (53 rows, **assistant-drafted labels pending human verification**,
`label_status` in `tests/fixtures/heldout_real_v3.metadata.json`; 51 clean/
English no-op rows excluded from headline accuracy). FNR is 0.000000 for every
variant on both sets.

| Variant | Gold TokAcc / EM / CER | Real53 TokAcc / EM / CER / WER | Real53 honest cov | Real53 unresolved |
|---|---|---:|---:|---:|
| seed legacy default | 0.970414 / 0.871429 / 0.024714 | 0.782609 / 0.301887 / 0.191778 / 0.218402 | 0.4000 | 228 (54/174) |
| seed legacy + curated | 1.000000 / 1.000000 / 0.0 | 0.786653 / 0.301887 / 0.187256 / 0.214358 | 0.4000 | 224 (50/174) |
| seed legacy + corpus ctx | 0.994083 / 0.971429 / 0.004219 | 0.794742 / 0.301887 / 0.183967 / 0.206269 | 0.4000 | 216 (42/174) |
| corpus PVD v3 legacy | 0.928994 / 0.800000 / 0.069319 | 0.813953 / 0.301887 / 0.160123 / 0.187058 | 0.5316 | 178 (150/28) |
| corpus PVD v3 + corpus ctx | 0.949704 / 0.842857 / 0.053044 | 0.822042 / 0.301887 / 0.156218 / 0.178969 | 0.5263 | 170 (142/28) |
| **v4 default** | **0.988166 / 0.942857 / 0.006028** | **0.882710 / 0.320755 / 0.097636 / 0.118301** | **0.7895** | **80 (50/30)** |
| v4 + curated context | 1.000000 / 1.000000 / 0.0 | 0.882710 / 0.320755 / 0.097636 / 0.118301 | 0.7895 | 80 (50/30) |
| v4 + corpus context | 0.997041 / 0.985714 / 0.001206 | **0.891810** / 0.320755 / 0.093114 / 0.109201 | 0.7868 | 71 (41/30) |
| v4 + both contexts | 1.000000 / 1.000000 / 0.0 | **0.891810** / 0.320755 / 0.093114 / 0.109201 | 0.7868 | 71 (41/30) |

Real53 token counts: T = 575 Latin tokens, E = 195 English-guarded, R = 300
surface/PVD-resolved, U = 80 (50 below threshold, 30 PVD-miss) for v4 default;
raw coverage 0.521739, honest 0.789474. Mixed-50 honest coverage rises from
0.9050 (legacy) to **0.9553** (v4; raw 0.7277, unresolved 8 vs 17).
`v3 → v4` delta (v3 fixture report): real53 Token Accuracy +0.103135
(0.779575→0.882710), Sentence EM +0.018868, gold Token Accuracy +0.017752.

Top remaining concrete errors (v4 default, 53 rows): `पनि → pani` (7),
`मा → ma` (7), `Nepal → नेपाल` (3), `BiBek → विवेक` (2), `Radhe → राधे` (2),
`alish → अलिश` (2), `nepal → नेपाल` (2), `कलाउटे → कलौटे` (2), and singletons
such as `Ashis → आशिष`, `Balen → बलेन`, `DNx → दिन्छ`, `Devika → देवीका`.
Most are context-dependent D20 tokens (pani/ma), proper-name/English label
policy choices, or spelling variants — not tokenizer/Preeti/unicode failures.

### 6.2 Threshold sweep (v4 default)

`benchmarks/v4_report.json` has a 0.50–0.90 sweep on both gold and Real53;
0.70 is on a stable plateau (gold Token Acc 0.988166 / EM 0.942857 / FNR 0;
real 0.882710 / 0.320755 / FNR 0; gold unresolved 4 context-dependent rows).

### 6.3 Latency (`benchmark_1000.txt`, 100 warm-up, 5 runs, pooled percentiles)

| Variant | mean ms/100 chars | p50 | p95 | p99 | mean ms/sentence |
|---|---:|---:|---:|---:|---:|
| seed legacy default | 0.201040 | 0.189783 | 0.274159 | 0.332486 | 0.230253 |
| **v4 default** | **0.583746** | 0.538050 | 0.922484 | 1.159326 | 0.668003 |
| v4 + corpus context | 1.079573 | 1.032791 | 1.593688 | 1.892232 | 1.234863 |
| v4 + both contexts | 1.123537 | 1.071392 | 1.682357 | 2.013400 | 1.285985 |

Hardware-dependent (CPython 3.14.0, Windows 11, AMD64 16 CPUs). v4 surface
lookup roughly doubles default latency vs legacy seed but stays under the
2 ms/100-char test gate.

### 6.4 Speech bridge results (`benchmarks/speech_v4.json`)

| Check | Rows | Result |
|---|---:|---|
| SLR143 `post_asr` drift vs raw | 675 | CER 0.000633, WER 0.000320, unchanged 95.85%, idempotence 100%, FNR 0.0 |
| SLR54 held-out `post_asr` drift | 595 | CER 0.000283, WER 0.005239, unchanged 99.50%, idempotence 100%, FNR 0.0 |
| Synthetic ASR-style noise (labeled synthetic) | 100 | raw CER 0.111776 / WER 0.330692 → 0.0 / 0.0 recovery 100% |
| `pre_tts` gold mixed+English FNR | 35 | FNR 0.0 |
| `pre_tts` 50-sentence mixed | 50 | honest coverage 0.9553 (v4; was 0.9050) |
| `pre_tts` held-out real Latin/mixed | 53 | honest coverage 0.7895, FNR 0.0, idempotence 100% |
| Feature probes / pairs | 8 / 84 | 8/8 pass; 40 post-ASR + 44 pre-TTS pairs |

Audio round-trip remains skipped with `performed=false` (no local whisper /
faster-whisper / piper / espeak-ng installed). SLR143 is CC BY-NC-SA 4.0
evaluation-only; raw files stay gitignored.

### 6.5 Quality gates (v4 + UI + D41)

- `python -m pytest` — **891 passed, 0 failed, 0 skipped/xfailed**.
- Coverage: **97% statement+branch total**; `typo_correction` 99%,
  `colloquial_context` 100%, `water_context` 100%, `translate` 100%,
  `inspector` 99%, `to_english` 98%, `transcribe` 99%, `local_translator` 93%,
  `real53_review` 98%, `ui_app` 100%, `surface_lexicon` 100%,
  `bigram_context` 97%, `cli` 95%, `normalize` 92%, `phonetic_code` 100%,
  `preeti_convert` 100%, `speech_norm` 100%, `tokenizer` 94%,
  `unicode_repair` 95%, `variant_dictionary` 92%, `__init__`/`__main__` 100%.
- `python -m mypy nepglish_norm scripts` — strict clean, 43 source files.
- `python -m ruff check .` — clean (E, F, W, I, B, UP; line length 100);
  zero `print()` calls and zero bare `except:` in package/scripts.
- Clean git tree; v1/v2/v3/v4 reports untouched, v4 report/fixtures/provenance
  committed; no changes to core `normalize()` defaults, `surface_lexicon_v4.json`,
  or `pvd_v4.json`. The new delta is isolated in
  `benchmarks/v4_typo_report.json` (see §6.6).

### 6.6 Typo-tolerant delta report (D41, separate from frozen v4 report)

`python scripts/benchmark_typo_v4.py` writes
`benchmarks/v4_typo_report.json`; it never writes or modifies
`benchmarks/v4_report.json` (records its SHA-256
`477900c2369ef7685b900faffd2052397c8da1511998740585f5935b2cfb8b43`).

- **Core v4 invariant:** running core `normalize()` v4 default with
  `typo_recovery=false` reproduces the frozen v4 metrics exactly (gold
  token accuracy `0.988166`, sentence EM `0.942857`; 53-row draft-labeled real
  token accuracy `0.88271`, sentence EM `0.320755`; FNR `0.0` on every
  slice). Adding the typo pre-pass leaves gold/noop unchanged and keeps FNR
  **`0.0`** on gold, labeled real, noop, and all 8 synthetic diagnostic
  probes.
- **Synthetic probe delta (not corpus data):** template FNR `0.700 → 0.000`,
  token accuracy `0.764706 → 1.000000`, sentence EM `0.25 → 1.00`;
  6 probes improve exact match, 2 safety probes stay unchanged
  (`ma xa ka ko ni ta`; ambiguous tie `acount`). All six safety checks pass
  (short words, ambiguous tie, exact surface, exact English).
- **Honest tradeoff on draft labels:** on the 53 assistant-drafted Real53 rows,
  16 typo corrections across 13 rows change token accuracy
  `0.88271 → 0.879676` and sentence EM `0.320755 → 0.301887` because some draft
  references retain input spelling errors (e.g. `parnk`, `comming`) and some
  unique surface-lexicon ED-1 matches choose a different valid Nepali word;
  FNR stays `0.0`. This is why the layer is toggleable and kept out of core
  `normalize()` and the frozen v4 report.
- **Latency:** typo layer alone (delete-1 index, warm) mean
  **0.0093 ms/100 chars**, p95 `0.0191 ms/100 chars` (target < 2 ms/100 chars).

## 7. Known limitations (summary of LIMITATIONS.md)

- **Real labels are assistant-drafted drafts** pending human review; all
  Real53 figures are draft-reference metrics.
- **D20 ambiguity remains token-local by default:** `pani` (`पनि`/`पानी`) and
  `ma` (`म`/`मा`) stay unresolved unless context flags are enabled; context
  flags are still opt-in pending human-verified evidence.
- **Surface lexicon limits:** shuddha-based conversions can inherit spelling
  biases; curated standard-spelling choices (`ठीक`, `जति`, `भाइ`, `चाहिँ`) are
  judgment calls; uncommon/unknown spellings fall back to PVD v4; proper names
  not in the English guard may be transliterated or left unresolved.
- **Calibrated corpus PVD** still has frequency-share weights, some rare
  correct words below threshold, and no probability calibration.
- **English guard** is finite (2,524 tokens) and includes some homographs;
  `man`/`sun` stay English; out-of-list English can fall through.
- **Unicode repair** is conservative (64-entry mojibake table, ZWJ removed,
  matra reorder fixpoint); pipeline-level fuzz non-idempotence on pathological
  isolated-matra + Latin substitutions remains documented.
- **UI cues are narrow/local:** `pani` water cue and colloquial cues
  (`tiye`, `ka`+verb, `mani`, `gai sakyo`) apply only to the UI inspector output;
  core `normalize()` keeps its safe defaults and v1–v4 benchmarks stay frozen.
- **Typo recovery (UI toggle, default on):** bounded Damerau-Levenshtein-1
  English/Romanized recovery; exact surface/English matches win and ambiguous
  ties stay untouched. `garek`/`xain` are already exact surface-lexicon entries
  (`garek → गरेका`, `xain → छैन`) so the exact-match rule prevents overriding
  them; `transcation` resolves via a unique transposition tie-break over the
  substitution alternative `translation`. On assistant-drafted Real53 labels
  some draft-reference spelling variants/typos are intentionally left as-is, so
  the typo layer slightly changes draft accuracy; see §6.6 and
  [LIMITATIONS.md](LIMITATIONS.md).
- **Local NLLB Output 2** requires gitignored weights built by the three
  scripts (CC-BY-NC-4.0 base/derivative; OPUS-100 card license unknown); it is
  deterministic on a given device, can mistranslate/drop clauses on unseen or
  noisy multi-sentence text, and falls back to deterministic gloss with a
  visible badge if weights are absent or local inference fails.
- **Speech** is text-only; no audio inference or verified ASR/TTS round-trip.

Full list with examples: [LIMITATIONS.md](LIMITATIONS.md).

## 8. License and data provenance

- **Code:** MIT (`LICENSE`). **Package version:** 0.4.0.
  Full URLs/licenses/row counts/SHA-256: [data/raw/PROVENANCE.md](data/raw/PROVENANCE.md).
- **`nepglish_norm/data/pvd_v4.json` (default):** calibrated real-corpus PVD,
  CC BY-SA 4.0 derived (sources: Boredoom17/Nepali-Corpus [IRIISNEPAL MIT,
  Nepali Wikipedia CC BY-SA 4.0, YouTube comments CC BY 4.0], OpenSLR SLR54
  CC BY-SA 4.0, Brihat Sabdakosh MIT); parent `data/pvd_corpus_v3.json`.
- **`nepglish_norm/data/surface_lexicon_v4.json`:** CC BY-SA 4.0 derived
  statistics + MIT curated overrides (`scripts/surface_overrides_v4.tsv`,
  18 rows) and seed variants.
- **`nepglish_norm/data/seed_pvd.json`:** explicitly **SYNTHETIC** legacy PVD
  (866 entries / 735 codes; MIT), not default in v4.
- **`nepglish_norm/data/context_cues.json`:** **SYNTHETIC** curated cues (MIT,
  opt-in); **`context_bigrams_v3.json`:** CC BY-SA 4.0 derived real-corpus
  statistics (opt-in).
- **`nepglish_norm/data/english_wordlist.txt`:** 2,524 tokens = 951
  FrequencyWords base (CC-BY-SA-4.0) + 314 v1/v2 curated + 48 v3
  (`data/wordlist_additions_v3.tsv`) + 1,211 v4
  (`data/wordlist_additions_v4.tsv`, 1,176 auto-rule + 35 manual allowlist;
  SHA `56a02243...`); MIT curated additions, collection inherits CC-BY-SA-4.0.
- **`tests/fixtures/heldout_real_v3.jsonl`:** 104-row cleaned/labeled fixture
  (SHA `ee216124...`; 53 labels assistant-drafted pending human review; backup
  `heldout_real_v3.unlabeled.bak`, SHA `ff43b568...`); **`gold_eval_v2.jsonl`**
  (70 authored rows); `sample_corpus.jsonl` clearly labeled synthetic fixture.
- **Speech data:** OpenSLR SLR143 transcripts/archive CC BY-NC-SA 4.0
  (evaluation-only, gitignored, no audio committed); SLR54 CC BY-SA 4.0.
- **Local NLLB translation model (Output 2, local-only/gitignored):**
  base `facebook/nllb-200-distilled-600M` is **CC-BY-NC-4.0** (non-commercial
  use only; attribution Meta AI/NLLB); pruned/fine-tuned derivatives inherit
  CC-BY-NC-4.0. Built by `scripts/prune_nllb_ne_en.py` (615,073,792 →
  401,670,144 params; vocab 256,204 → 47,804; `models/nllb-ne-en-pruned/`) and
  `scripts/train_nllb_lora.py` (merged fp16 `models/nllb-ne-en-ft/`).
  Training data: `Helsinki-NLP/opus-100` en-ne (bounded validation/test/train
  slices, revision `805090dc...`; dataset card lists license `unknown`,
  OPUS-derived, local non-commercial research use, raw files gitignored) +
  committed `data/translation_domain_pairs.tsv` (MIT/CC0). Real53 and
  `gold_eval_v2.jsonl` are excluded from training. See
  [data/raw/PROVENANCE.md](data/raw/PROVENANCE.md) for all hashes/metadata.
- **Reports:** `benchmarks/v1_baseline.json`, `benchmarks/v2_report.json`,
  `benchmarks/v3_report.json`, `benchmarks/v4_report.json` (untouched),
  `benchmarks/v4_typo_report.json` (separate D41 delta with synthetic
  diagnostic probes, no external corpus data added), `benchmarks/speech_v3.json`,
  `benchmarks/speech_v4.json`.
- **Dev/test tooling pinned:** `pytest==9.0.3`, `pytest-benchmark==5.3.1`,
  `pytest-cov==7.1.0`, `mypy==2.5.0`, `ruff==0.17.8`, `httpx==0.28.1` (dev);
  `fastapi==0.136.3`, `uvicorn==0.49.0` (`ui` extra); local NLLB model build/
  inference uses `torch 2.14.1+cu130`, `transformers 5.27.1`, `peft 0.22.0`,
  `sentencepiece 0.2.3`, `accelerate 1.16.0` in this environment (not required
  for core/v4 normalization; weights not committed; `tests/test_local_translator.py`
  requires the locally built `models/nllb-ne-en-ft/` weights); optional Local
  Whisper uses `faster-whisper` only when installed separately (not a required
  or pinned dependency; model weights are downloaded/cached by faster-whisper on
  first use, not committed); NepaliKit omitted (D4).
