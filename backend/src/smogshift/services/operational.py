"""B03 persisted-source validation shared by binding creation and operational consumption."""
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from sqlalchemy import select
from smogshift.database.models import (
    Worksite, WorkZone, Task, Worker, EnvironmentReading, ScenarioSet, PollutionScenario,
    ScenarioConcentration, ForecastSnapshot, RegulatoryReview, RegulatoryDocument, RegulatoryRule,
    TaskEligibilityDecision, OperationalBinding,
)
from smogshift.services.regulatory_review import digest, rows_version, regulatory_version
from smogshift.services.forecasts import is_forecast_fresh
from smogshift.services.regulatory import is_regulatory_check_fresh
from smogshift.services.eligibility import evaluate_task_eligibility, effective_time


def instant(value):
    result = datetime.fromisoformat(value)
    if result.tzinfo is None:
        raise ValueError("Source interval requires explicit timezone")
    return result


def concentration(value):
    if value is None:
        raise ValueError("Missing concentration")
    number = Decimal(str(value)) * 10
    if not number.is_finite() or number < 0 or number != number.to_integral_value():
        raise ValueError("Unsupported concentration precision or value")
    return int(number)


def source_state(session, inputs, review_id, scenario_set_id, now):
    """Check exact environmental coverage and reviewed eligibility; hash all consumed sources."""
    def rows(model, *conditions):
        return session.scalars(select(model).where(*conditions)
                               .execution_options(populate_existing=True)).all()

    site = session.get(Worksite, inputs.site_id, populate_existing=True)
    if site is None or site.organization_id != inputs.organization_id:
        raise ValueError("Operational site scope missing")
    workers = rows(Worker, Worker.organization_id == inputs.organization_id,
                   Worker.worker_id.in_([w.worker_id for w in inputs.workers]))
    if len(workers) != len(inputs.workers) or any(w.record_source == "synthetic" for w in workers):
        raise ValueError("Persisted operational workers required")
    # Embedded synthetic source references remain simulation-only even after outer relabeling.
    if any("synthetic" in str(v).lower() for w in inputs.workers
           for v in (w.qualification_reference, w.pay_terms_reference)) or "synthetic" in inputs.history_methodology.lower():
        raise ValueError("Synthetic worker sources are simulation-only")
    forecast = session.get(ForecastSnapshot, inputs.forecast_reference, populate_existing=True)
    if forecast is None or not is_forecast_fresh(forecast.fetched_at, now=now):
        raise ValueError("Persisted forecast missing or stale")
    if len(forecast.raw_payload_hash) != 64:
        raise ValueError("Forecast payload hash required")
    scenario_set = session.get(ScenarioSet, scenario_set_id, populate_existing=True)
    if (scenario_set is None or scenario_set.base_forecast_id != forecast.forecast_id
            or scenario_set.generator_version != inputs.scenario_set_version):
        raise ValueError("Scenario source-version linkage mismatch")
    start = instant(inputs.horizon_start)
    end = start + timedelta(minutes=30 * inputs.slot_count)
    zones = rows(WorkZone, WorkZone.zone_id.in_([z.zone_id for z in inputs.zones]))
    if len(zones) != len(inputs.zones) or any(
            z.organization_id != inputs.organization_id or z.site_id != site.site_id for z in zones):
        raise ValueError("Operational zone coverage mismatch")
    readings = rows(EnvironmentReading, EnvironmentReading.forecast_id == forecast.forecast_id,
                    EnvironmentReading.site_id == site.site_id,
                    EnvironmentReading.organization_id == inputs.organization_id)
    expected = {(z.zone_id, start + timedelta(minutes=30*t)) for z in inputs.zones for t in range(inputs.slot_count)}
    actual = {}
    for row in readings:
        at = instant(row.valid_from)
        if not start <= at < end:
            continue
        key = (row.zone_id, at)
        if key in actual or key not in expected or instant(row.valid_until) != at + timedelta(minutes=30):
            raise ValueError("Forecast coverage duplicate or interval mismatch")
        if (row.quality_status != "valid" or row.source_type != "forecast"
                or row.pollutant != "PM2.5" or row.unit != "ug/m3"
                or row.provenance_reference != forecast.source_url):
            raise ValueError("Unsupported forecast reading provenance or quality")
        actual[key] = concentration(row.concentration)
    if actual.keys() != expected:
        raise ValueError("Incomplete persisted forecast coverage")
    scenarios = rows(PollutionScenario, PollutionScenario.scenario_set_id == scenario_set_id)
    by_name = {s.scenario_name: s for s in scenarios}
    if len(by_name) != len(scenarios) or by_name.keys() != {s.scenario_name for s in inputs.scenarios}:
        raise ValueError("Scenario membership mismatch")
    coefficients = rows(ScenarioConcentration, ScenarioConcentration.scenario_id.in_([s.scenario_id for s in scenarios]))
    indexed = {}
    for row in coefficients:
        key = (row.scenario_id, row.zone_id, row.slot_index)
        if key in indexed or row.organization_id != inputs.organization_id or row.unit != "ug/m3" or row.pollutant != "PM2.5" or row.provenance_reference != scenario_set_id:
            raise ValueError("Invalid persisted scenario coefficient")
        indexed[key] = concentration(row.concentration)
    expected_coefficients = {}
    for sc in inputs.scenarios:
        persisted = by_name[sc.scenario_name]
        if (sc.source_reference != scenario_set_id or sc.is_base != persisted.is_base
                or sc.calibration_status != scenario_set.calibration_status):
            raise ValueError("Scenario metadata linkage mismatch")
        for zone, values in sc.pm25_tenths_ug_m3.items():
            for slot, value in enumerate(values):
                expected_coefficients[persisted.scenario_id, zone, slot] = value
                if sc.is_base and value != actual[zone, start + timedelta(minutes=30*slot)]:
                    raise ValueError("Base scenario differs from persisted forecast")
    if indexed != expected_coefficients:
        raise ValueError("Scenario coverage or concentrations mismatch")
    review = session.get(RegulatoryReview, review_id, populate_existing=True)
    if (review is None or review.organization_id != inputs.organization_id or review.site_id != site.site_id
            or review.jurisdiction_id != site.jurisdiction_id or not review.reviewer_id.strip()
            or not review.evidence_reference.strip()):
        raise ValueError("Explicit reviewed regulatory evidence required")
    if not is_regulatory_check_fresh(review.reviewed_at, now=now):
        raise ValueError("Regulatory review is stale")
    if instant(review.valid_from) > start or instant(review.valid_until) < end:
        raise ValueError("Reviewed regulatory interval does not cover horizon")
    if review.source_version != regulatory_version(session, site.jurisdiction_id):
        raise ValueError("Regulatory source versions changed; reassessment required")
    evidence = json.loads(review.evidence_json)
    if inputs.regulatory_reference not in evidence["document_hashes"]:
        raise ValueError("Snapshot regulatory source is outside reviewed evidence")
    for document_id, expected_hash in evidence["document_hashes"].items():
        doc = session.get(RegulatoryDocument, document_id, populate_existing=True)
        if doc is None or doc.document_hash != expected_hash or not is_regulatory_check_fresh(doc.retrieved_at, now=now):
            raise ValueError("Regulatory document missing, changed or stale")
        if (start < effective_time(doc.effective_from, timezone_name=site.timezone)
                or (doc.effective_until and end > effective_time(doc.effective_until, end=True, timezone_name=site.timezone))):
            raise ValueError("Regulatory document effective interval does not cover horizon")
    tasks = rows(Task, Task.task_id.in_([t.task_id for t in inputs.tasks]))
    task_map = {t.task_id: t for t in tasks}
    decisions = rows(TaskEligibilityDecision, TaskEligibilityDecision.organization_id == inputs.organization_id,
                     TaskEligibilityDecision.regulatory_snapshot_ref == review_id)
    decision_map = {}
    for d in decisions:
        key = (d.task_id, d.slot_interval)
        if key in decision_map:
            raise ValueError("Duplicate persisted eligibility")
        decision_map[key] = d
    for task in inputs.tasks:
        persisted = task_map.get(task.task_id)
        coverage = evidence["coverage"].get(task.task_id)
        if (persisted is None or persisted.organization_id != inputs.organization_id
                or persisted.site_id != site.site_id or persisted.zone_id != task.zone_id
                or coverage is None or len(coverage) != inputs.slot_count):
            raise ValueError("Reviewed task coverage missing")
        for slot, refs in enumerate(coverage):
            at = start + timedelta(minutes=30*slot)
            registry_rules = rows(RegulatoryRule, RegulatoryRule.document_id.in_(list(evidence["document_hashes"])),
                                  RegulatoryRule.industry_id == inputs.industry_id,
                                  RegulatoryRule.task_category == persisted.task_category)
            relevant = {r.rule_id for r in registry_rules
                        if (not json.loads(r.applicable_zone_types) or task.zone_type in json.loads(r.applicable_zone_types))
                        and at >= effective_time(r.effective_from, timezone_name=site.timezone)
                        and (not r.effective_until or at < effective_time(r.effective_until, end=True, timezone_name=site.timezone))}
            if set(refs) != relevant or not refs:
                raise ValueError("Reviewed coverage omits applicable regulatory rules")
            rules = []
            for rule_id in refs:
                rule = session.get(RegulatoryRule, rule_id, populate_existing=True)
                outcome = evidence["rule_outcomes"].get(rule_id)
                if rule is None or outcome is None or rule.document_id not in evidence["document_hashes"] or rule.industry_id != inputs.industry_id:
                    raise ValueError("Reviewed rule linkage mismatch")
                rules.append(dict(rule_id=rule_id, jurisdiction_id=site.jurisdiction_id,
                                  task_category=rule.task_category, applicable_zone_types=json.loads(rule.applicable_zone_types),
                                  effective_from=rule.effective_from, effective_until=rule.effective_until,
                                  verification_status="verified", activation_status=outcome["activation"],
                                  effect=rule.effect, conditional_outcome=outcome["conditional"],
                                  reviewed_evidence=outcome["evidence"]))
            result = evaluate_task_eligibility(task_id=task.task_id, task_category=persisted.task_category,
                zone_type=task.zone_type, jurisdiction_id=site.jurisdiction_id, at_date=at.isoformat(),
                regulatory_fresh=True, rules=rules, timezone_name=site.timezone)
            interval = at.isoformat() + "/" + (at + timedelta(minutes=30)).isoformat()
            decision = decision_map.get((task.task_id, interval))
            if (result["status"] == "review" or result["status"] != task.eligibility[slot] or decision is None
                    or decision.status != result["status"] or set(json.loads(decision.rule_references_json)) != set(result["rule_references"])):
                raise ValueError("Persisted regulatory eligibility unresolved or inconsistent")
    return digest([rows_version([forecast, scenario_set, review, site]), rows_version(readings),
                   rows_version(scenarios), rows_version(coefficients), rows_version(tasks),
                   rows_version(zones), rows_version(workers), rows_version(decisions)])


def bind_operational_snapshot(session, snapshot, *, review_id, scenario_set_id, now=None):
    from smogshift.services.snapshots import require_optimization_ready
    inputs = require_optimization_ready(snapshot)
    if inputs.fixture_tier is not None or inputs.provenance.startswith("synthetic"):
        raise ValueError("Synthetic data is simulation-only")
    version = source_state(session, inputs, review_id, scenario_set_id, now or datetime.now(timezone.utc))
    session.add(OperationalBinding(snapshot_id=snapshot.snapshot_id, review_id=review_id,
                                   scenario_set_id=scenario_set_id, source_version=version))
    session.flush()

