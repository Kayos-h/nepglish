# Decisions

Numbered record of every non-obvious decision: context, options considered,
choice, rationale, and how to revisit. Entries are added as work proceeds and
are referenced from code comments and docstrings.

## D1. Repository initialization and commit workflow

- **Context:** The workspace was not a git repository, while the brief
  requires a commit after every working-method step.
- **Options considered:** (a) one final commit at the end; (b) initialize a
  repository and commit once per step.
- **Choice:** `git init -b main`, repo-local author identity
  (`nepglish_norm implementer <nepglish_norm@localhost>`), and one commit per
  working-method step (Step 1 skeleton, Step 2 tests, one commit per module,
  Step 5 docs + benchmark).
- **Rationale:** The brief explicitly requires per-step commits; history makes
  review and rollback straightforward. Identity is repo-local so no global
  git configuration is touched.
- **How to revisit:** Set `git config user.name` / `user.email` to a real
  maintainer identity before publishing the repository.

## D2. Packaging, layout, and Python version

- **Context:** The layout sketch in the brief puts `tests/` under
  `nepglish_norm/`, while Section 8 names
  `tests/acceptance/test_acceptance.py`.
- **Options considered:** (a) `nepglish_norm/tests/`; (b) top-level `tests/`.
- **Choice:** Flat package `nepglish_norm/` at the repo root, top-level
  `tests/` containing `tests/acceptance/test_acceptance.py` and
  `tests/fixtures/`; `setuptools>=77` build backend; `requires-python >=3.10`;
  version `0.1.0`; MIT license.
- **Rationale:** Matches the Section 8 path exactly and standard pytest
  discovery; Python 3.10+ is needed for `X | None` runtime annotations and
  modern typing (local environment is Python 3.14).
- **How to revisit:** Adjust classifiers if a CI matrix is added; the flat
  layout can stay unchanged.

## D3. CLI parser: argparse instead of click

- **Context:** Section 4 lists `click` as required but explicitly allows
  argparse "if you prefer zero deps".
- **Options considered:** (a) `click==8.5.1`; (b) stdlib `argparse`.
- **Choice:** stdlib `argparse`.
- **Rationale:** Zero runtime dependencies; argparse exits with code 2 on
  usage errors, which already matches the 0/1/2 exit-code contract; the CLI
  is a small command tree (`normalize`, `pvd stats`, `pvd expand`) that does
  not need click's features.
- **How to revisit:** Switch to click only if the command tree grows beyond
  three commands or needs shell completion.

## D4. Dependency pins; NepaliKit omitted

- **Context:** Section 4 requires pinned versions and lists `NepaliKit` with
  "use if it adds value". Section 7 requires mypy, ruff, and coverage, which
  are not in Section 4's dependency list.
- **Options considered:** (a) include `NepaliKit==1.0.7`; (b) omit it and use
  stdlib `unicodedata`; (c) add dev tooling with justification.
- **Choice:** Runtime dependency is `shuddha==0.1.1` only. `NepaliKit==1.0.7`
  is deliberately not depended on: it pulls `sentencepiece` (compiled
  dependency) and its Unicode helpers add nothing over stdlib `unicodedata`
  for our six ordered rules. Dev extra pins `pytest==9.0.3`,
  `pytest-benchmark==5.3.1`, `pytest-cov==7.1.0`, `mypy==2.5.0`,
  `ruff==0.17.8`.
- **Rationale:** Keeps the package offline-friendly and light; the dev
  tooling is required to satisfy the Section 7 quality bar, justified here as
  Section 11 requires.
- **How to revisit:** If an edge case appears that stdlib cannot handle,
  re-evaluate NepaliKit; bump pins deliberately per release.

## D5. Added phonetic rules: `v -> b` merge and `x -> chh`, guarded from English

- **Context:** The literal rules in Section 3 Module 4 conflict with the
  mandatory test families. With `w/v -> V` and `b/B -> B`, the seven bhayena
  variants yield only 3 identical codes (`BYNA` x3, `VYNA` x2, `VNA`, `BNA`)
  instead of the required >=5. With `x` unmapped, `hunxa` yields `HNXA` while
  the other huncha variants yield `HNCA`.
- **Options considered:** (a) hardcode the test words (forbidden); (b) leave
  rules literal and xfail the families; (c) add documented general rules.
- **Choice:** (1) In the consonant-merge stage merge `v` into `b` (`B`):
  bhayena, vayena, vhayena, bhayana, vayna -> `BYNA`; vaena, bhaena -> `BNA`
  (5/7 identical, all edit distance <= 2). (2) Add the informal Romanized
  Nepali convention `x -> chh` (then `C`) in the digraph stage: hunxa and
  huncha both -> `HNCA` (5/5 identical). Both rules are general and get
  dedicated rule tests in Step 2 alongside the word-family tests. Both are
  scoped out of English tokens because `normalize()` checks the English
  wordlist before any code generation/lookup (D6).
- **Rationale:** Satisfies the mandatory families with rules, not word lists.
  An English wordlist token never reaches `phonetic_code` in the pipeline.
  Recorded consequence: because Devanagari `व` transliterates with `v`, it
  also codes into `B`-space and merges with `ब`/`भ` codes; ambiguity there is
  resolved by candidate weights or kept unresolved below threshold.
- **How to revisit:** If real-corpus collisions from `व`-words degrade
  coverage, consider transliterating `व` as `w` (coding to `V`) and re-check
  the bhayena family; changes must be driven by corpus evidence.
  - **v2 note (D20):** the example codes in this entry were shortened by the
    final short-a rule in D20 (`BYNA` -> `BYN`, `BNA` -> `BN`, `HNCA` -> `HNC`).
    The rule content and family behavior are unchanged; PVD keys were
    regenerated.

## D6. English wordlist: shipped ~1000-word file with provenance, growable

- **Context:** The list is the only guard preventing `v -> b` and `x -> chh`
  from corrupting English words. The brief originally sized it at 500; the
  founder corrected it to ~1000 and required a shipped data file with
  documented provenance.
- **Options considered:** (a) embed the list in Python code; (b) ship a data
  file; (c) pick a frequency source with unclear licensing.
