# Limitations

`nepglish_norm` is a deterministic, token-level normalizer. This file lists what
it does **not** solve, with concrete examples. Every item here is a deliberate
scope boundary, not a bug report — knowing them is part of using the package
responsibly.

## 1. Synthetic seed PVD (most important)

The shipped `seed_pvd.json` is **SYNTHETIC** — 859 hand-curated canonical words
(539 function + 320 finance/daily content) expanded to 866 `(code, word)` entries
across 763 codes, with synthetic prior counts. No real corpus (LipiMix, NepGlish
Banking NLU, Wikipedia transliterations) was obtained, so the file says:

> `"source": "SYNTHETIC — replace with corpus data before production use. ..."`

It is sized to pass the test suite and to make the flagship examples work. It
**will underperform on real NepGlish text** until the PVD is built from a real
corpus with `expand_from_corpus` / `scripts/generate_seed_pvd.py`.

The coverage metric is reported both ways over the 50 mixed test sentences, and
the test sentences themselves were written for this repository (not sampled
from production traffic):

| Metric | Value |
|---|---|
| Total Latin tokens (T) | 226 |
| English-wordlist protections (E) | 53 |
| PVD-resolved above threshold (R) | 155 |
| Unresolved (U = T − E − R) | 18 |
| Raw coverage (R / T) | 68.58% |
| Honest headline (R / (T − E)) | 89.60% |

These are **test-set** numbers, not accuracy claims about real traffic. They
mostly reflect that the fixture uses vocabulary present in the synthetic seed.
Reproduce with `python scripts/compute_coverage.py`.

## 2. Homophonic ambiguity and code collisions

`phonetic_code` deliberately collapses spelling variation; different words can
therefore share a code. The dictionary resolves a bucket only if the top
candidate reaches `CONFIDENCE_THRESHOLD` (0.70); otherwise the token is kept
Latin and reported in `unresolved`.

- **`pani`** — code `PNI` mixes `पनि` ("also") and `पानी` ("water") with
  synthetic weights 0.55 / 0.45, so it is always unresolved in both contexts.
  `normalize("pani ko bottle")` -> `"pani को bottle"`, with `pani` unresolved
  and both candidates exposed.
- **`ma`** — code `MA` mixes `म`, `मा`, `ममा`; `normalize("ma bholi bank
  aauchu")` leaves `ma` unresolved rather than guessing.
- **`malai` / `maile`** — both code `MLE`; **`garna` / `garen`** share `GRNA`;
  **`haina` / `huna`** share `HNA`; **`bhanne` / `bhane` / `banne`** share
  `BNE` (the seed gives `भन्ने` the top weight, so `bhane` currently resolves
  to `भन्ने` — a known wrong canonicalization for that spelling).
- These collisions are inherent to a consonant-skeleton code. They are not
  special-cased.

## 3. Context-dependent words are not disambiguated

The pipeline is token-local: it never looks at neighbouring tokens. Words whose
meaning depends on context (`pani`, `ma`, `ko`, `ho`, `cha`, and inflected forms
that collapse to one code) are resolved purely by bucket weights or left
unresolved. There is no POS tagger, no language model, no sentence context.

## 4. English word boundary errors

The English guard is an exact-token lookup in a ~1009-word list
(`nepglish_norm/data/english_wordlist.txt`, growable). Consequences:

- **English words outside the list** go through `phonetic_code`/PVD. They are
  usually kept unchanged as `pvd_miss` (e.g. `halkhabar`, `birsiye`, `block`
  before the list is grown), but in principle a rare English string could
  collide with a high-confidence Nepali bucket. The 50-sentence fixture lists
  such cases honestly in `unresolved` (e.g. `ma`, `malai`, `k`, `garna`,
  `halkhabar`, `pani`, `bhetaula`, `birsiye`, `maile`, `haina`, `gardinchu`).
- **English contractions split at the apostrophe.** `don't` tokenizes as
  `don` + `t`; `don` is intentionally kept in the wordlist to protect the stem,
  while fragments like `re`, `ve`, `ll`, `t` are not (and `re` collides with a
  Nepali vocative). Output text is preserved, but fragments may be counted as
  unresolved.
- **English/Nepali homographs** in the wordlist stay Latin: `man` (English
  "man" vs Nepali `मन`), `sun` (`सुन`), `box`/`tax` and similar strings are
  protected as English even if a user meant Nepali. `ma` was deliberately
  removed from the wordlist for the opposite reason.
