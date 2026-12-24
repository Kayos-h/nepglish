# Limitations (v2)

`nepglish_norm` is a deterministic, token-level normalizer. This file lists what
it does **not** solve, with concrete examples. Every item here is a deliberate
scope boundary, not a bug report — knowing them is part of using the package
responsibly.

## 1. Synthetic seed PVD (most important)

The shipped `seed_pvd.json` is **SYNTHETIC** — 859 hand-curated canonical words
(539 function + 320 finance/daily content) expanded to 866 `(code, word)`
entries across 735 codes, with synthetic prior counts; regenerated in v2 after
the D20 final short-`a` rule. No real corpus is present in `data/raw/`, so the
file says:

> `"source": "SYNTHETIC — replace with corpus data before production use. ..."`

It passes the test suite and flagships but **will underperform on real NepGlish
text** until the PVD is built from a real corpus with
`scripts/build_pvd_from_corpus.py` or expanded with `expand_from_corpus`.
`data/raw/README.md` explains the intake; `tests/fixtures/sample_corpus.jsonl`
is clearly labeled `TEST FIXTURE (SYNTHETIC — NOT A REAL CORPUS)` and only tests
the ingestion script — it is **not** a real corpus and is never shipped as a
PVD.

Coverage numbers are separated and reproduced by `scripts/benchmark_v2.py`:

| Set | T (Latin) | E (English guard) | R (PVD ≥0.70) | U (below / miss) | Raw R/T | Honest R/(T−E) |
|---|---|---|---|---|---|---|
| v1 50-sentence mixed fixture | 226 | 53 | 157 | 16 (12 / 4) | 69.47% | 90.75% |
| v2 held-out gold fixture (70 rows) | 195 | 121 | 60 | 14 (10 / 4) | 30.77% | 81.08% |

Gold raw coverage is low because English-heavy rows intentionally contribute
many English-guarded tokens; read raw and honest together. These are
**fixture** numbers written/curated for this repository, not accuracy claims on
production traffic. Reproduce with `python scripts/compute_coverage.py` and
`python scripts/benchmark_v2.py` (JSON in `benchmarks/v2_report.json`).

## 2. Homophonic ambiguity, code collisions, and D20 effects

`phonetic_code` deliberately collapses spelling variation; different words
share codes. The dictionary resolves a bucket only if the top candidate reaches
`CONFIDENCE_THRESHOLD` (0.70); otherwise the token is kept Latin and reported in
`unresolved`. The D20 final short-`a` trim increased some collisions:

- **`pani`** — `PNI` mixes `पनि` ("also") and `पानी` ("water") at 0.55 / 0.45,
  so it is unresolved by the default unigram path in every context.
  `normalize("pani ko bottle")` -> `"pani को bottle"` with both candidates.
  The opt-in context path resolves it to `पानी` via the next-token cue `ko`.
- **`ma`** — `ma` now codes to `M` (final short-`a` trimmed) which mixes `म`,
  `मा`, and `ममा`; default leaves `ma` unresolved.
- **`malai` / `maile`** — both `MLE` (`मलाई` 0.518 / `मैले` 0.482); unresolved
  by default, separated by opt-in surface cues.
- **`garna` / `garen`** — `GRN` mixes `गर्न` 0.363, `गरेन` 0.323, `गरेनन्`
  0.315; unresolved by default.
- **`haina` / `hoina` / `huna` / `hun`** — `HN` mixes `हुन्`, `होइन`,
  `होइनन्`, `हुन`; unresolved by default. Opt-in surface/bigram cues resolve
  `haina` -> `होइन`, `huna` -> `हुन`.
- **`gareko` / `garieko`** — `GRKO` mixes `गरिएको` 0.566 / `गरेको` 0.434;
  unresolved by default; opt-in surface cue maps `gareko` -> `गरेको`.
- **`bhanne` / `bhane` / `banne`** all code `BNE` (the seed gives `भन्ने` the
  top weight 0.88, so `bhane` currently resolves to `भन्ने` — a known wrong
  canonicalization for that spelling).
- These collisions are inherent to a consonant-skeleton code and are not
  special-cased.

## 3. Context-dependent words and the opt-in context tie-breaker

