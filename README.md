# nepglish_norm (v2)

## 1. Description

`nepglish_norm` is an offline, rule-based text normalization and
script-disambiguation layer for Nepali-English code-switched ("NepGlish") text
(package version **0.2.0**; v1 baseline commit `99237ce`). It repairs broken
Unicode (NFC issues, curated mojibake, repeated combining marks, ZWNJ/ZWJ,
misplaced matras, boundary zero-width/BOM), detects and converts legacy Preeti
font text via `shuddha`, tokenizes mixed text with exact offsets (keeping
apostrophe-internal English contractions as single tokens), maps Romanized
Nepali spelling variants to canonical Devanagari using phonetic codes and a
Phonetic Variant Dictionary (PVD), preserves English words in Latin script, and
never guesses below a confidence threshold. v2 adds final inherent-`a` (D20)
alignment across Devanagari/Romanized scripts, an expanded English guard, a
provenance-logged real-corpus PVD ingestion script, an opt-in context
tie-breaker (default off), a held-out gold evaluation fixture and separated
accuracy / coverage / latency benchmarks. It does not translate, spell-check,
call any LLM/network API, or require a database; every rule and threshold is
documented in [DECISIONS.md](DECISIONS.md), and scope boundaries are in
[LIMITATIONS.md](LIMITATIONS.md).

## 2. Install and quickstart

```bash
pip install -e .            # runtime (pins shuddha==0.1.1)
pip install -e ".[dev]"     # + pytest, pytest-benchmark, pytest-cov, mypy, ruff
```

```python
from nepglish_norm import normalize

result = normalize("mero account ko balance kati cha")
print(result.text)          # मेरो account को balance कति छ
print(result.unresolved)    # []
print(result.stats)         # {'tokens': 6, 'replaced': 4, 'unresolved': 0}

# opt-in curated context tie-breaker for ambiguous buckets (D22):
normalize("pani ko bottle", context_disambiguate=True).text  # पानी को bottle
```

```bash
python -m nepglish_norm normalize "mero account ko balance kati cha"
python -m nepglish_norm normalize --file input.txt --out output.txt
python -m nepglish_norm normalize --json "pani ko bottle"
python -m nepglish_norm normalize --context "pani ko bottle"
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
       |                      kept / ZWJ removed, misplaced matra reorder,
       |                      boundary BOM/zero-width trim
       v
 [2] preeti_convert ........ is_preeti()? -> preeti_to_unicode() via shuddha
       |
       v
 [3] tokenize .............. devanagari / latin / digit / punct / other,
       |                      exact offsets; "5000ko" -> digit + latin;
       |                      internal ' / ’ contractions stay one latin token
       |                      (don't, don’t); 'pani' -> punct + latin + punct;
       |                      URLs and e-mails are atomic other tokens
       v
 [4] decide per token ....... non-latin kept; latin: English wordlist guard
       |                      first (1265 words, contractions + domain terms),
       |                      else phonetic_code -> PVD lookup ->
       |                      replace iff top weight >= 0.70; else keep +
       |                      record candidates in unresolved/replacements.
       |                      Optional (context_disambiguate=True): curated
       |                      surface/bigram cues may resolve below-threshold
       |                      buckets (rule "context").
       v
 [5] reconstruct ............ original spacing and punctuation preserved
       |
       v
   NormalizationResult(text, replacements, unresolved, stats)
```

Long inputs (> 50,000 chars) are chunked at whitespace after whole-text repair
and Preeti detection; results are concatenated and counts merged.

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

## 5. Phonetic Variant Dictionary (PVD)

A PVD maps a `phonetic_code` to weighted canonical Devanagari candidates with
provenance. Each entry is `[word, weight, count]`; weights are normalized per
code to sum to 1.0, sorted descending, and `lookup()` returns `(word, weight)`
pairs. The shipped seed file is `nepglish_norm/data/seed_pvd.json`:

- **Size:** 859 canonical words (539 function + 320 finance/daily content),
  expanded to **866 entries across 735 codes** after v2 D20 regeneration.
