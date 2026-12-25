# nepglish_norm (v3)

## 1. Description

`nepglish_norm` is an offline, rule-based text normalization and
script-disambiguation layer for Nepali-English code-switched ("NepGlish") text
(package version **0.3.0**; v1 baseline commit `99237ce`, v2 `7cbe6ff`). It
repairs broken Unicode (NFC issues, curated mojibake, repeated combining marks,
ZWNJ/ZWJ, misplaced matras, boundary zero-width/BOM), detects and converts
legacy Preeti font text via `shuddha`, tokenizes mixed text with exact offsets
(keeping apostrophe-internal English contractions as single tokens), maps
Romanized Nepali spelling variants to canonical Devanagari using phonetic codes
and a Phonetic Variant Dictionary (PVD), preserves English words in Latin
script (including possessives such as `Ram's`), and never guesses below a
confidence threshold.

**v2** added final inherent-`a` (D20) alignment, an expanded English guard, a
provenance-logged real-corpus PVD ingestion script, an opt-in curated context
tie-breaker (default off), and the held-out `gold_eval_v2.jsonl` accuracy /
coverage / latency benchmark.

**v3 (0.3.0)** adds:

- **Bounded real-corpus intake and a real-corpus PVD**
  (`data/pvd_corpus_v3.json`: 32,212 entries / 9,685 codes) with full
  provenance in [data/raw/PROVENANCE.md](data/raw/PROVENANCE.md). The shipped
  default remains the explicitly **SYNTHETIC** seed PVD (`seed_pvd.json`); the
  corpus PVD and its opt-in bigram/surface context scorer
  (`corpus_context=True` / `--corpus-context`) are additive and evaluated
  separately.
- **48 new English-guard tokens** observed as false-positive conversions in the
  real corpus training split (`data/wordlist_additions_v3.tsv`; wordlist
  1,265 -> **1,313** tokens) plus possessive (`Ram's`) protection.
- **Speech/voice text bridge** (`speech_norm.py`): `pre_tts_normalize`,
  `post_asr_normalize`, `normalize_for_speech`, and CLI
  `--speech-mode {pre_tts,post_asr}`. No ASR/TTS model is bundled or invoked at
  runtime; the bridge normalizes text before TTS or after ASR.
- **Frozen held-out real fixture** `tests/fixtures/heldout_real_v3.jsonl`
  (104 rows: 51 clean/English no-op rows + 53 labeled real Latin/mixed rows
  with assistant-drafted labels pending human verification; 9 non-Nepali rows
  excluded), a real-sentence **D20 collision audit** covering M, HN, GRN, GRKO,
  PNI, MLE, and a `scripts/benchmark_v3.py` report alongside v1/v2
  (`benchmarks/v3_report.json`).
- **Speech evaluation** `scripts/eval_speech_v3.py` +
  `benchmarks/speech_v3.json` over OpenSLR SLR143 transcripts (675 rows,
  CC BY-NC-SA 4.0, evaluation-only) and the SLR54 held-out split (595 rows).

It does not translate, spell-check, call any LLM/network API at runtime, or
require a database. Every rule and threshold is documented in
[DECISIONS.md](DECISIONS.md); scope boundaries are in
[LIMITATIONS.md](LIMITATIONS.md).

## 2. Install and quickstart

```bash
pip install -e .            # runtime (pins shuddha==0.1.1)
pip install -e ".[dev]"     # + pytest, pytest-benchmark, pytest-cov, mypy, ruff
```

```python
from nepglish_norm import (
    normalize,
    normalize_for_speech,
    pre_tts_normalize,
    post_asr_normalize,
)

result = normalize("mero account ko balance kati cha")
print(result.text)          # मेरो account को balance कति छ
print(result.unresolved)    # []
print(result.stats)         # {'tokens': 6, 'replaced': 4, 'unresolved': 0}

# opt-in curated context tie-breaker for ambiguity buckets (D22, default off):
normalize("pani ko bottle", context_disambiguate=True).text  # पानी को bottle

# opt-in real-corpus bigram/surface scorer (D28, default off):
normalize("pani ko bottle", corpus_context=True).text        # पानी को bottle
normalize("HK ma chu", corpus_context=True).text             # HK मा छु

# speech text bridge (D29): no audio/ASR/TTS inference is performed
pre_tts_normalize("aaja 10:30 baje meeting cha 😊").text
# 'आज १० बजे ३० मिनेट meeting छ'
post_asr_normalize("mero naam , ram ho .").text
# 'मेरो नाम, राम हो.'
normalize_for_speech("mero phone 5000 ho", mode="pre_tts").text
```

```bash
python -m nepglish_norm normalize "mero account ko balance kati cha"
python -m nepglish_norm normalize --file input.txt --out output.txt
python -m nepglish_norm normalize --json "pani ko bottle"
python -m nepglish_norm normalize --context "pani ko bottle"
python -m nepglish_norm normalize --corpus-context "pani ko bottle"
python -m nepglish_norm normalize --speech-mode pre_tts "mero phone 5000 ho"
python -m nepglish_norm normalize --speech-mode post_asr "mero naam , ram ho ."
python -m nepglish_norm pvd stats
python -m nepglish_norm pvd expand corpus.tsv
```

