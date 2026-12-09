"""Stage semantics, cold-start protection, policy boundaries and time-budget regression tests."""
import time

import pytest
from smogshift.solver.contracts import Stage, Target
from smogshift.solver import cpsat_model
from test_solver_core import fixture, request, run, auth, disabled


def test_daily_before_cumulative_and_cold_start_no_worsening(monkeypatch):
    data,policy=fixture(two_zones=True)
    data["workers"][0]["history_ug_h_m3"]=[100.]*7
    policy["workers"][0]["comparable_history"]=True
    cold=data["workers"][1]["worker_id"]
    observed={}
    original=cpsat_model._stage

    def capture(model,name,direction,seconds,seed):
        solver,stage=original(model,name,direction,seconds,seed)
        if name=="M" and solver is not None:
            observed.update({s.scenario_name:solver.value(model.exposure[cold,s.scenario_name])
                             for s in model.inputs.scenarios})
        return solver,stage

    monkeypatch.setattr(cpsat_model,"_stage",capture)
    candidate,_=run(data,policy)
    names=[s.name for s in candidate.stages]
    assert names==["Z","M","F","B","G","S01","S02","S03","S04","S05"]
    assert all(candidate.exposure_scaled[cold][s] <= value for s,value in observed.items())
    assert observed
    assert candidate.metrics["F"] >= 700*600
    for stage in candidate.stages:
        if stage.status=="OPTIMAL":
            assert candidate.metrics[stage.name]==stage.incumbent
            assert stage.incumbent==round(stage.bound)


def test_unknown_stage_keeps_incumbent_and_feasible_bound(monkeypatch):
    data,policy=fixture()
    data["workers"][0]["history_ug_h_m3"]=[0.]*7
    policy["workers"][0]["comparable_history"]=True
    original=cpsat_model._stage

    def interrupt(model,name,direction,seconds,seed):
        if name=="F":
            return None,Stage(name=name,status="UNKNOWN",incumbent=None,bound=None,
                              elapsed_seconds=0.,direction=direction)
        solver,stage=original(model,name,direction,seconds,seed)
        if name=="M":
            stage=stage.model_copy(update={"status":"FEASIBLE"})
        return solver,stage

    monkeypatch.setattr(cpsat_model,"_stage",interrupt)
    candidate,stages=run(data,policy)
    assert candidate is not None
    assert stages[-1].status=="UNKNOWN"
    assert stages[-2].status=="FEASIBLE"
    assert candidate.metrics["M"]<=stages[-2].incumbent
    assert candidate.validation_status=="pending_independent_validation"


def test_model_invalid_is_exposed(monkeypatch):
    data,policy=fixture()
    def invalid(*args):
        return None,Stage(name="Z",status="MODEL_INVALID",incumbent=None,bound=None,
                          elapsed_seconds=0.,direction="min",detail="test invalid model")
    monkeypatch.setattr(cpsat_model,"_stage",invalid)
    with pytest.raises(ValueError,match="MODEL_INVALID"):
        run(data,policy)


def test_candidate_targets_are_independent():
    data,policy=fixture()
    high,_=run(data,policy,Target(b_paise=100,u_slots=2,t_score=2))
    impossible,stages=run(data,policy,Target(b_paise=1000,u_slots=2,t_score=2))
    low,_=run(data,policy,Target(b_paise=0,u_slots=0,t_score=0))
    assert high is not None and low is not None
    assert impossible is None and stages[0].status=="INFEASIBLE"
    assert high.request_hash==low.request_hash
    assert high.candidate_id!=low.candidate_id


