# Limitations (v3)

`nepglish_norm` is a deterministic, token-level normalizer. This file lists what
it does **not** solve, with concrete examples. Every item here is a deliberate
scope boundary, not a bug report — knowing them is part of using the package
responsibly.

## 1. Synthetic default PVD vs additive real-corpus PVD (most important)

The shipped default `seed_pvd.json` is still **SYNTHETIC** — 859 hand-curated
canonical words (539 function + 320 finance/daily content) expanded to 866
`(code, word)` entries across 735 codes, with synthetic prior counts;
regenerated in v2 after the D20 final short-`a` rule. It says so in its
`source`:

> `"source": "SYNTHETIC — replace with corpus data before production use. ..."`

v3 adds a **real-corpus** PVD, `data/pvd_corpus_v3.json` (32,212 entries /
9,685 codes, CC BY-SA 4.0 derived; `min_count=1`), built by the committed
intake + pair + PVD pipeline from bounded real corpora (see
[data/raw/PROVENANCE.md](data/raw/PROVENANCE.md)). It is **not the default**:

- 6,543 of its codes have a top weight >=0.70 (67.56%), but **3,759 of those
  are single-candidate codes that receive weight 1.0 automatically**; excluding
  singletons, only 2,784 codes (28.75%) are "confident". Weight is a normalized
  frequency share, not calibrated probability.
- Majority-frequency homographs can be confidently wrong: `PNI` gives `पनि`
  0.956 vs `पानी` 0.033, so `corpus_pvd_default` turns `pani ko bottle` into
  `पनि को bottle` unless the opt-in context scorer corrects it.
- On the 70-row gold fixture the corpus PVD scores lower than the seed
  (Token Acc 0.928994 / EM 0.80 vs 0.970414 / 0.871429).
- It improves real-text coverage on the 53-row labeled held-out Latin/mixed
  subset (draft-reference labels; see below): honest coverage 0.350679 seed ->
  0.477376 corpus PVD, FNR 0.0 both, while Sentence EM is lower (0.301887 seed
  vs 0.207547 corpus PVD); it is shipped as an evaluated additive asset rather
  than default or discarded.

Coverage numbers are separated and reproduced by `scripts/benchmark_v2.py` /
`scripts/benchmark_v3.py`:

| Set (default seed PVD) | T (Latin) | E (English guard) | R (PVD ≥0.70) | U (below / miss) | Raw R/T | Honest R/(T−E) |
|---|---|---|---|---|---|---|
| v2 50-sentence mixed fixture (1265 wordlist) | 226 | 53 | 157 | 16 (12 / 4) | 69.47% | 90.75% |
| v3 50-sentence mixed fixture (1313 wordlist) | 235 | 56 | 162 | 17 (13 / 4) | 68.94% | 90.50% |
| v2/v3 held-out gold fixture (70 rows) | 195 | 125 | 60 | 10 (10 / 0) | 30.77% | 85.71% |
| v3.1 labeled real Latin/mixed subset (53 rows, draft-reference labels) | 575 | 133 | 155 | 287 (55 / 232) | 26.96% | 35.07% |

Gold raw coverage is low because English-heavy rows intentionally contribute
many English-guarded tokens; read raw and honest together. These are
**fixture/held-out coverage** numbers, not production accuracy claims.
`tests/fixtures/sample_corpus.jsonl` remains a clearly labeled `TEST FIXTURE
(SYNTHETIC — NOT A REAL CORPUS)`, never shipped as a PVD.

The cleaned real held-out fixture (`tests/fixtures/heldout_real_v3.jsonl`, v3.1:
104 rows) removed 9 non-Nepali/non-English rows (Hindi, Urdu/Arabic, Bengali,
Indonesian) from the original 113-row sample (`heldout_real_v3.unlabeled.bak`);
exclusion IDs/reasons are in `heldout_real_v3.metadata.json`. **No
human-verified draft labels were present at execution time**, so the 53
Nepali/English Latin/mixed rows carry **assistant-drafted `expected` labels
pending human verification** (`label_status:
assistant_drafted_pending_human_verification`). Their metrics (seed default
Token Acc 0.779575 / EM 0.301887 / CER 0.193011; best variant corpus PVD +
corpus_context 0.812942 / 0.207547 / 0.166084; FNR 0.0) are **draft-reference
measurements**, not a human-verified production accuracy claim, and should be
re-run after human review. The 51 clean Devanagari/English rows keep
`expected == input`, so accuracy 1.0 there is a no-op/English-preservation
check, reported separately as `noop_subset` and excluded from headline accuracy.
No bonus rows were added.