Exit codes: `0` success, `1` runtime error, `2` usage error. Errors go to
stderr; `--verbose` adds a traceback. `--json` emits `text`, `replacements`,
`unresolved`, and `stats` as valid JSON.

## 3. Pipeline

```
   input text
       |
       v
 [1] repair_unicode ........ NFC, curated 64-entry cp1252 mojibake,
       |                      repeated combining marks, ZWNJ after virama
       |                      kept / ZWJ removed, misplaced matra reorder
       |                      to a fixpoint + collapse, boundary BOM/zero-width trim
       v
 [2] preeti_convert ........ is_preeti()? -> preeti_to_unicode() via shuddha
       |                      (lone weak alpha-pair signatures such as "lz" rejected)
       v
 [3] tokenize .............. devanagari / latin / digit / punct / other,
       |                      exact offsets; "5000ko" -> digit + latin;
       |                      internal ' / ’ contractions stay one latin token;
       |                      'pani' -> punct + latin + punct; URLs/emails atomic
       v
 [4] decide per token ....... non-latin kept; latin: English wordlist guard
       |                      first (1313 words, contractions, domain terms,
       |                      possessives), else phonetic_code -> PVD lookup ->
       |                      replace iff top weight >= 0.70; else keep +
       |                      record candidates in unresolved/replacements.
       |                      Optional context_disambiguate=True (curated cues)
       |                      or corpus_context=True (real-corpus bigram/surface
       |                      scorer; evidence-gated, see D28).
       v
 [5] reconstruct ............ original spacing and punctuation preserved
       |
       v
   NormalizationResult(text, replacements, unresolved, stats)
```

Long inputs (> 50,000 chars) are chunked at whitespace after whole-text repair
and Preeti detection; results are concatenated and counts merged.

**Speech bridge (`speech_norm.py`, D29, opt-in):**

- `pre_tts_normalize`: runs the core pipeline, converts `10:30` / `10:30 baje`
  to `१० बजे ३० मिनेट` (whole hours `10:00` -> `१० बजे`), converts Arabic digits
  to Devanagari digits, expands `₹` to `रुपैयाँ`, blanks Unicode categories
  `So`/`Sk`/`Sm`/`Sc` (emoji, modifiers, math symbols such as `+`/`=`, other
  currency symbols) plus variation selectors, and collapses whitespace.
  Punctuation such as `%` is retained.
- `post_asr_normalize`: runs the core pipeline, maps fullwidth punctuation
  (`，。！？；：｡`), collapses tabs/newlines/whitespace runs, and removes spaces
  before ASCII `[,.!?;:]`. A single space before the Devanagari danda `।` is
  intentionally preserved.

## 4. The "bhayena family" example

Input (`normalize`):

```
mero account ko balance kati cha? aaja 5000 pathako, bhayena ki bhayena bhanne confirm gardin na
```

Output:

```
मेरो account को balance कति छ? आज 5000 पठाएको, भएन कि भएन भन्ने confirm गर्दिन न
```

All seven spelling variants collapse onto two phonetic codes (v2 codes after
D20 final short-`a` trimming; v1 used `BYNA`/`BNA`), and both codes are in the
seed PVD with `भएन` as the top candidate:

| Variant | phonetic_code | Resolves to |
|---|---|---|
| `bhayena` | `BYN` | `भएन` |
| `vayena` | `BYN` | `भएन` |
| `vaena` | `BN` | `भएन` |
| `bhayana` | `BYN` | `भएन` |
| `vayna` | `BYN` | `भएन` |
| `vhayena` | `BYN` | `भएन` |
| `bhaena` | `BN` | `भएन` |

5 of 7 produce the identical code `BYN`; every pair is within edit distance 2
(`BN` vs `BYN` differs by one symbol). The `v -> b` merge and `x -> chh`
convention are documented in DECISIONS.md D5; the D20 schwa alignment makes
`काम`/`kaam` both `KM`, `भएन`/`bhaena` both `BN`, and `हुन्छ`/`huncha` both
`HNC`. English words such as `very`, `value`, `box`, `tax` are protected by the
shipped wordlist before phonetic coding (tests included).

## 5. Phonetic Variant Dictionaries (PVD) and wordlist

A PVD maps a `phonetic_code` to weighted canonical Devanagari candidates with
provenance. Each entry is `[word, weight, count]`; weights are normalized per
code to sum to 1.0, sorted descending, and `lookup()` returns `(word, weight)`
pairs.

### 5.1 Shipped default: synthetic seed PVD

`nepglish_norm/data/seed_pvd.json` remains the package default and is
explicitly **SYNTHETIC**:

- **Size:** 859 canonical words (539 function + 320 finance/daily content),
  expanded to **866 entries across 735 codes** after D20 regeneration.
