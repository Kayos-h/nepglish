# Data provenance and licenses (v0.4.0)

All external data is downloaded in bounded form into `data/raw/` (gitignored)
by committed scripts. Raw rows are never committed; derived artifacts are
committed with hashes and method notes below. As of v0.4.0 the shipped default
PVD is the calibrated real-corpus `nepglish_norm/data/pvd_v4.json` (CC BY-SA 4.0
derived), paired with the exact-spelling `surface_lexicon_v4.json`; the v2
SYNTHETIC `seed_pvd.json` remains shipped as a legacy/custom baseline and the
v3 corpus PVD remains shipped as a legacy comparison artifact.

## Corpus intake (Phase 1)

Reproduce with `python scripts/intake_real_corpus_v3.py` (manifest in
`data/raw/corpus/intake_manifest.json`, gitignored).

| Local path (gitignored) | Source URL | License | Size (bytes) | Rows | SHA-256 |
|---|---|---|---:|---:|---|
| `data/raw/corpus/nepali_corpus_sample.jsonl` | https://huggingface.co/datasets/Boredoom17/Nepali-Corpus (`nepali_corpus_full.parquet`, HF revision `be2b638c2802f4587614c34bd4f7cff430276412`, row groups 50, 53, 55, 56, 57, 58 read via HTTP range requests) | Per-row: MIT (IRIISNEPAL formal, 122,880 rows), CC BY-SA 4.0 (Nepali Wikipedia, 122,880 rows), CC BY 4.0 (YouTube comments, 409,056 rows) | 243,053,648 | 654,816 (devanagari 342,988; latin 294,439; mixed 17,389) | `dbf085d75de28ed80e6f0105d96fe6b8f4007854eb1caca5bf7771e30fa20206` |
| `data/raw/corpus/slr54_utt_spk_text.tsv` | https://www.openslr.org/resources/54/utt_spk_text.tsv | CC BY-SA 4.0 (Google, OpenSLR SLR54) | 10,883,770 | 157,905 utterances | `2e4379f4799a280ef71150bce91dc629cc87e89ae344db1ec1575b00c76740fa` |
| `data/raw/corpus/brihat_sabdakosh.json.gz` | https://raw.githubusercontent.com/bikashpadhikari/nepali-brihat-sabdakosh-json/main/sabdakosh.json.gz | MIT (repository; dictionary of Nepal Academy) | 4,590,871 | 123,371 headwords (112,275 single-token Devanagari) | `069e545570039de3260bee73a2610992feb154261361c6940f78e2e64eba03fb` |
| `data/raw/corpus/en_50k.txt` | https://raw.githubusercontent.com/hermitdave/FrequencyWords/master/content/2018/en/en_50k.txt | Content CC-BY-SA-4.0 (repo code MIT) | 622,749 | 50,000 ranked tokens | `5351ff405b1126ef555791dd4d9798a48e3e9a501a9fc481a9da957752cfb458` |

**Bounded intake rationale:** the full Boredoom parquet is 5.3 GB and the IRIIS
CSV is ~27.5 GB; both were skipped. Only six row groups (654,816 rows, 243 MB
JSONL) were read via HTTP range requests: RG50 (IRIISNEPAL MIT formal), RG53
(Nepali Wikipedia CC BY-SA 4.0), and RG55-58 (YouTube comments CC BY 4.0,
including all latin/mixed rows available in the selected slice). Row-group
54 (470 MB news/colloquial mix) and formal bulk RGs 0-49/51-52 were skipped.
Attribution: IRIISNEPAL (Yadav et al., MIT), Nepali Wikipedia contributors
(CC BY-SA 4.0), YouTube commenters (CC BY 4.0, via Boredoom17/Nepali-Corpus),
Nepal Academy Brihat Sabdakosh (MIT JSON, bikashpadhikari).

**Holdout separation:** rows whose SHA-256 of
`row_group:row_index:text` (Boredoom) or `slr54:line_number:text` (SLR54)
starts with `00` are excluded from every PVD/context/wordlist training pass.
This yields 3,129 held-out rows (Boredoom 2,534; SLR54 595); 113 are selected
deterministically into `data/derived/heldout_real_v3.jsonl` (40 clean
Devanagari, 42 Latin, 20 mixed, 11 pure-English-heavy). The base selection is
40/11/20/40; two extra held-out Latin rows are deterministically gap-filled
from the same holdout pool so the real-sentence D20 audit covers GRN (`garana`)
and MLE (`maile`) in addition to M, HN, GRKO, PNI (gap tokens must not be in
the English guard or the FrequencyWords en_50k list).

