"""B04 Wave 3 integration tests: exact values, multiple Pareto alternatives, scenario mismatch, and rollback."""

from datetime import datetime, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select

from smogshift.database import create_session_factory, create_sqlite_engine
from smogshift.database.models import (
    CandidatePlan,
    ForecastSnapshot,
    IndustryProfile,
    OptimizationRun,
    Organization,
    PlanAssignment,
    PlanScenarioMetric,
    PollutionScenario,
    ScenarioSet,
    ScenarioConcentration,
    SolverRunBinding,
    SolverStageResult,
    Task,
    WageProjectionRecord,
    WorkZone,
    Worker,
    WorkerSlotState,
    Worksite,
)
from smogshift.solver.contracts import Target
from smogshift.solver.cpsat_model import solve_target
from smogshift.solver.greedy import greedy
from smogshift.solver.persistence import filter_and_persist_pareto, persist_validated_candidate
from smogshift.solver.validator import ValidatedCandidate
from test_solver_core import fixture, request as make_request


def _upgrade_fresh_db(db_file: Path) -> None:
    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "migrations"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_file}")
    command.upgrade(cfg, "head")


def _seed_b04_db(session, data, now) -> dict[str, str]:
    org = data["organization_id"]
    site = data["site_id"]
    session.add(IndustryProfile(industry_id=data["industry_id"], industry_name=data["industry"]))
    session.add(Organization(organization_id=org, organization_name=org, industry_id=data["industry_id"]))
    session.commit()
    session.add(
        Worksite(
            site_id=site, organization_id=org, site_name=site,
            latitude=28.6, longitude=77.2, jurisdiction_id="DELHI_NCR",
        )
    )
    session.commit()
    for z in data["zones"]:
        session.add(WorkZone(zone_id=z["zone_id"], organization_id=org, site_id=site, zone_name=z["zone_id"], environment_type=z["zone_type"]))
    session.commit()
    for w in data["workers"]:
        session.add(Worker(worker_id=w["worker_id"], organization_id=org, display_name=w["display_name"], home_site_id=site))
    for t in data["tasks"]:
        session.add(Task(task_id=t["task_id"], organization_id=org, site_id=site, zone_id=t["zone_id"], task_name=t["task_name"], task_category="general", duration_minutes=t["duration_minutes"], required_workers=t["required_workers"]))
    session.add(
        ForecastSnapshot(
            forecast_id="F1", provider="open-meteo", model_name="cams_global",
            requested_lat=28.6, requested_lon=77.2, fetched_at=now,
            model_run_at="2026-12-08T00:00Z", native_resolution_km=40.0,
            native_interval_minutes=60, response_interval_minutes=60,
            raw_payload_hash="h1", source_url="https://air-quality-api.open-meteo.com",
        )
    )
    session.commit()
    session.add(ScenarioSet(scenario_set_id="SS1", base_forecast_id="F1", generator_version=data["scenario_set_version"], calibration_status="illustrative"))
    session.commit()
    sc_map = {}
    for idx, sc in enumerate(data["scenarios"]):
        sc_id = f"SC_{idx}"
        sc_map[sc["scenario_name"]] = sc_id
        session.add(PollutionScenario(scenario_id=sc_id, scenario_set_id="SS1", scenario_name=sc["scenario_name"], scenario_type="illustrative", shift_minutes=0, is_base=sc["is_base"]))
    session.flush()
    for sc in data["scenarios"]:
        for z,values in sc["pm25_tenths_ug_m3"].items():
            for t,value in enumerate(values):
                session.add(ScenarioConcentration(conc_id=f"{sc_map[sc['scenario_name']]}_{z}_{t}",
                    organization_id=org,scenario_id=sc_map[sc["scenario_name"]],zone_id=z,slot_index=t,
                    pollutant="PM2.5",concentration=value/10,unit="ug/m3",provenance_reference=sc["source_reference"]))
    session.commit()
    return sc_map



import json
from datetime import timedelta
from sqlalchemy import text, inspect, event
from sqlalchemy.exc import IntegrityError
from smogshift.solver.contracts import Candidate, Stage, SolveRequest, SolveResult, TargetAttempt
from smogshift.solver.cpsat_model import solve
from smogshift.solver.persistence import load_bound_request