- **Source:** generated by `scripts/generate_seed_pvd.py` from
  `scripts/seed_words.tsv`; file header says `SYNTHETIC — replace with corpus
  data before production use`.
- **Intrinsic stats:** `python -m nepglish_norm pvd stats` reports
  **confident-code coverage 91.43%** (672 of 735 codes have a top weight
  >= 0.70; v1: 92.53%, 706/763).
- **Sentence-set coverage (default path, reproducible with
  `scripts/benchmark_v2.py` / `scripts/benchmark_v3.py`):**

  | Set | T (Latin) | E (English guard) | R (PVD ≥0.70) | U (below / miss) | Raw R/T | Honest R/(T−E) |
  |---|---|---|---|---|---|---|
  | v2 50-sentence mixed fixture (1265 wordlist) | 226 | 53 | 157 | 16 (12 / 4) | **69.47%** | **90.75%** |
  | v3 default, 50-sentence mixed fixture (1313 wordlist) | 235 | 56 | 162 | 17 (13 / 4) | **68.94%** | **90.50%** |
  | v2/v3 held-out gold fixture (70 rows) | 195 | 125 | 60 | 10 (10 / 0) | **30.77%** | **85.71%** |

  Gold raw coverage is low because 15 English-heavy rows contribute many
  English-guarded tokens by design; read raw and honest together. These are
  fixture numbers, not real-world accuracy; see LIMITATIONS.md.

### 5.2 Additive real-corpus PVD (v3, not default)

`data/pvd_corpus_v3.json` (2,755,561 bytes, SHA-256
`37884703afbef5c8353f4afa5a96d59cca98838cb2f866dc3bbe6d61dd587ba7`, license
**CC BY-SA 4.0**, derived from real corpora listed in
[data/raw/PROVENANCE.md](data/raw/PROVENANCE.md)):

- **Size:** 32,212 entries across 9,685 codes; **6,543 confident codes**
  (67.56% at top weight >= 0.70) when singletons are counted, but **3,759
  single-candidate codes automatically receive weight 1.0**; excluding
  singletons, confident coverage is **2,784 codes / 28.75%**. `min_count` is 1.
- **How built:** `scripts/intake_real_corpus_v3.py` -> bounded raw intake
  (654,816 Boredoom17/Nepali-Corpus rows from six parquet row groups, 157,905
  SLR54 utterances, 123,371 Brihat headwords, 50,000 en_50k tokens) ->
  `scripts/build_corpus_pairs_v3.py` builds `(romanized, devanagari, count)`
  evidence from Devanagari token frequency plus shuddha-mapped Romanized token
  frequency validated against Brihat or >=5 observed Devanagari occurrences ->
  `scripts/build_pvd_from_corpus.py` with mandatory `--source`/`--license`.
  Rows selected by the SHA-256 prefix-`00` holdout predicate are excluded from
  all training counts.
- **Honest caveat:** weights are normalized frequency shares, not calibrated
  probabilities. High-frequency homographs can exceed 0.70 (e.g. `PNI`:
  `पनि` 0.956 vs `पानी` 0.033), so `corpus_pvd_default` maps `pani` in
  `pani ko bottle` to `पनि`; the seed PVD leaves `pani` unresolved by design.
  The corpus PVD scores lower than the seed on the synthetic gold fixture
  (Token Acc 0.928994 vs 0.970414), so **the default stays the seed PVD**;
  the corpus PVD is an additive, opt-in evaluation artifact.
- **Incremental expansion** (TSV of `romanized<TAB>devanagari<TAB>count`):

```bash
python -m nepglish_norm pvd expand corpus.tsv
python -m nepglish_norm pvd expand corpus.tsv --min-count 5 --pvd path/to/pvd.json --out out.json
```

`expand_from_corpus(path, min_count, *, pvd=None)` derives codes with
`phonetic_code(romanized)`, adds `count` as weight and provenance, never runs
at import, and never saves by itself. Regenerate the synthetic seed with
`python scripts/generate_seed_pvd.py`.

### 5.3 Opt-in real-corpus context scorer (v3, default off)

`nepglish_norm/bigram_context.py` loads
`nepglish_norm/data/context_bigrams_v3.json` (6 D20 codes, 106 surface
mappings, 354,005 bytes, SHA-256 `b3e458...`, CC BY-SA 4.0 derived
statistics), trained from the training split only by
`scripts/train_context_bigrams_v3.py`. It is deeply read-only, cached by
resolved path + file fingerprint, and invoked only with
`corpus_context=True` / `--corpus-context`. Decision rules (D28):

1. **Contextual path:** candidates with Devanagari left/right/attached-neighbor
   evidence compete on prior + log-count context score + a small spelling
   bonus; non-top spelling-mapped candidates get an extra spelling bonus.
   Top must lead by `MIN_MARGIN = 0.5`.
2. **Surface-only fallback:** with no contextual evidence, an exact-spelling
   mapping may select a candidate only if it is **not** the PVD top candidate
   and beats the top candidate's prior by `MIN_MARGIN`. Thus `hoina` ->
   `होइन` can resolve, while `ma` and `playlist ma save` stay unresolved rather
   than guessing the majority-spelling `म`.