**Held-out fixture cleanup and labels (v3.1, 2026-12-25):** the committed
evaluation fixture `tests/fixtures/heldout_real_v3.jsonl` is derived from the
raw 113-row sample (`tests/fixtures/heldout_real_v3.unlabeled.bak`, identical
to `data/derived/heldout_real_v3.jsonl`, SHA-256 `ff43b568...`) as follows:

- **Excluded 9 non-Nepali/non-English rows** (Hindi, Urdu/Arabic, Bengali,
  Indonesian) from the primary fixture because they are not valid targets for
  Nepali normalization accuracy. Original zero-based indices / one-based lines:
  `79/80` & `82/83` & `87/88` & `93/94` & `94/95` & `97/98` (Hindi),
  `80/81` (Urdu/Arabic), `84/85` (Bengali), `109/110` (Indonesian). Full row
  IDs, detected language, reasons and the zero/one-based mapping are recorded in
  `tests/fixtures/heldout_real_v3.metadata.json`. The backup retains all 113
  original rows unmodified; row 62 (row_id `00ea7088769cc39f`, ending
  `Jay nepal`) was verified as valid JSONL (no concatenation in the committed
  original).
- **Rows after exclusion: 104** = 40 clean Devanagari (MIT/IRIISNEPAL) +
  11 pure English-heavy (CC BY 4.0) + **53 Nepali/English Latin/mixed rows**
  (33 Latin + 20 mixed, CC BY 4.0). The 51 clean/English rows have
  `expected == input` (no-op preservation only, excluded from headline
  accuracy). The 53 Latin/mixed rows have populated `expected` labels;
  **no human-verified draft file was present in the workspace/git/attachments
  at execution time**, so these are **assistant-drafted labels pending human
  verification** (`label_status` in metadata). Bonus rows were left out (none
  were separately verified; held-out purity preserved).
- **Fixture:** 104 rows / 69,383 bytes, SHA-256
  `ee2161243404a1ed9f1f2f69e34efe6b26f8aed96c4c15c21b501872de5fa925`;
  metadata: `tests/fixtures/heldout_real_v3.metadata.json`.

## Derived artifacts (real-corpus, committed)