## 2. Homophonic ambiguity, code collisions, and D20 effects

`phonetic_code` deliberately collapses spelling variation; different words
share codes. The dictionary resolves a bucket only if the top candidate reaches
`CONFIDENCE_THRESHOLD` (0.70); otherwise the token is kept Latin and reported in
`unresolved`. The D20 final short-`a` trim increased some collisions:

- **`pani`** — `PNI` mixes `पनि` ("also") and `पानी` ("water") at 0.55 / 0.45,
  so it is unresolved by the default unigram path in every context.
  `normalize("pani ko bottle")` -> `"pani को bottle"` with both candidates.
  Opt-in curated context resolves it to `पानी` via the next-token cue `ko`;
  opt-in `corpus_context` resolves it via the Devanagari neighbor `को`.
- **`ma`** — `ma` codes to `M` (final short-`a` trimmed), mixing `म`, `मा`,
  and `ममा`; default leaves `ma` unresolved. `corpus_context` also leaves bare
  `ma` and `playlist ma save` unresolved (surface-only mapping to the PVD top
  is disallowed) and resolves `HK ma chu` -> `HK मा छु` from neighbor evidence.
- **`malai` / `maile`** — both `MLE` (`मलाई` 0.518 / `मैले` 0.482); unresolved
  by default, separated by opt-in curated cues; seed `corpus_context` resolves
  `maile` via spelling fallback but leaves noisy/no-context cases unresolved.
- **`garna` / `garen`** — `GRN` mixes `गर्न` 0.363, `गरेन` 0.323, `गरेनन्`
  0.315; unresolved by default.
- **`haina` / `hoina` / `huna` / `hun`** — `HN` mixes `हुन्`, `होइन`,
  `होइनन्`, `हुन`; unresolved by default. Opt-in curated context resolves
  `haina` -> `होइन`, `huna` -> `हुन`; `corpus_context` resolves standalone
  `hoina` -> `होइन` and `Hoina sabai thikai cha` -> `होइन सबै thikai छ` using
  non-top spelling evidence, but real-corpus bigrams are noisy and can favor a
  wrong neighbor in other contexts.
- **`gareko` / `garieko`** — `GRKO` mixes `गरिएको` 0.566 / `गरेको` 0.434;
  unresolved by default; opt-in surface cue maps `gareko` -> `गरेको`.
- **`bhanne` / `bhane` / `banne`** all code `BNE` (the seed gives `भन्ने` the
  top weight 0.88, so `bhane` currently resolves to `भन्ने` — a known wrong
  canonicalization for that spelling).
- **Known lexical edge cases in the seed PVD:** `bhai` resolves to `भइ`
  (0.817 vs `भाई` 0.183) and standalone `k` resolves to `का`; in chat these can
  mean "brother"/`भाई` and "what"/`के`. They are token-local majority choices,
  not context-aware corrections; leave them unresolved by lowering the
  threshold only with care, or use opt-in context. Corpus PVD/context options
  are evaluated separately and are not default.
- D20 collision audit on real held-out sentences covers all six codes (M 7
  rows/8 occurrences, HN 1, GRN 1, GRKO 1, PNI 7, MLE 1); unlabeled lines show
  variant outputs rather than claiming accuracy. These collisions are inherent
  to a consonant-skeleton code and are not special-cased.

## 3. Context-dependent words and the two opt-in context tie-breakers

The default pipeline is token-local: it never looks at neighbouring tokens.

