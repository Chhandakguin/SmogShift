"""Isolated B09 preparation: reproducible Delhi NCR construction benchmark.

Compares B0 original schedule (diagnostic), B1 compliant greedy, B2 deterministic
CP-SAT and B3 robust CP-SAT at a matched target (Track A, docs/BENCHMARKS.md).
Uses only actual solver outputs; no result is fabricated. Synthetic seeded
fixture only -- not field validation (docs/BENCHMARKS.md limitations).
"""
import argparse, hashlib, json, platform, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "src"))

from smogshift.core.inputs import OptimizationInput
from smogshift.fixtures.synthetic import generate_industry_fixture
from smogshift.solver.contracts import Budget, Slot, SolverPolicy, SolveRequest, Target
from smogshift.solver.cpsat_model import discover_targets, solve_target
from smogshift.solver.greedy import greedy
from smogshift.solver.validator import candidate_from_slots, validate_candidate


def _auth(v): return dict(mode="authorized", value=v, evidence="explicit synthetic assumption")
def _disabled(): return dict(mode="disabled", value=None, evidence="explicitly inapplicable in this simulation")

def _minutes(hhmm):
    h, m = hhmm.split(":"); return int(h) * 60 + int(m)

def build_policy(data):
    slots, zones = data["slot_count"], [z["zone_id"] for z in data["zones"]]
    policy = dict(version="solver-policy-v1", simulation_only=True,
                  discovery_floor=dict(b_paise=0, u_slots=1, t_score=1),
                  evidence="synthetic B09 benchmark assumptions", locked_assignments=[], workers=[], tasks=[], travel=[])
    for w in data["workers"]:
        start = _minutes(data["horizon_start"][11:16])  # 08:00 local, Asia/Kolkata
        attendance = [_minutes(w["available_from"]) <= start + 30 * t < _minutes(w["available_until"]) for t in range(slots)]
        policy["workers"].append(dict(
            worker_id=w["worker_id"],
            duty=_auth(dict(attendance=attendance, rest_zones=zones, waiting_zones=zones,
                            working_states=["on_task", "travel"], break_trigger_work_slots=99,
                            required_break_slots=w["minimum_break_slots"])),
            pay=_auth(dict(formula="hourly_verified_floor", payable_states=["on_task"], rounding="exact",
                           additive_allowance_paise=0, allowance_evidence="explicit zero")),
            outdoor_limit=_disabled(), exposure_cap_scaled=_disabled(), overtime=_disabled(),
            preferred_slots=_disabled(), comparable_history=False))
    for t in data["tasks"]:
        policy["tasks"].append(dict(
            task_id=t["task_id"], team_skills=_auth(t.get("role_requirements") or {}),
            maximum_segments=_auth(1 if not t["splittable"] else 4), alternative=_disabled(), backlog=_disabled(),
            preferred_slots=_disabled(),
            scenario_eligibility=_auth({s["scenario_name"]: [True] * slots for s in data["scenarios"]})))
    for a in zones:
        for b in zones:
            if a != b:
                policy["travel"].append(dict(origin=a, destination=b, exposure_zones=[a]))
    return policy

def build_request(data, mode, seed=42):
    inputs = OptimizationInput.model_validate(data)
    contract = SolverPolicy.model_validate_json(json.dumps(build_policy(data)))
    big = data["slot_count"] > 8  # Tier B needs larger discovery budget than Tier-A small.
    return SolveRequest.bind(inputs, contract, mode=mode, seed=seed,
        budget=Budget(discovery_seconds=30.0 if big else 5.0, exposure_seconds=15.0 if big else 5.0,
                      fairness_seconds=8.0 if big else 3.0, refinement_seconds=5.0 if big else 2.0,
                      validation_seconds=5.0 if big else 2.0))

def metrics_for(candidate, data, base_name):
    productive = sum(1 for s in candidate.slots if s.state == "on_task") * data["slot_minutes"]
    baseline_total = sum(w["baseline_pay_paise"] or 0 for w in data["workers"])
    capped_total = sum(candidate.capped_pay_paise.values())
    # exposure_scaled is worker -> scenario -> scaled exposure; transpose to scenario totals.
    exposure = {}
    for per_scenario in candidate.exposure_scaled.values():
        for sc, val in per_scenario.items():
            exposure[sc] = exposure.get(sc, 0) + val
    return dict(
        exposure_scaled_by_scenario=exposure,
        exposure_base_scaled=exposure.get(base_name),
        exposure_worst_scaled=max(exposure.values()) if exposure else None,
        productive_minutes=productive,
        capped_pay_paise=capped_total,
        baseline_pay_paise=baseline_total,
        wage_preservation_ratio=(capped_total / baseline_total) if baseline_total else None,
        selected_tasks=list(candidate.selected_tasks),
        metrics=dict(candidate.metrics),
    )