- **Choice:** Ship `nepglish_norm/data/english_wordlist.txt` (one lowercase
  word per line, `#` comments allowed, growable by appending). Base = top 1000
  alphabetic tokens (`[a-z]+`) by frequency from hermitdave/FrequencyWords
  `content/2018/en/en_50k.txt` (OpenSubtitles 2018 corpus; content
  CC-BY-SA-4.0, repository code MIT), filtered with a documented blocklist:
  single-letter fragments (`s`, `t`, `y`, `o`), interjections/transcription
  noise, explicit profanity, proper names/abbreviations, and the
  Nepali-colliding token `ma` (951 words remain). Project-curated supplement
  (MIT; collection as a whole inherits CC-BY-SA-4.0 via the base) = v1 58
  finance/daily words (including `account`, `balance`, `value`, `tax`,
  `bottle`, `address`, `block`, `rate`, `reply`, `solve`) + v2 256 additions
  (39 English contractions with internal straight apostrophes such as `don't`,
  `it's`, `can't`, `didn't`, `won't`; 217 finance/daily/tech domain terms such
  as `refund`, `statement`, `verify`, `insurance`, `received`, `request`,
  `delivered`, `friday`). Total v2: **1265 tokens**
  (base 951 + supplement 314); frequency cutoff rank 1000 for the base. Lookup
  is case-insensitive exact-token (curly `’` normalized to `'` for lookup) and
  runs before phonetic coding/PVD lookup. See D25.
- **Rationale:** FrequencyWords is public with an explicit license and its
  subtitle domain matches conversational NepGlish; the top 1000 alone misses
  required everyday/finance words, so a small documented supplement is needed.
- **How to revisit:** Append to the file as coverage gaps appear (record
  batches here); optionally replace the base with a larger or domain-specific
  frequency list. Note the data file is CC-BY-SA-4.0 (attribution/share-alike)
  while the code is MIT.

## D7. Coverage metric: four counts and two ratios

- **Context:** The final report needs a PVD coverage metric; English words are
  Latin tokens by design, so a raw percentage understates PVD performance.
- **Options considered:** (a) one ratio (resolved / all Latin tokens);
  (b) four counts plus both raw and honest ratios.
- **Choice:** Over the 50 mixed sentences of the A5 set (shared fixture
  `tests/fixtures/mixed_sentences_50.txt`), count Latin tokens T (after
  tokenization and mixed-token splitting), English-wordlist protections E,
  PVD-resolved tokens at/above threshold R, and unresolved U, with invariant
  `T == E + R + U`. Report **raw coverage = R / T** and **honest coverage =
  R / (T - E)**. Both are labeled in the final report and LIMITATIONS.md and
  produced by `scripts/compute_coverage.py` against the shared fixture.
- **Rationale:** Separates intended English protection from PVD failure and
  gives an interpretable headline; script-based measurement satisfies the
  "no unmeasured metrics" rule.
- **How to revisit:** Add per-corpus or per-domain breakdowns once a real
  corpus is wired in; keep the four-count identity as the reporting contract.

## D8. Benchmark batch is separate from the A5 sentence set

- **Context:** Section 7 requires a performance check over a 1000-sentence
  batch; A5 idempotence uses 50 mixed sentences.
- **Options considered:** (a) repeat the 50-sentence A5 set 20 times;
  (b) use a dedicated 1000-sentence fixture.
- **Choice:** Benchmark uses its own deterministic 1000-sentence fixture
  (`tests/fixtures/benchmark_1000.txt`), separate from the 50-sentence A5 and
  coverage fixture (`tests/fixtures/mixed_sentences_50.txt`).
- **Rationale:** Avoids overfitting the benchmark to acceptance data and
  keeps the 50-sentence set single-purpose for idempotence and coverage.
- **How to revisit:** Regenerate or extend the benchmark fixture from a real
  corpus later; keep both fixtures distinct.

## D9. `expand_from_corpus` signature and semantics

- **Context:** Section 3 Module 5 requires an `expand_from_corpus(path,
  min_count)` helper; the CLI exposes `pvd expand corpus.tsv`.
- **Options considered:** (a) method on `VariantDictionary`; (b) module-level
  helper with optional injected dictionary.
- **Choice:** Module-level
  `expand_from_corpus(path: Path, min_count: int, *, pvd: VariantDictionary | None = None) -> VariantDictionary`.
  When `pvd` is omitted, a fresh copy of the shipped default seed PVD is
  loaded. The helper reads a `(romanized, devanagari, count)` TSV, ignores
  rows below `min_count`, derives the code with `phonetic_code(romanized)`,
  adds/updates the candidate with the row count as provenance, and returns the
  updated dictionary. It never runs at import time and never writes to disk;
  the caller (or CLI) decides whether to `save()`.
- **Rationale:** Matches the brief's positional signature, keeps tests
  hermetic via injection, and separates mutation from persistence so importing
  the package never touches shipped data.
- **How to revisit:** Add streaming support if corpus TSVs become very large.

## D10. Tokenizer: mixed tokens split; URLs/emails atomic

- **Context:** Section 3 Module 3 allows either marking `5000ko` as `mixed`
  or splitting it; Section 6 item 12 requires splitting into `5000` + `ko`
  and normalizing `ko` -> `को`.
- **Options considered:** (a) emit one `mixed` token and split inside
  `normalize()`; (b) split mixed digit+word runs in the tokenizer.
- **Choice:** Split mixed runs at script boundaries into separate `digit` and
  `latin` tokens (`5000ko` -> digit `5000` + latin `ko`) with exact original
  offsets. The `"mixed"` label remains in the `Script` type for API
  completeness but is not emitted. URLs and e-mail addresses are emitted as a
  single `"other"` token so they are never sent to the PVD; emoji/symbols are
  `"other"`, remaining punctuation `"punct"`.
- **Rationale:** Matches Section 6 item 12 and keeps the normalize loop simple
  (every Latin token independently looked up); offsets always map back to the
  original text so reconstruction preserves spacing and punctuation.
- **How to revisit:** If suffix-attached PVD handling (e.g. `5000ko` as one
  unit) is ever needed, revisit with corpus evidence.

## D11. PVD JSON format with provenance; synthetic seed plan

- **Context:** The brief's example shows `[word, weight]` pairs, but it also
  requires a per-entry `provenance` field (corpus count) and honesty about
  synthetic data.
