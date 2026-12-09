"""Independent reconstruction tests: claims are never accepted as evidence."""
import pytest
from test_solver_core import fixture, request, auth
from smogshift.solver.contracts import Target
from smogshift.solver.cpsat_model import solve_target
from smogshift.solver.validator import validate_candidate, reconstruct

TARGET=Target(b_paise=0,u_slots=1,t_score=1)

@pytest.fixture
def solved():
    r=request(*fixture())
    c,_=solve_target(r,TARGET)
    assert c is not None
    return r,c

def test_real_consumption_and_missing_h33_evidence(solved):
    r,c=solved
    assert validate_candidate(r,c,expected_target=TARGET).is_valid
    result=validate_candidate(r,c.model_copy(update={"daily_reference_slots":()}))
    assert not result.is_valid
    assert any("H33" in e for e in result.violations)

@pytest.mark.parametrize("field",["exposure_scaled","actual_pay_paise","capped_pay_paise",
    "income_loss_paise","metrics","selected_tasks","request_hash"])
def test_tampered_claims_fail(solved,field):
    r,c=solved
    value=getattr(c,field)
    if field=="request_hash":
        value="forged"
    elif field=="selected_tasks":
        value=()
    else:
        import copy
        value=copy.deepcopy(value)
        key=next(iter(value))
        if field=="exposure_scaled":
            value[key][next(iter(value[key]))]+=1
        else:
            value[key]+=1
    assert not validate_candidate(r,c.model_copy(update={field:value})).is_valid

@pytest.mark.parametrize("damage",["missing","duplicate","teleport","roles","off_duty","task","attendance"])
def test_invalid_schedule_fails(solved,damage):
    r,c=solved
    rows=list(c.slots)
    active=next(i for i,s in enumerate(rows) if s.state=="on_task")
    if damage=="missing": rows.pop()
    elif damage=="duplicate": rows.append(rows[0])
    elif damage=="teleport": rows[active]=rows[active].model_copy(update={"zone_id":"missing"})
    elif damage=="roles": rows[active]=rows[active].model_copy(update={"roles":("role_a","role_b")})
    elif damage=="task": rows[active]=rows[active].model_copy(update={"task_id":"unknown"})
    elif damage=="off_duty": rows[active]=rows[active].model_copy(update={"state":"off_duty"})
    else: rows[active]=rows[active].model_copy(update={"state":"off_duty","zone_id":None,"task_id":None})
    assert not validate_candidate(r,c.model_copy(update={"slots":tuple(rows)})).is_valid

def test_target_budget_and_stage_tampering(solved):
    r,c=solved
    assert not validate_candidate(r,c,expected_target=Target(b_paise=9999,u_slots=1,t_score=1)).is_valid
    assert not validate_candidate(r,c,timeout_seconds=0).is_valid
    stage=c.stages[0].model_copy(update={"incumbent":-1})
    assert not validate_candidate(r,c.model_copy(update={"stages":(stage,)+c.stages[1:]})).is_valid

@pytest.mark.parametrize("mode",["deterministic","robust"])
def test_real_transit_history_and_d106(mode):
    d,p=fixture(two_zones=True)
    d["tasks"][1].update(essential=True,earliest_slot=2)
    d["workers"][0]["history_ug_h_m3"]=[1.25]*7
    p["workers"][0]["comparable_history"]=True
    d["workers"][0]["guaranteed_pay_paise"]=300
    r=request(d,p,mode)
    c,_=solve_target(r,TARGET)
    assert c is not None
    report=validate_candidate(r,c,expected_target=TARGET)
    assert report.is_valid,report.violations
    w=d["workers"][0]["worker_id"]
    assert c.actual_pay_paise[w]==300 and c.capped_pay_paise[w]==200
    assert any(s.state=="travel" for s in c.slots)

@pytest.mark.parametrize("restriction,code",[
    ("cap","H20"),("team","H11"),
    ("roles","H30"),("capacity","H14"),("window","H12"),("mask","H01"),
    ("break","H29"),("locked","H31")])
def test_reconstruction_rejects_changed_mandatory_rules(solved,restriction,code):
    _,c=solved
    d,p=fixture()
    if restriction=="cap":
        for w in p["workers"]: w["exposure_cap_scaled"]=auth(1)
    elif restriction=="team":
        for t in p["tasks"]: t["team_skills"]=auth({"absent":1})
    elif restriction=="roles":
        for t in d["tasks"]: t["role_requirements"]={"role_a":1}
    elif restriction=="capacity": d["zones"][0]["capacity"]=1
    elif restriction=="window":
        for t in d["tasks"]: t["end_slot"]=1
    elif restriction=="mask":
        for t in p["tasks"]: t["scenario_eligibility"]["value"]["adverse"]=[False]*4
    elif restriction=="break":
        for w in p["workers"]: w["duty"]["value"].update(break_trigger_work_slots=1,required_break_slots=4)
    else:
        active=next(s for s in c.slots if s.state=="on_task")
        p["locked_assignments"]=[[active.worker_id,active.task_id,(active.slot+1)%4]]
    r=request(d,p)
    _,errors=reconstruct(r,c.slots)
    assert any(code in error for error in errors),errors