- **Source:** **SYNTHETIC** — generated by `scripts/generate_seed_pvd.py` from
  `scripts/seed_words.tsv` (hand-curated wordlist + romanized variants). The
  file header says `SYNTHETIC — replace with corpus data before production use`.
  **No real corpus is present in `data/raw/`** (checked by the benchmark); the
  shipped PVD remains explicitly SYNTHETIC.
- **Intrinsic stats:** `python -m nepglish_norm pvd stats` reports
  **confident-code coverage 91.43%** (672 of 735 codes have a top weight
  >= 0.70; v1: 92.53%, 706/763).
- **Sentence-set coverage (reproducible with `scripts/compute_coverage.py` and
  `scripts/benchmark_v2.py`):**

  | Set | T (Latin) | E (English guard) | R (PVD ≥0.70) | U (below / miss) | Raw R/T | Honest R/(T−E) |
  |---|---|---|---|---|---|---|
  | v1 50-sentence mixed fixture | 226 | 53 | 157 | 16 (12 / 4) | **69.47%** | **90.75%** |
  | v2 held-out gold fixture (70 rows) | 195 | 125 | 60 | 10 (10 / 0) | **30.77%** | **85.71%** |

  The gold raw number is low because 15 English-heavy rows contribute many
  English-guarded tokens by design; read raw and honest together. These are
  fixture numbers, not real-world accuracy; see LIMITATIONS.md.
  Command: `python scripts/compute_coverage.py` (defaults to the 50-sentence
  mixed set).

**Real-corpus ingestion pipeline (v2, D23):**

```bash
python scripts/build_pvd_from_corpus.py data/raw/my_corpus.jsonl \
    --out data/derived/pvd_from_corpus.json \
    --source "exact dataset name, version and subset description" \
    --license "exact license identifier and attribution"
```

- Inputs (UTF-8): `.jsonl` objects with `romanized`, `devanagari`, optional
  positive `count` (default 1) and optional `source`/`license`; `.tsv`/`.txt`
  rows `romanized<TAB>devanagari[<TAB>count]` (`#` comments / blank lines
  ignored).
- `--source` and `--license` are mandatory and written into output metadata
  along with each input's SHA-256, format, row/observation counts, and observed
  per-row source/license strings. Output is deterministic (no timestamps) and
  loads with `VariantDictionary.load`.
- Local corpus files belong in `data/raw/` (git-ignored except its README).
  Because none were provided, the working ingestion script is tested on the
  clearly labeled `tests/fixtures/sample_corpus.jsonl` (`TEST FIXTURE
  (SYNTHETIC — NOT A REAL CORPUS)`, CC0-1.0); the main PVD stays SYNTHETIC.
  Compare any corpus PVD side-by-side with the synthetic seed before switching.

**Incremental expansion** (TSV of `romanized<TAB>devanagari<TAB>count`):

```bash
python -m nepglish_norm pvd expand corpus.tsv
python -m nepglish_norm pvd expand corpus.tsv --min-count 5 --pvd path/to/pvd.json --out out.json
```

`expand_from_corpus(path, min_count, *, pvd=None)` derives codes with
`phonetic_code(romanized)`, adds `count` as weight and provenance, never runs
at import, and never saves by itself. Regenerate the synthetic seed with
`python scripts/generate_seed_pvd.py`.

## 6. Known limitations (summary of LIMITATIONS.md)

- **Synthetic seed PVD:** 859 words / 866 entries (735 codes) passes tests and
  the flagships but **underperforms on real text** until the PVD is built from
  a real corpus; no real corpus is shipped.
- **Homophonic ambiguity & D20 collisions:** code collisions are left
  unresolved below threshold rather than guessed. `pani` (`PNI`: `पनि`/`पानी`,
  0.55/0.45); `ma` (`M`: `म`/`मा`/`ममा`); `malai`/`maile` (`MLE`);
  `garna`/`garen` (`GRN`); `haina`/`hoina`/`huna`/`hun` (`HN`);
  `gareko`/`garieko` (`GRKO`). `bhanne`/`bhane`/`banne` share `BNE` and the
  seed favours `भन्ने` (`bhane` is a known wrong canonicalization).