3. Context choices may have PVD weight below 0.70 because their evidence is
   contextual, not unigram; this is opt-in and measured separately.

Example: `normalize("HK ma chu", corpus_context=True)` -> `HK मा छु`;
`normalize("playlist ma save", corpus_context=True)` -> unchanged/unresolved;
`normalize("pani ko bottle", pvd=corpus_pvd, corpus_context=True)` ->
`पानी को bottle`.

### 5.4 English wordlist (1,313 tokens)

`nepglish_norm/data/english_wordlist.txt` = 951 FrequencyWords base tokens
(CC-BY-SA-4.0) + 314 v1/v2 curated additions (MIT) + **48 v3 additions** from
observed false-positive English conversions in the real-corpus training split
(`data/wordlist_additions_v3.tsv`, SHA-256 `626676ea...`, per-token counts /
conversion rules / FrequencyWords rank recorded). Curated additions are MIT;
the collection inherits CC-BY-SA-4.0 via the base. Possessive forms
(`Ram's`/`Ram’s`) are protected by a dedicated guard. Homographs `man` and
`sun` stay in the list and are documented in LIMITATIONS.md.

## 6. Real-corpus evaluation and D20 audit (v3)

The frozen held-out fixture `tests/fixtures/heldout_real_v3.jsonl` (v3.1: 104
rows: 40 clean Devanagari MIT, 11 pure English-heavy CC BY 4.0, 33 Latin CC BY
4.0, 20 mixed CC BY 4.0; SHA-256 `ee216124...`) comes from the SHA-256 holdout
pool and was never used for PVD/context/wordlist training. Nine non-Nepali /
non-English rows (Hindi, Urdu/Arabic, Bengali, Indonesian) were excluded from
the original 113-row sample; the unmodified original is kept at
`tests/fixtures/heldout_real_v3.unlabeled.bak`, with full exclusion IDs/reasons
in `tests/fixtures/heldout_real_v3.metadata.json`. The two extra Latin rows
deterministically gap-fill GRN (`garana`) and MLE (`maile`) so all six D20 codes
have real-sentence audit evidence.

**Label status and honesty boundary:** the 51 clean Devanagari/English rows
have `expected == input`; they are a **no-op preservation / English-protection
check, not Romanized disambiguation accuracy**, reported separately as
`noop_subset` and excluded from the headline. The 53 remaining Nepali/English
Latin/mixed rows have `expected` populated. No human-verified draft file was
present in the workspace, git history or attachments at execution time, so
those 53 labels are **assistant-drafted pending human verification**
(`label_status: assistant_drafted_pending_human_verification`); metrics below
are therefore draft-reference metrics until the labels are human-reviewed. No
bonus rows were added.

**Real labeled-subset comparison (53 rows, threshold 0.70; headline excludes
the 51 no-op rows):**

| Variant | Token Acc | Sentence EM | CER | WER | FNR | Honest cov | Unresolved (below / miss) | Context-resolved |
|---|---|---|---|---|---|---|---|---|
| seed default (shipped) | 0.779575 | 0.301887 | 0.193011 | 0.225480 | 0.0 | 0.350679 | 287 (55 / 232) | 0 |
| seed + curated context | 0.783620 | 0.301887 | 0.188489 | 0.221436 | 0.0 | 0.350679 | 283 (51 / 232) | 4 |
| seed + corpus context | 0.791709 | 0.301887 | 0.185200 | 0.213347 | 0.0 | 0.350679 | 275 (43 / 232) | 12 |
| corpus PVD default | 0.804853 | 0.207547 | 0.169990 | 0.200202 | 0.0 | 0.477376 | 231 (184 / 47) | 0 |
| corpus PVD + corpus context | **0.812942** | 0.207547 | **0.166084** | **0.192113** | 0.0 | 0.472851 | **223 (176 / 47)** | 10 |

The same variants on the 70-row synthetic gold fixture remain: seed default
Token Acc 0.970414 / EM 0.871429; seed + curated 1.000000 / 1.000000; seed +
corpus context 0.994083 / 0.971429; corpus PVD default 0.928994 / 0.800000;
corpus PVD + corpus context 0.949704 / 0.842857. Real-subset token coverage is
575 Latin tokens, 133 English-guarded (`total_latin=575, english_guarded=133`);
corpus PVD raises honest coverage from 0.350679 (seed) to 0.477376 but lowers
Sentence EM (0.207547 vs 0.301887), and all variants keep English FNR at 0.0.
Top concrete error tokens on the labeled real subset are led by unresolved
common Nepali words (`त -> ta`, `गीत -> geet`, `मा -> ma`, `पनि -> pani`,
`लाई -> lai`, `ले -> le`, `ठीक -> thik`, `ठीकै -> thikai`, `जय -> Jay`,
`Nepal -> नेपाल`), plus corpus-specific wrong mappings (`चाहिँ -> छै`,
`केपी -> कप`, `BiBek -> भएका`, `Radhe -> राधे`, `alish -> अलिश`). Full pair
counts are in `benchmarks/v3_report.json` under
`real_corpus_evaluation.heldout_real.variants.*.labeled_real_subset.top_error_tokens`.

