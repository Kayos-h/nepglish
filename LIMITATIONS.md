# Limitations (v4)

`nepglish_norm` is a deterministic, token-level normalizer. This file lists what
it does **not** solve, with concrete examples. Every item here is a deliberate
scope boundary, not a bug report — knowing them is part of using the package
responsibly.

## 1. Default calibrated PVD + surface lexicon: what changed and what is still uncertain

v0.4.0 changes the shipped default from the hand-curated synthetic seed PVD to:

- **`pvd_v4.json`** — calibrated real-corpus PVD (6,642 codes / 29,169 entries,
  3,147 confident codes, 716 evidence-filtered singletons; CC BY-SA 4.0
  derived), built by `scripts/calibrate_pvd_v4.py` from
  `data/pvd_corpus_v3.json`. Low-evidence singleton codes were dropped (3,043
  codes; original 3,759 singletons) and weights smoothed (K=10). Confident
  non-singleton coverage rises from 28.75% to 36.60%, but weights remain
  normalized frequency shares, not calibrated probabilities.
- **`surface_lexicon_v4.json`** — 22,057 exact-spelling tokens (18 curated
  overrides, 950 unique seed variants, 8 ambiguous seed variants, 21,081
  shuddha-validated training-corpus conversions; CC BY-SA 4.0 + MIT).
- **`seed_pvd.json`** remains shipped and explicitly **SYNTHETIC** (866
  entries / 735 codes, 859 hand-curated words); it is preserved for legacy
  benchmarks and custom-PVD tests, not used by the default path.

Remaining PVD/lexicon limitations:

- **Weights are heuristics, not probabilities.** Smoothing/filters reduce
  singleton overconfidence but do not calibrate confidence against accuracy.
- **Surface mappings inherit shuddha biases.** A Roman token is accepted only
  when its conversion is a Brihat headword or frequent Devanagari form and is
  not dwarfed by a better-attested corpus candidate, but shuddha's schwa
  behaviour can still pick a wrong-but-attested word; curated overrides fix
  specific known cases rather than solving Romanization globally.
- **Canonical spelling choices are judgment calls.** The lexicon prefers
  standard forms such as `ठीक`, `जति`, `भाइ`, `चाहिँ`, `हरू`, `अरू`, `यस्तै`;
  other valid spellings (e.g. `ठिक`, `जत्ति`, `कलौटे` vs `कलाउटे`) may differ
  from a particular annotation guide. Proper names (`Balen`, `Alish`,
  `BiBek`, `Radhe`, `Devika`) are not consistently transliterated or protected.
- **Default ambiguity policy is unchanged for true collisions:** `pani`
  (`पनि`/`पानी`) and `ma` (`म`/`मा`) still stay unresolved without context
  flags. `final53` v4 default leaves 80 tokens unresolved (50 below threshold,
  30 PVD-miss); 14 of the top errors are `pani`/`ma`.

Coverage numbers are separated and reproduced by `scripts/benchmark_v4.py`
(v4) and `scripts/benchmark_v3.py` (frozen legacy):

| Set (v4 default) | T (Latin) | E (English guard) | R (resolved ≥0.70) | U (below / miss) | Raw R/T | Honest R/(T−E) |
|---|---:|---:|---:|---:|---:|---:|
| v3.1 labeled real Latin/mixed subset (53 rows, draft labels) | 575 | 195 | 300 | 80 (50 / 30) | 52.17% | 78.95% |
| v4 mixed-50 fixture | 235 | 56 | 171 | 8 (3 / 5) | 72.77% | 95.53% |
| v4 gold fixture (70 rows) | 195 | 125 | 60 | 10 (10 / 0) | 30.77% | 85.71% |

The 70-row gold fixture still has 10 below-threshold tokens (4 after resolution
on context rows: `pani`, `ma`); gold raw coverage is low because 15
English-heavy rows intentionally contribute many English-guarded tokens.