- **`context_disambiguate=True` / `--context` (v2, default off):** a minimal
  **SYNTHETIC hand-curated** surface-preference and bigram-cue table
  (`data/context_cues.json`, MIT, not corpus-derived) aimed at top ambiguous
  buckets (`ma`, `pani`, `malai`/`maile`, `garna`, `haina`, `gareko`). It only
  runs below threshold, only chooses candidates already in the PVD bucket, and
  reaches 1.000000 Token Acc / EM on the 70-row gold fixture. That gain is
  curated, not real-traffic evidence; cues cannot resolve tokens with no cue
  match.
- **`corpus_context=True` / `--corpus-context` (v3, default off):** a real-corpus
  bigram/surface scorer over D20 codes using
  `nepglish_norm/data/context_bigrams_v3.json` (trained on non-holdout rows,
  CC BY-SA 4.0 derived). Decision rule (D28): candidates with Devanagari
  left/right/attached neighbor evidence compete on prior + log-count + small
  spelling bonus (extra bonus for non-top spelling-mapped candidates); with no
  contextual evidence, an exact-spelling mapping may select only a **non-top**
  candidate; top must lead by `MIN_MARGIN=0.5`. Context choices may carry PVD
  weight below 0.70 because the gate is contextual evidence + margin, not
  unigram confidence.
- **Limits of corpus context:** real-corpus bigrams are noisy; a wrong neighbor
  can still outvote a weaker signal, and context scoring adds latency (~0.53 vs
  ~0.17 ms/100 chars when enabled; model cached). On gold it scores 0.994083
  Token Acc / 0.971429 EM (8 context tokens, 2 conservative non-resolutions:
  `ma bholi bank aauchu`, `malai bhannu hola`), below curated context's 1.0.
  With corpus PVD: 0.949704 / 0.842857. Neither context flag is default.

## 4. English word boundary errors and homographs

The English guard is an exact-token lookup in a **1,313-token** growable list
(`english_wordlist.txt`: 951 FrequencyWords base + 314 v1/v2 curated + 48 v3
observed real-corpus false positives). Consequences:

- **English words outside the list** go through `phonetic_code`/PVD. They are
  usually kept unchanged as `pvd_miss`, but can collide with a Nepali bucket
  and be wrongly converted (v1 FNR 0.0160; v2/v3 default FNR 0.0 on gold and
  mixed/held-out readiness sets). `male` is a known English/Nepali homograph
  not in the guard (codes `MLE`).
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
  split (`'pani'` -> punct + latin + punct).
- **Possessives:** v3 protects English-style possessives (`Ram's`, `Ram’s`)
  with `_POSSESSIVE_RE = ^[A-Za-z]+['’]s$`, kept Latin with rule
  `english_wordlist`; this also shields names not in the wordlist.
- **Numbers glued to words** split deliberately: `5000ko` -> `5000` + `ko` ->
  `5000को`; `5000k` splits into `5000` + `k` (`k` is unresolved).

## 5. Preeti coverage

- Preeti conversion is delegated to `shuddha` and applied to the **whole
  string** when `is_preeti` fires; documents mixing Preeti, Unicode Devanagari,
  and English can be mishandled.
- Detection is a heuristic (24 signatures, >=2 hits per 100 chars, English-word
  ratio < 0.5, lone weak alpha-pair signature rejected). Very short or heavily
  mixed Preeti fragments can be missed; unusual Latin-heavy texts can be
  misread. v2 adds 10 messy real-world Preeti regression cases; v3 adds
  `WEAK_SIGNATURES` (7 alpha pairs including `lz`) after repeated `plz` in real
  comments was converted to gibberish, plus tests for marks-only text,
  low-density rejection and wrapped `shuddha` errors.
- `shuddha`'s mapping is the authority; if missing, `preeti_to_unicode` raises
  `ImportError`; conversion failures raise `ValueError` instead of silently
  degrading.

## 6. Unicode repair is conservative by design

- **Mojibake table is curated** (64 cp1252 sequences, all regression-tested).
  Characters whose UTF-8 bytes contain cp1252-undefined bytes (`ए`, `ऐ`, `झ`,
  `ु`, `ँ`, `्`) are intentionally omitted because replacement characters make
  them ambiguous; double-encoded or latin-1-decoded variants are not detected.
