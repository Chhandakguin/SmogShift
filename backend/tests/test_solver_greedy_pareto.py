import json
import pytest
from test_solver_core import fixture,request,auth
from smogshift.solver.contracts import Candidate,Target,Slot
from smogshift.solver.cpsat_model import solve_target
from smogshift.solver.greedy import greedy
from smogshift.solver.pareto import filter_candidates,scenario_diagnostics
from smogshift.solver.validator import candidate_from_slots,validate_candidate,ValidatedCandidate,reconstruct

TARGET=Target(b_paise=0,u_slots=1,t_score=1)

@pytest.mark.parametrize("transit",[False,True])
def test_greedy_real_validated_schedule(transit):
    d,p=fixture(two_zones=transit)
    d["tasks"][1]["essential"]=True
    r=request(d,p)
    result=greedy(r,TARGET)
    assert result.status=="VALIDATED_SIMULATION",result.detail
    c=Candidate.model_validate_json(result.candidate.candidate_json)
    assert validate_candidate(r,c,expected_target=TARGET).is_valid
    assert d["tasks"][1]["task_id"] in c.selected_tasks
    if transit:
        assert any(s.state=="travel" for s in c.slots)

def test_greedy_distinct_roles_nonexclusive_skills_and_negative():
    d,p=fixture()
    d["tasks"][0].update(essential=True,required_workers=2,role_requirements={"role_a":1,"role_b":1})
    p["tasks"][0]["team_skills"]=auth({"role_a":2,"role_b":2})
    result=greedy(request(d,p),TARGET)
    assert result.candidate is not None,result.detail
    d["workers"][1]["skills"]=["other"]
    result=greedy(request(d,p),TARGET)
    assert result.candidate is None
    assert result.status=="NO_VALIDATED_CANDIDATE"

def test_greedy_unknown_timeout_and_unmet_target():
    r=request(*fixture())
    assert greedy(r,TARGET,timeout_seconds=0).status=="TIMEOUT"
    result=greedy(r,Target(b_paise=10000,u_slots=1,t_score=1))
    assert result.candidate is None and result.status!="INFEASIBLE"

def test_filter_revalidates_forged_wrapper_and_target():
    r=request(*fixture())
    c,_=solve_target(r,TARGET)
    bad=c.model_copy(update={"metrics":dict(c.metrics,Z=0)})
    wrapper=ValidatedCandidate(bad.model_dump_json(),r.fingerprint)
    result=filter_candidates(r,TARGET,[c,wrapper])
    assert len(result.alternatives)==1 and len(result.rejected)==1
    assert result.recommendation is None
    assert not filter_candidates(r,Target(b_paise=999,u_slots=1,t_score=1),[c]).alternatives

def test_v01_duplicate_dominance_and_crossing_keep_every_scenario():
    d,p=fixture(True)
    duplicate=dict(d["scenarios"][0],scenario_name="duplicate",is_base=False)
    d["scenarios"].append(duplicate)
    for t in p["tasks"]:
        t["scenario_eligibility"]["value"]["duplicate"]=[True]*4
    info=scenario_diagnostics(request(d,p))
    assert len(info.duplicates)==1 and not info.pointwise_dominance
    assert len(info.retained)==3
    for s in d["scenarios"]:
        if s["scenario_name"]=="adverse":
            s["pm25_tenths_ug_m3"]={"A":[100]*4,"B":[100]*4}
    info=scenario_diagnostics(request(d,p))
    assert len(info.pointwise_dominance)==2 and len(info.retained)==3

def proposal(r, placements):
    d,_=r.materialize()
    rows=[]
    for w in d.workers:
        for t in range(d.slot_count):
            task=placements.get((w.worker_id,t))
            rows.append(Slot(worker_id=w.worker_id,slot=t,state="on_task" if task else "break",
                             zone_id="A",task_id=task))
    c,errors=candidate_from_slots(r,TARGET,rows)
    assert c is not None,errors
    return c

def test_pareto_dominance_and_equivalent_id_only_ordering():
    d,p=fixture()
    # Fix the baseline at the higher-coverage plan: S03 must not trade off against it.
    d["baseline_assignments"]=[dict(worker_id=w["worker_id"],task_id=t["task_id"],start_slot=0,end_slot=1)
                               for w,t in zip(d["workers"],d["tasks"])]
    r=request(d,p)
    a,b=[w["worker_id"] for w in d["workers"]]
    x,y=[t["task_id"] for t in d["tasks"]]
    low=proposal(r,{(a,0):x})
    high=proposal(r,{(a,0):x,(b,0):y})
    equivalent=high.model_copy(update={"candidate_id":"000-equivalent"})
    result=filter_candidates(r,TARGET,[low,high,equivalent])
    assert len(result.alternatives)==1
    assert Candidate.model_validate_json(result.alternatives[0].candidate_json).candidate_id=="000-equivalent"
    assert result.recommendation is None

@pytest.mark.parametrize("rule,code",[
    ("outdoor","H17"),("continuous","H16"),("work","H15"),("segments","H28"),
    ("dependency","H13"),("resource","H14"),("rounding","H23")])
