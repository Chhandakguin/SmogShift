"""B09 preparation tests: benchmark wiring only, small Tier-A fixture."""
import importlib.util
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "b09_construction", Path(__file__).resolve().parents[2] / "benchmarks" / "b09_construction.py")
b09 = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(b09)


def test_reproducible_fixture_hash():
    a = b09.run_benchmark(seed=42, small=True)
    b = b09.run_benchmark(seed=42, small=True)
    assert a["fixture_sha256"] == b["fixture_sha256"]
    assert a["matched_target"] == b["matched_target"]


def test_all_comparators_report_actual_status():
    r = b09.run_benchmark(seed=42, small=True)
    assert set(r["comparators"]) == {"B0_original_diagnostic", "B1_greedy", "B2_deterministic", "B3_robust"}
    for entry in r["comparators"].values():
        assert "runtime_seconds" in entry and "validation_status" in entry
        if entry["validation_status"] == "VALID":
            assert entry["exposure_worst_scaled"] is not None
            assert entry["productive_minutes"] >= 0
            assert entry["wage_preservation_ratio"] is not None