- **Numbers glued to English** are split deliberately: `5000ko` -> `5000` + `ko`
  -> `5000को`. `5000k` (meaning "5000 thousand") splits into `5000` + `k`; `k`
  is not an English wordlist entry and becomes unresolved.

## 5. Preeti coverage

- Preeti conversion is delegated to `shuddha` and is applied to the **whole
  string** when `is_preeti` fires. Documents mixing Preeti, Unicode Devanagari,
  and English in one text are converted as a unit; this can mishandle
  mixed-encoding documents.
- Detection is a heuristic (24 signatures, >=2 hits per 100 chars, English-word
  ratio < 0.5). Very short or heavily mixed Preeti fragments can be missed
  (false negatives); unusual Latin-heavy texts can be misread. Real Preeti false
  negatives should be added to `PREETI_SIGNATURES` (see DECISIONS D14).
- `shuddha`'s mapping is the authority; we do not reimplement Preeti glyphs. If
  `shuddha` is missing, `preeti_to_unicode` raises `ImportError` instead of
  silently degrading.

## 6. Unicode repair is conservative by design

- **Mojoibake table is curated** (64 cp1252 sequences). Characters whose UTF-8
  bytes contain cp1252-undefined bytes (`ए`, `ऐ`, `झ`, `ु`, `ँ`, `्`) are not
  mapped because replacement characters make them ambiguous. Double-encoded or
  latin-1-decoded variants are not detected.
- **ZWJ is removed entirely** per the brief ("Nepali does not use ZWJ
  meaningfully"). Valid Nepali orthography sometimes uses ZWJ (e.g. `गर्‍यो`);
  such text is changed by rule 4. ZWNJ is kept only immediately after a virama
  before a Devanagari letter; ZWNJ between non-Devanagari characters is left
  alone.
- **Matra reordering** only handles dependent vowel signs at an invalid position
  followed by a consonant cluster; other legacy-converter artifacts (reordered
  reph, broken anusvara placement, wrong nukta position) are not detected.
- NFC normalization follows Unicode: Devanagari nukta letters U+0958–U+095F are
  composition-excluded, so NFC turns precomposed forms into consonant + nukta;
  other "already normalized" text is untouched.

## 7. phonetic_code assumptions

- Devanagari transliteration for code generation keeps the inherent `a` even
  word-finally, so `phonetic_code("काम")` is `KMA` while `phonetic_code("kaam")`
  is `KM`. PVD keys therefore come from romanized variants in the seed/TSV;
  direct Devanagari codes are not guaranteed to match a user's Romanized code
  for every word.
- `v -> b` (D5) means Devanagari `व` also codes into `B`-space and can collide
  with `ब`/`भ` words. `x -> chh`, `f -> ph`, and `z -> j` are deliberate
  informal-spelling conventions, not classical transliteration.
- Digits and punctuation pass through the generic rules (`"5000"` -> `"50"`
  after repeat collapse). `normalize` never calls `phonetic_code` on digit or
  punctuation tokens.

## 8. Tokenizer and script edges

- URLs and e-mail addresses are atomic `other` tokens and never normalized;
  trailing punctuation is trimmed from URLs.
- Consecutive punctuation is grouped (`??` is one token); emoji with modifiers
  stay one `other` token.
- Non-Nepali, non-English scripts (Chinese, Arabic, …) are `other` tokens and are
  never sent to the PVD; they are preserved but not normalized.
- Latin tokens are split at any punctuation, including apostrophes and hyphens
  (`e-mail` -> `e` + `mail`).

## 9. Performance and environment

- Benchmark numbers were measured on this repository's machine (Windows,
  Python 3.14), not a literal 2023 laptop; see README section 8. The asserted
  limit (< 2 ms per 100 chars) is generous compared with the measured
  ~0.30 ms/100 chars, but hardware and corpus vocabulary change the number.
- Long-input chunking activates above 50,000 characters (10,000-char chunks at
  whitespace). A >100k-character input with no whitespace at all is hard-cut and
  could split a token at a chunk boundary.

## 10. Explicit non-goals

No translation, no grammar correction, no spell-checking against a general
Nepali dictionary, no speech/ASR/TTS, no LLM or network calls at runtime, no
database, no UI/dashboard. The package installs and runs offline after the
pinned dependencies are installed.