**Label provenance boundary:** the 53 Latin/mixed rows of
`tests/fixtures/heldout_real_v3.jsonl` carry **assistant-drafted `expected`
labels pending human verification** (no human-verified draft file was present
at execution time; `label_status` in `heldout_real_v3.metadata.json`). All
Real53 accuracy numbers are **draft-reference metrics**, not human-verified
production claims; re-run `scripts/benchmark_v4.py` after human review. The 51
clean Devanagari/English rows keep `expected == input` (no-op preservation
check, reported separately as `noop_subset`, excluded from headline accuracy).
Nine non-Nepali/non-English rows were excluded from the original 113-row
sample (metadata + PROVENANCE document IDs/languages/reasons; backup at
`heldout_real_v3.unlabeled.bak`). No bonus rows were added.

## 2. Homophonic ambiguity, code collisions, and D20 effects

`phonetic_code` deliberately collapses spelling variation; different words
share codes. The surface lexicon resolves different spellings that collapse to
one code when spelling evidence is clear (`lai`→लाई vs `le`→ले, `ta`→त,
`geet`→गीत, `tyo`→त्यो, `bhai`→भाइ, `bhane`→भने, `dai`→दाइ, `thik`→ठीक),
but the same-code D20 collisions remain:

- **`pani`** — `पनि` ("also") vs `पानी` ("water"); default unresolved (surface
  weights 0.55/0.45). Opt-in curated context and `corpus_context` resolve it
  using neighbor cues (`pani ko bottle` → `पानी को bottle`).
- **`ma`** — `म` vs `मा` (plus `ममा`); default unresolved (surface 0.545/0.455);
  opt-in context resolves `ghar ma kati` → `घर मा कति`, `ma bholi` → `म भोलि`.
- **`ki`** (कि/की), **`jana`** (जना/जान), **`sathi`** (साठी/साथी), **`paune`**
  (पाउने/पौने), **`kasalai`**, **`kahilekahi`** keep ambiguous seed
  distributions and stay unresolved by default.
- **Corpus PVD v3/v4 homograph skew:** `PNI` corpus top is still `पनि` 0.956
  vs `पानी` 0.033; calibration smooths but does not rebalance genuine frequency
  skew. Context flags correct water contexts from neighbor evidence.
- **`bhanne`/`bhane`/`banne`** share `BNE`; exact spellings are now separated
  by surface overrides/shuddha (`bhane`→भने, `bhanne`→भन्ने), while unseen
  variants still use PVD weights.
- **Spelling variants not curated** (e.g. `kalaute`→`कलौटे` vs desired
  `कलाउटे`) follow corpus/shuddha evidence; the lexicon does not enumerate
  every colloquial spelling.

## 3. Context-dependent words and the two opt-in context tie-breakers

The default pipeline is token-local: it never looks at neighboring tokens.

- **`context_disambiguate=True` / `--context` (v2, default off):** synthetic
  hand-curated surface/bigram cues (`data/context_cues.json`, MIT). On gold it
  raises v4 default 0.988166/0.942857 to 1.000000/1.000000; on Real53 it adds
  no measurable gain (the remaining ambiguous words are mostly `pani`/`ma`
  without matching cue patterns).
- **`corpus_context=True` / `--corpus-context` (v3, default off):** real-corpus
  bigram/surface scorer (`context_bigrams_v3.json`, 6 D20 codes, CC BY-SA 4.0);
  v4 candidates keep `विशेष` scoring as D28. On Real53 it improves Token Acc
  0.882710→0.891810, WER 0.118301→0.109201, unresolved 80→71, FNR 0.0; on gold
  0.988166/0.942857→0.997041/0.985714. Its margin is small and real-corpus
  bigrams can be noisy; it stays opt-in pending human-verified real labels
  and adds latency (v4 default ~0.58→~1.08 ms/100 chars).
- Neither context flag is default; passing an explicit `pvd=` disables the
  surface lexicon unless `use_surface_lexicon=True`.

## 4. English word boundary errors and homographs

The English guard is an exact-token lookup in a **2,524-token** growable list
(`english_wordlist.txt`: 951 FrequencyWords base + 314 v1/v2 curated + 48 v3
observed false positives + 1,211 v4 observed English tokens; 1,176 auto-rule +
35 manual allowlist). Consequences:

- **Out-of-list English** goes through surface lexicon/PVD and can be converted
  or left unresolved. The v4 batch reduces this substantially (e.g. `plz`,
  `artist`, `kitchen`, `skip`, `songs`, `uploaded`, `playlist`, `facebook`,
  `tiktok`, `male`, `female` are now protected) but the list is finite; add
  observed tokens with provenance when new gaps appear.
- **Homographs:** **`man`** (English vs `मन`), **`sun`** (`सुन`) and similar
  stay English-protected; this is regression-tested and documented here.
  `male`/`female` are now protected; `core` (English "core" vs South Asian
  "crore") is protected as English, so `100 core` stays Latin.
- **Curated batch rules:** the 1,176 auto tokens were selected from
  non-holdout training rows by English frequency/rank + pattern + Nepali
  blocklist, not individually reviewed; while conservative, some entry could
  still be a legitimately Nepali Romanized token in an edge context. Manual
  additions are individually listed in the TSV.
- **Contractions/possessives/units:** straight/curly contractions stay one
  token; `Ram's`/`Ram’s` are protected; single uppercase letters `K/M/B/T`
  following a digit (`137K`, `2k79`, `1M`) are preserved as Latin suffixes.
- **Numbers glued to words** split deliberately: `5000ko` → `5000` + `ko` →
  `5000को`.

## 5. Preeti coverage

- Preeti conversion delegates to `shuddha` on the whole string when
  `is_preeti` fires; mixed-encoding documents can be mishandled.
- Detection is heuristic: 24 signatures, ≥2 hits/100 chars, English ratio <0.5,
  lone weak alpha-pair signature rejected (`WEAK_SIGNATURES`). Short or heavily
  mixed Preeti can be missed; unusual Latin-heavy text can be misread.
- `shuddha` is the authority; missing dependency raises `ImportError`,
  conversion failure raises `ValueError`.

## 6. Unicode repair is conservative by design

- Curated 64-entry cp1252 mojibake table; ambiguous characters omitted.
- ZWJ removed entirely (`गर्‍यो`→`गर्यो`); ZWNJ kept only after virama before a
  letter.
- Matra reordering alternates reorder/collapse to a fixpoint (`अाभारि`→`अभारि`,
  `िाक`→`किा`), making one call idempotent.
- Pipeline-level fuzz non-idempotence remains possible on pathological strings
  mixing isolated matras with Latin tokens whose PVD substitution creates new
  matra adjacency; real fixtures are idempotent. A post-substitution repair pass
  was rejected for latency.

## 7. phonetic_code assumptions (D20)

- Word-final short `a` is trimmed; non-final inherent `a` remains, so
  Devanagari and Romanized codes do not match for every spelling.
- `v→b`, `x→chh`, `f→ph`, `z→j` are informal-spelling conventions, not
  classical transliteration.
- Digits/punctuation pass generic rules; `normalize` never sends them to PVD.

## 8. Tokenizer and script edges

- URLs and e-mails are atomic `other` tokens (preserved unnormalized; trailing
  punctuation trimmed).
- Emoji/ZWJ sequences stay one `other` token; non-Nepali/non-English scripts are
  preserved as `other`; Latin tokens split on punctuation except internal
  apostrophes.

## 9. Performance and environment

- v4 default latency on this machine (CPython 3.14.0, Windows 11, AMD64 16
  CPUs): mean **0.583746 ms/100 chars**, p50 0.538050, p95 0.922484, p99
  1.159326; ms/sentence mean 0.668003 / p50 0.615600 / p95 1.059200 / p99
  1.320405 (5 runs, 1000-sentence fixture, 100 warm-up, pooled `perf_counter`).
  Legacy seed path measured 0.201040 ms/100 chars mean in the same v4 report;
  v4 `+corpus_context` 1.079573; v4 `+both` 1.123537. Hardware/load changes
  results (~0.5–0.7 range observed for v4 default); test assertion remains
  < 2 ms/100 chars.
- Long-input chunking activates above 50,000 chars (10,000-char chunks).

## 10. Real-corpus and speech evaluation gaps