- **Context-dependent words:** default resolution is token-local (no context
  model). `normalize("pani ko bottle")` keeps `pani` unresolved with >= 2
  candidates while `ko` -> `को` and `bottle` stays English. The opt-in
  `context_disambiguate=True` / `--context` path uses **SYNTHETIC hand-curated**
  surface/bigram cues (`data/context_cues.json`, MIT) aimed at `ma`, `pani`,
  `malai`/`maile`, `garna`, `haina`; it is **off by default** (fast path
  untouched) and its gold-set gain is curated, not a real-traffic claim.
- **English word-boundary errors:** the English guard is a 1265-word growable
  list. Words outside it fall through (usually kept unchanged as `pvd_miss`);
  English/Nepali homographs in the list (`man`, `sun`) stay Latin and are
  documented here + in LIMITATIONS.md (regression-tested); `ma` was removed from
  the list on purpose. Internal straight/curly contractions (`don't`, `don’t`)
  are now single protected tokens; quote-wrapped tokens (`'pani'`) split into
  punct/latin/punct, and possessive forms like `Ram's` are single tokens not in
  the wordlist.
- **Preeti:** heuristic detection (24 signatures, >=2 hits/100 chars, English
  ratio < 0.5); whole-string conversion delegates to `shuddha`; mixed-encoding
  documents and very short fragments can be missed.
- **Unicode repair:** curated 64-entry mojibake table (6 ambiguous characters
  omitted); ZWJ removed everywhere per brief — valid forms like `गर्‍यो` become
  `गर्यो` (regression-tested); only one matra-reordering pattern is repaired.
- **phonetic_code:** D20 aligns final short-`a`, but code collisions increase
  (`हुन्`/`होइन`/`होइनन्`/`हुन` -> `HN`); Devanagari transliteration retains
  non-final inherent `a`, so PVD keys come from romanized variants.
- **Corpus bias:** no real corpus; weights and coverage reflect the curated
  wordlist, hand-written fixtures, and the held-out gold set authored here.

Full list with examples is in [LIMITATIONS.md](LIMITATIONS.md).

## 7. Tuning thresholds

Every numeric threshold is a named module constant; each has context, options,
choice, rationale and revisit guidance in [DECISIONS.md](DECISIONS.md):

| Constant | Value | Where | DECISIONS |
|---|---|---|---|
| `CONFIDENCE_THRESHOLD` | 0.70 | `normalize.py` | D16, D21 (sweep) |
| `context_disambiguate` | False (opt-in) | `normalize.py`, CLI `--context` | D22 |
| `LONG_TEXT_THRESHOLD`, `CHUNK_SIZE` | 50,000 / 10,000 | `normalize.py` | D16 |
| `MIN_SIGNATURE_HITS_PER_100_CHARS` | 2.0 | `preeti_convert.py` | D14 |
| `MAX_ENGLISH_WORD_RATIO` | 0.5 | `preeti_convert.py` | D14 |
| `PREETI_SIGNATURES` count | 24 | `preeti_convert.py` | D14 |
| `MAX_CODE_LENGTH`, `FIRST_PART_LENGTH`, `LAST_PART_LENGTH` | 6, 4, 2 | `phonetic_code.py` | D15 |
| final short-`a` trim rule | 1 symbol | `phonetic_code.py` rule 4b | D20 |
| English wordlist size / cutoff | 1265 / rank-1000 base + curated | `data/english_wordlist.txt` | D6, D25 |
| `WEIGHT_DECIMALS` | 6 | `scripts/generate_seed_pvd.py`, `scripts/build_pvd_from_corpus.py` | D11, D23 |

**Threshold sweep (D21, on the 70-row gold fixture):**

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
on the stable 0.60–0.85 plateau with zero false normalization, preserves the
v1 "never guess below threshold" contract and A4/`pani` behaviour, and is the
default. Raise to reduce wrong replacements; lower only with corpus evidence.

## 8. Benchmark results

Three separate measurements, produced by `python scripts/benchmark_v2.py` and
saved to `benchmarks/v2_report.json` (accuracy + coverage + threshold sweep +
latency are not blended into one score). The v1 baseline
(`benchmarks/v1_baseline.json`) was measured by running the same harness
against v1 commit `99237ce` in a detached git worktree.