def test_negative_constraint_boundaries(rule,code):
    d,p=fixture()
    w=d["workers"][0]["worker_id"]
    x,y=[t["task_id"] for t in d["tasks"]]
    r=request(d,p)
    c=proposal(r,{(w,0):x,(w,1):y})
    if rule=="outdoor": p["workers"][0]["outdoor_limit"]=auth(1)
    elif rule=="continuous": d["workers"][0]["maximum_continuous_slots"]=1
    elif rule=="work": d["workers"][0]["maximum_work_minutes"]=30
    elif rule=="segments":
        d["tasks"][0]["minimum_segment_slots"]=2
        d["tasks"][0]["duration_minutes"]=60
    elif rule=="dependency":
        d["dependencies"]=[dict(predecessor_task_id=x,successor_task_id=y,lag_slots=1)]
    elif rule=="resource":
        d["resources"]={"tool":1}
        d["tasks"][0]["resource_demand"]={"tool":2}
    else:
        d["workers"][1]["hourly_rate_paise"]=101
        d["workers"][1]["rate_paise"]=101
        # One paid slot yields half a paise under exact-pay policy.
        c=proposal(r,{(d["workers"][1]["worker_id"],0):x})
    _,errors=reconstruct(request(d,p),c.slots)
    assert any(code in e for e in errors),errors



def test_nominal_exposure_greedy_placement():
    d,p=fixture(True)
    d["tasks"]=d["tasks"][1:]
    p["tasks"]=p["tasks"][1:]
    d["tasks"][0]["essential"]=True
    # B is clean; earliest arrival minimizes full-duty nominal exposure.
    for s in d["scenarios"]:
        s["pm25_tenths_ug_m3"]={"A":[100]*4,"B":[1]*4}
    result=greedy(request(d,p),TARGET)
    assert result.candidate is not None,result.detail
    c=Candidate.model_validate_json(result.candidate.candidate_json)
    assert next(s.slot for s in c.slots if s.state=="on_task")==1


def test_pareto_preserves_real_disruption_tradeoff():
    d,p=fixture()
    r=request(d,p)
    a,b=[w["worker_id"] for w in d["workers"]]
    x,y=[t["task_id"] for t in d["tasks"]]
    low=proposal(r,{(a,0):x})
    high=proposal(r,{(a,0):x,(b,0):y})
    assert len(filter_candidates(r,TARGET,[low,high]).alternatives)==2


def test_h33_checks_individual_reference_not_only_maximum():
    from smogshift.solver.contracts import Stage
    d,p=fixture(True)
    r=request(d,p)
    a,b=[w["worker_id"] for w in d["workers"]]
    task=d["tasks"][1]["task_id"]
    rows=[]
    for w in (a,b):
        for t in range(4):
            state="break" if w==b or t>1 else "travel" if t==0 else "on_task"
            rows.append(Slot(worker_id=w,slot=t,state=state,zone_id="B" if w==a and t>0 else "A",
                             task_id=task if state=="on_task" else None))
    c,errors=candidate_from_slots(r,TARGET,tuple(rows))
    assert c is not None,errors
    reference=tuple(s.model_copy(update={"worker_id":b if s.worker_id==a else a}) for s in rows)
    stages=tuple(Stage(name=k,status="FEASIBLE",incumbent=c.metrics[k],bound=0.,elapsed_seconds=0.,direction="min") for k in ("Z","M"))
    c=c.model_copy(update={"stages":stages,"daily_reference_slots":reference})
    report=validate_candidate(r,c)
    assert not report.is_valid
    assert "H33: cold-start exposure worsened" in report.violations


def test_independent_manual_units_and_half_up_pay():
    d,p=fixture()
    d["workers"][0].update(hourly_rate_paise=101,rate_paise=101)
    p["workers"][0]["pay"]["value"]["rounding"]="half_up"
    r=request(d,p)
    w=d["workers"][0]["worker_id"]
    c=proposal(r,{(w,0):d["tasks"][0]["task_id"]})
    assert c.actual_pay_paise[w]==51
    assert c.exposure_scaled[w]["base"]==(10+80+10+80)*30
    assert c.metrics["Z"]==10800 and c.metrics["M"]==5400
    assert c.metrics["B"]==51 and c.metrics["G"]==10000


def test_greedy_split_task_respects_scenario_gaps():
    d,p=fixture()
    d["tasks"]=d["tasks"][:1]
    p["tasks"]=p["tasks"][:1]
    d["tasks"][0].update(essential=True,splittable=True,duration_minutes=60)
    p["tasks"][0]["maximum_segments"]=auth(2)
    p["tasks"][0]["scenario_eligibility"]["value"]["adverse"]=[True,False,True,False]
    r=request(d,p)
    result=greedy(r,TARGET)
    assert result.candidate is not None,result.detail
    c=Candidate.model_validate_json(result.candidate.candidate_json)
    assert [s.slot for s in c.slots if s.state=="on_task"]==[0,2]
    assert c.metrics["S05"]==1