def test_break_trigger_and_absent_worker():
    data,policy=fixture()
    task=data["tasks"][0]
    task.update(essential=True,duration_minutes=120,required_workers=1)
    policy["workers"][0]["duty"]["value"].update(break_trigger_work_slots=4,required_break_slots=1)
    policy["workers"][1]["duty"]["value"]["attendance"]=[False]*4
    candidate,stages=run(data,policy)
    assert candidate is None and stages[0].status=="INFEASIBLE"
    task["duration_minutes"]=90
    candidate,_=run(data,policy)
    assert candidate is not None
    absent=data["workers"][1]["worker_id"]
    assert all(s.state=="off_duty" and s.zone_id is None for s in candidate.slots if s.worker_id==absent)


def test_rounding_and_extra_earnings():
    data,policy=fixture()
    for worker in data["workers"]:
        worker.update(hourly_rate_paise=101,rate_paise=101,baseline_pay_paise=0)
    candidate,stages=run(data,policy)
    # Two one-slot tasks can be allocated together so exact total pay remains representable.
    assert candidate is not None
    data["workers"][1]["skills"]=["other"]
    data["tasks"]=data["tasks"][:1]
    policy["tasks"]=policy["tasks"][:1]
    candidate,stages=run(data,policy)
    assert candidate is None and stages[0].status=="INFEASIBLE"
    policy["workers"][0]["pay"]["value"]["rounding"]="half_up"
    candidate,_=run(data,policy)
    assert candidate.actual_pay_paise[data["workers"][0]["worker_id"]]==51
    assert candidate.metrics["B"]==0


def test_preferences_stability_and_overtime():
    data,policy=fixture()
    policy["workers"][0]["preferred_slots"]=auth([1,2])
    policy["workers"][0]["overtime"]=auth(dict(regular_work_slots=1,maximum_work_slots=2))
    policy["tasks"][0]["preferred_slots"]=auth([2])
    candidate,_=run(data,policy)
    assert all(k in candidate.metrics for k in ("S01","S02","S03","S04","S05"))
    assert candidate.metrics["S02"]==0


def test_build_deadline_and_default_budget():
    data,policy=fixture()
    req=request(data,policy)
    with pytest.raises(TimeoutError):
        cpsat_model.build_model(req,deadline=time.monotonic()-1)
    from smogshift.solver.contracts import Budget
    assert Budget().total_seconds==30.
    assert Budget().refinement_seconds==3.
    assert Budget().validation_seconds==1.5


@pytest.mark.parametrize("field",["working_states","payable_states"])
def test_duplicate_activity_policies_rejected(field):
    data,policy=fixture()
    group="duty" if field=="working_states" else "pay"
    policy["workers"][0][group]["value"][field]=["on_task","on_task"]
    with pytest.raises(ValueError,match="Duplicate"):
        run(data,policy)



def test_travel_time_and_off_duty_cannot_teleport():
    data,policy=fixture(two_zones=True)
    data["workers"]=data["workers"][:1]
    policy["workers"]=policy["workers"][:1]
    wid=data["workers"][0]["worker_id"]
    tid=data["tasks"][1]["task_id"]
    policy["locked_assignments"]=[[wid,tid,0]]
    candidate,stages=run(data,policy)
    assert candidate is None and stages[0].status=="INFEASIBLE"
    policy["locked_assignments"]=[[wid,tid,1]]
    candidate,_=run(data,policy)
    assert candidate is not None
    assert candidate.slots[0].state=="travel" and candidate.slots[0].zone_id=="A"
    policy["workers"][0]["duty"]["value"]["attendance"]=[False,True,True,True]
    candidate,stages=run(data,policy)
    assert candidate is None and stages[0].status=="INFEASIBLE"


