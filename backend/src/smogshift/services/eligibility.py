"""Deterministic task eligibility decisions with fail-closed jurisdiction, date, activation, and exemption checks."""

from typing import Any
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

VALID_EFFECTS = {"prohibit", "conditionally_allow", "allow", "review"}


def effective_time(value, *, end=False, timezone_name="Asia/Kolkata"):
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=ZoneInfo(timezone_name))
    if end and len(value) == 10:
        parsed += timedelta(days=1)
    return parsed


def evaluate_task_eligibility(
    *,
    task_id: str,
    task_category: str,
    zone_type: str,
    jurisdiction_id: str = "DELHI_NCR",
    at_date: str = "2026-12-08",
    regulatory_fresh: bool,
    rules: list[dict[str, Any]],
    forecast_pm25: float | None = None,
    timezone_name: str = "Asia/Kolkata",
) -> dict[str, Any]:
    """Determine task eligibility: eligible, prohibited, or review (fail-closed)."""
    _ = forecast_pm25  # Forecast AQI cannot independently activate legal restrictions.

    if not regulatory_fresh:
        return {
            "task_id": task_id,
            "status": "review",
            "reason": "Regulatory check is stale; operational scheduling blocked.",
            "rule_references": [],
        }

    applicable: list[dict[str, Any]] = []
    for r in rules:
        if not r.get("jurisdiction_id"):
            return {
                "task_id": task_id,
                "status": "review",
                "reason": f"Missing jurisdiction on rule {r.get('rule_id')}; failing closed.",
                "rule_references": [r.get("rule_id")],
            }
        if r["jurisdiction_id"] != jurisdiction_id:
            continue
        if r.get("task_category") is None or r.get("applicable_zone_types") is None:
            return {
                "task_id": task_id,
                "status": "review",
                "reason": f"Unknown applicability on rule {r.get('rule_id')}; failing closed.",
                "rule_references": [r.get("rule_id")],
            }
        eff_from = r.get("effective_from")
        eff_until = r.get("effective_until")
        at = effective_time(at_date, timezone_name=timezone_name)
        if eff_from and at < effective_time(eff_from, timezone_name=timezone_name):
            continue
        if eff_until and at >= effective_time(eff_until, end=True, timezone_name=timezone_name):
            continue
        if r["task_category"] == task_category and (not r["applicable_zone_types"] or zone_type in r["applicable_zone_types"]):
            applicable.append(r)

    if not applicable:
        return dict(task_id=task_id, status="review", reason="No reviewed applicable coverage",
                    rule_references=[])
    effects_seen: set[str] = set()
    prohibiting_ids: list[str] = []
    for rule in applicable:
        if rule.get("verification_status") != "verified":
            return {
                "task_id": task_id,
                "status": "review",
                "reason": f"Unverified applicable rule {rule.get('rule_id')}; scheduling blocked.",
                "rule_references": [rule.get("rule_id")],
            }
        act_status = rule.get("activation_status")
        if act_status not in {"active", "inactive", "revoked"}:
            return {
                "task_id": task_id,
                "status": "review",
                "reason": f"Unknown activation status on rule {rule.get('rule_id')}; failing closed.",
                "rule_references": [rule.get("rule_id")],
            }
        if act_status in {"inactive", "revoked"}:
            continue
        if rule.get("exempted") is True:
            if rule.get("exemption_verified") is not True:
                return {
                    "task_id": task_id,
                    "status": "review",
                    "reason": f"Unverified exemption on rule {rule.get('rule_id')}; failing closed.",
                    "rule_references": [rule.get("rule_id")],
                }
            continue

        eff = rule.get("effect")
        if eff not in VALID_EFFECTS:
            return {
                "task_id": task_id,
                "status": "review",
                "reason": f"Unknown effect '{eff}' on rule {rule.get('rule_id')}; failing closed.",
                "rule_references": [rule.get("rule_id")],
            }
        if eff == "conditionally_allow" and (
                rule.get("conditional_outcome") != "satisfied" or not rule.get("reviewed_evidence")):
            return dict(task_id=task_id, status="review", reason="Conditional permission unresolved",
                        rule_references=[rule.get("rule_id")])
        effects_seen.add(eff)
        if eff == "prohibit":
            prohibiting_ids.append(str(rule.get("rule_id")))
        elif eff == "review":
            return {
                "task_id": task_id,
                "status": "review",
                "reason": f"Requires review under rule {rule.get('rule_id')}.",
                "rule_references": [rule.get("rule_id")],
            }

    if "prohibit" in effects_seen and ("conditionally_allow" in effects_seen or "allow" in effects_seen):
        return {
            "task_id": task_id,
            "status": "review",
            "reason": "Conflicting active regulatory rules; failing closed.",
            "rule_references": [r.get("rule_id") for r in applicable],
        }

    if prohibiting_ids:
        return {
            "task_id": task_id,
            "status": "prohibited",
            "reason": f"Prohibited by verified active rule(s): {prohibiting_ids}.",
            "rule_references": prohibiting_ids,
        }

    return {
        "task_id": task_id,
        "status": "eligible",
        "reason": "No blocking verified regulatory restriction.",
        "rule_references": [r.get("rule_id") for r in applicable],
    }