**Definitions (fixed for v1/v2, documented in the report):** evaluation token
unit = `[\u0900-\u097f]+|[A-Za-z0-9]+(?:['’][A-Za-z0-9]+)*|[^\s]` (independent
of the package tokenizer); Token Accuracy = exact matched eval tokens / ref
tokens (micro); WER = eval-token edit distance / ref tokens; CER = character
Levenshtein / ref chars; Sentence EM = exact text rows / rows;
False-Normalization Rate (FNR) = reference English tokens (in reference
wordlist) missing from the actual Latin multiset / total reference English
tokens; Coverage T/E/R/U is counted from `NormalizationResult.replacements`
(with U split into below-threshold and PVD-miss).

**v1 vs v2 delta (same gold fixture, default unigram path, same v2 wordlist as
reference classifier):**

| Metric | v1 (`99237ce`) | v2 (default) | Delta |
|---|---|---|---|
| Token Accuracy | 0.964497 | **0.970414** | +0.005917 |
| Sentence Exact-Match Rate | 0.857143 (60/70) | **0.871429 (61/70)** | +0.014286 |
| CER | 0.030741 | **0.024714** | −0.006027 |
| WER | 0.035503 | **0.029586** | −0.005917 |
| False-Normalization Rate | 0.016000 | **0.000000** | −0.016000 |
| Gold coverage T / E / R / U | 199 / 101 / 62 / 36 | 195 / 125 / 60 / 10 | E +24, U −26 |
| Gold honest coverage R/(T−E) | 0.632653 | **0.857143** | +0.224490 |
| 50-sentence mixed honest coverage | 0.895954 | **0.907514** | +0.011560 |
| Latency mean ms/100 chars | 0.287861 | 0.248657 | −0.039204 |
| Latency p50 ms/100 chars | 0.266848 | 0.233694 | −0.033154 |
| Latency p95 ms/100 chars | 0.400700 | 0.360708 | −0.039992 |
| Latency p99 ms/100 chars | 0.491893 | 0.467491 | −0.024402 |

**Accuracy, v2 by category (default path; 70 held-out rows, never used to build
the PVD):** mixed chat token acc 0.8734 / sentence EM 0.55 (20 rows; ambiguity
rows intentionally left unresolved by default); English-heavy 1.0 / 1.0 (15
rows, FNR 0.0); clean Devanagari 1.0 / 1.0 (15); Preeti 1.0 / 1.0 (10); broken
Unicode/mojibake 1.0 / 1.0 (10). Overall Token Accuracy 0.970414, Sentence EM
0.871429, CER 0.024714, WER 0.029586, FNR 0.000000.

**Opt-in context tie-breaker (D22, not default):** with
`context_disambiguate=True` on the same gold set, Token Accuracy becomes
**1.000000**, Sentence EM **1.000000**, CER/WER **0.0**, FNR **0.0**; 10
below-threshold tokens move to rule `context`. The gain is real on this curated
gold fixture but the cues are hand-authored synthetic rules, so the default
stays the faster unigram path.

**Latency (v2, default path, `tests/fixtures/benchmark_1000.txt`, 1000
sentences, mean 114.64 chars, 100 warm-up sentences, 5 runs, pooled
per-sentence `perf_counter` samples, linear-interpolated percentiles):**

| Unit | Mean | p50 | p95 | p99 |
|---|---|---|---|---|
| ms / 100 chars | **0.248657** | 0.233694 | 0.360708 | 0.467491 |
| ms / sentence | **0.284774** | 0.267350 | 0.412105 | 0.532004 |

Batch mean: 285.64 ms per 1000-sentence pass (5 runs: 0.235897, 0.268431,
0.242589, 0.244113, 0.252257 mean ms/100 chars). Environment: CPython 3.14.0,
Windows 11 (`Windows-11-10.0.26300-SP0`), AMD64 (AMD64 Family 25 Model 117
Stepping 2, AuthenticAMD), 16 logical CPUs. Latency is hardware-dependent; the
test assertion remains < 2.0 ms/100 chars.

### Quality gates

