"""Targeted mathematical acceptance with independent tiny exhaustive schedule enumeration."""
import itertools
import time

import pytest
from pydantic import ValidationError
from smogshift.core.inputs import OptimizationInput
from smogshift.fixtures.synthetic import generate_industry_fixture
from smogshift.solver.contracts import SolverPolicy, SolveRequest, Budget, Target
from smogshift.solver.cpsat_model import build_model, solve_target, solve
from ortools.sat.python import cp_model


def auth(value):
    return dict(mode="authorized",value=value,evidence="explicit synthetic assumption")


def disabled():
    return dict(mode="disabled",value=None,evidence="explicitly inapplicable in this simulation")


def fixture(two_zones=False):
    data = generate_industry_fixture("Construction",small=True)
    data["workers"] = data["workers"][:2]
    data["tasks"] = data["tasks"][:2]
    data.update(slot_count=4,dependencies=[],baseline_assignments=[])
    for worker in data["workers"]:
        worker.update(skills=["skill","role_a","role_b"],available_from="08:00",available_until="10:00",
            hourly_rate_paise=100,rate_paise=100,baseline_pay_paise=200,guaranteed_pay_paise=0,
            maximum_work_minutes=120,maximum_continuous_slots=4,minimum_break_slots=0,
            history_ug_h_m3=[None]*7,home_zone_id="A")
    data["zones"] = [dict(zone_id=z,zone_type="outdoor",capacity=2) for z in (["A","B"] if two_zones else ["A"])]
    data["travel_slots"] = {a["zone_id"]:{b["zone_id"]:int(a!=b) for b in data["zones"]} for a in data["zones"]}
    for index,task in enumerate(data["tasks"]):
        task.update(zone_id="B" if two_zones and index else "A",zone_type="outdoor",required_skill="skill",
                    duration_minutes=30,required_workers=1,priority=1,earliest_slot=0,end_slot=4,
                    eligibility=["eligible"]*4,resource_demand={},alternative_paid_work=False,
                    backlog_ready=False,essential=False,fixed_crew=False,splittable=False,
                    minimum_segment_slots=1,role_requirements={})
    data["resources"]={}
    data["scenarios"] = [
        dict(scenario_name="base",is_base=True,calibration_status="illustrative",source_reference="synthetic",
             pm25_tenths_ug_m3={z["zone_id"]:[10,80,10,80] if z["zone_id"]=="A" else [50,10,50,10] for z in data["zones"]}),
        dict(scenario_name="adverse",is_base=False,calibration_status="illustrative",source_reference="synthetic",
             pm25_tenths_ug_m3={z["zone_id"]:[10,20,10,20] if z["zone_id"]=="A" else [100,100,100,100] for z in data["zones"]})]
    policy = dict(version="solver-policy-v1",simulation_only=True,discovery_floor=dict(b_paise=0,u_slots=1,t_score=1),evidence="synthetic test assumptions",
        locked_assignments=[],workers=[],tasks=[],travel=[])
    for worker in data["workers"]:
        policy["workers"].append(dict(worker_id=worker["worker_id"],
            duty=auth(dict(attendance=[True]*4,rest_zones=["A","B"] if two_zones else ["A"],waiting_zones=["A","B"] if two_zones else ["A"],
                          working_states=["on_task","travel"],break_trigger_work_slots=5,required_break_slots=0)),
            pay=auth(dict(formula="hourly_verified_floor",payable_states=["on_task"],rounding="exact",
                          additive_allowance_paise=0,allowance_evidence="explicit zero")),
            outdoor_limit=disabled(),exposure_cap_scaled=disabled(),overtime=disabled(),
            preferred_slots=disabled(),comparable_history=False))
    for task in data["tasks"]:
        policy["tasks"].append(dict(task_id=task["task_id"],team_skills=auth({}),maximum_segments=auth(1),
            alternative=disabled(),backlog=disabled(),preferred_slots=disabled(),
            scenario_eligibility=auth({s["scenario_name"]:[True]*4 for s in data["scenarios"]})))
    if two_zones:
        policy["travel"]=[dict(origin="A",destination="B",exposure_zones=["A"]),
                          dict(origin="B",destination="A",exposure_zones=["B"])]
    return data,policy


def request(data,policy,mode="robust"):
    inputs=OptimizationInput.model_validate(data)
    # JSON parsing accepts the immutable tuple representation.
    import json
    contract=SolverPolicy.model_validate_json(json.dumps(policy))
    return SolveRequest.bind(inputs,contract,mode=mode,seed=7,
        budget=Budget(discovery_seconds=0.3,exposure_seconds=1.,fairness_seconds=1.,
                      refinement_seconds=1.,validation_seconds=1.5))