**D20 collision audit on real held-out sentences** (report section
`d20_collision_audit`, `heldout_coverage_complete: true`): M (7 rows/8
occurrences; `corpus_context` resolves 7, leaves `playlist ma save` unresolved),
HN (1: `Hoina` -> `होइन` under both context variants, not `हुन`), GRN (1:
`garana`; corpus PVD confidently maps to `गर्न`), GRKO (1: `gareko`; seed
context resolves `गरेको`), PNI (7: corpus PVD maps all 7 `pani` -> `पनि`;
corpus context overrides the water/frequency case as demonstrated in unit
tests), MLE (1: `maile`; seed context resolves `मैले`, corpus PVD leaves it
below threshold). Full outputs and per-token decisions are in
`benchmarks/v3_report.json`.

## 7. Known limitations (summary of LIMITATIONS.md)

- **Synthetic default PVD vs real corpus PVD:** the shipped default is still
  the 866-entry synthetic seed. A real-corpus PVD (32,212 entries) is shipped
  additively, but its frequency-share confidence is inflated by 3,759
  singleton codes and majority-skewed homographs, and it underperforms the seed
  on the gold fixture; it is not the default. Real held-out Romanized rows lack
  gold canonical labels, so only coverage/FNR are measured there.
- **Homophonic ambiguity & D20 collisions:** code collisions stay unresolved
  below threshold on the default path. `pani` (`PNI`: `पनि`/`पानी` 0.55/0.45);
  `ma` (`M`: `म`/`मा`/`ममा`); `malai`/`maile` (`MLE`); `garna`/`garen` (`GRN`);
  `haina`/`hoina`/`huna`/`hun` (`HN`); `gareko`/`garieko` (`GRKO`).
  `bhanne`/`bhane`/`banne` share `BNE` and the seed favours `भन्ने`.
- **Context-dependent words:** default resolution is token-local. Opt-in
  curated `--context` (SYNTHETIC cues) reaches 1.0 on gold; opt-in
  `--corpus-context` is evidence-gated and conservative (0.994083 gold Token
  Acc; no-context `ma` stays unresolved; noisy corpus bigrams can still err,
  e.g. corpus context uses `होइन` spelling evidence over a noisy `हुन` bigram).
  Neither is default.
- **English word-boundary errors:** the English guard is a 1,313-token growable
  list. English/Nepali homographs in the list (`man`, `sun`) stay Latin;
  `male` remains outside the guard (a known homograph limitation). Words
  outside the list fall through (usually kept unchanged as `pvd_miss`).
- **Preeti:** heuristic detection (24 signatures, weak single-signature guard,
  >=2 hits/100 chars, English ratio < 0.5); mixed-encoding documents and very
  short fragments can be missed.
- **Unicode repair:** curated 64-entry mojibake table (ambiguous characters
  omitted); ZWJ removed everywhere (`गर्‍यो` -> `गर्यो`); matra reorder runs to
  a fixpoint and collapses new duplicates.
- **Speech bridge:** text-only; no ASR/TTS/audio models are bundled or run.
  `post_asr_normalize` preserves a single space before `।`; `pre_tts_normalize`
  blanks all `So/Sk/Sm/Sc` symbols by category. Audio round-trip checks are
  skipped and explicitly reported as not performed when no local ASR/TTS
  runtime is installed.
- **Corpus licenses:** real-corpus PVD/context statistics are derived CC
  BY-SA 4.0; SLR143 speech transcripts are CC BY-NC-SA 4.0 (evaluation-only,
  raw files gitignored).

Full list with examples is in [LIMITATIONS.md](LIMITATIONS.md).

## 8. Tuning thresholds and constants

Every numeric threshold is a named module constant; each has context, options,
choice, rationale and revisit guidance in [DECISIONS.md](DECISIONS.md):