TARGET=Target(b_paise=0,u_slots=1,t_score=1)

@pytest.fixture
def context(tmp_path):
    data,policy=fixture()
    data["forecast_reference"]="F1"
    # Deliberately make the adverse scenario exceed base: deterministic Z must differ.
    for s in data["scenarios"]:
        if not s["is_base"]:
            s["pm25_tenths_ug_m3"]={"A":[200]*4}
    data["workers"][0]["guaranteed_pay_paise"]=300
    db=tmp_path/"b04.db"
    _upgrade_fresh_db(db)
    engine=create_sqlite_engine(f"sqlite:///{db}")
    factory=create_session_factory(engine)
    with factory() as session:
        mapping=_seed_b04_db(session,data,datetime.now(timezone.utc))
        yield data,policy,session,mapping,factory
    engine.dispose()


def arguments(context, mode="robust", target=TARGET):
    d,p,s,m,f=context
    req=make_request(d,p,mode)
    candidate,_=solve_target(req,target)
    assert candidate is not None
    return dict(organization_id=d["organization_id"],run_id="RUN1",forecast_snapshot_id="F1",
                scenario_set_id="SS1",scenario_ids_by_name=m,request=req,target=target,
                candidate_or_validated=candidate)


@pytest.mark.parametrize("mode",["deterministic","robust"])
def test_exact_financial_scenario_and_stage_values(context,mode):
    d,p,s,m,f=context
    args=arguments(context,mode)
    candidate=args["candidate_or_validated"]
    plan=persist_validated_candidate(s,**args)
    s.commit()
    wages={w.worker_id:w for w in s.scalars(select(WageProjectionRecord)).all()}
    for worker in d["workers"]:
        row=wages[worker["worker_id"]]
        assert row.expected_pay_paise==200
        assert row.owed_pay_paise==worker["guaranteed_pay_paise"]
        assert row.projected_retained_pay_paise==candidate.actual_pay_paise[worker["worker_id"]]
        assert row.capped_baseline_preserved_paise==candidate.capped_pay_paise[worker["worker_id"]]
        assert row.potential_income_gap_paise==candidate.income_loss_paise[worker["worker_id"]]
    above=wages[d["workers"][0]["worker_id"]]
    assert (above.owed_pay_paise,above.projected_retained_pay_paise,above.capped_baseline_preserved_paise)==(300,300,200)
    assert plan.total_exposure_base==10800
    assert plan.total_exposure_worst==48000
    assert plan.maximum_worker_exposure==24000
    if mode=="deterministic":
        assert candidate.metrics["Z"]==10800 and candidate.metrics["M"]==5400
    metrics={row.scenario_id:row for row in s.scalars(select(PlanScenarioMetric)).all()}
    assert metrics[m["adverse"]].total_exposure==48000
    assert metrics[m["base"]].total_exposure==10800
    assert json.loads(metrics[m["adverse"]].worker_exposures_json)=={w["worker_id"]:24000 for w in d["workers"]}
    stages=s.scalars(select(SolverStageResult).order_by(SolverStageResult.stage_index)).all()
    assert len(stages)==len(candidate.stages)==10
    for row,stage in zip(stages,candidate.stages):
        assert (row.stage_name,row.direction,row.detail,row.solver_status)==(stage.name,stage.direction,stage.detail,stage.status)
        assert (row.objective_value,row.proven_bound,row.elapsed_seconds)==(stage.incumbent,stage.bound,stage.elapsed_seconds)
    assert stages[2].solver_status=="SKIPPED"
    assert plan.solver_status=="OPTIMAL" and plan.objective_bound is None
    run=s.get(OptimizationRun,"RUN1")
    assert run.started_at is None and run.finished_at is None
    binding=s.get(SolverRunBinding,"RUN1")
    assert json.loads(binding.evidence_json)["solver_elapsed_seconds"] is None
    assert load_bound_request(s,organization_id=d["organization_id"],run_id="RUN1")==args["request"]
    states=s.scalars(select(WorkerSlotState)).all()
    assert len(states)==len(candidate.slots)
    assignments=s.scalars(select(PlanAssignment)).all()
    assert sum(a.paid_minutes for a in assignments)==candidate.metrics["U"]*30