- `python -m pytest` — **461 passed, 0 failed, 0 skipped/xfailed** (v2):
  per-module unit tests, acceptance A1–A8, corpus-ingestion, context, CLI,
  v2 gold/benchmark tests, benchmark tests.
- Coverage: **94% statement+branch total**; `__init__` 100%, `__main__` 100%,
  `cli` 95% (>=70 requirement), `normalize` 91%, `phonetic_code` 100%,
  `preeti_convert` 91%, `tokenizer` 94%, `unicode_repair` 95%,
  `variant_dictionary` 92%.
- `python -m mypy` — strict, clean over 13 source files (package + scripts).
- `python -m ruff check .` — clean (E, F, W, I, B, UP; line length 100).

## 9. License and data provenance

- **Code:** MIT (`LICENSE`). **Package version:** 0.2.0 (v1 was 0.1.0).
- **`nepglish_norm/data/english_wordlist.txt`:** **1,265 tokens** = 951 base
  tokens from [hermitdave/FrequencyWords](https://github.com/hermitdave/FrequencyWords)
  `content/2018/en/en_50k.txt` (OpenSubtitles 2018; content **CC-BY-SA-4.0**,
  repo code MIT; filtered with documented blocklist) + 314 project-curated
  additions (v1 58 finance/daily words + v2 256 additions: 39 English
  contractions such as `don't`/`it's`/`can't` and 217 domain terms for
  banking/fintech/daily/tech, including `received`, `request`,
  `delivered`, `friday`). Curated additions are released under MIT; the
  collection as a whole inherits CC-BY-SA-4.0 because it includes the base.
  Growable by appending lowercase tokens (internal apostrophes allowed);
  loader skips `#` comments/blank lines. Homographs `man` and `sun` remain in
  the list and are documented in LIMITATIONS.md (regression-tested).
- **`nepglish_norm/data/seed_pvd.json`:** **SYNTHETIC** — deterministic output
  of `scripts/generate_seed_pvd.py` from `scripts/seed_words.tsv` (859
  hand-curated words: 539 function + 320 content; MIT output of this project;
  regenerated after D20: 866 entries / 735 codes). Not corpus-derived; the
  file's `source` says `SYNTHETIC — replace with corpus data before production
  use`.
- **`nepglish_norm/data/context_cues.json`:** **SYNTHETIC** hand-curated
  surface/bigram cues for opt-in context disambiguation (D22), MIT; not
  corpus-derived; disabled by default.
- **`tests/fixtures/sample_corpus.jsonl`:** clearly labeled **TEST FIXTURE
  (SYNTHETIC — NOT A REAL CORPUS)**, CC0-1.0, only for testing
  `scripts/build_pvd_from_corpus.py`; never shipped as a real PVD.
- **`tests/fixtures/gold_eval_v2.jsonl`:** 70 held-out rows authored for v2
  evaluation (`mixed_chat` 20, `english_heavy` 15, `clean_devanagari` 15,
  `preeti` 10, `broken_unicode` 10); never used to build the PVD. Preeti rows
  were generated with shuddha 0.1.1 `unicode_to_preeti` (MIT) from documented
  Unicode sentences. `tests/fixtures/benchmark_1000.txt` (1000 sentences, mean
  114.64 chars) is unchanged from v1 and separate from the 50-sentence A5 set.
- **Preeti conversion:** delegated to
  [shuddha](https://github.com/AnmolAdhikari/shuddha) 0.1.1 (MIT). The 10
  `PREETI_CASES`, 10 v2 messy regression cases, and 3 public samples (`g]kfn`,
  `sf7df08"`, `lzIff dGqfno`) derive from shuddha's public mapping/README/tests.
- **Reports:** `benchmarks/v2_report.json` (v2 accuracy/coverage/sweep/latency)
  and `benchmarks/v1_baseline.json` (v1 `99237ce` measured with the same
  harness in a detached worktree). No real corpus files exist in `data/raw/`.
- **Dev/test tooling pinned:** `pytest==9.0.3`, `pytest-benchmark==5.3.1`,
  `pytest-cov==7.1.0`, `mypy==2.5.0`, `ruff==0.17.8`; `NepaliKit` intentionally
  omitted (D4).