- Raw corpora (Boredoom17 row-group slice, SLR54, Brihat, en_50k) are
  gitignored; rebuilding requires network and `scripts/intake_real_corpus_v3.py`.
  Derived PVD/surface/wordlist/fixture artifacts are committed with hashes.
- Real53 labels are assistant-drafted pending human verification; real-text
  accuracy is not human-verified. Do not quote the 51 no-op rows' 1.0 as
  disambiguation accuracy.
- Speech evaluation is text-side only; no local ASR/TTS runtime was installed,
  so `audio_checks.performed=false`, `metrics_claimed=null`, and no audio CER/
  WER is claimed. SLR143 raw audio/transcripts are CC BY-NC-SA 4.0
  evaluation-only, gitignored; SLR54/SLR43 audio shards were not downloaded.
- Synthetic ASR-noise results are clearly labeled synthetic and deterministic,
  not real ASR errors.
- `post_asr_normalize` preserves single space before `।`; `pre_tts_normalize`
  blanks all `So/Sk/Sm/Sc` symbols and converts all Arabic digits globally
  (including digits inside URLs/emails).

## 11. Explicit non-goals

No translation, grammar correction, general Nepali spell-checking, ASR/TTS/
audio model inference, runtime LLM/network calls, database, or dashboard in
the core package. The speech bridge is text pre/post-processing only. The
optional local FastAPI playground (`scripts/ui_demo.py`, D36) is a separate
single-user test tool, not part of the core runtime. The package runs offline
after pinned dependencies (`shuddha==0.1.1`) are installed.

## 12. Local web UI limits

- The FastAPI playground (`python scripts/ui_demo.py`) is a localhost
  single-user testing tool, not a production web service: no authentication,
  CSRF protection, rate limiting, or multi-user concurrency controls. Bind to
  `127.0.0.1` (default) and do not expose it publicly.
- The Real53 Reviewer writes edited `expected` labels directly to the
  configured fixture (`tests/fixtures/heldout_real_v3.jsonl` by default),
  preserving other lines and refreshing sibling metadata hash/bytes. Editing
  labels does not change their `assistant_drafted_pending_human_verification`
  provenance status, and will invalidate hard-coded v4 benchmark metrics until
  the fixture is re-benchmarked. Use `--fixture <copy>` for safe experiments.
- **Output 2 — local offline NLLB Stage 2 + deterministic gloss fallback.**
  - **Local NLLB (primary)** uses the locally built, pruned and LoRA
    fine-tuned `facebook/nllb-200-distilled-600M` model in
    `models/nllb-ne-en-ft/` (`nepglish_norm/local_translator.py`). It is fully
    local/offline (`local_files_only=True`; zero API keys, zero cloud calls at
    runtime) and deterministic on a given machine (`do_sample=False`, fixed
    `num_beams=4`, fixed forced `eng_Latn` id, no temperature/top_p/top_k).
    Model/tokenizer weights are **not committed** (gitignored):
    `models/nllb-ne-en-pruned/` (~1.6 GB) and `models/nllb-ne-en-ft/`
    (~803 MB merged fp16) must be rebuilt with `scripts/prune_nllb_ne_en.py`,
    `scripts/prepare_translation_data.py`, and `scripts/train_nllb_lora.py`
    (requires torch/transformers/peft/sentencepiece/accelerate; tested on
    RTX 5060 Laptop 8 GB, CUDA fp16; CPU fp32 is supported but slower).
  - **License/data limits:** base NLLB and its derivatives are **CC-BY-NC-4.0**
    (non-commercial use only, attribution Meta AI/NLLB); OPUS-100 en-ne
    training slices have a dataset card license listed as `unknown`
    (OPUS-derived; local non-commercial research use, raw files gitignored);
    curated domain pairs are MIT/CC0 authored. Real53 and `gold_eval_v2.jsonl`
    are excluded from training. Translation quality was checked on the two
    reference domain sentences and 10 greedy pruning-equivalence sentences;
    no broad BLEU/COMET benchmark, real-audio, or long-document translation
    evaluation was run. The model can drop/mistranslate clauses on unseen
    multi-sentence or noisy inputs, has a fixed 600M distilled capacity, and
    inherits base-model biases; outputs are model-dependent, not rules.
  - **Deterministic gloss (fallback)** (`nepglish_norm/to_english.py`) is used
    only when local model weights are absent or local inference fails/returns
    empty. It uses a curated ~640-entry lexicon, ~45 phrase entries, explicit
    suffix rules, and deterministic clause reordering. `X को Y` reordering is
    restricted strictly to safe, adjacent noun pairs: substances/materials +
    container/object flip to `Y of X` (`पानी को bottle` → `bottle of water`),
    other safe noun pairs keep possessive (`account को balance` →
    `account's balance`); genitives before verbs, clauses, or unknown words
    remain a literal `of` and never merge/reorder across verbs. It can still
    produce literal/awkward English word order on complex sentences, lacks full
    morphology/idioms, and keeps unknown tokens verbatim with a `kept as-is`
    badge and UI badge `Deterministic gloss mode — local NLLB model not
    available`. `पानी` always maps to `water` (never `pani`); Latin `pani` is
    mapped to `water` only in clear water cues, otherwise kept/flagged. It
    never alters Output 1 or core normalization.