def test_distinct_targets_not_cross_filtered(context):
    d,p,s,m,f=context
    req=make_request(d,p)
    targets=(TARGET,Target(b_paise=250,u_slots=2,t_score=2))
    candidates=tuple(solve_target(req,t)[0] for t in targets)
    assert all(candidates)
    result=filter_and_persist_pareto(s,organization_id=d["organization_id"],run_id="RUN1",
        forecast_snapshot_id="F1",scenario_set_id="SS1",scenario_ids_by_name=m,request=req,
        targets=targets,candidates=candidates)
    s.commit()
    assert result["pareto_count"]==2
    plans=s.scalars(select(CandidatePlan)).all()
    assert {(x.target_b_paise,x.target_u_slots,x.target_t_score) for x in plans}=={(0,1,1),(250,2,2)}
    assert len(s.scalars(select(OptimizationRun)).all())==1
    assert all(x.pareto_status=="pareto_within_target" for x in plans)
    assert result["recommendation"] is None


@pytest.mark.parametrize("damage",["swapped","duplicate_ids","missing","coefficient","unit","duplicate_row","base_flag","version","provenance","organization"])
def test_exact_source_linkage_rejects_damage(context,damage):
    d,p,s,m,f=context
    args=arguments(context)
    if damage=="swapped": args["scenario_ids_by_name"]={"base":m["adverse"],"adverse":m["base"]}
    elif damage=="duplicate_ids": args["scenario_ids_by_name"]={name:m["base"] for name in m}
    elif damage=="missing": args["scenario_ids_by_name"]={"base":m["base"]}
    elif damage=="organization": args["organization_id"]="another-org"
    elif damage=="base_flag": s.get(PollutionScenario,m["base"]).is_base=False
    elif damage=="version": s.get(ScenarioSet,"SS1").generator_version="changed"
    else:
        row=s.scalars(select(ScenarioConcentration)).first()
        if damage=="coefficient": row.concentration+=0.1
        elif damage=="unit": row.unit="mg/m3"
        elif damage=="provenance": row.provenance_reference="different-source"
        else:
            s.add(ScenarioConcentration(conc_id="duplicate",organization_id=row.organization_id,
                scenario_id=row.scenario_id,zone_id=row.zone_id,slot_index=row.slot_index,pollutant=row.pollutant,
                concentration=row.concentration,unit=row.unit,provenance_reference=row.provenance_reference))
    s.flush()
    with pytest.raises(ValueError):
        persist_validated_candidate(s,**args)
    assert not s.scalars(select(OptimizationRun)).all()


def test_tamper_rejected_even_with_validated_wrapper(context):
    d,p,s,m,f=context
    args=arguments(context)
    c=args["candidate_or_validated"]
    bad=c.model_copy(update={"actual_pay_paise":{**c.actual_pay_paise,d["workers"][0]["worker_id"]:0}})
    args["candidate_or_validated"]=ValidatedCandidate(bad.model_dump_json(),args["request"].fingerprint)
    with pytest.raises(ValueError,match="rejected by independent validator"):
        persist_validated_candidate(s,**args)
    assert not s.scalars(select(CandidatePlan)).all()


def test_real_mid_write_failure_rolls_back_without_caller_rollback(context):
    d,p,s,m,f=context
    args=arguments(context)
    def fail(mapper,connection,target):
        raise RuntimeError("injected final wage write failure")
    event.listen(WageProjectionRecord,"before_insert",fail)
    try:
        with pytest.raises(RuntimeError,match="injected final"):
            persist_validated_candidate(s,**args)
    finally:
        event.remove(WageProjectionRecord,"before_insert",fail)
    # No session.rollback() repairs the assertion: service savepoint must undo all writes itself.
    for model in (OptimizationRun,CandidatePlan,SolverRunBinding,PlanAssignment,WorkerSlotState,PlanScenarioMetric,SolverStageResult,WageProjectionRecord):
        assert s.scalars(select(model)).all()==[]
    s.commit()
    with f() as other:
        assert other.scalars(select(OptimizationRun)).all()==[]
    assert persist_validated_candidate(s,**args) is not None
    s.rollback()
    with f() as other:
        assert other.scalars(select(OptimizationRun)).all()==[]