| Path | Built by | Rows / size | SHA-256 | Notes |
|---|---|---:|---|---|
| `data/derived/corpus_pairs_v3.tsv` (gitignored) | `scripts/build_corpus_pairs_v3.py` | 32,212 pair rows / 9,685 codes | `d60b45c01f80c37dd5055ffb595373eba49aaed39ab492e0b3e6f78cd88e8931` | Evidence = Devanagari token frequency + shuddha-mapped Romanized token frequency (validated against Brihat or ≥5 observed Devanagari count); held-out rows excluded. |
| `data/derived/corpus_pair_stats.json` (gitignored) | same | 21,193 bytes | `e1c6b9107e5d80108ba2784af7559ebcafa7774a74e6bf6f4c53617a19a7ef42` | Intake + pair stats + D20 collision evidence breakdown + heldout D20 gap metadata. |
| `data/derived/heldout_real_v3.jsonl` (gitignored, raw 113-row holdout) and **`tests/fixtures/heldout_real_v3.jsonl`** (committed v3.1 fixture) | same + documented cleanup/metadata | raw: 113 rows / 61,360 bytes, SHA `ff43b568...`; fixture: **104 rows / 69,383 bytes** | raw `ff43b568afea07edc162bc48b56a250f8d672f7db67b8029c4777dc1117e2970`; fixture `ee2161243404a1ed9f1f2f69e34efe6b26f8aed96c4c15c21b501872de5fa925`; metadata `tests/fixtures/heldout_real_v3.metadata.json` | Never used to build the PVD/context model; rows carry source/license. v3.1 excluded 9 non-Nepali/non-English rows (Hindi/Urdu/Arabic/Bengali/Indonesian; see metadata + note above), leaving 40 clean Devanagari + 11 English-heavy no-op rows (expected==input) and 53 labeled Latin/mixed rows (33 Latin/20 mixed; expected drafted by assistant pending human verification; backup at `tests/fixtures/heldout_real_v3.unlabeled.bak`). |
| **`data/pvd_corpus_v3.json`** (committed) | `scripts/build_pvd_from_corpus.py data/derived/corpus_pairs_v3.tsv --source ... --license ...` | 32,212 entries / 9,685 codes / 2,755,561 bytes | `37884703afbef5c8353f4afa5a96d59cca98838cb2f866dc3bbe6d61dd587ba7` | Real-corpus PVD v3 (CC BY-SA 4.0 derived data; attribution above). Legacy parent of calibrated `pvd_v4.json`; no longer the package default. |
| **`data/wordlist_additions_v3.tsv`** (committed) | `scripts/expand_wordlist_v3.py` | 48 tokens / 4,611 bytes | `626676ea470f0367bdf2717170d9bf2f685861e76e46091d6334df0a39b664b9` | Observed false-positive English tokens converted in real corpus (training split), FrequencyWords-ranked; per-token counts/conversions. Added to `english_wordlist.txt` (1,265 → 1,313 tokens; curated additions MIT; collection inherits CC-BY-SA-4.0 via base). |
| **`nepglish_norm/data/context_bigrams_v3.json`** (committed) | `scripts/train_context_bigrams_v3.py` | 6 codes / 106 surface mappings / 354,005 bytes | `b3e458b8251e8aeda535b179c84dbeb12b18ccf90bb5fd5304749873c7ab7aad` | Real Devanagari bigram + Romanized surface statistics for D20 codes; CC BY-SA 4.0 derived statistics. |
| **`nepglish_norm/data/pvd_v4.json`** (committed, v0.4.0 **default PVD**) | `scripts/calibrate_pvd_v4.py` from `data/pvd_corpus_v3.json` | 29,169 entries / 6,642 codes / 1,029,499 bytes | `3858b1d905b0db216ef8a492a06d03b8330f961122acc6e733baa15247a750e1` | Calibrated real-corpus PVD: candidates with count<2 dropped, low-evidence singleton codes (total<50) dropped (3,043 codes), shares smoothed (K=10) and renormalized; 6,543→3,147 confident codes, 716 singleton codes kept. CC BY-SA 4.0 derived data; parent SHA `37884703...`. Not synthetic; seed PVD remains available for legacy comparison. |
| **`nepglish_norm/data/surface_lexicon_v4.json`** (committed) | `scripts/build_surface_lexicon_v4.py` | 22,057 tokens / 826,941 bytes | `31531c3b3f34a9c2e8de30863a6179e61a71dd97575d7fdba40c67b68fddae7f` | Exact-spelling layer: 18 curated overrides (`scripts/surface_overrides_v4.tsv`, MIT), 950 unique + 8 ambiguous seed variant tokens, 21,081 validated shuddha mappings from the non-holdout training split (809,592 rows). Derived statistics CC BY-SA 4.0; curated/seed entries MIT. |
| **`scripts/surface_overrides_v4.tsv`** (committed) | hand-curated standard Nepali/chat fixes | 18 rows / 1,602 bytes | `735e8c3658c83c2de7b6f8add01a6ddb091ba62588e2166526d10698d2ab568b` | MIT curated overrides (k→के, j→जे, kp→केपी, bhai→भाइ, bhane→भने, bhanne→भन्ने, chai/xai→चाहिँ, vako→भएको, thik→ठीक, thikai→ठीकै, dai→दाइ, tara→तर, xa→छ, xaina/chaina/chhaina→छैन, thyo→थियो). |
| **`scripts/wordlist_v4_candidates.txt`** + **`data/wordlist_additions_v4.tsv`** (committed) | `scripts/expand_wordlist_v4.py` | 1,211 candidates / 9,916 bytes; 1,211 rows / 70,553 bytes | candidates `d83b72229db56499f1534678b4e2ad930f98d881a5a4d0a5b833a35f13b16353`; additions `56a02243aeac9189414f0ef484e3c0cb38a6dfa08ef8365a6fc466875e5337d9` | Observed English/brand/slang tokens from the non-holdout training split (1,176 auto-rule tokens: len 4–20, count≥10, en_50k rank≤25,000, not seed variant/Nepali blocklist, shuddha not high-frequency Devanagari; 35 curated manual allowlist, including plz/artist/kitchen/skip/songs/male/female). English wordlist grows 1,313→**2,524 tokens** (`english_wordlist.txt` SHA `4a95a8ae...`); collection inherits CC-BY-SA-4.0 via FrequencyWords base, curated additions MIT. |
| **`benchmarks/v4_report.json`** + **`benchmarks/speech_v4.json`** (committed) | `scripts/benchmark_v4.py`, `scripts/eval_speech_v3.py --out benchmarks/speech_v4.json` | 289,584 bytes / 54,466 bytes | v4 `477900c2369ef7685b900faffd2052397c8da1511998740585f5935b2cfb8b43`; speech `80002fe5e510458afa00847aafcc8a0c8af7d57f3af5433877b07372806f3e5e` | v4.0 benchmark report and speech evaluation; legacy v1/v2/v3 reports remain untouched. |

