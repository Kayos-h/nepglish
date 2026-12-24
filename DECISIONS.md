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
  Nepali-colliding token `ma` (951 words remain). Supplement = 53 curated
  common finance/daily-life English words missing from the top 1000, including
  test-required `account`, `balance`, `value`, `tax`, `bottle`. Total: 1004
  words (frequency cutoff rank 1000 for the base). Lookup is case-insensitive
  exact-token and runs before phonetic coding/PVD lookup.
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
  `scripts/generate_seed_pvd.py`, has at least 800 canonical entries (500
  function words + 300 finance/daily content words), and carries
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
