"""Wave 2 targeted tests for reproducible 6-industry synthetic fixtures."""

import pytest

from smogshift.fixtures.synthetic import APPROVED_INDUSTRIES, BENCHMARK_SIZES, generate_industry_fixture, generate_synthetic_holdouts


def test_all_six_industries_reproducible() -> None:
    """Verify all 6 approved industries generate deterministic seeded fixtures."""
    assert len(APPROVED_INDUSTRIES) == 6
    for industry in APPROVED_INDUSTRIES:
        f1 = generate_industry_fixture(industry, seed=42)
        f2 = generate_industry_fixture(industry, seed=42)
        assert f1 == f2
        assert (len(f1["workers"]), len(f1["tasks"])) == BENCHMARK_SIZES[industry]
        assert f1["slot_count"] == 18
        small = generate_industry_fixture(industry, small=True)
        assert (len(small["workers"]), len(small["tasks"]), small["slot_count"]) == (4, 3, 8)


def test_rejects_unsupported_industry() -> None:
    """Verify unsupported industry raises ValueError."""
    with pytest.raises(ValueError, match="Unsupported industry"):
        generate_industry_fixture("Mining", seed=42)


def test_exact_approved_sector_sizes():
    assert BENCHMARK_SIZES == {
        "Construction": (20, 15), "Agriculture": (12, 10), "Delivery": (10, 12),
        "Municipal services": (15, 12), "Security": (8, 8), "Industrial operations": (15, 15),
    }

def test_holdout_shapes_are_seeded_and_separate():
    fixture = generate_industry_fixture("Construction")
    rows = generate_synthetic_holdouts("Construction", seed=19)
    assert rows == generate_synthetic_holdouts("Construction", seed=19)
    assert rows != generate_synthetic_holdouts("Construction", seed=20)
    assert {s["scenario_name"] for s in rows} == {
        "HOLDOUT_double_peak", "HOLDOUT_afternoon_deterioration", "HOLDOUT_rapid_improvement",
    }
    for row in rows:
        assert row["calibration_status"] == "illustrative"
        assert all(len(values) == 18 for values in row["pm25_tenths_ug_m3"].values())
    assert all(not s["scenario_name"].startswith("HOLDOUT_") for s in fixture["scenarios"])
