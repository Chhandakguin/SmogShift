"""IMP-019â€“021: actual CP-SAT output and independent reconstruction, not helper-only checks."""
import json
import pytest
from test_solver_core import fixture,request,auth
from smogshift.solver.contracts import ExecutionPrefixContract,Target,Slot
from smogshift.solver.cpsat_model import solve_target
from smogshift.solver.validator import validate_candidate
from smogshift.services.monitoring import prepare_future_only_reoptimization

TARGET=Target(b_paise=0,u_slots=1,t_score=1)


def bind(data,policy, *, partial=False, cut=1):
    req=request(data,policy)
    rows=[]
    for i,w in enumerate(data["workers"]):
        slots=[dict(slot=t,state="break",zone_id="A",realized_exposure_scaled=17) for t in range(cut)]
        if partial:
            slots[0]=dict(slot=0,state="on_task",zone_id="A",task_id=data["tasks"][0]["task_id"],
                          realized_exposure_scaled=37) if i==0 else slots[0]
        rows.append(dict(worker_id=w["worker_id"],boundary_zone_id="A",
            accumulated_work_slots=1 if partial and i==0 else 0,
            accumulated_rest_slots=0 if partial and i==0 else cut,
            realized_productive_pay_paise=25 if partial and i==0 else 0,
            applied_guarantee_paise=0,applied_allowance_paise=0,slots=slots,
            worked_slots=[0] if partial and i==0 else [],outdoor_work_slots=[0] if partial and i==0 else [],rest_reset_slots=[]))
    prefix=ExecutionPrefixContract.model_validate_json(json.dumps(dict(
        organization_id=data["organization_id"],horizon_start=data["horizon_start"],executed_date=data["horizon_start"][:10],
        current_slot=cut,request_fingerprint=req.fingerprint,execution_evidence_id="verified-prefix-evidence",
        remaining_demand_slots={t["task_id"]:t["duration_minutes"]//30-int(partial and i==0) for i,t in enumerate(data["tasks"])},
        workers=rows)))
    return req.with_execution_prefix(prefix)


def checked(req,target=TARGET):
    c,stages=solve_target(req,target)
    assert c is not None,stages
    report=validate_candidate(req,c,expected_target=target)
    assert report.is_valid,report.violations
    return c


def test_partial_completion_realized_exposure_pay_and_changed_past_rules():
    d,p=fixture()
    d["tasks"][0].update(duration_minutes=60,essential=True)
    # New regulation is not a ruling on historical execution; future remains permissible.
    d["tasks"][0]["eligibility"][0]="review"
    for w in p["workers"]:
        w["duty"]["value"]["attendance"][0]=False
    req=bind(d,p,partial=True)
    c=checked(req)
    tid=d["tasks"][0]["task_id"]
    assert sum(s.task_id==tid and s.slot>=1 for s in c.slots)==1
    first=d["workers"][0]["worker_id"]
    assert next(s for s in c.slots if s.worker_id==first and s.slot==0).task_id==tid
    for w in req.execution_prefix.workers:
        rows=[s for s in c.slots if s.worker_id==w.worker_id]
        for scenario in d["scenarios"]:
            expected=sum(r.realized_exposure_scaled for r in w.slots)+sum(
                scenario["pm25_tenths_ug_m3"][r.zone_id][r.slot]*30 for r in rows[1:] if r.zone_id)
            assert c.exposure_scaled[w.worker_id][scenario["scenario_name"]]==expected
        assert c.actual_pay_paise[w.worker_id]==w.realized_productive_pay_paise+50*sum(r.state=="on_task" for r in rows[1:])
    bad=c.model_copy(update={"slots":tuple(s.model_copy(update={"state":"off_duty","zone_id":None,"task_id":None}) if s.slot==0 else s for s in c.slots)})
    assert not validate_candidate(req,bad).is_valid


def test_completed_task_never_scheduled_again_and_future_ban_preserves_past():
    d,p=fixture()
    d["tasks"][0]["eligibility"]=["prohibited"]*4
    req=bind(d,p,partial=True)
    c=checked(req)
    tid=d["tasks"][0]["task_id"]
    assert tid in c.selected_tasks
    assert not any(s.task_id==tid and s.slot>0 for s in c.slots)


def test_non_task_history_travel_boundary_and_new_restriction():
    d,p=fixture(True)
    req=bind(d,p)
    raw=req.execution_prefix.model_dump(mode="json")
    for w in raw["workers"]:
        w.update(boundary_zone_id="B",accumulated_work_slots=1,accumulated_rest_slots=0,worked_slots=[0])
        w["slots"]=[dict(slot=0,state="travel",zone_id="A",travel_end_zone_id="B",realized_exposure_scaled=123)]
    prefix=ExecutionPrefixContract.model_validate_json(json.dumps(raw))
    req=req.with_execution_prefix(prefix)
    c=checked(req)
    assert all(s.state=="travel" and s.zone_id=="A" for s in c.slots if s.slot==0)
    assert all(s.zone_id=="B" for s in c.slots if s.slot==1 and s.state!="travel")


@pytest.mark.parametrize("pay_type,amount",[("daily",250),("salaried",350),("piece",100)])
def test_non_hourly_consumption(pay_type,amount):
    d,p=fixture()
    for w,wp in zip(d["workers"],p["workers"]):
        w.update(pay_type=pay_type,hourly_rate_paise=None,rate_paise=100)
        pp=wp["pay"]["value"]
        pp["formula"]=pay_type
        if pay_type=="daily": pp["daily_entitlement_paise"]=amount
        elif pay_type=="salaried": pp["salaried_attributable_paise"]=amount
        else: pp.update(piece_rate_paise=100,verified_piece_units=0,
            projected_piece_units_per_task_slot={t["task_id"]:1 for t in d["tasks"]})
    req=request(d,p)
    c=checked(req)
    for w in d["workers"]:
        expected=amount if pay_type!="piece" else 100*sum(s.worker_id==w["worker_id"] and s.state=="on_task" for s in c.slots)
        assert c.actual_pay_paise[w["worker_id"]]==expected
        assert c.capped_pay_paise[w["worker_id"]]==min(200,expected)


def test_daily_partial_entitlement_and_previous_guarantee_not_duplicated():
    d,p=fixture()
    for w,wp in zip(d["workers"],p["workers"]):
        w.update(pay_type="daily",hourly_rate_paise=None,rate_paise=200,guaranteed_pay_paise=200)
        wp["pay"]["value"].update(formula="daily",daily_entitlement_paise=200,
            additive_allowance_paise=10,allowance_evidence="verified")
    req=bind(d,p)
    raw=req.execution_prefix.model_dump(mode="json")
    for w in raw["workers"]:
        w.update(realized_productive_pay_paise=50,applied_guarantee_paise=150,applied_allowance_paise=10)
    req=req.with_execution_prefix(ExecutionPrefixContract.model_validate_json(json.dumps(raw)))
    c=checked(req)
    assert set(c.actual_pay_paise.values())=={210}


def test_piece_actuals_and_projections_are_separate():
    d,p=fixture()
    for w,wp in zip(d["workers"],p["workers"]):
        w.update(pay_type="piece",hourly_rate_paise=None,rate_paise=100)
        wp["pay"]["value"].update(formula="piece",piece_rate_paise=100,verified_piece_units=4,
            projected_piece_units_per_task_slot={t["task_id"]:2 for t in d["tasks"]})
    req=bind(d,p)
    raw=req.execution_prefix.model_dump(mode="json")
    for w in raw["workers"]: w["realized_productive_pay_paise"]=400
    req=req.with_execution_prefix(ExecutionPrefixContract.model_validate_json(json.dumps(raw)))
    c=checked(req)
    for w in d["workers"]:
        future=sum(s.worker_id==w["worker_id"] and s.slot>=1 and s.state=="on_task" for s in c.slots)
        assert c.actual_pay_paise[w["worker_id"]]==400+200*future
    assert all(w.realized_productive_pay_paise==400 for w in req.execution_prefix.workers)


def test_prefix_binding_and_monitoring_cannot_be_optional():
    d,p=fixture()
    base=request(d,p)
    with pytest.raises(ValueError,match="mandatory"):
        prepare_future_only_reoptimization(base,TARGET,current_slot=1,actual_slots=(),completed_task_ids=set())
    bound=bind(d,p)
    assert bound.fingerprint!=base.fingerprint
    c=checked(bound)
    assert not validate_candidate(base,c).is_valid
    bad=bound.model_copy(update={"seed":8})
    with pytest.raises(ValueError,match="fingerprint"):
        solve_target(bad,TARGET)


@pytest.mark.parametrize("damage",["duplicate","date","demand","boundary","work"])
def test_adversarial_prefix_rejection(damage):
    d,p=fixture()
    req=bind(d,p)
    raw=req.execution_prefix.model_dump(mode="json")
    if damage=="duplicate": raw["workers"][0]["slots"].append(raw["workers"][0]["slots"][0])
    elif damage=="date": raw["executed_date"]="2020-01-01"
    elif damage=="demand": raw["remaining_demand_slots"][d["tasks"][0]["task_id"]]=0
    elif damage=="boundary": raw["workers"][0]["boundary_zone_id"]="B"
    else: raw["workers"][0]["accumulated_work_slots"]=2
    with pytest.raises(ValueError):
        req.with_execution_prefix(ExecutionPrefixContract.model_validate_json(json.dumps(raw)))




def test_continuous_work_and_incomplete_rest_cross_cutoff():
    d,p=fixture()
    d["workers"]=d["workers"][:1];p["workers"]=p["workers"][:1]
    d["tasks"]=d["tasks"][:1];p["tasks"]=p["tasks"][:1]
    d["tasks"][0].update(duration_minutes=60,splittable=True,essential=True)
    d["workers"][0].update(maximum_continuous_slots=1,minimum_break_slots=2,maximum_work_minutes=60)
    p["tasks"][0]["maximum_segments"]=auth(2)
    p["workers"][0]["outdoor_limit"]=auth(1)
    req=bind(d,p,partial=True)
    raw=req.execution_prefix.model_dump(mode="json")
    raw["current_slot"]=2
    w=raw["workers"][0]
    w["slots"].append(dict(slot=1,state="break",zone_id="A",realized_exposure_scaled=9))
    w["accumulated_rest_slots"]=1
    req=req.with_execution_prefix(ExecutionPrefixContract.model_validate_json(json.dumps(raw)))
    c=checked(req)
    assert c.slots[2].state=="break" and c.slots[3].state=="on_task"
    bad=c.model_copy(update={"slots":c.slots[:2]+(c.slots[3].model_copy(update={"slot":2}),c.slots[2].model_copy(update={"slot":3}))})
    assert not validate_candidate(req,bad).is_valid


def test_completed_historical_rest_not_reopened_by_new_minimum():
    d,p=fixture()
    d["workers"]=d["workers"][:1];p["workers"]=p["workers"][:1]
    d["workers"][0]["minimum_break_slots"]=2
    req=bind(d,p)
    raw=req.execution_prefix.model_dump(mode="json")
    raw["workers"][0]["rest_reset_slots"]=[0]
    req=req.with_execution_prefix(ExecutionPrefixContract.model_validate_json(json.dumps(raw)))
    c=checked(req)
    # The completed old break remains exactly one slot; new rules do not invalidate it.
    assert c.slots[0].state=="break"


@pytest.mark.parametrize("state",["idle_paid","off_duty"])
def test_historical_non_task_states_are_exact_and_not_repriced(state):
    d,p=fixture()
    req=bind(d,p)
    raw=req.execution_prefix.model_dump(mode="json")
    for w in raw["workers"]:
        w.update(accumulated_rest_slots=0,realized_productive_pay_paise=75 if state=="idle_paid" else 0)
        w["slots"]=[dict(slot=0,state=state,zone_id="A" if state=="idle_paid" else None,
                         realized_exposure_scaled=7 if state=="idle_paid" else 0)]
    req=req.with_execution_prefix(ExecutionPrefixContract.model_validate_json(json.dumps(raw)))
    c=checked(req)
    assert all(r.state==state for r in c.slots if r.slot==0)
    for w in req.execution_prefix.workers:
        assert c.actual_pay_paise[w.worker_id]==w.realized_productive_pay_paise+50*sum(r.state=="on_task" and r.slot>0 and r.worker_id==w.worker_id for r in c.slots)


def test_positive_monitoring_consumes_bound_prefix():
    d,p=fixture()
    bound=bind(d,p,partial=True)
    prefix=bound.execution_prefix
    actual=tuple(Slot(worker_id=w.worker_id,slot=r.slot,state=r.state,zone_id=r.zone_id,task_id=r.task_id,roles=r.roles)
                 for w in prefix.workers for r in w.slots)
    result=prepare_future_only_reoptimization(request(d,p),TARGET,current_slot=1,actual_slots=actual,
        completed_task_ids={d["tasks"][0]["task_id"]},execution_prefix=prefix)
    assert result["replacement_validated"] is not None
    assert result["request"].fingerprint==bound.fingerprint
    assert result["realized_exposure_scaled"][d["workers"][0]["worker_id"]]==37


@pytest.mark.parametrize("kind",["daily","salaried","piece","unknown"])
def test_missing_non_hourly_policies_reject_in_solver(kind):
    d,p=fixture()
    d["workers"][0].update(pay_type=kind,hourly_rate_paise=None,rate_paise=None if kind=="unknown" else 100)
    p["workers"][0]["pay"]["value"]["formula"]=kind
    with pytest.raises(ValueError):
        solve_target(request(d,p),TARGET)



@pytest.mark.parametrize("essential",[True,False])
def test_changed_future_ban_does_not_erase_or_complete_partial_work(essential):
    d,p=fixture()
    d["tasks"][0].update(duration_minutes=60,essential=essential,eligibility=["prohibited"]*4)
    req=bind(d,p,partial=True)
    c,stages=solve_target(req,TARGET)
    if essential:
        assert c is None and stages[0].status=="INFEASIBLE"
    else:
        assert c is not None and validate_candidate(req,c).is_valid
        tid=d["tasks"][0]["task_id"]
        assert tid not in c.selected_tasks
        assert sum(s.task_id==tid for s in c.slots)==1
        assert req.execution_prefix.remaining_demand_slots[tid]==1


def test_end_of_horizon_history_is_not_subject_to_new_rest_rules():
    d,p=fixture()
    for w in p["workers"]:
        w["duty"]["value"].update(break_trigger_work_slots=1,required_break_slots=2)
    req=bind(d,p,partial=True)
    raw=req.execution_prefix.model_dump(mode="json")
    raw["current_slot"]=4
    for w in raw["workers"]:
        w["slots"].extend(dict(slot=t,state="off_duty",zone_id=None,realized_exposure_scaled=0) for t in (1,2,3))
        w.update(accumulated_work_slots=0,accumulated_rest_slots=0)
    req=req.with_execution_prefix(ExecutionPrefixContract.model_validate_json(json.dumps(raw)))
    c=checked(req)
    assert c.metrics["U"]==1 and c.metrics["T"]==1
    assert sum(c.actual_pay_paise.values())==25


def test_applied_guarantee_survives_lower_future_floor():
    d,p=fixture()
    req=bind(d,p)
    raw=req.execution_prefix.model_dump(mode="json")
    for w in raw["workers"]:
        w.update(realized_productive_pay_paise=25,applied_guarantee_paise=300,applied_allowance_paise=7)
    req=req.with_execution_prefix(ExecutionPrefixContract.model_validate_json(json.dumps(raw)))
    c=checked(req)
    assert set(c.actual_pay_paise.values())=={332}


def test_missing_historical_classification_is_not_zero_filled():
    d,p=fixture()
    req=bind(d,p)
    raw=req.execution_prefix.model_dump(mode="json")
    del raw["workers"][0]["worked_slots"]
    with pytest.raises(ValueError):
        ExecutionPrefixContract.model_validate_json(json.dumps(raw))



def test_prefix_canonical_hash_and_huge_cutoff_rejection():
    d,p=fixture()
    req=bind(d,p)
    raw=req.execution_prefix.model_dump(mode="json")
    raw["workers"].reverse()
    assert req.with_execution_prefix(ExecutionPrefixContract.model_validate_json(json.dumps(raw))).fingerprint==req.fingerprint
    raw["current_slot"]=2**63-1
    with pytest.raises(ValueError):
        ExecutionPrefixContract.model_validate_json(json.dumps(raw))


def test_conflicting_entitlement_is_not_silently_ignored():
    d,p=fixture()
    p["workers"][0]["pay"]["value"]["daily_entitlement_paise"]=999
    with pytest.raises(ValueError,match="Conflicting financial terms"):
        solve_target(request(d,p),TARGET)



def test_future_staffing_rule_does_not_reject_verified_historical_crew():
    d,p=fixture()
    d["tasks"][0].update(duration_minutes=60,essential=True,required_workers=1)
    req=bind(d,p,partial=True)
    raw=req.execution_prefix.model_dump(mode="json")
    first=raw["workers"][0]
    second=raw["workers"][1]
    second.update(slots=first["slots"],worked_slots=[0],outdoor_work_slots=[0],
                  accumulated_work_slots=1,accumulated_rest_slots=0,realized_productive_pay_paise=25)
    # Two workers actually performed the historical slot; future staffing now requires one.
    req=req.with_execution_prefix(ExecutionPrefixContract.model_validate_json(json.dumps(raw)))
    c=checked(req)
    tid=d["tasks"][0]["task_id"]
    assert sum(s.task_id==tid and s.slot==0 for s in c.slots)==2
    assert sum(s.task_id==tid and s.slot>0 for s in c.slots)==1


def test_new_break_requirement_not_applied_to_worker_who_has_left():
    d,p=fixture()
    for w in p["workers"]:
        w["duty"]["value"].update(attendance=[False]*4,break_trigger_work_slots=1,required_break_slots=2)
    req=bind(d,p,partial=True)
    c=checked(req)
    assert all(s.state=="off_duty" for s in c.slots if s.slot>0)
