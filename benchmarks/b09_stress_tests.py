"""Isolated B09 stress benchmark: predeclared seeds and pollution uncertainty cases.

Extends the B09 Construction benchmark (Track A, docs/BENCHMARKS.md) without
modifying solver mathematics or existing benchmark files. Evaluates four
pollution uncertainty regimes -- early, late, spike, and persistent -- across
predeclared seeds, comparing:
  - B0_original_diagnostic: baseline schedule reconstructed & validated
  - B1_greedy: compliant greedy heuristic at the matched target
  - B2_deterministic: CP-SAT optimizing base forecast only at the matched target
  - B3_robust: CP-SAT minimizing worst-case exposure at the matched target

Units and financial metrics (AGENTS.md Rule 23, D106):
  - PM2.5 concentrations are stored as integer tenths of ug/m^3.
  - Preserves V5.0 / synthetic.py zone-concentration semantics: identical
    regional PM2.5 trajectories are applied across zones without inventing
    unsupported sheltering attenuation factors.
  - Each 30-minute slot contributes `pm25_tenths_ug_m3 * 30` scaled exposure
    units (`tenths_ug_m3_minutes`). Divide by `600` (10 tenths * 60 min/h) to
    convert to physical `ug*h/m^3`.
  - BPR (D106 capped baseline preservation ratio) =
      sum_i min(actual_pay_i, baseline_pay_i) / sum_i baseline_pay_i
  - WPR (uncapped wage preservation ratio) =
      sum_i actual_pay_i / sum_i baseline_pay_i
    WPR can exceed 1.0 when uncapped pay exceeds individual baselines and must
    never be conflated with D106 BPR.

All outcomes -- including positive, null (WI == 0), negative (WI < 0),
infeasible, timeout/UNKNOWN, and invalid runs -- are persisted and reported
verbatim with zero cherry-picking. Synthetic seeded fixtures only; not field
validation (docs/BENCHMARKS.md limitations).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import sys
import time
from pathlib import Path
from typing import Any

# Frozen protocol constants (docs/BENCHMARKS.md: Frozen Protocol)
PROTOCOL_VERSION = "b09-stress-v1"
PREDECLARED_SEEDS: tuple[int, ...] = (42, 101, 202)
PREDECLARED_CASES: tuple[str, ...] = ("early", "late", "spike", "persistent")

# Physical exposure unit conversion:
#   scaled_exposure = pm25_tenths_ug_m3 * slot_minutes  (tenths of ug/m^3 * min)
#   ug_h_m3         = scaled_exposure / 600.0           (10 tenths/ug * 60 min/h)
EXPOSURE_UNIT = "tenths_ug_m3_minutes"
EXPOSURE_UG_H_M3_DIVISOR = 600

# Hourly regional PM2.5 profiles (integer ug/m^3) for 9-hour shift (08:00-17:00;
# 18 half-hour slots; sliced to 8 slots / 08:00-12:00 when small=True).
# Base profile mirrors V5.0 Section 44 midday-trough structure.
BASE_REGIONAL_HOURLY_UG_M3: tuple[int, ...] = (210, 190, 150, 110, 90, 85, 110, 150, 190)

CASE_SCENARIO_NAMES: dict[str, str] = {
    "early": "S02_early",
    "late": "S03_late",
    "spike": "S04_spike",
    "persistent": "S05_persistent",
}

# Hourly regional PM2.5 (integer ug/m^3) for non-spike adverse regimes.
ADVERSE_REGIONAL_HOURLY_UG_M3: dict[str, tuple[int, ...]] = {
    # Earlier, sharper morning surge peaking at shift start (08:00-10:00).
    "early": (280, 240, 175, 115, 90, 85, 105, 140, 175),
    # Delayed peak shifting into the base midday/late-morning trough.
    "late": (130, 155, 225, 250, 210, 140, 105, 130, 165),
    # Sustained elevated pollution with no midday relief across the horizon.
    "persistent": (220, 215, 210, 210, 205, 205, 210, 215, 220),
}

# Acute temporary spike magnitude (+180 ug/m^3 = +1800 tenths) injected into
# two consecutive 30-minute slots centered on the base trough window.
SPIKE_DELTA_TENTHS_UG_M3 = 1800
SPIKE_DURATION_SLOTS = 2


def scaled_to_ug_h_m3(scaled: int | None) -> float | None:
    """Convert scaled exposure (tenths ug/m^3 * min) to physical ug*h/m^3."""
    if scaled is None:
        return None
    return round(scaled / EXPOSURE_UG_H_M3_DIVISOR, 4)


def _hourly_to_slot_tenths(hourly_ug_m3: tuple[int, ...], slot_count: int) -> list[int]:
    """Expand hourly ug/m^3 to 30-minute slot integer tenths of ug/m^3."""
    return [10 * hourly_ug_m3[slot // 2] for slot in range(slot_count)]


def _zone_trajectories(
    zones: list[dict[str, Any]],
    regional_tenths: list[int],
) -> dict[str, list[int]]:
    """Apply identical regional slot PM2.5 (tenths ug/m^3) to all zones.

    Preserves V5.0 / synthetic.py zone-concentration semantics without
    introducing unsupported zone attenuation assumptions.
    """
    return {zone["zone_id"]: list(regional_tenths) for zone in zones}


def build_uncertainty_scenarios(
    case_name: str,
    zones: list[dict[str, Any]],
    slot_count: int,
) -> list[dict[str, Any]]:
    """Build [S01_base, adverse] optimization scenarios for a predeclared stress case.

    No scenario name begins with `HOLDOUT_` (reserved for separate replay).
    Every scenario covers all zones with exact `slot_count` non-negative integer
    tenths of ug/m^3 using identical regional concentrations across zones.
    """
    if case_name not in CASE_SCENARIO_NAMES:
        raise ValueError(
            f"Unknown stress case {case_name!r}; expected one of {PREDECLARED_CASES}"
        )
    if slot_count < 1 or slot_count > len(BASE_REGIONAL_HOURLY_UG_M3) * 2:
        raise ValueError(f"Unsupported slot_count={slot_count}")

    base_regional = _hourly_to_slot_tenths(BASE_REGIONAL_HOURLY_UG_M3, slot_count)
    if case_name == "spike":
        adverse_regional = list(base_regional)
        spike_start = slot_count // 2
        spike_end = min(slot_count, spike_start + SPIKE_DURATION_SLOTS)
        for t in range(spike_start, spike_end):
            adverse_regional[t] += SPIKE_DELTA_TENTHS_UG_M3
        adverse_ref = (
            f"b09-stress-v1:spike:+{SPIKE_DELTA_TENTHS_UG_M3}tenths@"
            f"slots[{spike_start}:{spike_end}]; same regional profile across zones"
        )
    else:
        adverse_regional = _hourly_to_slot_tenths(
            ADVERSE_REGIONAL_HOURLY_UG_M3[case_name], slot_count
        )
        adverse_ref = (
            f"b09-stress-v1:{case_name}; same regional profile across zones"
        )

    return [
        {
            "scenario_name": "S01_base",
            "is_base": True,
            "calibration_status": "illustrative",
            "source_reference": "b09-stress-v1:base; same regional profile across zones",
            "pm25_tenths_ug_m3": _zone_trajectories(zones, base_regional),
        },
        {
            "scenario_name": CASE_SCENARIO_NAMES[case_name],
            "is_base": False,
            "calibration_status": "illustrative",
            "source_reference": adverse_ref,
            "pm25_tenths_ug_m3": _zone_trajectories(zones, adverse_regional),
        },
    ]


def compute_bpr_wpr(
    capped_pay_paise: int,
    actual_pay_paise: int,
    baseline_pay_paise: int,
) -> dict[str, Any]:
    """Compute distinct D106 BPR (capped) and WPR (uncapped) earnings metrics.

    Units: monetary amounts in integer paise; ratios unitless in [0, inf);
    percentages in [0, inf).
    """
    bpr = (capped_pay_paise / baseline_pay_paise) if baseline_pay_paise > 0 else None
    wpr = (actual_pay_paise / baseline_pay_paise) if baseline_pay_paise > 0 else None
    return {
        "baseline_pay_paise": baseline_pay_paise,
        "capped_pay_paise": capped_pay_paise,
        "actual_pay_paise": actual_pay_paise,
        "income_loss_paise": baseline_pay_paise - capped_pay_paise,
        "bpr_wpr_gap_paise": actual_pay_paise - capped_pay_paise,
        "bpr": round(bpr, 6) if bpr is not None else None,
        "bpr_pct": round(100.0 * bpr, 4) if bpr is not None else None,
        "wpr": round(wpr, 6) if wpr is not None else None,
        "wpr_pct": round(100.0 * wpr, 4) if wpr is not None else None,
    }


def metrics_for_candidate(
    candidate: Any,
    data: dict[str, Any],
    base_name: str,
) -> dict[str, Any]:
    """Extract exposure (scaled + ug*h/m^3), BPR/WPR, and work metrics."""
    productive_minutes = (
        sum(1 for s in candidate.slots if s.state == "on_task") * data["slot_minutes"]
    )
    baseline_total = sum(w["baseline_pay_paise"] or 0 for w in data["workers"])
    capped_total = sum(candidate.capped_pay_paise.values())
    actual_total = sum(candidate.actual_pay_paise.values())

    # candidate.exposure_scaled is worker_id -> scenario_name -> scaled int.
    exposure_scaled: dict[str, int] = {}
    for per_scenario in candidate.exposure_scaled.values():
        for sc_name, val in per_scenario.items():
            exposure_scaled[sc_name] = exposure_scaled.get(sc_name, 0) + val

    exposure_base_scaled = exposure_scaled.get(base_name)
    exposure_worst_scaled = max(exposure_scaled.values()) if exposure_scaled else None
    exposure_ug_h_m3_by_scenario = {
        sc: scaled_to_ug_h_m3(val) for sc, val in sorted(exposure_scaled.items())
    }

    result: dict[str, Any] = {
        "exposure_unit": EXPOSURE_UNIT,
        "exposure_ug_h_m3_divisor": EXPOSURE_UG_H_M3_DIVISOR,
        "exposure_scaled_by_scenario": dict(sorted(exposure_scaled.items())),
        "exposure_ug_h_m3_by_scenario": exposure_ug_h_m3_by_scenario,
        "exposure_base_scaled": exposure_base_scaled,
        "exposure_base_ug_h_m3": scaled_to_ug_h_m3(exposure_base_scaled),
        "exposure_worst_scaled": exposure_worst_scaled,
        "exposure_worst_ug_h_m3": scaled_to_ug_h_m3(exposure_worst_scaled),
        "productive_minutes": productive_minutes,
        "selected_tasks": list(candidate.selected_tasks),
        "metrics": dict(candidate.metrics),
    }
    result.update(compute_bpr_wpr(capped_total, actual_total, baseline_total))
    return result


def compare_b2_b3(
    b2_entry: dict[str, Any],
    b3_entry: dict[str, Any],
) -> dict[str, Any]:
    """Compare B2 deterministic vs. B3 robust at the matched attainable target.

    Implements Price of Robustness (docs/BENCHMARKS.md):
      RP_pct = 100 * (E_rob_base - E_det_base) / E_det_base
      WI_pct = 100 * (E_det_worst - E_rob_worst) / E_det_worst

    Preserves all outcomes verbatim:
      - `robust_improved`:       E_rob_worst < E_det_worst (WI_pct > 0)
      - `null_equivalent`:       E_rob_worst == E_det_worst (WI_pct == 0)
      - `negative_robust_worse`: E_rob_worst > E_det_worst (WI_pct < 0)
      - `incomplete_comparison`: either B2 or B3 failed validation or returned
                                 no candidate.
    """
    b2_valid = b2_entry.get("validation_status") == "VALID"
    b3_valid = b3_entry.get("validation_status") == "VALID"
    b2_rt = b2_entry.get("runtime_seconds")
    b3_rt = b3_entry.get("runtime_seconds")
    runtime_ratio = (
        round(b3_rt / b2_rt, 4)
        if isinstance(b2_rt, (int, float)) and isinstance(b3_rt, (int, float)) and b2_rt > 0
        else None
    )

    if not (b2_valid and b3_valid):
        return {
            "outcome_classification": "incomplete_comparison",
            "b2_validation_status": b2_entry.get("validation_status"),
            "b3_validation_status": b3_entry.get("validation_status"),
            "RP_pct": None,
            "WI_pct": None,
            "base_exposure_delta_scaled": None,
            "base_exposure_delta_ug_h_m3": None,
            "worst_exposure_delta_scaled": None,
            "worst_exposure_delta_ug_h_m3": None,
            "bpr_delta_pct": None,
            "wpr_delta_pct": None,
            "runtime_ratio_b3_over_b2": runtime_ratio,
        }

    e_det_base = b2_entry["exposure_base_scaled"]
    e_rob_base = b3_entry["exposure_base_scaled"]
    e_det_worst = b2_entry["exposure_worst_scaled"]
    e_rob_worst = b3_entry["exposure_worst_scaled"]

    base_delta = e_rob_base - e_det_base
    worst_delta = e_rob_worst - e_det_worst  # negative = robust reduced worst-case
    rp_pct = round(100.0 * base_delta / e_det_base, 4) if e_det_base else None
    wi_pct = round(100.0 * (e_det_worst - e_rob_worst) / e_det_worst, 4) if e_det_worst else None

    if e_rob_worst < e_det_worst:
        classification = "robust_improved"
    elif e_rob_worst == e_det_worst:
        classification = "null_equivalent"
    else:
        classification = "negative_robust_worse"

    b2_bpr, b3_bpr = b2_entry.get("bpr_pct"), b3_entry.get("bpr_pct")
    b2_wpr, b3_wpr = b2_entry.get("wpr_pct"), b3_entry.get("wpr_pct")
    return {
        "outcome_classification": classification,
        "b2_validation_status": b2_entry.get("validation_status"),
        "b3_validation_status": b3_entry.get("validation_status"),
        "RP_pct": rp_pct,
        "WI_pct": wi_pct,
        "base_exposure_delta_scaled": base_delta,
        "base_exposure_delta_ug_h_m3": scaled_to_ug_h_m3(base_delta),
        "worst_exposure_delta_scaled": worst_delta,
        "worst_exposure_delta_ug_h_m3": scaled_to_ug_h_m3(worst_delta),
        "bpr_delta_pct": (
            round(b3_bpr - b2_bpr, 4)
            if b2_bpr is not None and b3_bpr is not None
            else None
        ),
        "wpr_delta_pct": (
            round(b3_wpr - b2_wpr, 4)
            if b2_wpr is not None and b3_wpr is not None
            else None
        ),
        "runtime_ratio_b3_over_b2": runtime_ratio,
    }


def summarize_suite(runs: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate outcome counts across all runs with zero cherry-picking."""
    buckets = (
        "robust_improved",
        "null_equivalent",
        "negative_robust_worse",
        "incomplete_comparison",
        "no_target_discovered",
    )
    overall = {k: 0 for k in buckets}
    by_case: dict[str, dict[str, int]] = {}
    for run in runs:
        case = run["stress_case"]
        by_case.setdefault(case, {k: 0 for k in buckets})
        cls = run["comparison"]["outcome_classification"]
        overall[cls] = overall.get(cls, 0) + 1
        by_case[case][cls] = by_case[case].get(cls, 0) + 1
    return {
        "total_runs": len(runs),
        "cherry_picking_prohibited": True,
        "outcome_counts": overall,
        "outcome_counts_by_case": by_case,
    }