The default pipeline is token-local: it never looks at neighbouring tokens.
`context_disambiguate=True` (CLI `--context`) adds a minimal, **SYNTHETIC
hand-curated** surface-preference and bigram-cue table
(`data/context_cues.json`, MIT, not corpus-derived) aimed only at the top
ambiguous buckets (`ma`, `pani`, `malai`/`maile`, `garna`, `haina`, plus
`gareko`/`garieko`). It only runs for Latin tokens whose unigram decision is
below threshold, only chooses a candidate already present in the PVD bucket,
and records the rule `"context"` with the chosen candidate's PVD weight.

- On the 70-row held-out gold fixture, default Token Accuracy is 0.970414 /
  Sentence EM 0.871429 (61/70), while `context_disambiguate=True` reaches
  1.000000 / 1.000000 (70/70) with unchanged 0.0 FNR.
- That gain is real on the curated fixture but the cues were hand-authored for
  the same ambiguity families, so it is **not proof for arbitrary real
  traffic**. The default fast unigram path stays untouched (D22); enable the
  flag only after real-corpus validation.
- Cues cannot resolve a token with no cue match (`normalize("pani",
  context_disambiguate=True)` stays unresolved), and never override
  above-threshold PVD decisions.

## 4. English word boundary errors and homographs

The English guard is an exact-token lookup in a 1,261-token growable list
(`english_wordlist.txt`, base + curated v1/v2 additions). Consequences:

- **English words outside the list** go through `phonetic_code`/PVD. They are
  usually kept unchanged as `pvd_miss`, but can collide with a Nepali bucket
  and be wrongly converted (v1 had FNR 0.0165 on the v2 gold fixture before the
  wordlist expansion; v2 FNR is 0.0 on those rows). Grow the list carefully.
- **English/Nepali homographs** in the list stay Latin: **`man`** (English
  "man" vs Nepali `मन`), **`sun`** (`सुन`), and similar short strings are
  protected as English even if a user meant Nepali. `ma` was deliberately
  removed from the wordlist for the opposite reason. This homograph
  limitation is documented here and covered by a regression test reading this
  file (`test_english_homographs_man_sun_stay_english_and_are_documented`).
- **Contractions:** v2 tokenizes internal straight/curly apostrophes between
  Latin letters as one token (`don't`, `it's`, `can't`, `didn't`, `won't`,
  `don’t`) and the wordlist contains common English contractions (curly
  apostrophes normalize to straight for lookup). Quote-wrapped tokens still
  split (`'pani'` -> punct + latin + punct), as do other punctuation; possessive
  forms such as `Ram's` are single tokens not in the wordlist and become
  unresolved/kept unless added.
- **Numbers glued to words** split deliberately: `5000ko` -> `5000` + `ko` ->
  `5000को`; `5000k` splits into `5000` + `k` (`k` is unresolved).

## 5. Preeti coverage

- Preeti conversion is delegated to `shuddha` and applied to the **whole
  string** when `is_preeti` fires; documents mixing Preeti, Unicode Devanagari,
  and English can be mishandled.
- Detection is a heuristic (24 signatures, >=2 hits per 100 chars, English-word
  ratio < 0.5). Very short or heavily mixed Preeti fragments can be missed;
  unusual Latin-heavy texts can be misread. v2 adds 10 messy real-world Preeti
  regression cases (conjuncts, reph, short-i, ru/ri signs, digits, danda, `k|`,
  `¿`, `{`, `|`, `F`) and an English `ef`-substring false-positive guard test;
  real false negatives should still be added to `PREETI_SIGNATURES`.
- `shuddha`'s mapping is the authority; if missing, `preeti_to_unicode` raises
  `ImportError` instead of silently degrading.

## 6. Unicode repair is conservative by design

- **Mojibake table is curated** (64 cp1252 sequences, all regression-tested).
  Characters whose UTF-8 bytes contain cp1252-undefined bytes (`ए`, `ऐ`, `झ`,
  `ु`, `ँ`, `्`) are intentionally omitted because replacement characters make
  them ambiguous; e.g. `à¤\ufffd` / control-byte forms are left untouched.
  Double-encoded or latin-1-decoded variants are not detected. v2 adds literal
  regression cases for `किताब`, `बजार`, `चेक`, `फोन`, `गाडी`, `किताब र चेक`,
  Devanagari digits `५०००`, and `आज बजार।`.
