"""Wave 2 targeted tests for reproducible 6-industry synthetic fixtures."""

import pytest

from smogshift.fixtures.synthetic import APPROVED_INDUSTRIES, BENCHMARK_SIZES, generate_industry_fixture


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