def run(data,policy,target=Target(b_paise=0,u_slots=1,t_score=1),mode="robust"):
    return solve_target(request(data,policy,mode),target)


def test_sparse_rejection_and_staffing_boundary():
    data,policy=fixture()
    first=data["tasks"][0]
    first.update(essential=True,required_workers=2)
    data["workers"][1]["skills"]=["other"]
    candidate,stages=run(data,policy)
    assert candidate is None and stages[0].status=="INFEASIBLE"
    first["required_workers"]=1
    candidate,_=run(data,policy)
    assert candidate is not None
    assert first["task_id"] in candidate.selected_tasks
    model=build_model(request(data,policy))
    assert not any(w==data["workers"][1]["worker_id"] for w,j,t in model.x)


@pytest.mark.parametrize("damage",["policy","unknown_pay","formula","alternative","scenario","overflow","operational"])
def test_fail_closed_input_policies(damage):
    data,policy=fixture()
    if damage=="policy":
        policy["workers"][0]["exposure_cap_scaled"]=dict(mode="missing",value=None,evidence="")
    elif damage=="unknown_pay":
        data["workers"][0].update(baseline_pay_paise=None)
    elif damage=="formula":
        policy["workers"][0]["pay"]["value"]["formula"]="daily_prorata"
    elif damage=="alternative":
        data["tasks"][0]["alternative_paid_work"]=True
    elif damage=="scenario":
        policy["tasks"][0]["scenario_eligibility"]["value"].pop("adverse")
    elif damage=="overflow":
        data["workers"][0]["baseline_pay_paise"]=2**62
    else:
        policy["simulation_only"]=False
    with pytest.raises(ValueError):
        run(data,policy)


def test_h11_nonexclusive_and_h30_distinct_roles():
    data,policy=fixture()
    data["workers"][1]["skills"]=["skill"]
    task=data["tasks"][0]
    task["essential"]=True
    policy["tasks"][0]["team_skills"]=auth({"role_a":1,"role_b":1})
    candidate,_=run(data,policy)
    assert candidate is not None  # One worker may possess both team skills.
    task.update(required_workers=2,role_requirements={"role_a":1,"role_b":1})
    candidate,stages=run(data,policy)
    assert candidate is None and stages[0].status=="INFEASIBLE"
    data["workers"][1]["skills"].append("role_b")
    assert run(data,policy)[0] is not None


def test_owed_floor_and_d106_actual_pay_separation():
    data,policy=fixture()
    data["workers"][0].update(guaranteed_pay_paise=1200,baseline_pay_paise=600)
    data["workers"][1].update(skills=["other"],baseline_pay_paise=600)
    candidate,_=run(data,policy)
    first,second=[w["worker_id"] for w in data["workers"]]
    assert candidate.actual_pay_paise[first]==1200
    assert candidate.capped_pay_paise[first]==600
    assert candidate.capped_pay_paise[second]==0
    assert candidate.metrics["B"]==600
    assert candidate.income_loss_paise[second]==600


@pytest.mark.parametrize("constraint",["regulatory","scenario","capacity","resource","exposure","outdoor","break","backlog","lock"])
def test_mandatory_infeasible_cases(constraint):
    data,policy=fixture()
    task=data["tasks"][0]
    task.update(essential=True,duration_minutes=120,required_workers=2,minimum_segment_slots=4)
    if constraint=="regulatory":
        task["eligibility"][1]="prohibited"
    elif constraint=="scenario":
        policy["tasks"][0]["scenario_eligibility"]["value"]["adverse"][1]=False
    elif constraint=="capacity":
        data["zones"][0]["capacity"]=1
    elif constraint=="resource":
        data["resources"]={"tool":1}
        task["resource_demand"]={"tool":2}
    elif constraint=="exposure":
        policy["workers"][0]["exposure_cap_scaled"]=auth(0)
    elif constraint=="outdoor":
        policy["workers"][0]["outdoor_limit"]=auth(3)
    elif constraint=="break":
        data["workers"][0].update(maximum_continuous_slots=2,minimum_break_slots=1)
    elif constraint=="backlog":
        policy["tasks"][0]["backlog"]=auth(dict(demand_id="D",remaining_slots=3,consumed=False))
        task["backlog_ready"]=True
    else:
        policy["locked_assignments"]=[[data["workers"][0]["worker_id"],data["tasks"][1]["task_id"],0]]
    candidate,stages=run(data,policy)
    assert candidate is None and stages[0].status=="INFEASIBLE"


