"""H01-H36 applicability and precision gates before CP-SAT construction."""
from datetime import datetime, time
from decimal import Decimal
from zoneinfo import ZoneInfo
from smogshift.core.inputs import MAX_INT


def authorized(feature, label, *, mandatory=False):
    if feature.mode == "missing" or (mandatory and feature.mode != "authorized"):
        raise ValueError(f"Missing applicable policy: {label}")
    return feature.value if feature.mode == "authorized" else None


def check_request(request):
    inputs, policy = request.materialize()
    from .execution import check_prefix
    prefix = check_prefix(request,request.execution_prefix) if request.execution_prefix else None
    cut = prefix.current_slot if prefix else 0
    if request.seed > 2**31-1:
        raise ValueError("CP-SAT random seed must fit signed 32-bit range")
    # B03 operational readiness and B06 authority cannot be replaced by a solver flag.
    if not policy.simulation_only:
        raise ValueError("Wave 1 accepts simulation policies only; operational release gates remain required")
    if policy.discovery_floor.u_slots == 0 and policy.discovery_floor.t_score == 0:
        raise ValueError("Explicit meaningful work or completion floor required for target discovery")
    if not policy.evidence.strip():
        raise ValueError("Explicit simulation assumptions required")
    workers = {w.worker_id: w for w in inputs.workers}
    tasks = {t.task_id: t for t in inputs.tasks}
    wp = {w.worker_id: w for w in policy.workers}
    tp = {t.task_id: t for t in policy.tasks}
    zones = {z.zone_id for z in inputs.zones}
    scenarios = {s.scenario_name for s in inputs.scenarios}
    if len(wp) != len(policy.workers) or wp.keys() != workers.keys():
        raise ValueError("Worker policies must cover the exact input cohort")
    if len(tp) != len(policy.tasks) or tp.keys() != tasks.keys():
        raise ValueError("Task policies must cover the exact input cohort")
    local_start = datetime.fromisoformat(inputs.horizon_start).astimezone(ZoneInfo(inputs.timezone))
    first_minute = local_start.hour * 60 + local_start.minute
    financial_bound = 0
    history_bound = 0
    for wid, worker in workers.items():
        item = wp[wid]
        duty = authorized(item.duty, f"H16/H29/H31 {wid}", mandatory=True)
        pay = authorized(item.pay, f"H23/H34 {wid}", mandatory=True)
        for label, feature in (("H17", item.outdoor_limit), ("H20", item.exposure_cap_scaled),
                               ("S04", item.overtime), ("S02", item.preferred_slots)):
            authorized(feature, label)
        if len(duty.attendance) != inputs.slot_count or not set(duty.rest_zones + duty.waiting_zones) <= zones:
            raise ValueError("Invalid attendance or activity locations")
        if not duty.waiting_zones or (worker.minimum_break_slots and not duty.rest_zones):
            raise ValueError("Supported waiting/rest locations required")
        if len(set(duty.working_states)) != len(duty.working_states) or len(set(pay.payable_states)) != len(pay.payable_states):
            raise ValueError("Duplicate activity states in working/pay policy")
        if "on_task" not in duty.working_states or "off_duty" in duty.working_states or "break" in duty.working_states:
            raise ValueError("Invalid working-time state policy")
        begin, end = time.fromisoformat(worker.available_from), time.fromisoformat(worker.available_until)
        for t, present in enumerate(duty.attendance):
            minute = first_minute + t * 30
            if t >= cut and present and not begin.hour*60+begin.minute <= minute < end.hour*60+end.minute:
                raise ValueError("Attendance exceeds worker availability")
        expected = {"hourly":"hourly_verified_floor","daily":"daily","salaried":"salaried","piece":"piece"}
        if pay.formula != expected.get(worker.pay_type):
            raise ValueError(f"Unsupported financial formula: {pay.formula}")
        optional_terms = {"daily_entitlement_paise":"daily", "salaried_attributable_paise":"salaried",
                          "piece_rate_paise":"piece", "verified_piece_units":"piece",
                          "projected_piece_units_per_task_slot":"piece"}
        if any(getattr(pay,key) is not None and kind!=worker.pay_type for key,kind in optional_terms.items()):
            raise ValueError("Conflicting financial terms cannot be silently ignored")
        if any(v is None for v in (worker.baseline_pay_paise,worker.guaranteed_pay_paise)) or not worker.pay_terms_reference:
            raise ValueError("Verified terms, baseline and owed floor required")
        if worker.pay_type == "hourly":
            if worker.hourly_rate_paise is None:
                raise ValueError("Verified hourly rate required")
            maximum_pay = (worker.hourly_rate_paise*inputs.slot_count+1)//2
        elif worker.pay_type == "daily":
            if pay.daily_entitlement_paise is None:
                raise ValueError("Explicit daily entitlement required")
            maximum_pay = pay.daily_entitlement_paise
        elif worker.pay_type == "salaried":
            if pay.salaried_attributable_paise is None:
                raise ValueError("Explicit attributable salaried amount required")
            maximum_pay = pay.salaried_attributable_paise
        else:
            if (pay.piece_rate_paise is None or pay.verified_piece_units is None
                    or pay.projected_piece_units_per_task_slot is None
                    or set(pay.projected_piece_units_per_task_slot)!=set(tasks)
                    or pay.piece_rate_paise!=worker.rate_paise):
                raise ValueError("Explicit verified piece rate/output rules required for every task")
            if prefix is None and pay.verified_piece_units:
                raise ValueError("Realized piece output requires execution prefix")
            maximum_pay = pay.piece_rate_paise*sum(pay.projected_piece_units_per_task_slot.values())*inputs.slot_count
        if "off_duty" in pay.payable_states or "on_task" not in pay.payable_states:
            raise ValueError("Payable productive work required; off-duty guarantee is accounted separately")
        if pay.additive_allowance_paise and not pay.allowance_evidence.strip():
            raise ValueError("Separately verified additive allowance required")
        if item.comparable_history:
            if any(v is None for v in worker.history_ug_h_m3):
                raise ValueError("H26 incomplete history cannot be declared comparable")
            history = sum(Decimal(str(v)) for v in worker.history_ug_h_m3) * 600
            if history != history.to_integral_value():
                raise ValueError("History precision is not representable at exposure scale")
            history_bound = max(history_bound, int(history))
        if item.preferred_slots.mode == "authorized" and not set(item.preferred_slots.value) <= set(range(inputs.slot_count)):
            raise ValueError("Worker preference outside horizon")
        if item.overtime.mode == "authorized":
            overtime = item.overtime.value
            if overtime.regular_work_slots > overtime.maximum_work_slots or overtime.maximum_work_slots*30 > worker.maximum_work_minutes:
                raise ValueError("Overtime authorization cannot override maximum working time")
        historical = next((w for w in prefix.workers if w.worker_id==wid),None) if prefix else None
        realized = historical.realized_productive_pay_paise+historical.applied_guarantee_paise if historical else 0
        financial_bound += max(worker.guaranteed_pay_paise,maximum_pay+realized) + max(pay.additive_allowance_paise,historical.applied_allowance_paise if historical else 0)
    for tid, task in tasks.items():
        item = tp[tid]
        authorized(item.team_skills, f"H11 {tid}", mandatory=True)
        segments = authorized(item.maximum_segments, f"H28 {tid}", mandatory=True)
        alternative = authorized(item.alternative, f"H24 {tid}", mandatory=task.alternative_paid_work)
        if alternative is not None and not alternative.strip():
            raise ValueError("H24 explicit approval for genuine finite alternative work required")
        authorized(item.backlog, f"H36 {tid}")
        authorized(item.preferred_slots, f"S02 {tid}")
        masks = authorized(item.scenario_eligibility, f"H22 {tid}", mandatory=True)
        if masks.keys() != scenarios or any(len(mask) != inputs.slot_count for mask in masks.values()):
            raise ValueError("Scenario eligibility must cover every scenario and slot")
        if not task.splittable and segments != 1:
            raise ValueError("H09 non-splittable task must have one segment")
        if "review" in task.eligibility[cut:]:
            raise ValueError("H02 unresolved regulatory eligibility")
        if item.backlog.mode == "authorized" and not item.backlog.value.demand_id.strip():
            raise ValueError("H36 demand identity required")
        if item.preferred_slots.mode == "authorized" and not set(item.preferred_slots.value) <= set(range(inputs.slot_count)):
            raise ValueError("Task preference outside horizon")
    travel = {(p.origin, p.destination): p.exposure_zones for p in policy.travel}
    pairs = {(a,b) for a in zones for b in zones if a != b}
    if len(travel) != len(policy.travel) or travel.keys() != pairs:
        raise ValueError("H18/H19 explicit travel exposure required for every zone pair")
    for (a,b), route in travel.items():
        if len(route) != inputs.travel_slots[a][b] or not set(route) <= zones:
            raise ValueError("Travel exposure must cover exactly the declared transit duration")
        if not route:
            raise ValueError("Distinct zones need positive travel duration on the discrete grid")
    for wid,tid,t in policy.locked_assignments:
        if wid not in workers or tid not in tasks or not 0 <= t < inputs.slot_count:
            raise ValueError("Invalid locked assignment")
    maximum = max(v for s in inputs.scenarios for values in s.pm25_tenths_ug_m3.values() for v in values)
    exposure_bound = maximum * 30 * inputs.slot_count * len(workers) + (sum(s.realized_exposure_scaled for w in prefix.workers for s in w.slots) if prefix else 0)
    # CP-SAT sums/products require headroom for bound propagation and F03 cross-products.
    if max(financial_bound*10000, exposure_bound+history_bound,
           sum(t.priority for t in inputs.tasks), sum(w.baseline_pay_paise for w in inputs.workers)*10000) > MAX_INT//4:
        raise ValueError("CP-SAT integer arithmetic overflow risk")
    return inputs, policy

