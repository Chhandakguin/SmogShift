"""Isolated tests for B09 pollution uncertainty stress benchmark."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "b09_stress_tests", REPO_ROOT / "benchmarks" / "b09_stress_tests.py"
)
stress = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(stress)


def test_predeclared_protocol_constants():
    assert stress.PREDECLARED_SEEDS == (42, 101, 202)
    assert stress.PREDECLARED_CASES == ("early", "late", "spike", "persistent")
    assert stress.EXPOSURE_UNIT == "tenths_ug_m3_minutes"
    assert stress.EXPOSURE_UG_H_M3_DIVISOR == 600
    assert not hasattr(stress, "SHELTERED_ATTENUATION_NUM")
    assert not hasattr(stress, "SHELTERED_ATTENUATION_DEN")


@pytest.mark.parametrize("case_name", stress.PREDECLARED_CASES)
@pytest.mark.parametrize("small", [True, False])
def test_stress_fixtures_validate_and_preserve_identical_regional_zone_semantics(
    case_name, small
):
    from smogshift.core.inputs import OptimizationInput

    data = stress.build_stress_fixture(case_name, seed=42, small=small)
    parsed = OptimizationInput.model_validate(data)
    assert len(parsed.scenarios) == 2
    assert sum(1 for s in parsed.scenarios if s.is_base) == 1
    assert all(not s.scenario_name.startswith("HOLDOUT_") for s in parsed.scenarios)

    base, adverse = parsed.scenarios
    assert base.scenario_name == "S01_base"
    assert adverse.scenario_name == stress.CASE_SCENARIO_NAMES[case_name]
    assert base.pm25_tenths_ug_m3 != adverse.pm25_tenths_ug_m3
    # Preserve V5.0 / synthetic.py semantics: identical regional concentrations across zones.
    for scenario in parsed.scenarios:
        assert (
            scenario.pm25_tenths_ug_m3["construction_station"]
            == scenario.pm25_tenths_ug_m3["construction_field"]
        )


def test_bpr_and_wpr_are_reported_distinctly():
    # Uncapped actual pay exceeds baseline (WPR > 1.0) while D106 capped BPR stays <= 1.0.
    m = stress.compute_bpr_wpr(
        capped_pay_paise=90000,
        actual_pay_paise=115000,
        baseline_pay_paise=100000,
    )
    assert m["bpr"] == pytest.approx(0.9)
    assert m["bpr_pct"] == pytest.approx(90.0)
    assert m["wpr"] == pytest.approx(1.15)
    assert m["wpr_pct"] == pytest.approx(115.0)
    assert m["income_loss_paise"] == 10000
    assert m["bpr_wpr_gap_paise"] == 25000


def test_exposure_unit_conversion():
    # 100 ug/m^3 (= 1000 tenths) for 60 min (two 30-min slots) = 60000 scaled = 100.0 ug*h/m^3.
    assert stress.scaled_to_ug_h_m3(60000) == pytest.approx(100.0)
    assert stress.scaled_to_ug_h_m3(0) == 0.0
    assert stress.scaled_to_ug_h_m3(None) is None


def test_compare_b2_b3_preserves_positive_null_negative_and_incomplete_outcomes():
    det = {
        "validation_status": "VALID",
        "exposure_base_scaled": 100000,
        "exposure_worst_scaled": 150000,
        "bpr_pct": 100.0,
        "wpr_pct": 105.0,
        "runtime_seconds": 1.0,
    }
    rob_better = {**det, "exposure_base_scaled": 105000, "exposure_worst_scaled": 135000, "runtime_seconds": 2.0}
    rob_null = {**det, "exposure_base_scaled": 100000, "exposure_worst_scaled": 150000, "runtime_seconds": 1.5}
    rob_worse = {**det, "exposure_base_scaled": 102000, "exposure_worst_scaled": 165000, "runtime_seconds": 2.5}
    rob_failed = {"validation_status": "NO_CANDIDATE", "runtime_seconds": 5.0}

    pos = stress.compare_b2_b3(det, rob_better)
    assert pos["outcome_classification"] == "robust_improved"
    assert pos["RP_pct"] == pytest.approx(5.0)
    assert pos["WI_pct"] == pytest.approx(10.0)

    nul = stress.compare_b2_b3(det, rob_null)
    assert nul["outcome_classification"] == "null_equivalent"
    assert nul["WI_pct"] == pytest.approx(0.0)

    neg = stress.compare_b2_b3(det, rob_worse)
    assert neg["outcome_classification"] == "negative_robust_worse"
    assert neg["WI_pct"] == pytest.approx(-10.0)

    inc = stress.compare_b2_b3(det, rob_failed)
    assert inc["outcome_classification"] == "incomplete_comparison"
    assert inc["WI_pct"] is None

    summary = stress.summarize_suite(
        [
            {"stress_case": "early", "comparison": pos},
            {"stress_case": "late", "comparison": nul},
            {"stress_case": "spike", "comparison": neg},
            {"stress_case": "persistent", "comparison": inc},
        ]
    )
    assert summary["total_runs"] == 4
    assert summary["cherry_picking_prohibited"] is True
    assert summary["outcome_counts"] == {
        "robust_improved": 1,
        "null_equivalent": 1,
        "negative_robust_worse": 1,
        "incomplete_comparison": 1,
        "no_target_discovered": 0,
    }


def test_small_stress_case_end_to_end_preserves_comparators_and_reproducibility():
    r1 = stress.run_stress_case("late", seed=42, small=True)
    r2 = stress.run_stress_case("late", seed=42, small=True)
    assert r1["fixture_sha256"] == r2["fixture_sha256"]
    assert r1["matched_target"] == r2["matched_target"]
    assert set(r1["comparators"]) == {
        "B0_original_diagnostic",
        "B1_greedy",
        "B2_deterministic",
        "B3_robust",
    }
    for entry in r1["comparators"].values():
        assert "runtime_seconds" in entry and entry["runtime_seconds"] >= 0.0
        assert "validation_status" in entry
        if entry["validation_status"] == "VALID":
            assert entry["exposure_unit"] == "tenths_ug_m3_minutes"
            assert entry["exposure_ug_h_m3_divisor"] == 600
            assert entry["exposure_worst_scaled"] is not None
            assert entry["exposure_worst_ug_h_m3"] == pytest.approx(
                entry["exposure_worst_scaled"] / 600.0, abs=1e-4
            )
            assert entry["bpr"] is not None
            assert entry["wpr"] is not None
            assert entry["bpr"] <= entry["wpr"] + 1e-9
    assert r1["comparison"]["outcome_classification"] in {
        "robust_improved",
        "null_equivalent",
        "negative_robust_worse",
        "incomplete_comparison",
        "no_target_discovered",
    }