Provenance embedded in each derived JSON is also stored in its own `source` /
`license` fields. Re-running the intake/pair/PVD/wordlist/training scripts on
the same raw intake (and the same committed wordlist/seed state) reproduces the
committed hashes.

## Speech intake (Phase 2, v0.3.0)

Bounded speech evaluation intake: OpenSLR **SLR143** (Nepali TTS Data, male and
female voices; 675 transcripts + 675 WAVs). The archive and WAVs stay under
`data/raw/speech/` (gitignored); only the two transcript TSVs are extracted for
text-side evaluation and the manifest is written by
`scripts/intake_speech_v3.py` (streaming download, size + SHA-256 verified).

| Path | URL | License | Bytes | Rows / inventory | SHA-256 |
|---|---|---|---:|---|---|
| `data/raw/speech/male-female-data.tgz` | https://www.openslr.org/resources/143/male-female-data.tgz | CC BY-NC-SA 4.0 (OpenSLR SLR143; evaluation-only, not for commercial redistribution) | 173,442,380 | 675 WAVs (197,169,644 bytes packed) + 2 transcript TSVs | `c915cf2ba7af8b289322d02c87294b6e60bf16ecd5eae1c3c48427b2215069b1` |
| `data/raw/speech/slr143/MaleVoice.tsv` | extracted from archive above | CC BY-NC-SA 4.0 | 25,444 | 109 transcripts | `137cfa3c11e5749137ea58fef2df7a44d998f51bdc8b34c9b8f1058891e83cd6` |
| `data/raw/speech/slr143/FemaleVoice.tsv` | extracted from archive above | CC BY-NC-SA 4.0 | 126,099 | 566 transcripts | `0555ceac5eb79aa0bae0730e0ef143ae44d799725ace58644ca71ae385f730eb` |
| `data/raw/speech/speech_manifest.json` (gitignored) | `scripts/intake_speech_v3.py` | derived metadata | — | 675 rows total | recorded in manifest |

**Why SLR143 only / bounded scope:** SLR143 provides paired transcripts + WAVs
at 173 MB (bounded). The optional SLR54/SLR43 audio shards were **not**
downloaded (SLR54 transcripts already exist in the text corpus intake above and
its held-out split is reused for text-side speech checks). The archive is
treated as untrusted data: only `MaleVoice.tsv`/`FemaleVoice.tsv` basenames are
extracted; nothing is executed.

**Audio-tool availability (checked at evaluation time):** no local ASR/TTS
runtime (`whisper`, `faster_whisper`, `piper`, `espeak-ng`) is installed in
this environment. `scripts/eval_speech_v3.py` therefore reports
`audio_checks.performed = false` with the checked tools and reasons, and
evaluates the text side (transcript cleaning stability, readiness, and a clearly
labeled deterministic synthetic-ASR-noise experiment). No audio metrics are
claimed. Install a local runtime (e.g. `faster-whisper` + `piper`) to exercise
the optional WAV round-trip in a future run.

**Speech-linked derived output:** `benchmarks/speech_v3.json` (metrics,
before/after pairs, skipped-audio report); it is regenerated by
`scripts/eval_speech_v3.py` from the fixtures + raw transcripts above.

## Local NLLB translation model (UI Output 2, v0.4.0, 2026-12-25)

The local offline Output-2 translator is built from the Hugging Face model
**`facebook/nllb-200-distilled-600M`** (URL
`https://huggingface.co/facebook/nllb-200-distilled-600M`, snapshot
`f8d333a098d19b4fd9a8b18f94170487ad3f821d`, license **CC-BY-NC-4.0**
Creative Commons Attribution-NonCommercial 4.0 International — non-commercial
use only, attribution to Meta AI / NLLB team). It is downloaded to the local HF
cache / `models/` only; **no model weights are committed** (`models/` is
gitignored) and no runtime API key/cloud call is used.