- **Browser microphone (Web Speech API):** zero-dependency mode requires
  `SpeechRecognition`/`webkitSpeechRecognition` (Chrome/Edge recommended;
  availability differs by browser), microphone permission, and may use the
  browser vendor's speech service — specifically Google cloud access for
  Chrome's implementation, which is blocked in Brave/some VPNs/shields. It is
  not an offline local ASR model; a `network` error now shows that guidance
  and suggests Chrome/Edge with shields off or Local Whisper. Recognition
  quality for `ne-NP` code-mixed speech varies; live interim text can change
  as hypotheses revise; errors (permission/no-speech/network/language) are
  shown inline. On speech end the transcript is routed through `post_asr`,
  then both outputs refresh.
- **Optional Local Whisper (`/api/transcribe`):** `faster-whisper` is not
  installed or pinned by default (confirmed absent in this environment); the
  UI status and backend reason show the exact install command
  `pip install faster-whisper`. Enabling Local Whisper requires the user to
  run that (plus its audio decode stack), and the first transcription
  downloads/caches a model (network required on first use, model weights never
  committed). Default model is `small` (`NEPGLISH_WHISPER_MODEL` can select
  `medium`, etc.), biased with a Nepali/English code-mixing prompt and
  `language=None` (auto language detection), `vad_filter=False`,
  `temperature=0.0`, `beam_size=5`; defaults are CPU `int8` on Windows so no
  CUDA is required (`NEPGLISH_WHISPER_DEVICE`/`NEPGLISH_WHISPER_COMPUTE_TYPE`
  can override). The frontend explicitly requests `getUserMedia({audio:true})`
  (or the selected device), verifies a live audio track, lists microphones via
  `enumerateDevices()`, shows a live `AudioContext` + `AnalyserNode` input
  meter, records with `MediaRecorder.start(250)`, and waits for the final
  `ondataavailable` event plus `onstop` before building/uploading the Blob;
  the status line displays exact `blob.size`/`blob.type` (e.g.
  `Sent 42.3 KB (43320 bytes, audio/webm;codecs=opus)`) and a zero-size Blob
  shows the diagnostic directly. Empty/oversized uploads return structured
  400/413 diagnostics (`blob_bytes`, `suffix`, `reason`); decoder/ffmpeg and
  model-load failures return `status:"error"` with `blob_bytes`, `suffix`,
  `decoder_error` and the exact exception (logged at WARNING). Real-audio
  accuracy, latency, and GPU behaviour were not benchmarked in this environment
  because `faster-whisper` and its decode stack are absent; diagnostics are
  covered with mocked audio/decoder tests. When absent, `/api/transcribe` and
  `/api/options` return clear `available:false,status:"unavailable"` JSON and
  the UI disables the toggle, staying on Browser Web Speech. Raw uploads are
  capped at 25 MB, temp files are deleted after transcription, and the UI
  requires MediaRecorder/getUserMedia support.