- **Options considered:** (a) keep two-element entries and drop provenance;
  (b) switch to object entries; (c) three-element arrays.
- **Choice:** Canonical entry is `[word, weight, count]` where `count` is the
  integer provenance count (synthetic counts are documented as synthetic);
  loader also accepts legacy two-element `[word, weight]` entries (count 0).
  Loader normalizes weights per code to sum to 1.0; `lookup()` returns
  `(word, weight)` pairs sorted descending. The seed
  `nepglish_norm/data/seed_pvd.json` is generated by
  `scripts/generate_seed_pvd.py` from `scripts/seed_words.tsv` (859 canonical
  words: 539 function + 320 finance/daily content; 866 `(code, word)` entries
  across 735 codes after variant expansion and v2/D20 regeneration; weights
  rounded to 6 decimals with the residual applied to the top candidate), and
  carries
  `"source": "SYNTHETIC — replace with corpus data before production use"`
  unless a real corpus is obtained and verified.
- **Rationale:** Keeps close compatibility with the brief's example while
  retaining provenance and honesty; weights remain the only lookup authority.
- **How to revisit:** If a real corpus (LipiMix, NepGlish Banking NLU,
  Wikipedia + transliterations) becomes accessible, regenerate the seed,
  replace `source`/license fields, and re-run the coverage script.

## D12. Seed ambiguity for `pani`

- **Context:** Acceptance A4 and `normalize("pani ko bottle")` require `pani`
  to stay unresolved with >= 2 candidates below threshold.
- **Options considered:** (a) make `पनि` dominant (>= 0.70) and lose the
  ambiguity test; (b) encode both homophones below threshold.
- **Choice:** The `PNI` bucket contains both `पनि` and `पानी`, weights
  summing to 1.0 with max < 0.70 (provisional synthetic prior 0.55 / 0.45).
  The test sentence `pani ko bottle` must keep `pani` unresolved with both
  candidates while `ko` -> `को` resolves and `bottle` is English-protected.
- **Rationale:** Encodes genuine homophony so context ambiguity is tested, not
  just documented in LIMITATIONS.md.
- **How to revisit:** Replace provisional weights with real corpus
  frequencies; keep the two-candidate bucket regardless of weight shift.


## D13. Unicode repair rule interpretations and the curated mojibake table

- **Context:** Module 1 lists six ordered rules but leaves edge semantics open
  (which NFC changes occur in Devanagari, which mojibake sequences to cover,
  what "between two Devanagari letters" means, how to move a matra before a
  conjunct, and how RepairEvent offsets are measured).
- **Options considered:** (a) general cp1252/latin-1 mojibake detection vs a
  curated table; (b) simple matra swap vs moving after the whole cluster;
  (c) whole-string event vs per-substring events for NFC.
- **Choice:**
  1. `nfc_normalize`: whole-string `unicodedata.normalize("NFC", text)`; one
     event spanning the whole input at offset 0 when text changes. Devanagari
     nukta letters U+0958..U+095F are NFC composition-excluded, so precomposed
     forms (which are not NFC) become consonant + U+093C; five test cases use
     these.
  2. `mojibake_fix`: explicit three-character map of UTF-8 Devanagari decoded as
     Windows-1252 (cp1252). Built from the curated character set below; 64
     entries. Six characters (ए, ऐ, झ, ु, ँ, ्) are intentionally omitted
     because their UTF-8 bytes include cp1252-undefined bytes (0x81, 0x8D,
     0x8F, 0x90, 0x9D), which become ambiguous replacement characters. Every
     entry:
    à¤… -> अ   à¤† -> आ   à¤‡ -> इ
    à¤ˆ -> ई   à¤‰ -> उ   à¤Š -> ऊ
    à¤‹ -> ऋ   à¤“ -> ओ   à¤” -> औ
    à¤• -> क   à¤– -> ख   à¤— -> ग
    à¤˜ -> घ   à¤™ -> ङ   à¤š -> च
    à¤› -> छ   à¤œ -> ज   à¤ž -> ञ
    à¤Ÿ -> ट   à¤  -> ठ   à¤¡ -> ड
    à¤¢ -> ढ   à¤£ -> ण   à¤¤ -> त
    à¤¥ -> थ   à¤¦ -> द   à¤§ -> ध
    à¤¨ -> न   à¤ª -> प   à¤« -> फ
    à¤¬ -> ब   à¤­ -> भ   à¤® -> म
    à¤¯ -> य   à¤° -> र   à¤² -> ल
    à¤µ -> व   à¤¶ -> श   à¤· -> ष
    à¤¸ -> स   à¤¹ -> ह   à¤¾ -> ा
    à¤¿ -> ि   à¥€ -> ी   à¥‚ -> ू
    à¥ƒ -> ृ   à¥‡ -> े   à¥ˆ -> ै
    à¥‹ -> ो   à¥Œ -> ौ   à¤‚ -> ं
    à¤ƒ -> ः   à¤¼ -> ़   à¥¤ -> ।
    à¥¦ -> ०   à¥§ -> १   à¥¨ -> २
    à¥© -> ३   à¥ª -> ४   à¥« -> ५
    à¥¬ -> ६   à¥­ -> ७   à¥® -> ८
    à¥¯ -> ९

  3. `collapse_combining_marks`: only consecutive identical Devanagari
     combining marks (category Mn/Mc in U+0900..U+097F) collapse to one; one
     event per run. Non-Devanagari combining marks are untouched.
  4. `zwj_remove`: ZWJ (U+200D) is removed everywhere (runs as one event).
     `zwnj_remove`: ZWNJ (U+200C) is kept (collapsed to one) only when the
     immediately preceding character is virama (U+094D) and the next character
     is a Devanagari letter (category L*); it is removed when both neighbours
     are Devanagari letters; otherwise it is left as-is (precision over
     recall) — trailing boundary ZWNJ is later trimmed by rule 6.
  5. `matra_reorder`: a dependent vowel sign (U+093E..U+094C) at an invalid
     position (not immediately after a consonant, or after consonant + nukta)
     and immediately followed by a Devanagari consonant is moved after the
     whole following consonant cluster (nukta, virama chains, skipping
     ZWNJ/ZWJ). `िघर` -> `घिर`, `िक्ष` -> `क्षि`.
  6. `trim_boundary_zero_width`: leading/trailing runs of U+FEFF, U+200B,
     U+200C, U+200D are trimmed; one event per side.
  - `RepairEvent.offset` is the character offset in the string version on
    which that rule ran (after earlier rules shifted positions). Event order is
    application order.