def test_adaptive_targets_preserve_anchors_and_reject_unproven_midpoints(monkeypatch):
    from types import SimpleNamespace
    data,policy=fixture()
    req=request(data,policy).model_copy(update={"max_targets":3})
    anchors={"T":(10,8,9),"B":(100,2,3),"Z":(5,1,1)}
    proposals=[]
    def model(request,target=None,**kwargs):
        return SimpleNamespace(objectives={"B":"B","U":"U","T":"T","Z":"Z"},target=target)
    def stage(m,name,direction,seconds,seed):
        if name=="Z" and m.target != req.materialize()[1].discovery_floor:
            proposals.append(m.target)
            return None,Stage(name=name,status="UNKNOWN",incumbent=None,bound=None,
                              elapsed_seconds=0.,direction=direction)
        values=dict(zip(("B","U","T"),anchors[name]))
        solver=SimpleNamespace(value=lambda key:values[key])
        return solver,Stage(name=name,status="OPTIMAL",incumbent=0,bound=0.,
                            elapsed_seconds=0.,direction=direction)
    monkeypatch.setattr(cpsat_model,"build_model",model)
    monkeypatch.setattr(cpsat_model,"_stage",stage)
    targets,records=cpsat_model.discover_targets(req)
    assert targets[0]==Target(b_paise=100,u_slots=2,t_score=3)
    assert targets[1]==Target(b_paise=5,u_slots=1,t_score=1)
    assert all(t not in targets for t in proposals)
    assert any(r.status=="UNKNOWN" for r in records)


def test_job_allocations_preserve_phase_and_validation_reserves(monkeypatch):
    data,policy=fixture()
    req=request(data,policy)
    targets=tuple(Target(b_paise=i,u_slots=1,t_score=1) for i in range(3))
    monkeypatch.setattr(cpsat_model,"discover_targets",lambda request:(targets,()))
    seen=[]
    def candidate(request,target,*,allocations):
        seen.append(allocations)
        return None,()
    monkeypatch.setattr(cpsat_model,"solve_target",candidate)
    result=cpsat_model.solve(req)
    assert len(result.target_attempts)==3
    assert sum(a[0] for a in seen)<=req.budget.exposure_seconds
    assert sum(a[1] for a in seen)<=req.budget.fairness_seconds
    assert sum(a[2] for a in seen)<=req.budget.refinement_seconds
    assert result.validation_reserve_seconds==1.5
    assert result.deliverable_candidates==()


@pytest.mark.parametrize("restriction",["duty_zone","maximum_work","unavailable","duplicate_backlog"])
def test_remaining_mandatory_boundaries(restriction):
    data,policy=fixture()
    task=data["tasks"][0]
    task.update(essential=True,required_workers=2,duration_minutes=120)
    if restriction=="duty_zone":
        data["workers"][0]["prohibited_zones"]=["A"]
    elif restriction=="maximum_work":
        data["workers"][0]["maximum_work_minutes"]=90
    elif restriction=="unavailable":
        policy["workers"][0]["duty"]["value"]["attendance"]=[False]*4
    else:
        for item,task_input in zip(policy["tasks"],data["tasks"]):
            item["backlog"]=auth(dict(demand_id="SAME",remaining_slots=4,consumed=False))
            task_input.update(backlog_ready=True,essential=True)
    candidate,stages=run(data,policy)
    assert candidate is None and stages[0].status=="INFEASIBLE"


def test_paid_waiting_state_requires_pay_and_counts_exposure():
    data,policy=fixture()
    req=request(data,policy)
    model=cpsat_model.build_model(req)
    wid=data["workers"][0]["worker_id"]
    model.cp.add(model.state[wid,"idle_paid",0]==1)
    from ortools.sat.python import cp_model
    solver=cp_model.CpSolver()
    solver.parameters.max_time_in_seconds=2.
    assert solver.solve(model.cp)==cp_model.INFEASIBLE
    policy["workers"][0]["pay"]["value"]["payable_states"].append("idle_paid")
    model=cpsat_model.build_model(request(data,policy))
    model.cp.add(model.state[wid,"idle_paid",0]==1)
    assert solver.solve(model.cp) in (cp_model.FEASIBLE,cp_model.OPTIMAL)
    assert solver.value(model.exposure[wid,"base"])==30*(10+80+10+80)
    assert solver.value(model.earned[wid])>=50