| Local path (gitignored) | Built by | Rows / size / stats | Metadata SHA-256 | License / notes |
|---|---|---|---:|---|
| `models/nllb-ne-en-pruned/` | `scripts/prune_nllb_ne_en.py` | `model.safetensors` 1,606,740,320 bytes; `tokenizer.json` 2,523,070 bytes; params 615,073,792 → **401,670,144**; vocab 256,204 → **47,804** (corpus tokens 46,051 + base chars 484 + specials 7 + closure 1,741; 110,925 of 514,098 merges); 10/10 greedy verification sentences matched unpruned model on CUDA | `prune_metadata.json` 3,689 bytes, `176d9772bda66a1ef08ee92c1476c2cd0b88c1c25024da9fcb73ad74244d14b7` | CC-BY-NC-4.0; keeps `<s>`,`<pad>`,`</s>`,`<unk>`,`<mask>`,`npi_Deva`,`eng_Latn`; weight tying preserved; corpus vocab sources Boredoom17 slice + SLR54 + `english_wordlist.txt` + Real53 + `gold_eval_v2.jsonl` |
| `models/nllb-ne-en-ft/` (default Output 2) | `scripts/train_nllb_lora.py` (data from `scripts/prepare_translation_data.py`) | merged fp16 `model.safetensors` 803,399,680 bytes; `tokenizer.json` 6,693,616 bytes; LoRA r=16/alpha=32 on q/k/v/out_proj (4,718,592 trainable / 406,388,736 total); 1,031 pairs × 4 epochs (training loss 3.0705, ~604s on RTX 5060 Laptop 8 GB); 4× domain repeat; fp16 + gradient checkpointing + max_length 128 + batch 4 × accum 4 + seed 42 | `train_metadata.json` 2,621 bytes, `7213327e80bba669c006c9b703596bf1db3652f9ef2531bc3c6a2e9d978d5fd4` | CC-BY-NC-4.0; merged fp16 + `lora_adapter/`; deterministic `do_sample=False`, `num_beams=4`, forced `eng_Latn` (id 47801) |
| `data/raw/translation/opus100_en-ne_{validation,test,train}.parquet` (gitignored) | `scripts/prepare_translation_data.py` (bounded download) | validation 100,742 bytes (2,000 rows), test 93,474 bytes (2,000 rows), train 23,913,307 bytes (406,381 rows); SHA-256 `4c8cd81e...`, `2d296935...`, `03d977b0...` | manifest `data/raw/translation/opus100_intake_manifest.json` | `Helsinki-NLP/opus-100` config `en-ne`, revision `805090dc28bf78897da9641cdf08b61287580df9`, URL `https://huggingface.co/datasets/Helsinki-NLP/opus-100`; **dataset card license lists `unknown`** (OPUS-derived; used locally for non-commercial research; raw files not redistributed) |
| `data/translation_domain_pairs.tsv` (committed) | hand-curated banking/chat/shop-ledger + domain pairs | 180 rows / 14,267 bytes; SHA-256 `a0dd58c0a5abb70831950d2c93458fc4eea353b564d8e7d6269a73f97c5effc5` | — | MIT/CC0 authored for this project; includes the two UI reference patterns |
| `data/derived/translation_train.tsv` + manifest (gitignored) | `scripts/prepare_translation_data.py` | 5,530 pairs / 615,824 bytes: domain_curated 177, opus_validation 1,478, opus_test 1,131, opus_train_sample 2,744; 4 exact Real53/gold overlaps dropped; SHA-256 `5cc3dce7...` | manifest SHA-256 `19997636...` | Real53 and `gold_eval_v2.jsonl` held out from training |

Local NLLB reference outputs (deterministic, `models/nllb-ne-en-ft/`):
`भाइ के भने चाहिँ? मेरो account को balance कति छ. पानी को bottle` →
`What did brother say? What is my account balance? A bottle of water.`;
`मेरो account को पैसा कहाँ गयो , मैले transaction गरेको थिएँ उसको खाता मा नि आएको छैन मेरो बाट गइसक्यो` →
`Where did my account money go? I had made a transaction. It has not arrived in his account. It has gone from my side.`
If `models/nllb-ne-en-ft/` weights are absent, Output 2 falls back to the
deterministic MIT `nepglish_norm/to_english.py` gloss mapper with the badge
`Deterministic gloss mode — local NLLB model not available`.

