# data/raw — local real-corpus intake (not committed)

No real corpus is shipped in this repository. v1/v2's shipped
`nepglish_norm/data/seed_pvd.json` stays explicitly **SYNTHETIC**.

Place local corpus files here (they are git-ignored except this README) and
build a provenance-logged PVD with:

```bash
python scripts/build_pvd_from_corpus.py data/raw/my_corpus.jsonl \
    --out data/derived/pvd_from_corpus.json \
    --source "exact dataset name, version and subset description" \
    --license "exact license identifier and attribution"
```

Supported inputs (UTF-8):

- `.jsonl`: one object per line with `romanized` and `devanagari` strings;
  optional positive integer `count` (default 1) and optional `source` /
  `license` strings (recorded per input).
- `.tsv` / `.txt`: `romanized<TAB>devanagari[<TAB>count]`; blank lines and
  `#` comments ignored.

The script records each input's SHA-256, format, row/observation counts,
observed source/license strings, and the supplied `--source`/`--license` in the
output PVD metadata. Never label a fixture or synthetic file as real corpus
data; `tests/fixtures/sample_corpus.jsonl` is a clearly labeled test fixture
(`TEST FIXTURE (SYNTHETIC — NOT A REAL CORPUS)`), used only to test the
ingestion script.

After building a corpus PVD, compare it side-by-side with the synthetic seed
(`python scripts/benchmark_v2.py`) before switching any application default.