def test_immutable_binding_and_stale_coefficient_consumption(context):
    d,p,s,m,f=context
    args=arguments(context)
    persist_validated_candidate(s,**args)
    s.commit()
    for statement in ("UPDATE solver_run_bindings SET request_json='{}'", "DELETE FROM solver_run_bindings",
                      "UPDATE optimization_runs SET random_seed=8"):
        with pytest.raises(IntegrityError,match="immutable"):
            s.execute(text(statement))
        s.rollback()
    with pytest.raises(ValueError,match="organization-scoped"):
        load_bound_request(s,organization_id="other",run_id="RUN1")
    row=s.scalars(select(ScenarioConcentration)).first()
    row.concentration+=0.1
    s.commit()
    with pytest.raises(ValueError,match="coefficient"):
        load_bound_request(s,organization_id=d["organization_id"],run_id="RUN1")


def test_interrupted_stage_retains_candidate_and_fractional_bound(context):
    d,p,s,m,f=context
    args=arguments(context)
    c=args["candidate_or_validated"]
    first=c.stages[0].model_copy(update={"status":"FEASIBLE","bound":float(c.metrics["Z"])-0.5})
    unknown=Stage(name="M",status="UNKNOWN",incumbent=None,bound=None,elapsed_seconds=0.125,
                  direction="min",detail="Budget exhausted")
    args["candidate_or_validated"]=c.model_copy(update={"stages":(first,unknown),"daily_reference_slots":()})
    plan=persist_validated_candidate(s,**args)
    stages=s.scalars(select(SolverStageResult).order_by(SolverStageResult.stage_index)).all()
    assert plan.solver_status=="FEASIBLE" and plan.objective_bound is None
    assert stages[0].proven_bound==first.bound and stages[0].solver_status=="FEASIBLE"
    assert stages[1].objective_value is None and stages[1].proven_bound is None
    assert stages[1].detail=="Budget exhausted" and stages[1].elapsed_seconds==0.125


def test_real_solve_execution_evidence_and_timing(context):
    d,p,s,m,f=context
    req=make_request(d,p)
    started=datetime.now(timezone.utc)
    result=solve(req)
    assert result.candidates_for_validation
    targets=tuple(dict.fromkeys(t.target.model_dump_json() for t in result.target_attempts))
    targets=tuple(Target.model_validate_json(t) for t in targets)
    persisted=filter_and_persist_pareto(s,organization_id=d["organization_id"],run_id="RUN1",
        forecast_snapshot_id="F1",scenario_set_id="SS1",scenario_ids_by_name=m,request=req,
        targets=targets,candidates=result.candidates_for_validation,execution=result,execution_started_at=started)
    assert persisted["persisted_plan_ids"]
    binding=s.get(SolverRunBinding,"RUN1")
    evidence=json.loads(binding.evidence_json)
    assert evidence["execution"]==result.model_dump(mode="json")
    assert evidence["solver_elapsed_seconds"]==result.elapsed_seconds
    run=s.get(OptimizationRun,"RUN1")
    assert (run.finished_at-run.started_at).total_seconds()==pytest.approx(result.elapsed_seconds,abs=0.000001)
    assert run.time_limit_seconds==5 # integer ceiling; exact 4.8 remains in request budget
    assert SolveRequest.model_validate_json(binding.request_json)==req


@pytest.mark.parametrize("status",["SKIPPED","UNKNOWN","INFEASIBLE","MODEL_INVALID"])
def test_false_status_evidence_rejected_before_writes(context,status):
    d,p,s,m,f=context
    args=arguments(context)
    c=args["candidate_or_validated"]
    index=2 if status=="SKIPPED" else 1
    bad=c.stages[index].model_copy(update={"status":status,"incumbent":123,"bound":123.25})
    args["candidate_or_validated"]=c.model_copy(update={"stages":c.stages[:index]+(bad,)})
    with pytest.raises(ValueError,match="stage"):
        persist_validated_candidate(s,**args)
    assert not s.scalars(select(OptimizationRun)).all()


