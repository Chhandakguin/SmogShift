"""Reproducible seeded synthetic fixtures for all six approved industries (docs/PRD.md, docs/BENCHMARKS.md)."""

import random
from typing import Any

BENCHMARK_SIZES = {
    "Construction": (20, 15), "Agriculture": (12, 10), "Delivery": (10, 12),
    "Municipal services": (15, 12), "Security": (8, 8), "Industrial operations": (15, 15),
}
APPROVED_INDUSTRIES = tuple(BENCHMARK_SIZES)
SECTOR_PROFILES = {
    "Construction": {"skills": ["masonry", "scaffolding"], "zone": "outdoor"},
    "Agriculture": {"skills": ["irrigation", "harvesting"], "zone": "outdoor"},
    "Delivery": {"skills": ["two_wheeler", "loading"], "zone": "mobile"},
    "Municipal services": {"skills": ["collection", "sorting"], "zone": "outdoor"},
    "Security": {"skills": ["patrol", "access_control"], "zone": "outdoor"},
    "Industrial operations": {"skills": ["machine_operation", "maintenance"], "zone": "indoor"},
}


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
            "baseline_pay_paise": rng.choice([120000, 144000, 176000]),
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

    dependencies = [{"predecessor_task_id": f"{slug}_T01", "successor_task_id": f"{slug}_T02"}]
    scenarios = [{"scenario_name": "S01_base", "pm25_ug_m3": 180.0, "calibration_status": "illustrative"}]

    return {
        "industry": industry,
        "industry_id": f"IND{APPROVED_INDUSTRIES.index(industry) + 1:03d}",
        "fixture_tier": "small_test" if small else "B",
        "slot_minutes": 30,
        "slot_count": slots,
        "seed": seed,
        "provenance": "synthetic_v5.0",
        "workers": workers,
        "tasks": tasks,
        "dependencies": dependencies,
        "scenarios": scenarios,
    }