- **ZWJ is removed entirely** per the brief. Valid Nepali orthography sometimes
  uses ZWJ; `गर्‍यो` becomes `गर्यो` (`zwj_remove`, offset 3), regression-tested.
  ZWNJ is kept only immediately after a virama before a Devanagari letter; other
  ZWNJ is left alone unless between letters.
- **Matra reordering** handles dependent vowel signs at an invalid position
  followed by a consonant cluster, alternating reorder/collapse to a fixpoint
  so one call is idempotent (real regression: `अाभारि -> अभारि`; multiple
  misplaced signs `िाक -> किा`). Other legacy-converter artifacts are not
  detected.
- **Pipeline-level idempotence on pathological fuzz:** `repair_unicode` itself
  is idempotent, and Preeti/speech outputs are idempotent on real fixtures, but
  arbitrary nonsense mixing isolated matras with Latin tokens whose PVD
  substitution creates new matra adjacency can still change on a second full
  `normalize()` pass. Real Devanagari/Romanized text does not exhibit this;
  running repair after every substitution was rejected as a ~45% latency cost.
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

- v3 default latency on this repository's machine (CPython 3.14.0, Windows 11,
  AMD64 16 CPUs): mean 0.235451 ms/100 chars, p50 0.217777, p95 0.328748, p99
  0.379746; ms/sentence mean 0.269652 / p50 0.250800 / p95 0.377605 / p99
  0.438701 (5 runs, 1000-sentence fixture, 100 warm-up sentences, pooled
  `perf_counter` samples; v2 was 0.248657 mean on the same machine earlier).
  Hardware and run-to-run load change these numbers noticeably (~0.17-0.24
  mean across runs); the test assertion remains < 2 ms/100 chars. Opt-in
  `corpus_context=True` measured mean 0.692635 ms/100 chars (cached model);
  curated context 0.224428; corpus PVD default 0.261471. Full numbers are in
  `benchmarks/v3_report.json`; v1/v2 baselines are untouched.
- Long-input chunking activates above 50,000 characters (10,000-char chunks at
  whitespace); a >100k-character input with no whitespace is hard-cut and could
  split a token.

## 10. Real-corpus and speech evaluation gaps

- Real corpus intake and a real-corpus PVD now exist, but raw corpora
  (Boredoom17/Nepali-Corpus row-group slice, SLR54, Brihat, en_50k) are
  gitignored; reproducing them requires network access and
  `scripts/intake_real_corpus_v3.py`. Derived PVD/model/fixture artifacts are
  committed with hashes.
- The 53 labeled real Latin/mixed rows carry **assistant-drafted expected labels
  pending human verification** (no human-verified draft file was found at
  execution time), so real-text accuracy figures are draft-reference metrics;
  human review should precede tuning decisions. The 51 clean/English no-op rows
  remain excluded from headline accuracy; do not quote their 1.0 as
  disambiguation accuracy. Nine non-Nepali/non-English rows were removed from
  the original fixture (metadata/PROVENANCE document the exclusions).
- Speech evaluation is text-side only: no local ASR/TTS runtime was installed,
  so `audio_checks.performed=false`, `metrics_claimed=null`, and no audio CER/
  WER is claimed. SLR143 raw audio/transcripts are CC BY-NC-SA 4.0
  (evaluation-only, gitignored); SLR54/SLR43 audio shards were not downloaded.
- The 100-row synthetic ASR-noise experiment is clearly labeled **synthetic**
  and deterministic; it measures recovery of injected whitespace/BOM/ZWJ/dupe-
  matra noise, not real ASR errors. Real ASR error patterns (substitutions,
  deletions, domain bias) are not covered.
- `post_asr_normalize` preserves a single space before `।`; `pre_tts_normalize`
  blanks all `So/Sk/Sm/Sc` symbols and converts all Arabic digits globally
  (including digits inside URLs/emails, a known pre-TTS limitation; URLs are
  not stripped or spoken by a dedicated rule).

## 11. Explicit non-goals

No translation, no grammar correction, no spell-checking against a general
Nepali dictionary, no ASR/TTS/audio model inference, no runtime LLM or network
calls, no database, no UI/dashboard. The speech bridge is text pre/post
processing only. The package installs and runs offline after the pinned
dependencies are installed.