def test_h28_splittable_and_precedence():
    data,policy=fixture()
    task=data["tasks"][0]
    task.update(essential=True,splittable=True,duration_minutes=60,eligibility=["eligible","prohibited","eligible","prohibited"])
    policy["tasks"][0]["maximum_segments"]=auth(2)
    candidate,_=run(data,policy)
    assert candidate is not None
    task["minimum_segment_slots"]=2
    candidate,stages=run(data,policy)
    assert candidate is None and stages[0].status=="INFEASIBLE"
    task.update(minimum_segment_slots=1)
    data["tasks"][1].update(essential=True,end_slot=2)
    data["dependencies"]=[dict(predecessor_task_id=task["task_id"],successor_task_id=data["tasks"][1]["task_id"],lag_slots=0)]
    candidate,stages=run(data,policy)
    assert candidate is None and stages[0].status=="INFEASIBLE"


def test_fixed_crew_cannot_swap_across_attendance():
    data,policy=fixture()
    task=data["tasks"][0]
    task.update(essential=True,duration_minutes=60,earliest_slot=0,end_slot=2,fixed_crew=True)
    policy["workers"][0]["duty"]["value"]["attendance"]=[True,False,False,False]
    policy["workers"][1]["duty"]["value"]["attendance"]=[False,True,False,False]
    candidate,stages=run(data,policy)
    assert candidate is None and stages[0].status=="INFEASIBLE"
    task["fixed_crew"]=False
    assert run(data,policy)[0] is not None


def test_policy_hash_binding_and_pending_delivery():
    data,policy=fixture()
    req=request(data,policy)
    old=req.fingerprint
    policy["workers"][0]["exposure_cap_scaled"]=auth(100000)
    assert req.fingerprint==old
    assert request(data,policy).fingerprint!=old
    result=solve(req)
    assert result.candidates_for_validation
    assert result.deliverable_candidates==()
    assert result.status=="AWAITING_INDEPENDENT_VALIDATION"
    assert result.validation_reserve_seconds >= 1.4
    assert all(c.validation_status=="pending_independent_validation" for c in result.candidates_for_validation)


@pytest.mark.parametrize("mode",["deterministic","robust"])
def test_tiny_exhaustive_path_oracle(mode):
    data,policy=fixture(two_zones=True)
    data["workers"]=data["workers"][:1]
    policy["workers"]=policy["workers"][:1]
    worker=data["workers"][0]
    worker["baseline_pay_paise"]=200
    # Enumerate all 4-slot location paths and optional one-slot tasks independently.
    # Actions: wait, work at current zone, or travel. A break has identical exposure/pay
    # to wait in this fixture, so it does not create a different objective vector.
    outcomes=[]
    for actions in itertools.product(("wait","work","travel"),repeat=4):
        zone="A"; completed=set(); exposures=[0,0]; valid=True
        for slot,action in enumerate(actions):
            for si,scenario in enumerate(data["scenarios"]):
                exposures[si]+=30*scenario["pm25_tenths_ug_m3"][zone][slot]
            if action=="work":
                tid=0 if zone=="A" else 1
                if tid in completed:
                    valid=False
                completed.add(tid)
            elif action=="travel":
                zone="B" if zone=="A" else "A"
        if valid and completed:
            z=exposures[0] if mode=="deterministic" else max(exposures)
            actual=50*len(completed); preserved=min(200,actual)
            loss_bps=(10000*(200-preserved)+199)//200
            outcomes.append((z,z,-preserved,loss_bps,-len(completed),0,len(completed),0,0))
    candidate,_=run(data,policy,mode=mode)
    assert candidate is not None
    measured=candidate.metrics
    value=(measured["Z"],measured["M"],-measured["B"],measured["G"],-measured["S01"],
           measured["S02"],measured["S03"],measured["S04"],measured["S05"])
    assert value==min(outcomes)
    assert len(candidate.slots)==4
    assert candidate.exposure_scaled[worker["worker_id"]].keys()=={"base","adverse"}


def test_zero_baseline_and_history_stage_skip():
    data,policy=fixture()
    for worker in data["workers"]:
        worker["baseline_pay_paise"]=0
    candidate,_=run(data,policy)
    assert candidate.metrics["B"]==0 and candidate.metrics["G"]==0
    assert next(s for s in candidate.stages if s.name=="F").status=="SKIPPED"

