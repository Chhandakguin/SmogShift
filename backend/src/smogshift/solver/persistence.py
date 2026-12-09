"""Simulation persistence boundary. Caller owns commit; failures roll back the entire write set."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
import math
import time
from zoneinfo import ZoneInfo

import ortools
from sqlalchemy import select
from sqlalchemy.orm import Session

from smogshift.database.models import (CandidatePlan, ForecastSnapshot, OptimizationRun,
    PlanAssignment, PlanScenarioMetric, ScenarioSet, PollutionScenario, ScenarioConcentration,
    SolverStageResult, SolverRunBinding, WageProjectionRecord, WorkerSlotState)
from .contracts import Candidate, SolveRequest, SolveResult, Target
from .pareto import filter_candidates, scenario_diagnostics
from .validator import ValidatedCandidate, validate_candidate


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _extract_candidate(item):
    return Candidate.model_validate_json(item.candidate_json if isinstance(item, ValidatedCandidate)
                                         else item.model_dump_json())


def _verify_source_linkage(session, request, forecast_snapshot_id, scenario_set_id, scenario_ids_by_name):
    inputs, _ = request.materialize()
    forecast = session.get(ForecastSnapshot, forecast_snapshot_id, populate_existing=True)
    scenario_set = session.get(ScenarioSet, scenario_set_id, populate_existing=True)
    if forecast is None or inputs.forecast_reference != forecast_snapshot_id:
        raise ValueError("Forecast identity does not match optimization input")
    if scenario_set is None or scenario_set.base_forecast_id != forecast_snapshot_id:
        raise ValueError("Scenario set does not reference the input forecast")
    if scenario_set.generator_version != inputs.scenario_set_version:
        raise ValueError("Scenario generator version mismatch")
    expected = {s.scenario_name: s for s in inputs.scenarios}
    rows = session.scalars(select(PollutionScenario).where(PollutionScenario.scenario_set_id == scenario_set_id).execution_options(populate_existing=True)).all()
    if (set(scenario_ids_by_name) != set(expected) or len(set(scenario_ids_by_name.values())) != len(expected)
            or {r.scenario_id for r in rows} != set(scenario_ids_by_name.values())):
        raise ValueError("Scenario mapping mismatch")
    manifest = []
    for row in sorted(rows, key=lambda r:r.scenario_name):
        source = expected.get(row.scenario_name)
        if (source is None or scenario_ids_by_name[source.scenario_name] != row.scenario_id
                or row.is_base != source.is_base or scenario_set.calibration_status != source.calibration_status):
            raise ValueError("Scenario identity/base/calibration mismatch")
        concentrations = session.scalars(select(ScenarioConcentration).where(
            ScenarioConcentration.scenario_id == row.scenario_id,
            ScenarioConcentration.organization_id == inputs.organization_id).execution_options(populate_existing=True)).all()
        coefficients = {(z,t):v for z,values in source.pm25_tenths_ug_m3.items() for t,v in enumerate(values)}
        seen = set()
        records = []
        for c in concentrations:
            key = (c.zone_id,c.slot_index)
            if (key in seen or key not in coefficients or c.pollutant != "PM2.5" or c.unit != "ug/m3"
                    or c.concentration is None or Decimal(str(c.concentration))*10 != coefficients[key]
                    or c.provenance_reference != source.source_reference):
                raise ValueError("Scenario coefficient/provenance linkage mismatch")
            seen.add(key)
            records.append(dict(id=c.conc_id, zone=c.zone_id, slot=c.slot_index,
                                coefficient_tenths=coefficients[key], provenance=c.provenance_reference))
        if seen != set(coefficients):
            raise ValueError("Scenario coefficient coverage mismatch")
        manifest.append(dict(id=row.scenario_id, name=row.scenario_name, is_base=row.is_base,
                             coefficients=sorted(records,key=lambda r:(r["zone"],r["slot"]))))
    return dict(forecast_id=forecast_snapshot_id, forecast_payload_hash=forecast.raw_payload_hash,
                scenario_set_id=scenario_set_id, generator_version=scenario_set.generator_version,
                calibration_status=scenario_set.calibration_status, scenarios=manifest)


def _persist_plan_children(
    session: Session,
    *,
    organization_id: str,
    run_id: str,
    scenario_ids_by_name: dict[str, str],
    request: SolveRequest,
    candidate: Candidate,
    validation_status: str,
    pareto_status: str,
) -> CandidatePlan:
    inputs, policy = request.materialize()
    plan_id = hashlib.sha256(f"{organization_id}/{run_id}/{candidate.candidate_id}".encode()).hexdigest()[:40]
    tz = ZoneInfo(inputs.timezone)
    horizon_dt = datetime.fromisoformat(inputs.horizon_start)
    if horizon_dt.tzinfo is None:
        horizon_dt = horizon_dt.replace(tzinfo=tz)
    else:
        horizon_dt = horizon_dt.astimezone(tz)

    base_names = [s.scenario_name for s in inputs.scenarios if s.is_base]
    base_name = base_names[0] if base_names else inputs.scenarios[0].scenario_name
    base_exposure = sum(sc_map.get(base_name, 0) for sc_map in candidate.exposure_scaled.values())
    # Evaluation covers ALL scenarios even when optimization used only the base scenario.
    worst_exposure = max(sum(v[s.scenario_name] for v in candidate.exposure_scaled.values()) for s in inputs.scenarios)
    maximum_worker = max(v for values in candidate.exposure_scaled.values() for v in values.values())
    statuses = [s.status for s in candidate.stages if s.status != "SKIPPED"]
    complete = len(candidate.stages) == 10 and all(s == "OPTIMAL" for s in statuses)

    plan = CandidatePlan(
        plan_id=plan_id,
        organization_id=organization_id,
        run_id=run_id,
        target_b_paise=candidate.target.b_paise,
        target_u_slots=candidate.target.u_slots,
        target_t_score=candidate.target.t_score,
        total_exposure_base=base_exposure,
        total_exposure_worst=worst_exposure,
        maximum_worker_exposure=maximum_worker,
        projected_retained_pay=int(candidate.metrics.get("B", 0)),
        priority_weighted_completion=int(candidate.metrics.get("T", 0)),
        schedule_change_count=int(candidate.metrics.get("S03", 0)),
        solver_status="OPTIMAL" if complete else "FEASIBLE",
        # A lexicographic plan has no single scalar bound; named stage records retain each bound.
        objective_bound=None,
        pareto_status=pareto_status,
        recommendation_status="none",
        validation_status=validation_status,
    )
    session.add(plan)
    session.flush()

    for idx, st in enumerate(candidate.stages):
        session.add(
            SolverStageResult(
                stage_result_id=f"{plan_id}_st_{idx}",
                organization_id=organization_id,
                plan_id=plan_id,
                stage_index=idx,
                solver_status=st.status,
                objective_value=st.incumbent,
                proven_bound=st.bound,
                stage_name=st.name, direction=st.direction, detail=st.detail,
                elapsed_seconds=st.elapsed_seconds,
                elapsed_ms=int(round(st.elapsed_seconds * 1000)),
            )
        )

    wp_map = {w.worker_id: w for w in policy.workers}
    for slot in candidate.slots:
        session.add(
            WorkerSlotState(
                slot_state_id=f"{plan_id}_{slot.worker_id}_{slot.slot}",
                organization_id=organization_id,
                plan_id=plan_id,
                worker_id=slot.worker_id,
                slot_index=slot.slot,
                activity_state=slot.state,
                location_zone_id=slot.zone_id,
            )
        )
        if slot.zone_id is not None:
            start_dt = horizon_dt + timedelta(minutes=inputs.slot_minutes * slot.slot)
            end_dt = start_dt + timedelta(minutes=inputs.slot_minutes)
            wp = wp_map[slot.worker_id]
            payable_states = wp.pay.value.payable_states if wp.pay.mode == "authorized" and wp.pay.value else ()
            paid_mins = inputs.slot_minutes if slot.state in payable_states else 0
            session.add(
                PlanAssignment(
                    assignment_id=f"{plan_id}_asg_{slot.worker_id}_{slot.slot}",
                    organization_id=organization_id,
                    plan_id=plan_id,
                    worker_id=slot.worker_id,
                    task_id=slot.task_id,
                    zone_id=slot.zone_id,
                    start_at=start_dt.isoformat(),
                    end_at=end_dt.isoformat(),
                    paid_minutes=paid_mins,
                    assignment_type="work" if slot.state == "on_task" else ("rest" if slot.state == "break" else "approved_other"),
                )
            )

    by_scenario: dict[str, dict[str, int]] = {}
    for worker_id, sc_map in candidate.exposure_scaled.items():
        for sc_name, val in sc_map.items():
            by_scenario.setdefault(sc_name, {})[worker_id] = val

    for sc_name, worker_map in by_scenario.items():
        sc_id = scenario_ids_by_name[sc_name]
        vals = list(worker_map.values())
        session.add(
            PlanScenarioMetric(
                metric_id=f"{plan_id}_m_{sc_name}",
                organization_id=organization_id,
                plan_id=plan_id,
                scenario_id=sc_id,
                total_exposure=sum(vals),
                max_worker_exposure=max(vals) if vals else 0,
                worker_exposures_json=json.dumps(worker_map, sort_keys=True),
            )
        )

    for w in inputs.workers:
        if w.baseline_pay_paise is not None and w.worker_id in candidate.actual_pay_paise:
            session.add(
                WageProjectionRecord(
                    wage_proj_id=f"{plan_id}_wp_{w.worker_id}",
                    organization_id=organization_id,
                    plan_id=plan_id,
                    worker_id=w.worker_id,
                    expected_pay_paise=w.baseline_pay_paise,
                    owed_pay_paise=w.guaranteed_pay_paise,
                    projected_retained_pay_paise=candidate.actual_pay_paise[w.worker_id],
                    potential_income_gap_paise=candidate.income_loss_paise[w.worker_id],
                    assumptions_json=_json(dict(pay_terms_reference=w.pay_terms_reference,
                        policy=wp_map[w.worker_id].pay.model_dump(mode="json"))),
                )
            )

    return plan



def _execution_evidence(request, candidates, execution):
    _check_stage_evidence(tuple(s for c in candidates for s in c.stages))
    if execution is None:
        return None
    execution = SolveResult.model_validate_json(execution.model_dump_json())
    if (execution.request_hash != request.fingerprint or execution.elapsed_seconds < 0
            or not 0 <= execution.validation_reserve_seconds <= request.budget.validation_seconds):
        raise ValueError("Execution/request or timing mismatch")
    recorded = {c.candidate_id:c for c in execution.candidates_for_validation}
    if len(recorded) != len(execution.candidates_for_validation):
        raise ValueError("Duplicate execution candidate identity")
    for candidate in candidates:
        if recorded.get(candidate.candidate_id) != candidate:
            raise ValueError("Execution candidate evidence mismatch")
        if not any(a.candidate_id == candidate.candidate_id and a.target == candidate.target
                   and a.stages == candidate.stages for a in execution.target_attempts):
            raise ValueError("Execution target attempt evidence mismatch")
    stages = (*execution.discovery, *(s for a in execution.target_attempts for s in a.stages))
    _check_stage_evidence(stages)
    if sum(s.elapsed_seconds for s in stages) > execution.elapsed_seconds+0.000001:
        raise ValueError("Execution elapsed time is shorter than recorded stages")
    return execution


def _check_stage_evidence(stages):
    for stage in stages:
        if stage.status not in {"OPTIMAL","FEASIBLE","UNKNOWN","INFEASIBLE","MODEL_INVALID","SKIPPED"} or stage.elapsed_seconds < 0:
            raise ValueError("Invalid execution stage evidence")
        if stage.status in {"UNKNOWN","SKIPPED"} and (stage.incumbent is not None or stage.bound is not None):
            raise ValueError("Unknown/skipped stage cannot establish an incumbent or bound")
        if (stage.status in {"INFEASIBLE","MODEL_INVALID"} and stage.incumbent is not None
                or stage.status == "MODEL_INVALID" and stage.bound is not None):
            raise ValueError("Failed stage cannot establish an incumbent or model-invalid bound")
        if stage.status in {"OPTIMAL","FEASIBLE"}:
            if stage.incumbent is None or stage.bound is None:
                raise ValueError("Missing stage incumbent/bound")
            if ((stage.direction == "min" and stage.bound > stage.incumbent)
                    or (stage.direction == "max" and stage.bound < stage.incumbent)
                    or (stage.status == "OPTIMAL" and abs(stage.bound-stage.incumbent)>0.01)):
                raise ValueError("Stage bound semantics mismatch")


def _persist_batch(session, *, organization_id, run_id, forecast_snapshot_id, scenario_set_id,
                   scenario_ids_by_name, request, candidates, targets, execution=None, execution_started_at=None,
                   single=False):
    request = SolveRequest.model_validate_json(request.model_dump_json())
    inputs, _ = request.materialize()
    if inputs.organization_id != organization_id:
        raise ValueError("Organization scope mismatch between caller and SolveRequest")
    candidates = tuple(_extract_candidate(c) for c in candidates)
    targets = tuple(Target.model_validate_json(t.model_dump_json()) for t in targets)
    if not targets or len(set(t.model_dump_json() for t in targets)) != len(targets):
        raise ValueError("Explicit distinct expected targets required")
    if any(c.target not in targets for c in candidates):
        raise ValueError("Candidate target is not an expected adaptive target")
    execution = _execution_evidence(request,candidates,execution)
    if execution_started_at is not None and (execution is None or execution_started_at.tzinfo is None):
        raise ValueError("Aware execution start and measured SolveResult required for timestamps")
    if execution_started_at is not None and (
            execution_started_at+timedelta(seconds=execution.elapsed_seconds) > datetime.now(timezone.utc)+timedelta(milliseconds=1)):
        raise ValueError("Execution timestamps cannot be in the future")
    # Explicit BEGIN prevents SQLite legacy transaction mode from committing a standalone SAVEPOINT.
    connection = session.connection()
    if connection.dialect.name == "sqlite" and not connection.connection.driver_connection.in_transaction:
        connection.exec_driver_sql("BEGIN")
    with session.begin_nested():
        source = _verify_source_linkage(session,request,forecast_snapshot_id,scenario_set_id,scenario_ids_by_name)
        started = time.monotonic()
        reserve = request.budget.validation_seconds if execution is None else execution.validation_reserve_seconds
        accepted, rejected = [], []
        for target in targets:
            group = tuple(c for c in candidates if c.target == target)
            if not group:
                continue
            if time.monotonic()-started >= reserve:
                raise TimeoutError("Persistence validation reserve exhausted")
            if single:
                report = validate_candidate(request,group[0],expected_target=target,
                    timeout_seconds=max(0.,reserve-(time.monotonic()-started)))
                if not report.is_valid:
                    raise ValueError(f"Candidate rejected by independent validator: {report.violations}")
                accepted.append(report.validated)
            else:
                # Compare within each target only: different adaptive floors are different scopes.
                result = filter_candidates(request,target,group)
                accepted.extend(result.alternatives)
                rejected.extend(result.rejected)
        validation_seconds = time.monotonic()-started
        if validation_seconds > reserve:
            raise TimeoutError("Persistence validation reserve exhausted")
        horizon = datetime.fromisoformat(inputs.horizon_start)
        tz = ZoneInfo(inputs.timezone)
        horizon = horizon.replace(tzinfo=tz) if horizon.tzinfo is None else horizon.astimezone(tz)
        end = horizon+timedelta(minutes=inputs.slot_minutes*inputs.slot_count)
        run = OptimizationRun(run_id=run_id,organization_id=organization_id,
            planning_start=horizon.isoformat(),planning_end=end.isoformat(),slot_minutes=inputs.slot_minutes,
            mode=request.mode,forecast_snapshot_id=forecast_snapshot_id,scenario_set_id=scenario_set_id,
            regulatory_snapshot_id=inputs.regulatory_reference,policy_version=inputs.policy_version,
            input_snapshot_hash=request.fingerprint,solver_version="b04-wave1-v1",random_seed=request.seed,
            # Legacy integer field is the ceiling; binding retains the exact fractional budget.
            time_limit_seconds=math.ceil(request.budget.total_seconds),
            run_status="validated_simulation" if accepted else "no_validated_candidate",
            started_at=execution_started_at,
            finished_at=execution_started_at+timedelta(seconds=execution.elapsed_seconds)
                if execution_started_at is not None else None)
        session.add(run)
        session.flush()
        plans=[]
        for validated in accepted:
            candidate=_extract_candidate(validated)
            plans.append(_persist_plan_children(session,organization_id=organization_id,run_id=run_id,
                scenario_ids_by_name=scenario_ids_by_name,request=request,candidate=candidate,
                validation_status=validated.validation_status,
                pareto_status="not_evaluated" if single else "pareto_within_target"))
        evidence = dict(scope="solve_result" if execution is not None else "candidate_only",
            execution=execution.model_dump(mode="json") if execution is not None else None,
            expected_targets=[t.model_dump(mode="json") for t in targets],
            submitted_candidates=[c.model_dump(mode="json") for c in candidates],
            persisted_candidates={p.plan_id:_extract_candidate(c).candidate_id for p,c in zip(plans,accepted)},
            rejected=rejected, validation_seconds=validation_seconds,
            solver_elapsed_seconds=execution.elapsed_seconds if execution is not None else None)
        session.add(SolverRunBinding(run_id=run_id,organization_id=organization_id,
            request_hash=request.fingerprint,request_json=request.model_dump_json(),engine_version="b04-wave1-v1",
            ortools_version=ortools.__version__,source_json=_json(source),evidence_json=_json(evidence)))
        session.flush()
    return dict(scenario_diagnostics=scenario_diagnostics(request),pareto_count=len(plans),rejected=tuple(rejected),
                recommendation=None,persisted_plan_ids=[p.plan_id for p in plans],plans=tuple(plans))


def persist_validated_candidate(session: Session, *, organization_id: str, run_id: str,
    forecast_snapshot_id: str, scenario_set_id: str, scenario_ids_by_name: dict[str,str],
    request: SolveRequest, target: Target, candidate_or_validated: Candidate | ValidatedCandidate,
    execution: SolveResult | None=None, execution_started_at: datetime | None=None) -> CandidatePlan:
    """Atomic candidate write, independently validated; caller explicitly commits or rolls back."""
    result=_persist_batch(session,organization_id=organization_id,run_id=run_id,
        forecast_snapshot_id=forecast_snapshot_id,scenario_set_id=scenario_set_id,
        scenario_ids_by_name=scenario_ids_by_name,request=request,targets=(target,),
        candidates=(candidate_or_validated,),execution=execution,execution_started_at=execution_started_at,single=True)
    return result["plans"][0]


def filter_and_persist_pareto(session: Session, *, organization_id: str, run_id: str,
    forecast_snapshot_id: str, scenario_set_id: str, scenario_ids_by_name: dict[str,str],
    request: SolveRequest, candidates: tuple[Candidate | ValidatedCandidate,...],
    target: Target | None=None, targets: tuple[Target,...] | None=None,
    execution: SolveResult | None=None, execution_started_at: datetime | None=None) -> dict:
    """Persist adaptive alternatives under one run, with Pareto filtering per distinct target."""
    if (target is None) == (targets is None):
        raise ValueError("Supply target or targets, exclusively")
    return _persist_batch(session,organization_id=organization_id,run_id=run_id,
        forecast_snapshot_id=forecast_snapshot_id,scenario_set_id=scenario_set_id,
        scenario_ids_by_name=scenario_ids_by_name,request=request,targets=targets if targets is not None else (target,),
        candidates=candidates,execution=execution,execution_started_at=execution_started_at)


def load_bound_request(session: Session, *, organization_id: str, run_id: str) -> SolveRequest:
    """Reopen only an intact, current-version binding with matching persisted coefficients."""
    binding=session.scalars(select(SolverRunBinding).where(SolverRunBinding.run_id==run_id,
                            SolverRunBinding.organization_id==organization_id)).one_or_none()
    if binding is None:
        raise ValueError("Missing organization-scoped immutable solver binding")
    request=SolveRequest.model_validate_json(binding.request_json)
    if (request.fingerprint!=binding.request_hash or binding.engine_version!="b04-wave1-v1"
            or binding.ortools_version!=ortools.__version__ or request.materialize()[0].organization_id!=organization_id):
        raise ValueError("Reproducible request/version binding mismatch")
    source=json.loads(binding.source_json)
    current=_verify_source_linkage(session,request,source["forecast_id"],source["scenario_set_id"],
                                   {s["name"]:s["id"] for s in source["scenarios"]})
    if current!=source:
        raise ValueError("Persisted source version has changed")
    return request