def _load_runtime():
    """Import solver runtime and existing B09 policy helpers without altering them."""
    repo_root = Path(__file__).resolve().parents[1]
    backend_src = str(repo_root / "backend" / "src")
    bench_dir = str(Path(__file__).resolve().parent)
    if backend_src not in sys.path:
        sys.path.insert(0, backend_src)
    if bench_dir not in sys.path:
        sys.path.insert(0, bench_dir)

    import b09_construction
    from smogshift.fixtures.synthetic import generate_industry_fixture
    from smogshift.solver.contracts import Candidate, Slot
    from smogshift.solver.cpsat_model import discover_targets, solve_target
    from smogshift.solver.greedy import greedy
    from smogshift.solver.validator import candidate_from_slots, validate_candidate

    return {
        "build_request": b09_construction.build_request,
        "generate_industry_fixture": generate_industry_fixture,
        "Candidate": Candidate,
        "Slot": Slot,
        "discover_targets": discover_targets,
        "solve_target": solve_target,
        "greedy": greedy,
        "candidate_from_slots": candidate_from_slots,
        "validate_candidate": validate_candidate,
    }


def build_stress_fixture(
    case_name: str,
    seed: int = 42,
    *,
    small: bool = False,
) -> dict[str, Any]:
    """Construct a seeded Construction fixture for a named pollution uncertainty case."""
    rt = _load_runtime()
    data = rt["generate_industry_fixture"]("Construction", seed=seed, small=small)
    data["organization_id"] = "delhi_ncr_construction_org"  # synthetic label only
    data["scenario_set_version"] = f"{PROTOCOL_VERSION}:{case_name}"
    data["scenarios"] = build_uncertainty_scenarios(
        case_name=case_name,
        zones=data["zones"],
        slot_count=data["slot_count"],
    )
    return data