- **Rationale:** Precision over recall: never "fix" valid Devanagari, ASCII, or
  Latin; every rule is idempotent and covered by 25 labeled cases. The explicit
  table avoids guessing on ambiguous double-encoded sequences.
- **How to revisit:** Extend the mojibake table if real documents show more
  sequences; revisit cluster handling if corpus evidence shows other legacy
  converter artifacts. Tuning lives in module constants; tests pin behavior.

## D14. Preeti detection thresholds and conversion wrapper

- **Context:** Module 2 requires a curated 15-25 signature set, >=2 hits per
  100 characters, and a low English-word ratio, with no false positives on
  English/Romanized Nepali and no false negatives on Preeti.
- **Options considered:** (a) reuse shuddha.detect; (b) weighted scoring;
  (c) unweighted counts with an English-word-ratio gate.
- **Choice:** 24 signatures (selected for frequency in Preeti and rarity in
  English/Romanized Nepali): `g] sf cf df vf ef zf xf k| lz dG qfno 0f 7f 8f
  ] } \ { | « ¿ ÷ ¡`. `MIN_SIGNATURE_HITS_PER_100_CHARS = 2.0`; hits are
  summed `text.count(signature)` over all signatures. `MAX_ENGLISH_WORD_RATIO =
  0.5`, where ratio = share of `[A-Za-z]+` tokens present in the shipped
  1009-word English wordlist. `is_preeti` returns False when hits == 0 or when
  the English ratio is >= 0.5. Tuned on 10 generated Preeti sentences + 3
  verbatim public samples (observed 13.8-40.0 hits/100 chars, English ratio
  0.00-0.22) vs 10 English sentences (0-2.6 hits/100 chars, ratio 0.62-1.00),
  10 Romanized Nepali sentences (0 hits), clean Devanagari (0 hits), and short
  strings.
  - `preeti_to_unicode` imports `shuddha` lazily inside the function; missing
    shuddha raises `ImportError` with install guidance (never falls back);
    shuddha conversion errors are re-raised as `ValueError` with the original
    cause; empty input returns "" without importing shuddha. The converter
    output is passed through `repair_unicode` so a second normalization pass is
    a no-op.
  - Test provenance: 10 Preeti cases were produced with shuddha 0.1.1's public
    `unicode_to_preeti` (MIT, github.com/AnmolAdhikari/shuddha) from the
    documented Unicode sentences; 3 additional verbatim public samples (`g]kfn`,
    `sf7df08"`, `lzIff dGqfno`) come from shuddha's README/tests.
- **Rationale:** Unweighted hits plus an English gate meet the requirement with
  simple, explainable rules; lazy import keeps `is_preeti` usable if shuddha is
  missing; wrapping preserves a stable API.
