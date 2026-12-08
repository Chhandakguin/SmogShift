"""Reproducible seeded synthetic fixtures for all six approved industries (docs/PRD.md, docs/BENCHMARKS.md)."""

import random
from typing import Any

from smogshift.core.inputs import INDUSTRIES

BENCHMARK_SIZES = {
    "Construction": (20, 15), "Agriculture": (12, 10), "Delivery": (10, 12),
    "Municipal services": (15, 12), "Security": (8, 8), "Industrial operations": (15, 15),
}
APPROVED_INDUSTRIES = INDUSTRIES
SECTOR_PROFILES = {
    "Construction": {"skills": ["masonry", "scaffolding"], "zone": "outdoor"},
    "Agriculture": {"skills": ["irrigation", "harvesting"], "zone": "outdoor"},
    "Delivery": {"skills": ["two_wheeler", "loading"], "zone": "mobile"},
    "Municipal services": {"skills": ["collection", "sorting"], "zone": "outdoor"},
    "Security": {"skills": ["patrol", "access_control"], "zone": "outdoor"},
    "Industrial operations": {"skills": ["machine_operation", "maintenance"], "zone": "indoor"},
}


def _zone_trajectories(zones, hourly, slots):
    # Repeat hourly PM2.5 in two half-hour slots. The stored integer scale is ten.
    return {zone: [10 * hourly[slot // 2] for slot in range(slots)] for zone in zones}


def generate_synthetic_holdouts(industry: str, seed: int = 42) -> list[dict[str, Any]]:
    """Separate illustrative stress inputs for later replay; no observed history is synthesized."""
    if industry not in APPROVED_INDUSTRIES:
        raise ValueError(f"Unsupported industry: {industry}")
    slug = industry.lower().replace(" ", "_")
    zones = (f"{slug}_field", f"{slug}_station")
    rng = random.Random(f"holdout:{industry}:{seed}")
    shapes = {
        "double_peak": [180, 240, 170, 100, 130, 110, 160, 240, 200],
        "afternoon_deterioration": [160, 155, 140, 130, 165, 210, 245, 260, 275],
        "rapid_improvement": [220, 205, 135, 85, 65, 60, 55, 60, 65],
    }
    result = []
    for name, hourly in shapes.items():
        offset = rng.randint(-5, 5)
        result.append(dict(
            scenario_name=f"HOLDOUT_{name}", is_base=False, calibration_status="illustrative",
            source_reference=f"synthetic-stress-v1:{industry}:{seed}:{name}",
            pm25_tenths_ug_m3=_zone_trajectories(zones, [v + offset for v in hourly], 18),
        ))
    return result


def generate_industry_fixture(industry: str, seed: int = 42, *, small: bool = False) -> dict[str, Any]:
    """Generate deterministic sector-specific scheduling inputs for an approved industry."""
    if industry not in APPROVED_INDUSTRIES:
        raise ValueError(f"Unsupported industry: {industry}")

    rng = random.Random(f"{industry}:{seed}")
    slug = industry.lower().replace("/", "_").replace(" ", "_")
    profile = SECTOR_PROFILES[industry]

    worker_count, task_count = (4, 3) if small else BENCHMARK_SIZES[industry]
    slots = 8 if small else 18
    workers = [
        {
            "worker_id": f"{slug}_W{i:02d}",
            "display_name": f"{industry} Worker {i}",
            "skills": [profile["skills"][i % len(profile["skills"])]],
            "available_from": "08:00",
            "available_until": "12:00" if small else "17:00",
            "hourly_rate_paise": rng.choice([15000, 18000, 22000]),
        }
        for i in range(1, worker_count + 1)
    ]

    tasks = [
        {
            "task_id": f"{slug}_T{j:02d}",
            "task_name": f"{industry} Task {j}",
            "zone_type": profile["zone"],
            "required_skill": profile["skills"][0],
            "duration_minutes": rng.choice([60, 90, 120]),
            "required_workers": rng.choice([1, 2]),
            "priority": j,
        }
        for j in range(1, task_count + 1)
    ]

    zone_types = [profile["zone"], "sheltered"]
    zone_ids = [f"{slug}_field", f"{slug}_station"]
    for index, worker in enumerate(workers):
        worker.update(
            pay_type="hourly", pay_terms_reference=f"synthetic:{worker['worker_id']}:hourly",
            qualification_reference=f"synthetic:qualifications:{index}",
            home_zone_id=zone_ids[index % 2], maximum_continuous_slots=4 if industry == "Security" else 8,
            minimum_break_slots=1, rate_paise=worker["hourly_rate_paise"],
            paid_break_policy="unpaid", partial_day_policy="actual payable minutes",
            pay_rounding="nearest paise, half up", guaranteed_pay_paise=0, maximum_work_minutes=min(480, slots * 30),
            history_ug_h_m3=[None] * 7 if index == 0 else [float(120 + index)] * 7,
            prohibited_zones=[],
        )
        if industry == "Delivery" and index % 3 == 0:
            worker["available_from"] = "09:00"
        worker["baseline_pay_paise"] = 0
    for index, task in enumerate(tasks):
        zone = index % 2
        task.update(
            zone_id=zone_ids[zone], zone_type=zone_types[zone],
            required_skill=profile["skills"][zone],
            earliest_slot=1 if industry == "Agriculture" and index == 1 else 0, end_slot=slots,
            eligibility=["eligible"] * slots,
            resource_demand={"machine": 1} if industry == "Industrial operations" and not zone else {},
            alternative_paid_work=industry == "Agriculture" and bool(zone),
            backlog_ready=industry == "Construction" and bool(zone),
            essential=industry == "Municipal services" and index == 0,
            fixed_crew=industry == "Security", splittable=False,
            minimum_segment_slots=task["duration_minutes"] // 30,
            role_requirements={profile["skills"][zone]: 1} if industry == "Industrial operations" else {},
        )
        if industry == "Construction" and index == 0:
            task["eligibility"][:2] = ["prohibited"] * 2

    # Original planned work can be disrupted by later eligibility decisions. Allocate each
    # synthetic baseline crew once per slot, with verified skills, availability and travel.
    baseline = []
    available = {w["worker_id"]: int(w["available_from"] == "09:00") * 2 for w in workers}
    locations = {w["worker_id"]: w["home_zone_id"] for w in workers}
    for task in tasks:
        duration = task["duration_minutes"] // 30
        for start in range(task["earliest_slot"], task["end_slot"] - duration + 1):
            crew = [w for w in workers if task["required_skill"] in w["skills"]
                    and available[w["worker_id"]] + int(locations[w["worker_id"]] != task["zone_id"]) <= start]
            if len(crew) < task["required_workers"]:
                continue
            for worker in crew[:task["required_workers"]]:
                wid = worker["worker_id"]
                baseline.append(dict(worker_id=wid, task_id=task["task_id"], start_slot=start, end_slot=start + duration))
                available[wid] = start + duration
                locations[wid] = task["zone_id"]
                worker["baseline_pay_paise"] += duration * worker["hourly_rate_paise"] // 2
            break

    # Section 44 illustrative hourly trajectories. Repeat each hour in two 30-minute slots.
    hourly = {
        "base": [210,190,150,120,90,80,100,140,180],
        "early": [250,210,170,120,90,85,100,130,170],
        "delayed": [130,160,230,200,155,110,90,120,160],
        "spike": [210,190,150,120,140,240,150,140,180],
        "persistent": [195,190,185,180,175,175,180,185,190],
    }
    scenarios = [
        dict(scenario_name=f"S{index:02d}_{name}", is_base=name == "base", calibration_status="illustrative",
             source_reference="V5.0 illustrative hourly PM2.5; same synthetic profile across zones",
             pm25_tenths_ug_m3=_zone_trajectories(zone_ids, values, slots))
        for index, (name, values) in enumerate(hourly.items(), 1) if not small or name in {"base", "early", "delayed"}
    ]
    return {
        "schema_version": "v5.0", "policy_version": "synthetic-policy-v1",
        "forecast_reference": "V5.0-section-44-illustration", "scenario_set_version": "synthetic-v1",
        "history_methodology": "synthetic-v1 PM2.5 concentration-hours over occupational duty",
        "regulatory_reference": "synthetic-eligibility-v1",
        "organization_id": f"{slug}_org", "site_id": f"{slug}_site",
        "horizon_start": "2026-01-15T08:00:00+05:30", "timezone": "Asia/Kolkata",
        "industry": industry, "industry_id": f"IND{APPROVED_INDUSTRIES.index(industry) + 1:03d}",
        "fixture_tier": "small_test" if small else "B", "slot_minutes": 30, "slot_count": slots,
        "seed": seed, "provenance": "synthetic_v5.0", "workers": workers, "tasks": tasks,
        "zones": [dict(zone_id=z, zone_type=kind, capacity=worker_count) for z, kind in zip(zone_ids, zone_types)],
        "resources": {"machine": 1} if industry == "Industrial operations" else {},
        "travel_slots": {a: {b: int(a != b) for b in zone_ids} for a in zone_ids},
        "dependencies": [dict(predecessor_task_id=tasks[0]["task_id"], successor_task_id=tasks[1]["task_id"], lag_slots=0)],
        "baseline_assignments": baseline,
        "scenarios": scenarios,
    }
