"""Scheduled HTTP retrieval and source-bound simulation reoptimization (IMP-022).

Provider changes requiring new metadata/review are retained as evidence and block
consumption. They never inherit verification from a previously reviewed document.
"""
import base64
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
import math
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from smogshift.database.models import (
    ForecastSnapshot,
    MonitoringSource,
    PollutionScenario,
    RegulatoryDocument,
    ScenarioConcentration,
    ScenarioSet,
    SolverRunBinding,
    Worksite,
)
from smogshift.services.forecasts import fetch_open_meteo_forecast, normalize_open_meteo_payload
from smogshift.services.regulatory import fetch_caqm_document
from smogshift.services.scenarios import generate_uncertainty_scenarios
from smogshift.services.execution_evidence import load_execution_review
from smogshift.solver.contracts import SolveRequest, SolveResult, Target, TargetAttempt
from smogshift.solver.cpsat_model import solve_target
from smogshift.solver.persistence import load_bound_request, persist_validated_candidate
from smogshift.solver.validator import validate_candidate


def _aware(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _quantize_tenths(conc: float | Decimal) -> int:
    return int((Decimal(str(conc)) * 10).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _regional_zone_ids(inputs, base_scenario) -> tuple[str, ...]:
    outdoor = tuple(z.zone_id for z in inputs.zones if z.zone_type == "outdoor" and z.zone_id in base_scenario.pm25_tenths_ug_m3)
    return outdoor if outdoor else tuple(base_scenario.pm25_tenths_ug_m3.keys())


def retrieve_monitoring_sources(session, *, organization_id, run_id, document_id,
                                 execution_evidence_id, target: Target,
                                 forecast_transport=None, regulatory_transport=None, now=None,
                                 reviewed_native_resolution_km: float | None = None,
                                 reviewed_native_interval_minutes: int | None = None):
    """Poll forecast every 30m and official document every 15m, durable across restarts."""
    from .monitoring import invalidate_stale_plans, submit_durable_monitoring_job
    ref = now or datetime.now(timezone.utc)
    request = load_bound_request(session, organization_id=organization_id, run_id=run_id)
    inputs, _ = request.materialize()
    forecast = session.get(ForecastSnapshot, inputs.forecast_reference)
    doc = session.get(RegulatoryDocument, document_id)
    site = session.get(Worksite, inputs.site_id)
    if doc is None or site is None or doc.jurisdiction_id != site.jurisdiction_id:
        raise ValueError("Configured official document is missing or outside site jurisdiction")
    previous = session.scalars(select(MonitoringSource).where(
        MonitoringSource.organization_id == organization_id, MonitoringSource.run_id == run_id,
        MonitoringSource.document_id == document_id,
    ).order_by(MonitoringSource.created_at.desc())).first()
    evidence = json.loads(previous.source_json) if previous else {}
    def due(key, minutes):
        value = evidence.get(key)
        return not value or ref - datetime.fromisoformat(value) >= timedelta(minutes=minutes)
    fetched = False
    if due("forecast_checked_at", 30):
        evidence["forecast_checked_at"] = ref.isoformat()
        try:
            response = fetch_open_meteo_forecast(forecast.requested_lat, forecast.requested_lon,
                                                 transport=forecast_transport)
            slots = normalize_open_meteo_payload(response["payload"],
                horizon_start_local=datetime.fromisoformat(inputs.horizon_start),
                timezone_name=inputs.timezone, slot_count=inputs.slot_count)
            evidence.update(forecast_hash=response["raw_payload_hash"], forecast_url=response["source_url"],
                forecast_payload=response["payload"], normalized_slots=slots)
            evidence.pop("forecast_error", None)
        except Exception as exc:
            evidence["forecast_error"] = f"{type(exc).__name__}: {exc}"
        fetched = True
    if due("regulatory_checked_at", 15):
        evidence["regulatory_checked_at"] = ref.isoformat()
        try:
            response = fetch_caqm_document(doc.official_url, transport=regulatory_transport)
            evidence.update(document_hash=response["document_hash"], document_url=response["official_url"],
                document_bytes_base64=base64.b64encode(response["content_bytes"]).decode("ascii"))
            evidence.pop("regulatory_error", None)
        except Exception as exc:
            evidence["regulatory_error"] = f"{type(exc).__name__}: {exc}"
        fetched = True
    if not fetched:
        return {"status": "not_due", "event_id": previous.event_id if previous else None}
    evidence["regulatory_review_required"] = evidence.get("document_hash") != doc.document_hash
    evidence["forecast_ingestion_required"] = evidence.get("forecast_hash") != forecast.raw_payload_hash
    evidence["forecast_promoted"] = False
    base = next(s for s in inputs.scenarios if s.is_base)
    regional_zones = _regional_zone_ids(inputs, base)
    readings = evidence.get("normalized_slots", [])
    coverage_ok = len(readings) == inputs.slot_count and all(r["quality_status"] == "valid" for r in readings)
    evidence["source_failure"] = bool(evidence.get("forecast_error") or evidence.get("regulatory_error") or not coverage_ok)
    evidence["max_pm25_delta_ug_m3"] = (max(abs(value/10-r["concentration"])
        for reg_id in regional_zones for value,r in zip(base.pm25_tenths_ug_m3[reg_id],readings,strict=True))
        if coverage_ok else None)
    evidence["material_change"] = (evidence["source_failure"] or evidence["regulatory_review_required"]
        or evidence["max_pm25_delta_ug_m3"] >= 25)

    source_forecast_id = forecast.forecast_id
    source_request_json = request.model_dump_json()
    if (
        evidence["forecast_ingestion_required"]
        and not evidence["source_failure"]
        and not evidence["regulatory_review_required"]
        and reviewed_native_resolution_km is not None
        and reviewed_native_interval_minutes is not None
    ):
        if (
            not math.isfinite(reviewed_native_resolution_km)
            or reviewed_native_resolution_km <= 0
            or not isinstance(reviewed_native_interval_minutes, int)
            or isinstance(reviewed_native_interval_minutes, bool)
            or reviewed_native_interval_minutes <= 0
        ):
            raise ValueError("Reviewed provider native_resolution_km and native_interval_minutes must be positive.")
        raw_payload = evidence["forecast_payload"]
        promoted_forecast_id = hashlib.sha256(
            f"{forecast.forecast_id}/{evidence['forecast_hash']}".encode()
        ).hexdigest()[:32]
        if session.get(ForecastSnapshot, promoted_forecast_id) is None:
            session.add(
                ForecastSnapshot(
                    forecast_id=promoted_forecast_id,
                    provider="open-meteo",
                    model_name="cams_global",
                    requested_lat=forecast.requested_lat,
                    requested_lon=forecast.requested_lon,
                    returned_lat=raw_payload.get("latitude"),
                    returned_lon=raw_payload.get("longitude"),
                    fetched_at=ref,
                    model_run_at=raw_payload.get("model_run_at"),
                    native_resolution_km=float(reviewed_native_resolution_km),
                    native_interval_minutes=reviewed_native_interval_minutes,
                    response_interval_minutes=60,
                    raw_payload_hash=evidence["forecast_hash"],
                    source_url=evidence["forecast_url"],
                )
            )
            session.flush()
        promoted_ss_id = hashlib.sha256(f"{promoted_forecast_id}/scenarios".encode()).hexdigest()[:32]
        gen_scenarios = generate_uncertainty_scenarios([float(r["concentration"]) for r in readings])
        gen_by_name = {sc["scenario_name"]: sc["concentrations"] for sc in gen_scenarios}
        regions = tuple(base.pm25_tenths_ug_m3.keys())
        promoted_scenarios = [
            {
                "scenario_name": orig_sc.scenario_name,
                "is_base": orig_sc.is_base,
                "calibration_status": "illustrative",
                "source_reference": promoted_forecast_id,
                "concentrations": (
                    gen_by_name["base"]
                    if orig_sc.is_base
                    else gen_by_name.get(orig_sc.scenario_name, gen_by_name["persistent_elevated"])
                ),
            }
            for orig_sc in inputs.scenarios
        ]
        if session.get(ScenarioSet, promoted_ss_id) is None:
            session.add(
                ScenarioSet(
                    scenario_set_id=promoted_ss_id,
                    base_forecast_id=promoted_forecast_id,
                    generator_version=promoted_ss_id,
                    calibration_status="illustrative",
                )
            )
            session.flush()
            for idx, sc in enumerate(promoted_scenarios):
                sc_id = f"{promoted_ss_id}_{idx}"
                session.add(
                    PollutionScenario(
                        scenario_id=sc_id,
                        scenario_set_id=promoted_ss_id,
                        scenario_name=sc["scenario_name"],
                        scenario_type="illustrative",
                        shift_minutes=0,
                        is_base=sc["is_base"],
                    )
                )
                session.flush()
                for reg_id in regions:
                    vals = (
                        [_quantize_tenths(c) / 10.0 for c in sc["concentrations"]]
                        if reg_id in regional_zones
                        else [v / 10.0 for v in next(s for s in inputs.scenarios if s.scenario_name == sc["scenario_name"]).pm25_tenths_ug_m3[reg_id]]
                    )
                    for slot_i, conc in enumerate(vals):
                        session.add(
                            ScenarioConcentration(
                                conc_id=f"{sc_id}_{reg_id}_{slot_i}",
                                organization_id=organization_id,
                                scenario_id=sc_id,
                                zone_id=reg_id,
                                slot_index=slot_i,
                                pollutant="PM2.5",
                                concentration=float(conc),
                                unit="ug/m3",
                                provenance_reference=promoted_forecast_id,
                            )
                        )
        input_dict = json.loads(request.input_json)
        input_dict["forecast_reference"] = promoted_forecast_id
        input_dict["scenario_set_version"] = promoted_ss_id
        orig_by_name = {s.scenario_name: s for s in inputs.scenarios}
        input_dict["scenarios"] = [
            {
                "scenario_name": sc["scenario_name"],
                "is_base": sc["is_base"],
                "calibration_status": "illustrative",
                "source_reference": promoted_forecast_id,
                "pm25_tenths_ug_m3": {
                    reg_id: (
                        [_quantize_tenths(c) for c in sc["concentrations"]]
                        if reg_id in regional_zones
                        else list(orig_by_name[sc["scenario_name"]].pm25_tenths_ug_m3[reg_id])
                    )
                    for reg_id in regions
                },
            }
            for sc in promoted_scenarios
        ]
        from smogshift.core.inputs import OptimizationInput
        _, policy = request.materialize()
        promoted_inputs = OptimizationInput.model_validate(input_dict)
        promoted_req = SolveRequest.bind(
            promoted_inputs,
            policy,
            mode=request.mode,
            seed=request.seed,
            budget=request.budget,
            max_targets=request.max_targets,
        )
        if request.execution_prefix is not None:
            rebound_prefix = request.execution_prefix.model_copy(
                update={"request_fingerprint": promoted_req.base_fingerprint}
            )
            promoted_req = promoted_req.with_execution_prefix(rebound_prefix)
        source_forecast_id = promoted_forecast_id
        source_request_json = promoted_req.model_dump_json()
        evidence["forecast_ingestion_required"] = False
        evidence["forecast_promoted"] = True
        evidence["promoted_scenario_manifest"] = {
            "scenario_set_id": promoted_ss_id,
            "scenarios": [
                {"name": sc["scenario_name"], "id": f"{promoted_ss_id}_{idx}"}
                for idx, sc in enumerate(promoted_scenarios)
            ],
        }

    # Actual bytes and normalized readings survive even when metadata/review blocks promotion.
    source_json = json.dumps(evidence, sort_keys=True, default=str, separators=(",", ":"))
    event_id = hashlib.sha256(f"{organization_id}/{run_id}/{source_json}".encode()).hexdigest()
    session.add(MonitoringSource(event_id=event_id, organization_id=organization_id, run_id=run_id,
        execution_evidence_id=execution_evidence_id, forecast_id=source_forecast_id,
        document_id=document_id, request_json=source_request_json,
        target_json=target.model_dump_json(), source_json=source_json, created_at=ref))
    session.commit()
    changed = evidence["regulatory_review_required"] or evidence["forecast_ingestion_required"]
    if evidence["material_change"]:
        invalidate_stale_plans(session, organization_id=organization_id, run_id=run_id)
    submitted = submit_durable_monitoring_job(session, organization_id=organization_id,
        event_id=event_id, job_id=event_id)
    return {"status": "review_required" if changed else "retrieved", "event_id": event_id,
            "submission": submitted}


def execute_source_bound_job(session, job):
    """Actual CP-SAT -> independent validator -> atomic B04 persistence; never release operationally."""
    from .monitoring import assess_persisted_freshness
    source = session.get(MonitoringSource, (job.source_event_id, job.organization_id))
    if source is None or source.event_id != job.event_id:
        raise ValueError("Missing exact immutable event source")
    evidence = json.loads(source.source_json)
    if evidence.get("source_failure") or evidence.get("regulatory_review_required") or evidence.get("forecast_ingestion_required"):
        raise ValueError("Retrieved change requires explicit metadata ingestion/regulatory review before reoptimization")
    base_request = load_bound_request(session, organization_id=job.organization_id, run_id=source.run_id)
    source_request = SolveRequest.model_validate_json(source.request_json)
    if evidence.get("forecast_promoted"):
        b_in, _ = base_request.materialize()
        s_in, _ = source_request.materialize()
        if (
            b_in.organization_id != s_in.organization_id
            or b_in.site_id != s_in.site_id
            or b_in.horizon_start != s_in.horizon_start
            or b_in.slot_count != s_in.slot_count
            or b_in.timezone != s_in.timezone
            or b_in.workers != s_in.workers
            or b_in.tasks != s_in.tasks
            or b_in.zones != s_in.zones
            or b_in.regulatory_reference != s_in.regulatory_reference
            or base_request.policy_json != source_request.policy_json
            or (
                base_request.execution_prefix is not None
                and source_request.execution_prefix is not None
                and base_request.execution_prefix.model_copy(update={"request_fingerprint": ""})
                != source_request.execution_prefix.model_copy(update={"request_fingerprint": ""})
            )
            or (base_request.execution_prefix is None) != (source_request.execution_prefix is None)
            or s_in.forecast_reference != source.forecast_id
        ):
            raise ValueError("Promoted source request alters non-forecast fields")
        request = source_request
    else:
        request = base_request
        if request.fingerprint != source_request.fingerprint:
            raise ValueError("Source request binding mismatch")
    freshness = assess_persisted_freshness(session, forecast_id=source.forecast_id, document_id=source.document_id)
    if not freshness["forecast_ok"] or not freshness["reg_ok"]:
        raise ValueError("Persisted source freshness blocks reoptimization")
    forecast = session.get(ForecastSnapshot, source.forecast_id)
    document = session.get(RegulatoryDocument, source.document_id)
    if (evidence.get("forecast_hash") != forecast.raw_payload_hash
            or evidence.get("document_hash") != document.document_hash):
        raise ValueError("Retrieved source hash differs from persisted source")
    if request.execution_prefix is None or source.execution_evidence_id != request.execution_prefix.execution_evidence_id:
        raise ValueError("Future-only jobs require a reviewed, bound execution prefix")
    base = base_request.model_copy(update={"execution_prefix_json": None})
    prefix = load_execution_review(session, base, organization_id=job.organization_id,
        evidence_id=source.execution_evidence_id, current_slot=request.execution_prefix.current_slot)
    if evidence.get("forecast_promoted"):
        prefix = prefix.model_copy(update={"request_fingerprint": request.base_fingerprint})
    if request.with_execution_prefix(prefix).fingerprint != request.fingerprint:
        raise ValueError("Reviewed execution prefix differs from event request")
    from .interventions import _compute_verified_zone_eligibility
    inputs, _ = request.materialize()
    for task in inputs.tasks:
        _, eligibility, _ = _compute_verified_zone_eligibility(session,
            organization_id=job.organization_id, site_id=inputs.site_id,
            horizon_start=inputs.horizon_start, slot_count=inputs.slot_count, task_id=task.task_id,
            new_zone_id=task.zone_id, expected_zone_type=task.zone_type,
            regulatory_review_id=inputs.regulatory_reference,
            reference_now=None)
        if list(task.eligibility[prefix.current_slot:]) != eligibility[prefix.current_slot:]:
            raise ValueError("Persisted regulatory eligibility differs from bound future restrictions")
    base_scenario = next(s for s in inputs.scenarios if s.is_base)
    regional_zones = _regional_zone_ids(inputs, base_scenario)
    readings = evidence.get("normalized_slots", [])
    if len(readings) != inputs.slot_count or any(r["quality_status"] != "valid" for r in readings):
        raise ValueError("Retrieved forecast lacks complete valid slot coverage")
    observed = [_quantize_tenths(r["concentration"]) for r in readings]
    if any(list(base_scenario.pm25_tenths_ug_m3[reg_id]) != observed for reg_id in regional_zones):
        raise ValueError("Retrieved regional forecast does not match persisted base coefficients")
    target = Target.model_validate_json(source.target_json)
    started = datetime.now(timezone.utc)
    clock_start = time.monotonic()
    candidate, _ = solve_target(request, target)
    if candidate is None:
        raise ValueError("No feasible replacement candidate")
    elapsed = time.monotonic() - clock_start
    execution = SolveResult(request_hash=request.fingerprint, candidates_for_validation=(candidate,),
        discovery=(), target_attempts=(TargetAttempt(target=target, candidate_id=candidate.candidate_id,
        stages=candidate.stages),), status="target_completed", elapsed_seconds=elapsed,
        validation_reserve_seconds=request.budget.validation_seconds, notices=())
    report = validate_candidate(request, candidate, expected_target=target)
    if not report.is_valid or report.validated is None:
        raise ValueError(f"Replacement failed independent validation: {report.violations}")
    manifest = (
        evidence["promoted_scenario_manifest"]
        if evidence.get("forecast_promoted")
        else json.loads(session.get(SolverRunBinding, source.run_id).source_json)
    )
    result_id = hashlib.sha256(f"{job.job_id}/{job.lease_token}".encode()).hexdigest()
    persist_validated_candidate(session, organization_id=job.organization_id, run_id=result_id,
        forecast_snapshot_id=source.forecast_id, scenario_set_id=manifest["scenario_set_id"],
        scenario_ids_by_name={s["name"]:s["id"] for s in manifest["scenarios"]},
        request=request, target=target, candidate_or_validated=report.validated,
        execution=execution, execution_started_at=started)
    return {"status": "completed", "run_id": result_id, "approval_status": "pending_human_review"}