- **ZWJ is removed entirely** per the brief ("Nepali does not use ZWJ
  meaningfully"). Valid Nepali orthography sometimes uses ZWJ; specifically
  `गर्‍यो` (ग + र + ् + ZWJ + य + ो) becomes `गर्यो` (rule `zwj_remove`, event
  offset 3) — this is documented behaviour and regression-tested in
  `test_unicode_repair.py`, `test_tokenizer.py` (ZWJ emoji stays one `other`
  token), and a gold row. ZWNJ is kept only immediately after a virama before a
  Devanagari letter; other ZWNJ is left alone unless between letters.
- **Matra reordering** only handles dependent vowel signs at an invalid position
  followed by a consonant cluster; other legacy-converter artifacts are not
  detected.
- NFC normalization follows Unicode: Devanagari nukta letters U+0958–U+095F are
  composition-excluded, so NFC turns precomposed forms into consonant + nukta.

## 7. phonetic_code assumptions (D20)

- Devanagari transliteration keeps inherent `a` except for the word-final
  short-`a` trim added in D20, so `काम`/`kaam` -> `KM`, `नाम`/`naam` -> `NM`,
  `भएन`/`bhaena` -> `BN`, `हुन्छ`/`huncha` -> `HNC`. Non-final inherent `a` is
  still kept, so Devanagari and Romanized forms do not match for every possible
  spelling; PVD keys therefore come from romanized variants in the seed/TSV.
- `v -> b` (D5) means Devanagari `व` also codes into `B`-space and can collide
  with `ब`/`भ` words. `x -> chh`, `f -> ph`, and `z -> j` are deliberate
  informal-spelling conventions, not classical transliteration.
- Digits and punctuation pass through the generic rules (`"5000"` -> `"50"`).
  `normalize` never calls `phonetic_code` on digit or punctuation tokens.

## 8. Tokenizer and script edges

- URLs and e-mail addresses are atomic `other` tokens and never normalized;
  trailing punctuation is trimmed from URLs.
- Consecutive punctuation is grouped (`??` is one token); emoji with modifiers
  and ZWJ sequences (`👨‍👩‍👧`) stay one `other` token.
- Non-Nepali, non-English scripts (Chinese, Arabic, …) are `other` tokens and
  are never sent to the PVD; they are preserved but not normalized.
- Latin tokens split at punctuation other than internal apostrophes.

## 9. Performance and environment

- `scripts/benchmark_v2.py` measured v2 default latency on this repository's
  machine (CPython 3.14.0, Windows 11, AMD64 16 CPUs): mean 0.268763 ms/100
  chars, p50 0.245727, p95 0.392814, p99 0.490083 (5 runs, 1000-sentence
  fixture, 100 warm-up sentences); ms/sentence mean 0.307763 / p50 0.281950 /
  p95 0.448205 / p99 0.558036. This is not a literal 2023 laptop; hardware and
  vocabulary change the numbers. The test assertion remains < 2 ms per 100
  chars. v1 baseline and full delta are in `benchmarks/v1_baseline.json` and
  README section 8.
- Context disambiguation is opt-in and not part of the default latency
  measurement.
- Long-input chunking activates above 50,000 characters (10,000-char chunks at
  whitespace); a >100k-character input with no whitespace is hard-cut and could
  split a token.

## 10. Real corpus gap

`scripts/build_pvd_from_corpus.py` is shipped, tested, and deterministic, but
no real corpus was available in `data/raw/`. Until one is supplied (with real
provenance/license metadata), every PVD weight remains a synthetic prior and
every metric in this repo is measured on authored fixtures — honest for
regression tracking, not a production accuracy claim.

## 11. Explicit non-goals

No translation, no grammar correction, no spell-checking against a general
Nepali dictionary, no speech/ASR/TTS, no LLM or network calls at runtime, no
database, no UI/dashboard. The package installs and runs offline after the
pinned dependencies are installed.