def run_stress_case(
    case_name: str,
    seed: int = 42,
    *,
    small: bool = False,
) -> dict[str, Any]:
    """Execute one (seed, uncertainty_case) Track A stress comparison."""
    rt = _load_runtime()
    data = build_stress_fixture(case_name, seed=seed, small=small)
    base_name = next(s["scenario_name"] for s in data["scenarios"] if s["is_base"])
    fixture_sha256 = hashlib.sha256(
        json.dumps(data, sort_keys=True).encode("utf-8")
    ).hexdigest()

    run: dict[str, Any] = {
        "protocol_version": PROTOCOL_VERSION,
        "industry": "Construction",
        "region_label": "Delhi NCR (synthetic)",
        "stress_case": case_name,
        "seed": seed,
        "small": small,
        "slot_count": data["slot_count"],
        "slot_minutes": data["slot_minutes"],
        "workers": len(data["workers"]),
        "tasks": len(data["tasks"]),
        "scenarios": [s["scenario_name"] for s in data["scenarios"]],
        "fixture_sha256": fixture_sha256,
        "exposure_unit": EXPOSURE_UNIT,
        "exposure_ug_h_m3_divisor": EXPOSURE_UG_H_M3_DIVISOR,
        "comparators": {},
    }

    robust_req = rt["build_request"](data, "robust", seed)
    t0 = time.monotonic()
    targets, discovery_stages = rt["discover_targets"](robust_req)
    run["discovery_seconds"] = round(time.monotonic() - t0, 3)
    run["discovery_stage_statuses"] = [s.status for s in discovery_stages]
    run["discovered_target_count"] = len(targets)

    if not targets:
        run["matched_target"] = None
        run["comparison"] = {
            "outcome_classification": "no_target_discovered",
            "b2_validation_status": None,
            "b3_validation_status": None,
            "RP_pct": None,
            "WI_pct": None,
            "base_exposure_delta_scaled": None,
            "base_exposure_delta_ug_h_m3": None,
            "worst_exposure_delta_scaled": None,
            "worst_exposure_delta_ug_h_m3": None,
            "bpr_delta_pct": None,
            "wpr_delta_pct": None,
            "runtime_ratio_b3_over_b2": None,
        }
        return run

    # Any target discovered on robust_req is attainable on deterministic_req
    # under identical constraints and scenario_eligibility masks (Track A).
    target = targets[0]
    run["matched_target"] = target.model_dump()

    # B0 original schedule: diagnostic only (may be invalid under current eligibility).
    Slot = rt["Slot"]
    rows = []
    placed = {
        (a["worker_id"], t): a["task_id"]
        for a in data["baseline_assignments"]
        for t in range(a["start_slot"], a["end_slot"])
    }
    home = {w["worker_id"]: w["home_zone_id"] for w in data["workers"]}
    for w in data["workers"]:
        for t in range(data["slot_count"]):
            task_id = placed.get((w["worker_id"], t))
            rows.append(
                Slot(
                    worker_id=w["worker_id"],
                    slot=t,
                    state="on_task" if task_id else "break",
                    zone_id=home[w["worker_id"]],
                    task_id=task_id,
                )
            )
    t0 = time.monotonic()
    cand0, errors0 = rt["candidate_from_slots"](robust_req, target, tuple(rows))
    entry0: dict[str, Any] = {
        "runtime_seconds": round(time.monotonic() - t0, 3),
        "validation_status": "NOT_CONSTRUCTED",
        "validation_errors": list(errors0),
    }
    if cand0 is not None:
        v0 = rt["validate_candidate"](robust_req, cand0, expected_target=target)
        entry0.update(
            validation_status="VALID" if v0.is_valid else "INVALID",
            violations=list(v0.violations),
            **metrics_for_candidate(cand0, data, base_name),
        )
    run["comparators"]["B0_original_diagnostic"] = entry0

    # B1 greedy heuristic under robust_req at the matched target.
    t0 = time.monotonic()
    g = rt["greedy"](robust_req, target)
    entry1: dict[str, Any] = {
        "runtime_seconds": round(time.monotonic() - t0, 3),
        "status": g.status,
        "detail": g.detail,
        "validation_status": "NOT_VALIDATED",
    }
    if g.candidate is not None:
        c1 = rt["Candidate"].model_validate_json(g.candidate.candidate_json)
        v1 = rt["validate_candidate"](robust_req, c1, expected_target=target)
        entry1.update(
            validation_status="VALID" if v1.is_valid else "INVALID",
            violations=list(v1.violations),
            **metrics_for_candidate(c1, data, base_name),
        )
    run["comparators"]["B1_greedy"] = entry1

    # B2 deterministic and B3 robust CP-SAT at the exact same matched target.
    for name, mode in (("B2_deterministic", "deterministic"), ("B3_robust", "robust")):
        req = robust_req if mode == "robust" else rt["build_request"](data, mode, seed)
        t0 = time.monotonic()
        cand, stages = rt["solve_target"](req, target)
        entry: dict[str, Any] = {
            "runtime_seconds": round(time.monotonic() - t0, 3),
            "stage_statuses": [s.status for s in stages],
            "validation_status": "NO_CANDIDATE",
        }
        if cand is not None:
            v = rt["validate_candidate"](req, cand, expected_target=target)
            entry.update(
                validation_status="VALID" if v.is_valid else "INVALID",
                violations=list(v.violations),
                **metrics_for_candidate(cand, data, base_name),
            )
        run["comparators"][name] = entry

    run["comparison"] = compare_b2_b3(
        run["comparators"]["B2_deterministic"],
        run["comparators"]["B3_robust"],
    )
    return run