| Constant | Value | Where | DECISIONS |
|---|---|---|---|
| `CONFIDENCE_THRESHOLD` | 0.70 | `normalize.py` | D16, D21 (sweep) |
| `context_disambiguate` | False (opt-in) | `normalize.py`, CLI `--context` | D22 |
| `corpus_context` | False (opt-in) | `normalize.py`, CLI `--corpus-context` | D28 |
| `SURFACE_WEIGHT` / `SURFACE_NON_TOP_WEIGHT` / `SURFACE_FALLBACK_WEIGHT` | 0.05 / 0.5 / 0.15 | `bigram_context.py` | D28 |
| `BIGRAM_WEIGHT` / `ATTACH_WEIGHT` / `PRIOR_WEIGHT` / `MIN_MARGIN` | 3.0 / 0.5 / 0.2 / 0.5 | `bigram_context.py` | D28 |
| `MIN_BIGRAM_COUNT` / `MIN_CANDIDATE_TOTAL` | 3 / 500 | `bigram_context.py` | D28 |
| `LONG_TEXT_THRESHOLD`, `CHUNK_SIZE` | 50,000 / 10,000 | `normalize.py` | D16 |
| `MIN_SIGNATURE_HITS_PER_100_CHARS` / `MAX_ENGLISH_WORD_RATIO` | 2.0 / 0.5 | `preeti_convert.py` | D14 |
| `WEAK_SIGNATURES` | 7 alpha pairs (`lz`, `ef`, ...) | `preeti_convert.py` | D14, D27 |
| `MAX_CODE_LENGTH`, `FIRST_PART_LENGTH`, `LAST_PART_LENGTH` | 6, 4, 2 | `phonetic_code.py` | D15 |
| final short-`a` trim rule | 1 symbol | `phonetic_code.py` rule 4b | D20 |
| English wordlist size / cutoff | 1313 / rank-1000 base + curated | `data/english_wordlist.txt` | D6, D25, D27 |
| `WEIGHT_DECIMALS` | 6 | `scripts/generate_seed_pvd.py`, `scripts/build_pvd_from_corpus.py` | D11, D23 |
| `SPEECH_SYMBOL_CATEGORIES` | `So`, `Sk`, `Sm`, `Sc` | `speech_norm.py` | D29 |

**Threshold sweep (D21, on the 70-row gold fixture, default path):**

| Threshold | Token Acc | Sentence EM | FNR | Raw cov | Honest cov | U (below / miss) |
|---|---|---|---|---|---|---|
| 0.50 | 0.973373 | 0.885714 | 0.0 | 0.333333 | 0.928571 | 5 / 0 |
| 0.55 | 0.970414 | 0.871429 | 0.0 | 0.317949 | 0.885714 | 8 / 0 |
| 0.60–0.85 (0.70 default) | 0.970414 | 0.871429 | 0.0 | 0.307692 | 0.857143 | 10 / 0 |
| 0.90 | 0.967456 | 0.871429 | 0.0 | 0.302564 | 0.842857 | 11 / 0 |

0.50 gains marginally on aggregate gold token accuracy (+0.003) and one more
exact sentence, but it starts auto-resolving ambiguous low-weight buckets
(`malai` 0.518, `pani` 0.55, `gareko` 0.566) where wrong picks occur (`pani ->
पनि` in `pani ko bottle`, `gareko -> गरिएको` in `maile gareko ho`). 0.70 sits
on the stable 0.60–0.85 plateau with zero false normalization and is the
default. The v3 report also includes a corpus-PVD threshold sweep.

## 9. Benchmark results

All numbers below are reproduced by
`python scripts/benchmark_v2.py` / `python scripts/benchmark_v3.py` /
`python scripts/eval_speech_v3.py` and saved to `benchmarks/v2_report.json`,
`benchmarks/v3_report.json`, and `benchmarks/speech_v3.json`. Speed, coverage,
accuracy, real-corpus and speech measurements are kept separate (no blended
vanity score). The frozen v1 baseline (`benchmarks/v1_baseline.json`) was
measured with the same harness against commit `99237ce`.

**Definitions (fixed for v1/v2/v3):** evaluation token unit =
`[\u0900-\u097f]+|[A-Za-z0-9]+(?:['’][A-Za-z0-9]+)*|[^\s]`; Token Accuracy =
exact matched eval tokens / ref tokens (micro DP); WER = eval-token edit
distance / ref tokens; CER = character Levenshtein / ref chars; Sentence EM =
exact expected rows / expected rows; False-Normalization Rate (FNR) = reference
English tokens missing from the actual Latin multiset / total reference English
tokens; Coverage T/E/R/U is counted from `NormalizationResult.replacements`
(U split below-threshold / PVD-miss; raw = R/T, honest = R/(T−E)).

### 9.1 v1 -> v2 -> v3 delta (default path; same gold fixture + 1000-sentence latency fixture)

| Metric | v1 (`99237ce`) | v2 (`7cbe6ff`) | v3 (default) | v2 -> v3 |
|---|---|---|---|---|
| Token Accuracy | 0.964497 | 0.970414 | **0.970414** | 0.0 |
| Sentence Exact-Match Rate | 0.857143 (60/70) | 0.871429 (61/70) | **0.871429** | 0.0 |
| CER | 0.030741 | 0.024714 | **0.024714** | 0.0 |
| WER | 0.035503 | 0.029586 | **0.029586** | 0.0 |
| False-Normalization Rate | 0.016000 | 0.000000 | **0.000000** | 0.0 |
| Gold coverage T / E / R / U | 199 / 101 / 62 / 36 | 195 / 125 / 60 / 10 | **195 / 125 / 60 / 10** | 0 |
| Gold honest coverage R/(T−E) | 0.632653 | 0.857143 | **0.857143** | 0.0 |
| 50-sentence mixed honest coverage | 0.895954 | 0.907514 (v2 wordlist) | **0.905028** (1313 wordlist) | −0.002486 |
| Wordlist tokens | 1009 | 1265 | **1313** | +48 |
| Seed PVD entries / codes | 866 / 763 (v1 codec) | 866 / 735 | **866 / 735** | 0 |
| Corpus PVD entries / codes | n/a | n/a | **32,212 / 9,685** (additive, not default) | new |
| Latency ms/100 chars mean | 0.287861 | 0.248657 | **0.235451** | −0.013206 |
| Latency ms/100 chars p50 | 0.266848 | 0.233694 | **0.217777** | −0.015917 |
| Latency ms/100 chars p95 | 0.400700 | 0.360708 | **0.328748** | −0.031960 |
| Latency ms/100 chars p99 | 0.491893 | 0.467491 | **0.379746** | −0.087745 |

