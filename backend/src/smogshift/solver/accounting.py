"""H19 occupational exposure, H23/H34 pay and D106 objectives in exact integer units."""
from decimal import Decimal
from .execution import worker_prefix


def add_accounting(m, mode):
    cp, inputs = m.cp, m.inputs
    wp = {w.worker_id:w for w in m.policy.workers}
    tp = {t.task_id:t for t in m.policy.tasks}
    horizon = inputs.slot_count
    cut = m.prefix.current_slot if m.prefix else 0
    bound = max(value for s in inputs.scenarios for values in s.pm25_tenths_ug_m3.values()
                for value in values)*30*horizon + (max(sum(r.realized_exposure_scaled for r in w.slots) for w in m.prefix.workers) if m.prefix else 0)
    for worker in inputs.workers:
        m.check_time()
        wid = worker.worker_id
        history = worker_prefix(m.prefix,wid)
        realized_exposure = sum(r.realized_exposure_scaled for r in history.slots) if history else 0
        for scenario in inputs.scenarios:
            exposure = m.exposure[wid,scenario.scenario_name] = cp.new_int_var(0,bound,f"E[{wid},{scenario.scenario_name}]")
            # Units: concentration tenths times minutes; divide by 600 for microgram-hours/m3.
            cp.add(exposure == realized_exposure + sum(m.occupancy[wid,z,t]*values[t]*30
                for z,values in scenario.pm25_tenths_ug_m3.items() for t in range(cut,horizon)))
            if wp[wid].exposure_cap_scaled.mode == "authorized":
                cp.add(exposure-realized_exposure <= max(0,wp[wid].exposure_cap_scaled.value-realized_exposure))
        pay = wp[wid].pay.value
        paid = cp.new_int_var(0,horizon,f"paid_slots[{wid}]")
        cp.add(paid == sum(m.state[wid,state,t] for state in pay.payable_states for t in range(cut,horizon)))
        realized = history.realized_productive_pay_paise if history else 0
        prior_floor = realized+(history.applied_guarantee_paise if history else 0)
        allowance = max(pay.additive_allowance_paise,history.applied_allowance_paise if history else 0)
        if worker.pay_type == "hourly":
            rate = worker.hourly_rate_paise
            maximum = (rate*horizon+1)//2
            work_pay = cp.new_int_var(0,maximum,f"work_pay[{wid}]")
            numerator = cp.new_int_var(0,rate*horizon+1,f"pay_numerator[{wid}]")
            cp.add(numerator == rate*paid + int(pay.rounding in {"ceiling","half_up"}))
            cp.add_division_equality(work_pay,numerator,2)
            if pay.rounding == "exact":
                cp.add(work_pay*2 == rate*paid)
            productive = realized+work_pay
            maximum += realized
        elif worker.pay_type == "piece":
            # Projected units are tied to FUTURE assignments, never relabeled as verified output.
            productive = realized+sum(m.x.get((wid,tid,t),0)*units*pay.piece_rate_paise
                for tid,units in pay.projected_piece_units_per_task_slot.items() for t in range(cut,horizon))
            maximum = realized+pay.piece_rate_paise*sum(pay.projected_piece_units_per_task_slot.values())*horizon
        else:
            attended = any(wp[wid].duty.value.attendance[cut:]) or (history and any(r.state!="off_duty" for r in history.slots))
            entitlement = (pay.daily_entitlement_paise if attended else 0) if worker.pay_type=="daily" else pay.salaried_attributable_paise
            productive = maximum = max(realized,entitlement)
        maximum = max(maximum,worker.guaranteed_pay_paise,prior_floor)
        floor_pay = cp.new_int_var(0,maximum,f"pay_floor[{wid}]")
        cp.add_max_equality(floor_pay,[productive,worker.guaranteed_pay_paise,prior_floor])
        actual = m.earned[wid] = cp.new_int_var(0,maximum+allowance,f"actual_pay[{wid}]")
        cp.add(actual == floor_pay+allowance)
        preserved = m.preserved[wid] = cp.new_int_var(0,worker.baseline_pay_paise,f"preserved[{wid}]")
        cp.add_min_equality(preserved,[actual,worker.baseline_pay_paise])
        loss = m.loss[wid] = cp.new_int_var(0,worker.baseline_pay_paise,f"loss[{wid}]")
        cp.add(loss == worker.baseline_pay_paise-preserved)
    objective_scenarios = [s.scenario_name for s in inputs.scenarios if mode == "robust" or s.is_base]
    z = cp.new_int_var(0,bound*len(inputs.workers),"Z")
    cp.add_max_equality(z,[sum(m.exposure[w.worker_id,s] for w in inputs.workers) for s in objective_scenarios])
    daily = cp.new_int_var(0,bound,"M")
    cp.add_max_equality(daily,[m.exposure[w.worker_id,s] for w in inputs.workers for s in objective_scenarios])
    comparable = [w for w in inputs.workers if wp[w.worker_id].comparable_history]
    historical = None
    if comparable:
        histories = {w.worker_id:int(sum(Decimal(str(v)) for v in w.history_ug_h_m3)*600) for w in comparable}
        historical = cp.new_int_var(0,bound+max(histories.values()),"F")
        cp.add_max_equality(historical,[histories[w.worker_id]+m.exposure[w.worker_id,s]
                                       for w in comparable for s in objective_scenarios])
    b = sum(m.preserved.values())
    g = cp.new_int_var(0,10000,"G")
    ratios = []
    for worker in inputs.workers:
        baseline = worker.baseline_pay_paise
        if baseline > 0:
            ratio = cp.new_int_var(0,10000,f"loss_bps[{worker.worker_id}]")
            numerator = cp.new_int_var(0,10001*baseline-1,f"loss_numerator[{worker.worker_id}]")
            cp.add(numerator == 10000*m.loss[worker.worker_id]+baseline-1)
            cp.add_division_equality(ratio,numerator,baseline)
            ratios.append(ratio)
    cp.add_max_equality(g,ratios or [0])
    priority = sum(task.priority*m.selected[task.task_id] for task in inputs.tasks)
    work = sum(m.x.values())
    preferences = []
    overtime = []
    for worker in inputs.workers:
        wid = worker.worker_id
        policy = wp[wid]
        if policy.preferred_slots.mode == "authorized":
            preferences.extend(m.state[wid,"on_task",t] for t in range(cut,horizon) if t not in policy.preferred_slots.value)
        if policy.overtime.mode == "authorized":
            excess = cp.new_int_var(0,horizon,f"overtime[{wid}]")
            history = worker_prefix(m.prefix,wid)
            cp.add_max_equality(excess,[0,(len(history.worked_slots) if history else 0)+sum(m.state[wid,state,t]
                for state in policy.duty.value.working_states for t in range(cut,horizon))-policy.overtime.value.regular_work_slots])
            overtime.append(excess)
    for task in inputs.tasks:
        if tp[task.task_id].preferred_slots.mode == "authorized":
            preferences.extend(m.active[task.task_id,t] for t in range(cut,horizon)
                               if t not in tp[task.task_id].preferred_slots.value)
    baseline = {(a.worker_id,a.task_id,t) for a in inputs.baseline_assignments for t in range(max(cut,a.start_slot),a.end_slot)}
    # Absent sparse variables count as baseline removals, preserving stability semantics.
    stability = sum(1-m.x.get(key,0) for key in baseline)+sum(var for key,var in m.x.items() if key[2]>=cut and key not in baseline)
    interruptions = sum(m.segment.values())-sum(m.selected[t.task_id] for t in inputs.tasks
        if not m.prefix or m.prefix.remaining_demand_slots[t.task_id]==t.duration_minutes//30)
    m.objectives.update(Z=z,M=daily,F=historical,B=b,G=g,U=work,T=priority,S01=priority,
                        S02=sum(preferences),S03=stability,S04=sum(overtime),S05=interruptions)