def run_stress_suite(
    seeds: tuple[int, ...] = PREDECLARED_SEEDS,
    cases: tuple[str, ...] = PREDECLARED_CASES,
    *,
    small: bool = False,
) -> dict[str, Any]:
    """Run the full (seeds x uncertainty cases) B09 stress suite without filtering."""
    t_suite = time.monotonic()
    runs = [
        run_stress_case(case_name, seed=seed, small=small)
        for seed in seeds
        for case_name in cases
    ]
    return {
        "benchmark": "B09-stress-tests",
        "protocol_version": PROTOCOL_VERSION,
        "predeclared_protocol": (
            tuple(seeds) == PREDECLARED_SEEDS and tuple(cases) == PREDECLARED_CASES
        ),
        "predeclared_seeds": list(PREDECLARED_SEEDS),
        "executed_seeds": list(seeds),
        "predeclared_cases": list(PREDECLARED_CASES),
        "executed_cases": list(cases),
        "small": small,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "suite_runtime_seconds": round(time.monotonic() - t_suite, 3),
        "metric_definitions": {
            "exposure_unit": EXPOSURE_UNIT,
            "exposure_ug_h_m3_formula": f"exposure_scaled / {EXPOSURE_UG_H_M3_DIVISOR}",
            "bpr": "D106 capped individual baseline preservation: sum(min(actual_i, baseline_i)) / sum(baseline_i)",
            "wpr": "Uncapped wage preservation ratio: sum(actual_i) / sum(baseline_i)",
            "RP_pct": "100 * (E_rob_base - E_det_base) / E_det_base",
            "WI_pct": "100 * (E_det_worst - E_rob_worst) / E_det_worst (negative = robust worse; 0 = null)",
        },
        "limitations": (
            "Synthetic seeded Construction fixtures using identical regional PM2.5 "
            "concentrations across zones per V5.0 synthetic fixture semantics; "
            "not field validation (docs/BENCHMARKS.md)."
        ),
        "summary": summarize_suite(runs),
        "runs": runs,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--seeds",
        type=int,
        nargs="+",
        default=list(PREDECLARED_SEEDS),
        help="Seeds to evaluate (default: predeclared 42 101 202).",
    )
    parser.add_argument(
        "--cases",
        nargs="+",
        choices=list(PREDECLARED_CASES),
        default=list(PREDECLARED_CASES),
        help="Uncertainty cases to evaluate (default: early late spike persistent).",
    )
    parser.add_argument(
        "--small",
        action="store_true",
        help="Tier-A small fixture (4 workers, 3 tasks, 8 slots).",
    )
    parser.add_argument("--output", default=None, help="Optional JSON output path.")
    args = parser.parse_args(argv)

    out = run_stress_suite(
        seeds=tuple(args.seeds),
        cases=tuple(args.cases),
        small=args.small,
    )
    text = json.dumps(out, indent=2, sort_keys=True)
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
