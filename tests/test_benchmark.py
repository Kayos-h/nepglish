"""Benchmark tests for nepglish_norm.normalize."""

from __future__ import annotations

import time
from typing import Any

from nepglish_norm.normalize import normalize
from tests.helpers import BENCHMARK_1000, MIXED_SENTENCES_50


def test_benchmark_fixture_is_1000_sentences_separate_from_a5_set() -> None:
    assert len(BENCHMARK_1000) == 1000
    assert len(set(BENCHMARK_1000)) > 900
    assert len(set(BENCHMARK_1000) & set(MIXED_SENTENCES_50)) == 0


def test_benchmark_mean_under_2ms_per_100_chars() -> None:
    for sentence in BENCHMARK_1000[:50]:
        normalize(sentence)
    per_100_ms: list[float] = []
    for sentence in BENCHMARK_1000:
        start = time.perf_counter()
        normalize(sentence)
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        per_100_ms.append(elapsed_ms * 100.0 / max(len(sentence), 1))
    mean = sum(per_100_ms) / len(per_100_ms)
    assert mean < 2.0, f"mean {mean:.3f} ms per 100 chars (limit 2.0)"


def test_benchmark_batch_runs_with_pytest_benchmark(benchmark: Any) -> None:
    results = benchmark.pedantic(
        lambda: [normalize(sentence) for sentence in BENCHMARK_1000],
        rounds=1,
        iterations=1,
    )
    assert len(results) == 1000