def run_benchmark(seed=42, small=False):
    data = generate_industry_fixture("Construction", seed=seed, small=small)
    data["organization_id"] = "delhi_ncr_construction_org"  # synthetic label only
    base_name = next(s["scenario_name"] for s in data["scenarios"] if s["is_base"])
    results = {"benchmark": "B09-preparation", "industry": "Construction", "region_label": "Delhi NCR (synthetic)",
               "seed": seed, "small": small, "slot_count": data["slot_count"],
               "workers": len(data["workers"]), "tasks": len(data["tasks"]),
               "scenarios": [s["scenario_name"] for s in data["scenarios"]],
               "fixture_sha256": hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest(),
               "python": platform.python_version(), "comparators": {}}

    robust_req = build_request(data, "robust", seed)
    t0 = time.monotonic()
    targets, _ = discover_targets(robust_req)
    results["discovery_seconds"] = round(time.monotonic() - t0, 3)
    if not targets:
        results["comparators"] = {"error": "no targets discovered"}
        return results
    target = targets[0]
    results["matched_target"] = target.model_dump()

    # B0 original schedule: diagnostic only (may be invalid under current eligibility).
    rows = []
    placed = {(a["worker_id"], t): a["task_id"] for a in data["baseline_assignments"]
              for t in range(a["start_slot"], a["end_slot"])}
    home = {w["worker_id"]: w["home_zone_id"] for w in data["workers"]}
    for w in data["workers"]:
        for t in range(data["slot_count"]):
            task = placed.get((w["worker_id"], t))
            rows.append(Slot(worker_id=w["worker_id"], slot=t, state="on_task" if task else "break",
                             zone_id=home[w["worker_id"]], task_id=task))
    t0 = time.monotonic()
    cand0, errors0 = candidate_from_slots(robust_req, target, tuple(rows))
    entry0 = {"runtime_seconds": round(time.monotonic() - t0, 3), "validation_status": "NOT_CONSTRUCTED",
              "validation_errors": errors0}
    if cand0 is not None:
        v = validate_candidate(robust_req, cand0, expected_target=target)
        entry0.update(validation_status="VALID" if v.is_valid else "INVALID", violations=list(v.violations),
                      **metrics_for(cand0, data, base_name))
    results["comparators"]["B0_original_diagnostic"] = entry0

    # B1 greedy (robust request context, same target)
    t0 = time.monotonic()
    g = greedy(robust_req, target)
    entry = {"runtime_seconds": round(time.monotonic() - t0, 3), "status": g.status, "detail": g.detail,
             "validation_status": "NOT_VALIDATED"}
    if g.candidate is not None:
        from smogshift.solver.contracts import Candidate
        c = Candidate.model_validate_json(g.candidate.candidate_json)
        v = validate_candidate(robust_req, c, expected_target=target)
        entry.update(validation_status="VALID" if v.is_valid else "INVALID", violations=list(v.violations),
                     **metrics_for(c, data, base_name))
    results["comparators"]["B1_greedy"] = entry

    # B2 deterministic / B3 robust CP-SAT at matched target
    for name, mode in (("B2_deterministic", "deterministic"), ("B3_robust", "robust")):
        req = robust_req if mode == "robust" else build_request(data, mode, seed)
        t0 = time.monotonic()
        cand, stages = solve_target(req, target)
        entry = {"runtime_seconds": round(time.monotonic() - t0, 3),
                 "stage_statuses": [s.status for s in stages], "validation_status": "NO_CANDIDATE"}
        if cand is not None:
            v = validate_candidate(req, cand, expected_target=target)
            entry.update(validation_status="VALID" if v.is_valid else "INVALID", violations=list(v.violations),
                         **metrics_for(cand, data, base_name))
        results["comparators"][name] = entry
    return results

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--small", action="store_true", help="Tier-A small fixture (4 workers, 3 tasks, 8 slots)")
    p.add_argument("--output", default=None)
    a = p.parse_args(argv)
    out = run_benchmark(seed=a.seed, small=a.small)
    text = json.dumps(out, indent=2, sort_keys=True)
    if a.output:
        Path(a.output).write_text(text, encoding="utf-8")
    print(text)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