def test_false_execution_duration_rejected(context):
    d,p,s,m,f=context
    args=arguments(context)
    c=args["candidate_or_validated"]
    result=SolveResult(request_hash=args["request"].fingerprint,candidates_for_validation=(c,),
        discovery=(),target_attempts=(TargetAttempt(target=TARGET,candidate_id=c.candidate_id,stages=c.stages),),
        status="AWAITING_INDEPENDENT_VALIDATION",elapsed_seconds=0.,validation_reserve_seconds=1.5,notices=())
    with pytest.raises(ValueError,match="shorter than recorded stages"):
        persist_validated_candidate(s,**args,execution=result)
    assert not s.scalars(select(OptimizationRun)).all()


def test_cached_source_cannot_hide_external_change(context):
    d,p,s,m,f=context
    args=arguments(context)
    persist_validated_candidate(s,**args)
    s.commit()
    retained=s.scalars(select(ScenarioConcentration)).first()
    original=retained.concentration
    s.commit()  # expire_on_commit=False intentionally retains stale ORM attributes.
    with f() as other:
        row=other.get(ScenarioConcentration,retained.conc_id)
        row.concentration+=0.1
        other.commit()
    assert retained.concentration==original
    with pytest.raises(ValueError,match="coefficient"):
        load_bound_request(s,organization_id=d["organization_id"],run_id="RUN1")


def test_0004_preserves_populated_0003_and_metadata(tmp_path):
    from sqlalchemy import MetaData, insert
    from smogshift.database.models import Base
    from alembic.migration import MigrationContext
    from alembic.autogenerate import compare_metadata
    db=tmp_path/"legacy.db"
    cfg=Config(str(Path(__file__).resolve().parents[1]/"alembic.ini"))
    cfg.set_main_option("script_location",str(Path(__file__).resolve().parents[1]/"migrations"))
    cfg.set_main_option("sqlalchemy.url",f"sqlite:///{db}")
    command.upgrade(cfg,"0003")
    engine=create_sqlite_engine(f"sqlite:///{db}")
    reflected=MetaData()
    reflected.reflect(bind=engine)
    t_map=reflected.tables
    d,p=fixture()
    now=datetime.now(timezone.utc)
    org=d["organization_id"]
    site=d["site_id"]
    def _ins(tbl_name, **vals):
        ref_tbl = t_map[tbl_name]
        orm_tbl = Base.metadata.tables[tbl_name]
        row = {}
        for col in ref_tbl.columns:
            if col.name in vals:
                row[col.name] = vals[col.name]
            elif col.name in orm_tbl.columns and orm_tbl.columns[col.name].default is not None:
                arg = orm_tbl.columns[col.name].default.arg
                row[col.name] = arg(None) if callable(arg) else arg
        conn.execute(insert(ref_tbl).values(**row))

    with engine.begin() as conn:
        _ins("industry_profiles", industry_id=d["industry_id"], industry_name=d["industry"])
        _ins("organizations", organization_id=org, organization_name=org, industry_id=d["industry_id"])
        _ins("worksites", site_id=site, organization_id=org, site_name=site, latitude=28.6, longitude=77.2, jurisdiction_id="DELHI_NCR")
        for z in d["zones"]:
            _ins("work_zones", zone_id=z["zone_id"], organization_id=org, site_id=site, zone_name=z["zone_id"], environment_type=z["zone_type"])
        for w in d["workers"]:
            _ins("workers", worker_id=w["worker_id"], organization_id=org, display_name=w["display_name"], home_site_id=site)
        for tk in d["tasks"]:
            _ins("tasks", task_id=tk["task_id"], organization_id=org, site_id=site, zone_id=tk["zone_id"], task_name=tk["task_name"], task_category="general", duration_minutes=tk["duration_minutes"], required_workers=tk["required_workers"])
        _ins("forecast_snapshots", forecast_id="F1", provider="open-meteo", model_name="cams_global", requested_lat=28.6, requested_lon=77.2, fetched_at=now, model_run_at="2026-12-08T00:00Z", native_resolution_km=40.0, native_interval_minutes=60, response_interval_minutes=60, raw_payload_hash="h1", source_url="https://air-quality-api.open-meteo.com")
        _ins("scenario_sets", scenario_set_id="SS1", base_forecast_id="F1", generator_version=d["scenario_set_version"], calibration_status="illustrative")
        for idx,sc in enumerate(d["scenarios"]):
            sc_id=f"SC_{idx}"
            _ins("pollution_scenarios", scenario_id=sc_id, scenario_set_id="SS1", scenario_name=sc["scenario_name"], scenario_type="illustrative", shift_minutes=0, is_base=sc["is_base"])
            for z,values in sc["pm25_tenths_ug_m3"].items():
                for slot_i,val in enumerate(values):
                    _ins("scenario_concentrations", conc_id=f"{sc_id}_{z}_{slot_i}", organization_id=org, scenario_id=sc_id, zone_id=z, slot_index=slot_i, pollutant="PM2.5", concentration=val/10, unit="ug/m3", provenance_reference=sc["source_reference"])
        _ins("optimization_runs", run_id="old", organization_id=org, planning_start="old-start", planning_end="old-end", forecast_snapshot_id="F1", scenario_set_id="SS1", regulatory_snapshot_id="old-reg", input_snapshot_hash="old-hash", solver_version="legacy")
        _ins("candidate_plans", plan_id="old-plan", organization_id=org, run_id="old", target_b_paise=0, target_u_slots=1, target_t_score=1, total_exposure_base=100, total_exposure_worst=200, maximum_worker_exposure=150, projected_retained_pay=200, priority_weighted_completion=1, solver_status="FEASIBLE")
        _ins("solver_stage_results", stage_result_id="old-stage", organization_id=org, plan_id="old-plan", stage_index=0, solver_status="FEASIBLE", objective_value=200, proven_bound=100, elapsed_ms=125)
        _ins("wage_projections", wage_proj_id="old-wage", organization_id=org, plan_id="old-plan", worker_id=d["workers"][0]["worker_id"], expected_pay_paise=200, owed_pay_paise=300, projected_retained_pay_paise=350, potential_income_gap_paise=0)
    engine.dispose()
    command.upgrade(cfg,"head")
    engine=create_sqlite_engine(f"sqlite:///{db}")
    with create_session_factory(engine)() as s:
        row=s.get(SolverStageResult,"old-stage")
        assert (row.objective_value,row.proven_bound,row.elapsed_ms)==(200,100,125)
        assert row.stage_name is None and row.direction is None and row.elapsed_seconds is None and row.detail is None
        w=s.get(WageProjectionRecord,"old-wage")
        assert (w.owed_pay_paise,w.projected_retained_pay_paise,w.capped_baseline_preserved_paise)==(300,350,200)
        assert not s.scalars(select(SolverRunBinding)).all()
        with pytest.raises(ValueError,match="Missing"):
            load_bound_request(s,organization_id=d["organization_id"],run_id="old")
        assert s.execute(text("PRAGMA foreign_key_check")).all()==[]
    with engine.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn),Base.metadata)==[]
    engine.dispose()