The v3 default accuracy/coverage is intentionally unchanged from v2 (the seed
PVD and threshold are frozen); v3 improvements are in Unicode repair
idempotence, Preeti false-positive handling, real-corpus assets, speech bridge,
held-out real evaluation, and English-guard coverage. Latency is
machine-dependent and measured fresh in each run (same method as v2:
`benchmark_1000.txt`, 100 warm-up sentences, 5 runs, pooled per-sentence
`perf_counter`, linear percentiles; CPython 3.14.0, Windows 11, AMD64, 16
logical CPUs). v3 opt-in latency (mean ms/100 chars): seed default 0.231152;
seed + curated context 0.224428; seed + corpus context 0.692635 (model cached
after first load); corpus PVD default 0.261471. v3 ms/sentence mean 0.269652,
p50 0.250800, p95 0.377605, p99 0.438701.

**Accuracy by category, v3 default (70 gold rows, never used to build the
PVD):** mixed chat Token Acc 0.873418 / EM 0.55 / CER 0.114206 (20 rows;
ambiguity rows intentionally unresolved by default); English-heavy 1.0 / 1.0
(15, FNR 0.0); clean Devanagari 1.0 / 1.0 (15); Preeti 1.0 / 1.0 (10); broken
Unicode/mojibake 1.0 / 1.0 (10). Overall Token Accuracy **0.970414**, Sentence
EM **0.871429**, CER **0.024714**, WER **0.029586**, FNR **0.000000**.

**Opt-in context variants on gold / real held-out:** see the table in section 6
and `benchmarks/v3_report.json` (`accuracy.variants`,
`real_corpus_evaluation.heldout_real`). The shipped default remains the seed
PVD with context scoring off.

### 9.2 Speech bridge results (`benchmarks/speech_v3.json`)

Real transcripts: **SLR143** 675 rows (109 male, 566 female; CC BY-NC-SA 4.0,
evaluation-only) and the **SLR54 held-out split** 595 rows (CC BY-SA 4.0,
never used in PVD training). No local ASR/TTS runtime (`whisper`,
`faster-whisper`, `piper`, `espeak-ng`) is installed, so the audio round-trip
is **not performed** and no audio metrics are claimed; all results below are
text-side, with the synthetic noise section clearly labeled.

| Check | Rows | Result |
|---|---:|---|
| SLR143 `post_asr_normalize` drift vs raw transcript | 675 | CER 0.000633, WER 0.000320, unchanged 95.85%, idempotence 100%, FNR 0.0 |
| SLR143 issue cleanup | 675 | double spaces 5 -> 0, space before ASCII punct 22 -> 0, ZWJ 1 -> 0, `danda_double_space` 1 -> 0; single space before `।` (267) and valid ZWNJ-after-virama (39) preserved |
| SLR54 held-out `post_asr_normalize` drift vs raw | 595 | CER 0.000283, WER 0.005239, unchanged 99.50%, idempotence 100%, FNR 0.0; 3 ZWJ rows fixed |
| Synthetic ASR-style noise (clearly synthetic, not real ASR) | 100 clean SLR143 rows | raw noise CER 0.111776 / WER 0.330692 -> normalized CER 0.0 / WER 0.0, exact recovery 100% |
| `pre_tts_normalize` gold mixed+English FNR | 35 | FNR 0.0 (123 English tokens), base-normalize Token Acc 0.953271 (speech-specific digit/time rewrites scored separately) |
| `pre_tts_normalize` 50-sentence mixed fixture | 50 | honest coverage 0.905028, FNR 0.0, idempotence 100% |
| `pre_tts_normalize` held-out real Latin/mixed | 53 | honest coverage 0.350679 (155/575 resolved), unresolved 287, FNR 0.0, idempotence 100% |
| Labeled feature probes | 8 | 8/8 pass (times, ₹, digits, emoji/symbols, Preeti, ZWJ, contractions, newlines) |
| Readiness before/after pairs | 40 post-ASR + 44 pre-TTS | included in `benchmarks/speech_v3.json` |

### 9.3 Quality gates (v3)

- `python -m pytest` — **537 passed, 0 failed, 0 skipped/xfailed**.
- Coverage: **95% statement+branch total**; per module: `__init__` 100%,
  `__main__` 100%, `bigram_context` 97%, `cli` 95% (>=70 requirement),
  `normalize` 91%, `phonetic_code` 100%, `preeti_convert` 100%,
  `speech_norm` 100%, `tokenizer` 94%, `unicode_repair` 95%,
  `variant_dictionary` 92%.