- **Targeted `pani` water cue (UI only):** `nepglish_norm/water_context.py`
  resolves ambiguous Latin `pani` to `पानी` in the UI Output 1 only for narrow
  curated cues (`pani ko bottle/glass/बोतल`, `pani khanu`, `pani paryo`,
  `tato pani`, etc.). Bare `pani`, `pani cha`, `ma pani`, and `pani ko
  <non-container>` stay unresolved. Core `normalize()`, CLI defaults, PVDs,
  surface lexicon, and v1–v4 benchmarks are unchanged (core
  `normalize("pani ko bottle")` still yields `pani को bottle`), so the UI
  Output 1 intentionally differs from the bare core default only when the
  water cue applies; the UI token inspector marks it
  `Context-disambiguated (water cue)` and shows the cue reason.
- **Colloquial surface/phrase cues (UI only):**
  `nepglish_norm/colloquial_context.py` adds exact UI output overrides
  `tiye` → `थिएँ`, verb-followed `ka` → `कहाँ` (other `ka` keeps core `का`),
  location/account `mani` → `मा नि`, and phrase `gai sakyo`/`gayi sakyo` →
  `गइसक्यो`. These are curated narrow rules for the listed contexts (not a
  general grammar model); core `normalize()` and v1–v4 benchmarks remain
  unchanged, so the UI Output 1 intentionally differs from bare core defaults
  where these cues match.
- **Typo recovery (D41, UI/API inspection layer, toggle default on):**
  `nepglish_norm/typo_correction.py` uses a bounded Damerau-Levenshtein-1
  delete-1 index for ASCII alphabetic tokens of length ≥ 5 only. English tokens
  are checked against `english_wordlist.txt` only when they are not exact
  surface-lexicon tokens; Romanized Nepali tokens are checked against
  `surface_lexicon_v4.json` and never override exact surface matches or guarded
  English words. Ambiguous ties are left untouched, except that a unique
  adjacent-transposition match beats substitution alternatives so
  `transcation` → `transaction` (rather than `translation`). Because
  `garek` and `xain` are already exact surface entries (`गरेका` and `छैन`), the
  never-override-exact-match rule leaves them unchanged; short words
  (`ma`, `xa`, `ka`, `ko`, `ni`, `ta`) are excluded. On the assistant-drafted
  Real53 rows the layer changes 16 tokens across 13 rows and slightly lowers
  draft-reference token accuracy (`0.88271 → 0.879676`) while FNR stays `0.0`;
  it is deliberately not part of core `normalize()` or the frozen v4 report.
  Synthetic diagnostic probes are not corpus data. Latency (delete-1 index,
  warm) is ~0.009 ms/100 chars, well under the 2 ms/100 chars target. See
  `DECISIONS.md` D41 and `benchmarks/v4_typo_report.json`.
- Inspector token attribution mirrors the core decision path rather than
  changing it. Unicode repair can merge/split tokens (mojibake); affected
  tokens are attributed via token-sequence matching, and the exact repair
  events are always listed separately. In speech modes, token chips describe
  core token decisions while the final output panels show the speech-rewritten
  text (`core_output` is shown when they differ); UI cues are applied to the
  core token output before speech post-processing. `english_output` is
  computed from the final Output 1 text (so speech rewriting applies to
  Output 2 too); colloquial phrase entries merge two source tokens into one
  inspector entry/token count.
- HTML/CSS/JS live in a single package-data file (`ui_demo.html`) and are not
  measured by Python coverage (frontend MediaRecorder/meter/device behavior is
  covered by static/route tests and browser checks, not unit-tested in JS);
  backend coverage is 93–100% for the UI/local model modules
  (`typo_correction` 99%, `colloquial_context` 100%, `water_context` 100%,
  `translate` 100%, `inspector` 99%, `local_translator` 93%, `to_english` 98%,
  `transcribe` 99%, `ui_app` 100%). `tests/test_local_translator.py` requires
  the locally built gitignored weights `models/nllb-ne-en-ft/`; without them
  the rest of the suite still uses deterministic gloss fallback.
- FastAPI/uvicorn are optional `[ui]` dependencies; core library/CLI runtime
  still requires only `shuddha==0.1.1`.