- **How to revisit:** Tune the two constants against a larger labeled sample;
  add signatures (per brief section 6 #8) when a real Preeti false negative is
  found; lower `MAX_ENGLISH_WORD_RATIO` if short Preeti fragments inside
  English-heavy documents are missed.

## D15. phonetic_code scan order and transcription choices

- **Context:** The seven rules are fixed, but details needed decisions:
  Devanagari transliteration coverage, extra letter mappings, digit handling,
  and vowel-drop/cap edge behavior.
- **Options considered:** (a) drop final inherent 'a' during Devanagari
  transliteration (schwa deletion); (b) retain inherent 'a' and derive PVD keys
  from romanized variants; (c) leave f/z unmapped.
- **Choice:**
  - Devanagari Romanization: base consonants map to bare consonant symbols;
    independent vowels, matras, anusvara/chandrabindu -> n, visarga -> h,
    virama suppresses the inherent 'a', ZWNJ/ZWJ are skipped, Devanagari digits
    0-9 map to ASCII digits; precomposed nukta letters U+0958..U+095F and
    consonant+nukta both map to q/kh/g/z/r/rh/f/y. All other characters pass
    through.
  - Inherent 'a' is retained, including word-finally, so `काम` transliterates
    to "kaama" and codes to KMA while Romanized "kaam" codes to KM. PVD keys
    therefore come from the romanized variants in `scripts/seed_words.tsv` (and
    `expand_from_corpus` rows), never from the Devanagari side alone.
  - Digraph replacements run in the fixed order x->chh, chh->C, ch->C, kh->K,
    gh->G, bh->B, vh->B, ph->F, th->T, dh->D, sh->S, ss->S, aa->A, ee/ii->I,
    oo/uu->U, au/ou->O, ai->E. `v->B` and `x` are the D5 additions. In the
    consonant merge, `f->P` (f is a common typing of ph) and `z->J` (z/j
    variants in Perso-Arabic loanwords) are included.
  - Vowel dropping keeps the first and last character of the post-merge string
    even if they are vowels; collapsing repeats and capping at 6 (first 4 + last
    2) happen after dropping; the final `.upper()` also uppercases digits-safe
    punctuation. Digits pass through literally (`"123"` -> `"123"`,
    `"5000"` -> `"50"` after repeat collapse, `"aeiou"` -> `"AO"`,
    `"bcdfgmn"` -> `"BCDPMN"`).
- **Rationale:** Keeping inherent 'a' preserves exact agreement with common
  Romanized spellings of words like भएन (bhaena) and हुन्छ (huncha); using
  romanized variants to build the PVD avoids the final-schwa mismatch.
- **How to revisit:** If corpus data shows a need for schwa deletion, add a
  rule plus tests and regenerate the seed PVD; revisit `f`/`z` mappings if they
  cause bucket collisions in coverage reports.

## D16. normalize semantics, long-input chunking, cached defaults

- **Context:** The pipeline order is fixed; remaining choices were stats
  semantics, record rules, chunk boundaries for inputs >100k chars, and default
  resource caching without global mutable state.
- **Choice:**
  - `stats["tokens"]` is the total number of tokens emitted by `tokenize`
    (all scripts); `stats["replaced"]` counts Latin tokens with
    `chosen is not None`; `stats["unresolved"]` is `len(unresolved)`. One
    `Replacement` is recorded for every Latin token, including English-protected
    ones (`chosen=None`, `candidates=[]`, `confidence=0.0`,
    `rule="english_wordlist"`). Rule names are constants `RULE_PVD="pvd"`,
    `RULE_ENGLISH="english_wordlist"`, `RULE_BELOW="below_threshold"`,
    `RULE_MISS="pvd_miss"`.
  - Below-threshold and PVD-miss tokens are kept verbatim and appended to
    `unresolved` in occurrence order (duplicates preserved). Devanagari, digit,
    punct and other tokens are never looked up and never recorded as
    replacements.
  - `CONFIDENCE_THRESHOLD = 0.70`; replacement happens when top candidate weight
    `>=` threshold. Tuning: raise to reduce false replacements, lower to
    increase recall; `pani` is intentionally below (0.55/0.45).
  - Long inputs: `LONG_TEXT_THRESHOLD = 50_000` chars, `CHUNK_SIZE = 10_000`.
    The whole text is repaired and (if Preeti) converted first; then chunks are
    cut at the last whitespace within each window (hard cut only when no
    whitespace exists); chunk results are concatenated and their
    replacements/unresolved/stats merged. Tested with >100k chars for exact
    output and linear overhead (`long_time <= 4 * short_time + 0.2 s`).
  - Default resources: `_load_default_pvd()` and `_load_english_wordlist()` are
    `lru_cache(maxsize=1)` singletons returning a read-only-by-convention
    `VariantDictionary` (never mutated by `normalize`) and an immutable
    `frozenset`; nothing is exposed for mutation through the public API.
- **Rationale:** Clear, testable accounting; chunking preserves output
  equivalence; caches keep the pipeline within the benchmark budget without
  mutable module state.
- **How to revisit:** Tune `LONG_TEXT_THRESHOLD`/`CHUNK_SIZE` if real documents
  show chunk-boundary issues; if per-call isolation is required, load the
  default PVD per call at a performance cost.

## D17. PVD statistics, weight handling, and coverage definitions

- **Context:** `pvd stats` asks for "PVD size, coverage"; the final report asks
  for a coverage metric. Both need explicit definitions.
- **Choice:**
  - `VariantDictionary.size()` = number of stored `(code, word)` canonical
    entries. Current shipped seed (v2, after D20 regeneration): 866 entries
    across 735 codes (859 canonical words after variant expansion; 539 function
    + 320 content rows).
  - Internal weights are stored raw; `lookup` and `save` normalize per code to
    sum to 1.0 (sorted weight desc, ties by word); `load` normalizes raw weights
    per code; `save` writes `[word, weight, count]` with weight rounded at 6
    decimals by the generator (residual applied to the top candidate).
  - `add()` requires a non-empty code/word and a finite weight `> 0`; it adds
    raw weight and leaves provenance count unchanged for existing words (0 for
    new ones). `load` accepts 2- or 3-element entries, skips zero weights,
    merges duplicate code/word pairs, and raises `ValueError` for negative /
    non-finite weights, bad counts, wrong entry shapes, or non-object roots.
  - `pvd stats` coverage = **confident-code coverage**: share of code buckets
    whose top candidate weight is `>= CONFIDENCE_THRESHOLD`. Current v2 seed:
    672/735 = 91.43% (v1 seed: 706/763 = 92.53%).
  - Final-report coverage (`scripts/compute_coverage.py`) over the 50-sentence
    A5 fixture (v2): T = 226 Latin tokens, E = 53 English-wordlist protections,
    R = 157 PVD-resolved, U = 16 unresolved (12 below-threshold + 4 PVD-miss);
    raw R/T = 69.47%; honest R/(T-E) = 90.75%. v1 numbers were R=155/U=18,
    raw 68.58%, honest 89.60%.
  - v2 held-out gold coverage (`scripts/benchmark_v2.py`): T = 195, E = 125,
    R = 60, U = 10 (10 below + 0 miss); raw 30.77%, honest 85.71%. See D21/D24.
- **Rationale:** Separates intrinsic dictionary shape from sentence-set
  performance; both numbers are reproducible from a script/test.
- **How to revisit:** Definition stays fixed; numbers change when seed/wordlist
  or corpus data changes — re-run the script and update README/report.

## D18. CLI output and error conventions

- **Context:** CLI commands and exit codes are specified; exact stdout/--out,
  JSON, error and default-path behaviors needed pinning for tests and users.
- **Choice:** stdout text output ends with a newline; `--out` writes exact
  normalized text with no added newline; `--json` writes valid JSON
  (`text`, `replacements` with `candidates` as `[word, weight]` arrays and
  `chosen: null` when kept, `unresolved`, `stats`) to stdout or `--out`.
  Providing neither TEXT nor `--file` is a usage error (exit 2); stdin is not
  read. Both TEXT and `--file` is also exit 2. `pvd stats` prints the two lines
  shown in D17; `pvd expand CORPUS` defaults `--min-count 1`, `--pvd` shipped
  seed, and `--out` equal to `--pvd` (in-place), printing a summary. Runtime
  errors (exit 1) print `error: ...` to stderr with no traceback unless
  `--verbose` is present (accepted before or after the subcommand); `--help`
  exits 0.
- **Rationale:** Deterministic, script-friendly behavior matching the exit-code
  contract in the brief.
- **How to revisit:** Add stdin support or a `--threshold` flag if requested.

## D19. Quality gates, benchmark methodology, and environment notes

- **Environment:** Windows (win32 10.0.26300), Python 3.14.0, Git Bash;
  repository initialized locally with a repo-local commit identity; dependency
  versions pinned in `pyproject.toml` (`shuddha==0.1.1`; dev `pytest==9.0.3`,
  `pytest-benchmark==5.3.1`, `pytest-cov==7.1.0`, `mypy==2.5.0`,
  `ruff==0.17.8`).
- **Gates (v1 final run):** 372 tests passed, 0 failed, 0 xfailed. Coverage
  95% total; `mypy` strict clean over 11 files; `ruff` clean. (v2 gates are
  recorded in D24/README: 461 tests passed, 94% coverage, mypy 13 files; v1
  baseline preserved in this history.)
- **Benchmark method (v1):** separate fixture `tests/fixtures/benchmark_1000.txt`
  (1000 distinct sentences, mean 114.64 chars, range 97-134); worker warms up
  100 sentences; per-sentence `time.perf_counter()` timed in ms, scaled as
  `elapsed_ms * 100 / len(sentence)`, averaged over the 1000 sentences, best of
  3 runs. v1 measured mean **0.3018 ms per 100 chars** with a 3-run harness;
  v2 uses the percentile harness in `scripts/benchmark_v2.py` and re-measured
  v1 in `benchmarks/v1_baseline.json` for an apples-to-apples delta (see D24).
- **Rationale:** Reproducible scripts/tests + documented method satisfy the
  "no unmeasured metrics" rule.
- **How to revisit:** Rerun benchmark and coverage after any data/rule change;
  re-measure on target hardware and a real corpus before release claims.


## D20. phonetic_code final inherent-`a` (schwa) alignment (v2)

- **Context:** In v1, Devanagari transliteration kept the inherent word-final
  `a` while common Romanized spellings end in the consonant, so `phonetic_code("काम")`
  was `KMA` while `phonetic_code("kaam")` was `KM`; `नाम`/`naam`, `राम`/`raam`,
  `घर`/`ghar`, `बजार`/`bazar`, `सम्पर्क`/`samparka` had the same asymmetry, so
  Devanagari and Romanized forms did not share a phonetic space.
- **Options considered:** (a) drop word-final inherent `a` only during
  Devanagari transliteration (fails for verb forms like `भएन`/`bhaena` and
  `हुन्छ`/`huncha`, where typed final `a` is pronounced and must still match);
  (b) drop a final short-`a` symbol symmetrically at code level after vowel
  dropping; (c) change the PVD to store separate Devanagari/Romanized keys.
- **Choice (b):** new rule **4b**, applied after rule 4 and before repeat
  collapse: if the post-rule-4 symbol list has **more than one symbol**, its
  last symbol is `a` or `A`, and the symbol immediately before it is **not** a
  vowel, drop that last symbol. This trims the word-final inherent schwa from
  Devanagari transliteration and a typed final short `a`/`aa` from Romanized
  input identically. Final `i`, `e`, `o`, `u` (and `I,E,O,U`) are still kept
  when they are the last symbol, and single-symbol codes are never emptied
  (`"a"` -> `A`, `"aa"` -> `A`, `"i"` -> `I`).
- **Effects:** `काम`/`kaam` -> `KM`; `नाम`/`naam` -> `NM`; `राम`/`raam` -> `RM`;
  `घर`/`ghar` -> `GR`; `बजार`/`bazar`/`bajaar` -> `BJR`; `सम्पर्क`/`samparka` ->
  `SMPRK`; `आमा`/`aama` -> `AM`; `भएन`/`bhaena` -> `BN` (the 7-variant family is
  now 5×`BYN` + 2×`BN`); `हुन्छ`/`huncha` family -> `HNC`; `छ`/`cha` family -> `C`;
  `आज` -> `AJ`; `न` -> `N`. The seed PVD was regenerated with
  `scripts/generate_seed_pvd.py` (866 entries across 735 codes), affected test
  expectations were updated, and cross-script pairs are asserted in
  `tests/test_phonetic_code.py` (`test_d20_*` and the Devanagari table).
- **Rationale:** A code-level trim is the only rule that aligns both scripts
  for both nominal consonant-final words and verb forms whose final inherent
  vowel is pronounced; it preserves the v1 vowel-retention rule for other final
  vowels and leaves single-symbol codes intact.
- **How to revisit:** If real corpus evidence shows final short-a carries
  contrasts needed in a bucket, revisit with a corpus-derived rule (e.g.,
  keeping `A` from long `aa` while dropping only inherent `a`); any change
  requires regenerating the PVD and re-running the v2 gold evaluation.


## D21. Confidence threshold sweep and default threshold justification (v2)

- **Context:** v2 requires a threshold sweep at
  `[0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80, 0.85, 0.90]` reporting Coverage
  vs Token Accuracy vs False-Normalization Rate, with the chosen default
  justified.
- **Options considered:** keep v1's 0.70; raise to 0.80/0.90 for safety; lower
  to 0.50 for coverage.
- **Choice:** keep **`CONFIDENCE_THRESHOLD = 0.70`**. Measured on the 70-row
  held-out gold fixture (default unigram path, `benchmarks/v2_report.json`):
  - 0.50: token accuracy 0.973373, sentence EM 0.885714, FNR 0.0, raw coverage
    0.333333, honest 0.928571, U 5 below + 0 miss.
  - 0.55: 0.970414 / 0.871429, FNR 0.0, raw 0.317949, honest 0.885714, U 8 + 0.
  - 0.60, 0.65, 0.70, 0.75, 0.80, 0.85: identical plateau — 0.970414 /
    0.871429, FNR 0.0, raw 0.307692, honest 0.857143, U 10 + 0.
  - 0.90: 0.967456 / 0.871429, FNR 0.0, raw 0.302564, honest 0.842857, U 11 + 0.
- **Rationale:** 0.70 sits on the stable 0.60–0.85 plateau with zero
  false-normalization; raising to 0.90 loses coverage and accuracy with no FNR
  benefit. 0.50 gains only marginally on aggregate gold (+0.003 token accuracy,
  +1 exact sentence) while auto-resolving ambiguous low-weight buckets
  (`malai` 0.518, `pani` 0.55, `gareko` 0.566) where wrong picks occur
  (`pani -> पनि` in `pani ko bottle`; `gareko -> गरिएको` in `maile gareko
  ho`). Keeping 0.70 preserves the v1 "never guess below threshold" contract
  and acceptance A4 (`pani` 0.55/0.45 unresolved).
- **How to revisit:** Re-run the sweep on a real-corpus gold set; lower only if
  real-corpus precision on newly resolved buckets justifies it, and update
  acceptance tests deliberately.

## D22. Opt-in context tie-breaker (default off)

- **Context:** v1's default unigram path leaves `ma`, `pani`,
  `malai`/`maile`, `garna`, `haina` (and `gareko`/`garieko`, `huna`, etc.)
  unresolved because of code collisions. v2 asked for a minimal opt-in
  bigram/context scorer aimed at the top ambiguous tokens, keeping the default
  fast unigram path unless the accuracy benchmark proves a clear net win.
- **Options considered:** (a) enable context by default; (b) implement an
  opt-in curated scorer (`context_disambiguate=False` default, CLI `--context`);
  (c) train a corpus bigram model (no real corpus available; would be
  synthetic-disguised-as-real).
- **Choice (b):** add `context_disambiguate: bool = False` to `normalize()`
  and `--context` to the CLI. The cue table
  `nepglish_norm/data/context_cues.json` is **SYNTHETIC — hand-curated**
  (source/license embedded, MIT; not corpus-derived). It has
  `surface_preferences` (spelling -> candidate for `MLE`, `GRN`, `HN`, `GRKO`)
  and `bigram_cues` (previous/next cue words for `M`, `PNI`, `MLE`, `GRN`,
  `HN`). It is consulted **only** when the unigram decision is below threshold
  and the candidates are non-empty; a chosen candidate must already be in the
  PVD bucket. Scoring: surface match +2, each matching prev/next cue +1; a
  unique highest positive scorer wins; ties/no cue -> no replacement. The
  replacement uses `rule="context"` and records the selected candidate's PVD
  weight as `confidence` (which may be below 0.70); `stats["replaced"]` counts
  it, `unresolved` does not. Above-threshold PVD decisions and
  English-wordlist protection are never overridden. The default path does not
  load the cue file (no latency change).
- **Measured effect:** on the 70-row gold fixture, default is Token Accuracy
  0.970414 / Sentence EM 0.871429 (61/70), context_on is **1.000000 /
  1.000000 (70/70)** with FNR 0.0; 10 below-threshold tokens become `context`.
  This is a clear net win on the curated gold fixture, but the cues were
  authored for these ambiguity families, so it is not evidence for arbitrary
  real traffic. Per the task's opt-in clause and v1 compatibility, the default
  remains `False`; real-corpus evaluation is required before changing that.
- **How to revisit:** Evaluate `--context` on a real-corpus gold set; if it
  wins there, consider making it default or replacing cues with corpus-derived
  bigram counts (recorded provenance).

## D23. Real-corpus PVD ingestion pipeline; no fabricated corpus (v2)

- **Context:** v2 requires a reproducible CLI that reads local corpus files
  (TSV/JSONL/TXT), computes real `(phonetic_code, canonical_devanagari)`
  frequency counts and confidence weights, logs provenance/license metadata,
  and outputs a `VariantDictionary`-compatible PVD. If no local corpus exists
  in `data/raw/`, ship the script, test it on a clearly labeled fixture, and
  keep the main PVD SYNTHETIC.
- **Check:** `data/raw/` did not exist in the repo; no real corpus files were
  supplied. We did **not** invent one. The shipped `seed_pvd.json` remains
  explicitly SYNTHETIC.
- **Choice:** add `scripts/build_pvd_from_corpus.py`:
  - `.jsonl` rows: object with `romanized`, `devanagari`, optional positive
    integer `count` (default 1), optional `source`/`license` strings recorded
    per input; `.tsv`/`.txt` rows: `romanized<TAB>devanagari[<TAB>count]`
    (`#` comments/blank lines skipped). Unsupported suffixes are rejected.
  - Mandatory `--source` and `--license` flags (non-empty), `--out`, optional
    `--min-count >= 1`, `--version`. Output metadata carries `version`,
    `source`, `license`, `generated_by`, and a `provenance` object: per-input
    filename, format, SHA-256, rows, observations, observed sources/licenses;
    totals (`rows_read/used`, `observations_read/used`, `total_entries`,
    `total_codes`, method). Output is deterministic (no timestamps; sorted
    codes/candidates); weights normalized per code, rounded to 6 decimals with
    residual applied to top candidate; entries `[word, weight, count]`.
  - Tested end-to-end on `tests/fixtures/sample_corpus.jsonl`, clearly labeled
    `TEST FIXTURE (SYNTHETIC — NOT A REAL CORPUS)` / `CC0-1.0 (authored for
    nepglish_norm tests)`, with 10 rows including same-code aggregation and
    provenance counts (e.g., PNI `पानी` 40 / `पनि` 35). Tests also cover
    TSV/TXT/multi-input, `--min-count`, determinism, and malformed-input
    errors. `data/raw/README.md` documents intake; `.gitignore` ignores
    `data/raw/*` except the README.
  - `scripts/benchmark_v2.py` records `pvd.real_corpus_mode` with
    `real_corpus_files_found: []` and notes the SYNTHETIC status; when real
    files appear, it points to the ingestion script for side-by-side comparison.
- **Rationale:** Honest provenance boundary: a working, tested ingestion path
  without disguising synthetic fixtures as real data.
- **How to revisit:** Place real corpus files in `data/raw/` with exact
  source/license, build a corpus PVD, compare against the synthetic seed on the
  gold set, then decide whether to ship/switch.

## D24. v2 gold evaluation, metric definitions, latency benchmark, and delta

- **Context:** v2 requires a dedicated held-out fixture
  (`tests/fixtures/gold_eval_v2.jsonl`, never used to build the PVD) covering
  mixed chat, English-heavy, clean Devanagari, Preeti/legacy, and broken
  Unicode/mojibake; separate speed, coverage, and accuracy benchmarks; a
  reproducible `scripts/benchmark_v2.py`; JSON report `benchmarks/v2_report.json`;
  and an exact v1-vs-v2 delta table.
- **Gold fixture:** 70 rows (`mixed_chat` 20, `english_heavy` 15,
  `clean_devanagari` 15, `preeti` 10, `broken_unicode` 10). Rows contain only
  `{input, expected, category}`. Preeti rows were generated with shuddha
  0.1.1 `unicode_to_preeti` from documented Unicode sentences; broken rows cover
  BOM, mojibake, NFC precomposed nukta, ZWNJ, ZWJ (`गर्‍यो` -> `गर्यो`), and
  misplaced matra. The seed PVD is built only from `scripts/seed_words.tsv`
  (tests assert "gold" never appears in the generator or wordlist).
- **Metric definitions (fixed across v1/v2):** evaluation tokenizer =
  `[\u0900-\u097f]+|[A-Za-z0-9]+(?:['’][A-Za-z0-9]+)*|[^\s]` (independent of
  package tokenizer so both versions use the same units); Token Accuracy =
  exact matched eval tokens / ref tokens (micro DP alignment); WER = eval-token
  edit distance (S+D+I) / ref tokens; CER = character Levenshtein / ref chars;
  Sentence EM = rows with actual == expected / rows; False-Normalization Rate =
  reference English tokens (all Latin eval tokens in `english_heavy` rows, plus
  Latin eval tokens in the reference wordlist elsewhere) missing from the actual
  Latin token multiset / total reference English tokens.
  Coverage T/E/R/U is counted from `NormalizationResult.replacements`; U split
  into `below_threshold` vs `pvd_miss`; raw = R/T, honest = R/(T−E). The
  reference English wordlist for FNR is the v2 1265-token file in both runs so
  FNR is comparable.
- **v1 baseline method:** ran the same `scripts/benchmark_v2.py` with
  `PYTHONPATH` pointing at a detached git worktree of commit `99237ce` and
  saved `benchmarks/v1_baseline.json`. The script auto-detects that v1
  `normalize()` lacks `context_disambiguate` (`context_on: null`). v2 report
  loads that baseline and computes `delta_v1_v2`.
- **Measured v1 → v2 (gold default, unigram path):**
  - Token Accuracy 0.964497 -> 0.970414 (+0.005917)
  - Sentence EM 0.857143 -> 0.871429 (+0.014286)
  - CER 0.030741 -> 0.024714 (−0.006027); WER 0.035503 -> 0.029586 (−0.005917)
  - False-Normalization Rate 0.016000 -> 0.000000 (−0.016000)
  - Gold coverage T/E/R/U 199/101/62/36 -> 195/125/60/10; honest coverage
    0.632653 -> 0.857143 (+0.224490); raw 0.311558 -> 0.307692 (−0.003866)
  - 50-sentence mixed honest coverage 0.895954 -> 0.907514 (+0.011560)
  - Latency ms/100 chars: mean 0.287861 -> 0.248657 (−0.039204), p50 0.266848
    -> 0.233694 (−0.033154), p95 0.400700 -> 0.360708 (−0.039992), p99 0.491893
    -> 0.467491 (−0.024402); v2 ms/sentence mean 0.284774, p50 0.267350,
    p95 0.412105, p99 0.532004; batch mean 285.641 ms vs v1 330.783 ms.
- **v2 by-category (default):** mixed_chat token acc 0.873418 / EM 0.55 (20
  rows), english_heavy 1.0/1.0 FNR 0.0 (15), clean_devanagari 1.0/1.0 (15),
  preeti 1.0/1.0 (10), broken_unicode 1.0/1.0 (10). Overall default: Token
  Accuracy 0.970414, Sentence EM 0.871429, CER 0.024714, WER 0.029586, FNR 0.0.
  Context_on: 1.0/1.0/CER 0/WER 0/FNR 0 (10 context-resolved tokens).
- **Latency method (v2):** fixture `tests/fixtures/benchmark_1000.txt` (1000
  distinct sentences, mean 114.64 chars, separate from A5/gold), 100 warm-up
  sentences, 5 runs (>=5), per-sentence `time.perf_counter()`, pooled
  per-sentence samples, linear-interpolated percentiles; both ms/100 chars and
  ms/sentence; records environment: CPython 3.14.0,
  Windows 11 `Windows-11-10.0.26300-SP0`, AMD64 Family 25 Model 117 Stepping 2
  AuthenticAMD, 16 logical CPUs. Hardware-dependent; assertion remains
  < 2 ms/100 chars.
- **How to revisit:** Re-run `python scripts/benchmark_v2.py` after any rule,
  data, or threshold change; update README delta table and D21/D24 values.

## D25. Contraction tokenization, expanded English guard, and homographs (v2)

- **Context:** Phase 1 required keeping apostrophe-internal English
  contractions as single tokens, expanding the English wordlist carefully with
  domain terms, and a regression test that common English homographs (`man`,
  `sun`) are documented in LIMITATIONS.md unless handled by context.
- **Options considered:** (a) split at every apostrophe and special-case
  contraction stems; (b) tokenize internal straight (`'`) or curly (`’`)
  apostrophes as part of a Latin run only when a Latin letter follows; (c)
  context-aware homograph handling.
- **Choice (b):** in `tokenizer.py`, a Latin run consumes `'`/`’` only when
  the next character is a Latin letter (`don't`, `it's`, `can't`, `didn't`,
  `won't`, `don’t`). Quotes wrapping a Nepali token (`'pani'`, `‘pani’`,
  `"pani"`) split into punct + latin + punct; `'don't'` is punct + one latin
  token + punct. `normalize._is_english_word` normalizes curly `’` to `'` for
  wordlist lookup, so both apostrophe styles hit the English guard.
- **Wordlist expansion:** 1009 -> **1265 tokens** (+256 project-curated, MIT:
  39 contractions and 217 domain terms incl. `received`, `request`, `delivered`,
  `friday`; base 951 stays CC-BY-SA-4.0 from
  FrequencyWords; header updated with provenance and license note; collection
  inherits CC-BY-SA-4.0). No candidate collided with the Nepali-romanization
  blocklist; `ma` remains excluded. FNR on gold dropped 0.016000 -> 0.000000.
- **Homographs:** `man` and `sun` remain in the wordlist (English priority) and
  are explicitly documented in LIMITATIONS.md; regression test
  `test_english_homographs_man_sun_stay_english_and_are_documented` asserts both
  protection (`normalize("man sun")` unchanged, rule `english_wordlist`) and
  that LIMITATIONS.md contains `` `man` ``, `` `sun` ``, and "homograph".
- **Rationale:** Keeps contractions atomic without breaking Nepali quote edge
  cases; makes the guard cover common banking/tech English missed by the
  top-1000 cutoff; documents unavoidable English/Nepali homograph ambiguity
  instead of pretending context resolves it.
- **How to revisit:** Grow the wordlist (record batches here); add
  contraction/domain regression cases if new boundaries appear.