- `python -m mypy nepglish_norm scripts` — strict, clean over 23 source files.
- `python -m ruff check .` — clean (E, F, W, I, B, UP; line length 100).
- `git status` — clean working tree; all reports/fixtures/provenance committed.

## 10. License and data provenance

- **Code:** MIT (`LICENSE`). **Package version:** 0.3.0 (v1 0.1.0, v2 0.2.0).
  Full external-data provenance, URLs, licenses, row counts and SHA-256
  digests: [data/raw/PROVENANCE.md](data/raw/PROVENANCE.md).
- **`nepglish_norm/data/english_wordlist.txt`:** **1,313 tokens** = 951 base
  tokens from [hermitdave/FrequencyWords](https://github.com/hermitdave/FrequencyWords)
  `content/2018/en/en_50k.txt` (OpenSubtitles 2018; content **CC-BY-SA-4.0**,
  repo code MIT; filtered with documented blocklist) + 314 v1/v2 project-curated
  additions + **48 v3 additions** in `data/wordlist_additions_v3.tsv`
  (SHA-256 `626676ea470f0367bdf2717170d9bf2f685861e76e46091d6334df0a39b664b9`,
  observed false-positive conversions in the real-corpus training split,
  FrequencyWords-ranked, per-token counts/rules). Curated additions are MIT;
  the collection inherits CC-BY-SA-4.0 via the base. Homographs `man`/`sun`
  remain and are documented in LIMITATIONS.md.
- **`nepglish_norm/data/seed_pvd.json`:** **SYNTHETIC** (866 entries / 735
  codes; 859 hand-curated words; MIT output of this project) — still the
  package default.
- **`nepglish_norm/data/context_cues.json`:** **SYNTHETIC** hand-curated cues
  for opt-in curated context (D22), MIT; disabled by default.
- **`data/pvd_corpus_v3.json`:** real-corpus PVD, **CC BY-SA 4.0** derived
  frequency data (32,212 entries / 9,685 codes; sources: Boredoom17/Nepali-Corpus
  [IRIISNEPAL MIT, Nepali Wikipedia CC BY-SA 4.0, YouTube comments CC BY 4.0],
  OpenSLR SLR54 CC BY-SA 4.0, Brihat Sabdakosh MIT); additive, not default.
- **`nepglish_norm/data/context_bigrams_v3.json`:** real-corpus bigram/surface
  statistics (CC BY-SA 4.0 derived; trained on non-holdout rows only).
- **`tests/fixtures/heldout_real_v3.jsonl`:** cleaned/labeled held-out real
  fixture (v3.1: 104 rows; SHA-256
  `ee2161243404a1ed9f1f2f69e34efe6b26f8aed96c4c15c21b501872de5fa925`;
  40 Devanagari rows MIT/IRIISNEPAL via Boredoom17, 64 Latin/mixed/English rows
  CC BY 4.0/YouTube via Boredoom17; attribution in PROVENANCE). 9
  non-Nepali/non-English rows excluded from the original 113-row sample
  (`tests/fixtures/heldout_real_v3.unlabeled.bak`, SHA-256 `ff43b568...`);
  exclusion IDs/languages/reasons and label status in
  `tests/fixtures/heldout_real_v3.metadata.json`. The 53 Latin/mixed rows have
  **assistant-drafted expected labels pending human verification**; the 51
  clean/English rows are no-op expected==input.
- **`tests/fixtures/gold_eval_v2.jsonl`:** 70 authored held-out rows for v2/v3
  evaluation; never used to build the PVD. `tests/fixtures/sample_corpus.jsonl`
  is a clearly labeled **TEST FIXTURE (SYNTHETIC — NOT A REAL CORPUS)**, CC0-1.0.
- **Speech data:** OpenSLR **SLR143** archive/transcripts are **CC BY-NC-SA
  4.0** (evaluation-only, not for commercial redistribution; raw archive and
  WAVs stay under gitignored `data/raw/speech/`; only transcript TSVs are
  extracted for evaluation). OpenSLR **SLR54** transcripts are CC BY-SA 4.0
  (Google). No audio is committed or redistributed.
- **Preeti conversion:** delegated to
  [shuddha](https://github.com/AnmolAdhikari/shuddha) 0.1.1 (MIT). All raw
  corpus/speech files stay gitignored; derived committed artifacts and hashes
  are listed in PROVENANCE.
- **Reports:** `benchmarks/v1_baseline.json`, `benchmarks/v2_report.json`,
  `benchmarks/v3_report.json`, `benchmarks/speech_v3.json`.
- **Dev/test tooling pinned:** `pytest==9.0.3`, `pytest-benchmark==5.3.1`,
  `pytest-cov==7.1.0`, `mypy==2.5.0`, `ruff==0.17.8`; `NepaliKit` intentionally
  omitted (D4).