def test_second_adaptive_alternative_failure_rolls_back_entire_run(context):
    d,p,s,m,f=context
    req=make_request(d,p)
    targets=(TARGET,Target(b_paise=250,u_slots=2,t_score=2))
    candidates=tuple(solve_target(req,t)[0] for t in targets)
    inserted=[]
    def fail_second_plan(mapper,connection,row):
        inserted.append(row.plan_id)
        if len(set(inserted))==2:
            raise RuntimeError("second alternative failed")
    event.listen(WageProjectionRecord,"before_insert",fail_second_plan)
    try:
        with pytest.raises(RuntimeError,match="second alternative failed"):
            filter_and_persist_pareto(s,organization_id=d["organization_id"],run_id="RUN1",
                forecast_snapshot_id="F1",scenario_set_id="SS1",scenario_ids_by_name=m,
                request=req,targets=targets,candidates=candidates)
    finally:
        event.remove(WageProjectionRecord,"before_insert",fail_second_plan)
    assert len(set(inserted))==2
    for model in (OptimizationRun,CandidatePlan,SolverRunBinding,PlanAssignment,WorkerSlotState,
                  PlanScenarioMetric,SolverStageResult,WageProjectionRecord):
        assert s.scalars(select(model)).all()==[]
    s.commit()
    with f() as other:
        assert other.scalars(select(OptimizationRun)).all()==[]
