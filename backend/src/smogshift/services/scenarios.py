"""Uncertainty scenario generation (clamped boundary, illustrative) and V01 dominance/duplicate detection."""

import math
from typing import Any


def generate_uncertainty_scenarios(base_slots: list[float | None]) -> list[dict[str, Any]]:
    """Generate 5 deterministic illustrative scenarios; reject negative/non-finite concentrations."""
    for idx, val in enumerate(base_slots):
        if val is not None and (not math.isfinite(val) or val < 0):
            raise ValueError(f"Invalid concentration at slot {idx}: {val}")

    def _scale(v: float | None, mult: float = 1.0, add: float = 0.0) -> float | None:
        return None if v is None else round(v * mult + add, 2)

    n = len(base_slots)
    earlier = [base_slots[min(n - 1, i + 2)] if n else None for i in range(n)]
    delayed = [base_slots[max(0, i - 2)] if n else None for i in range(n)]
    spike = [_scale(v, 1.35, 15.0) if (n // 3 <= i <= (2 * n) // 3) else _scale(v) for i, v in enumerate(base_slots)]
    persistent = [_scale(v, 1.20, 10.0) for v in base_slots]

    return [
        {"scenario_name": "base", "is_base": True, "concentrations": [_scale(v) for v in base_slots]},
        {"scenario_name": "earlier_peak", "is_base": False, "concentrations": [_scale(v) for v in earlier]},
        {"scenario_name": "delayed_peak", "is_base": False, "concentrations": [_scale(v) for v in delayed]},
        {"scenario_name": "temporary_spike", "is_base": False, "concentrations": spike},
        {"scenario_name": "persistent_elevated", "is_base": False, "concentrations": persistent},
    ]


def detect_dominated_and_duplicate_scenarios(scenarios: list[dict[str, Any]]) -> dict[str, list[str]]:
    """V01: Validate equal coverage, then detect exact duplicate and pointwise-dominated scenarios."""
    if not scenarios:
        return {"duplicates": [], "dominated": []}

    expected_len = len(scenarios[0]["concentrations"])
    expected_mask = [v is None for v in scenarios[0]["concentrations"]]
    for s in scenarios[1:]:
        c = s["concentrations"]
        if len(c) != expected_len or [v is None for v in c] != expected_mask:
            raise ValueError(f"Scenario {s['scenario_name']} has unequal coverage for V01 comparison.")

    duplicates: list[str] = []
    dominated: list[str] = []

    for i, s_b in enumerate(scenarios):
        c_b = s_b["concentrations"]
        for j, s_a in enumerate(scenarios):
            if i == j:
                continue
            c_a = s_a["concentrations"]
            if c_a == c_b and i > j:
                duplicates.append(s_b["scenario_name"])
                break
            if all(a is not None and b is not None and a >= b for a, b in zip(c_a, c_b)) and any(
                a > b for a, b in zip(c_a, c_b) if a is not None and b is not None
            ):
                dominated.append(s_b["scenario_name"])
                break

    return {"duplicates": duplicates, "dominated": dominated}
