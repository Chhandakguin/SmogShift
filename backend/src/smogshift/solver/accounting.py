"""H19 occupational exposure, H23/H34 pay and D106 objectives in exact integer units."""
from decimal import Decimal


def add_accounting(m, mode):
    cp, inputs = m.cp, m.inputs
    wp = {w.worker_id:w for w in m.policy.workers}
    tp = {t.task_id:t for t in m.policy.tasks}
    horizon = inputs.slot_count
    bound = max(value for s in inputs.scenarios for values in s.pm25_tenths_ug_m3.values()
                for value in values)*30*horizon
    for worker in inputs.workers:
        m.check_time()
        wid = worker.worker_id
        for scenario in inputs.scenarios:
            exposure = m.exposure[wid,scenario.scenario_name] = cp.new_int_var(0,bound,f"E[{wid},{scenario.scenario_name}]")
            # Units: tenths µg/m³ times minutes. Divide by 600 for µg·h/m³.
            cp.add(exposure == sum(m.occupancy[wid,z,t]*values[t]*30
                for z,values in scenario.pm25_tenths_ug_m3.items() for t in range(horizon)))
            if wp[wid].exposure_cap_scaled.mode == "authorized":
                cp.add(exposure <= wp[wid].exposure_cap_scaled.value)
        pay = wp[wid].pay.value
        paid = cp.new_int_var(0,horizon,f"paid_slots[{wid}]")
        cp.add(paid == sum(m.state[wid,state,t] for state in pay.payable_states for t in range(horizon)))
        rate = worker.hourly_rate_paise
        maximum = (rate*horizon+1)//2
        work_pay = cp.new_int_var(0,maximum,f"work_pay[{wid}]")
        numerator = cp.new_int_var(0,rate*horizon+1,f"pay_numerator[{wid}]")
        # Half-hour grid: payable paise = hourly paise * slots / 2, rounded once per worker.
        cp.add(numerator == rate*paid + int(pay.rounding in {"ceiling","half_up"}))
        cp.add_division_equality(work_pay,numerator,2)
        if pay.rounding == "exact":
            cp.add(work_pay*2 == rate*paid)
        floor_pay = cp.new_int_var(0,max(maximum,worker.guaranteed_pay_paise),f"pay_floor[{wid}]")
        cp.add_max_equality(floor_pay,[work_pay,worker.guaranteed_pay_paise])
        actual = m.earned[wid] = cp.new_int_var(0,max(maximum,worker.guaranteed_pay_paise)+pay.additive_allowance_paise,
                                               f"actual_pay[{wid}]")
        cp.add(actual == floor_pay+pay.additive_allowance_paise)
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
            preferences.extend(m.state[wid,"on_task",t] for t in range(horizon) if t not in policy.preferred_slots.value)
        if policy.overtime.mode == "authorized":
            excess = cp.new_int_var(0,horizon,f"overtime[{wid}]")
            cp.add_max_equality(excess,[0,sum(m.state[wid,state,t]
                for state in policy.duty.value.working_states for t in range(horizon))-policy.overtime.value.regular_work_slots])
            overtime.append(excess)
    for task in inputs.tasks:
        if tp[task.task_id].preferred_slots.mode == "authorized":
            preferences.extend(m.active[task.task_id,t] for t in range(horizon)
                               if t not in tp[task.task_id].preferred_slots.value)
    baseline = {(a.worker_id,a.task_id,t) for a in inputs.baseline_assignments for t in range(a.start_slot,a.end_slot)}
    # Absent sparse variables count as baseline removals, preserving stability semantics.
    stability = sum(1-m.x.get(key,0) for key in baseline)+sum(var for key,var in m.x.items() if key not in baseline)
    interruptions = sum(m.segment.values())-sum(m.selected.values())
    m.objectives.update(Z=z,M=daily,F=historical,B=b,G=g,U=work,T=priority,S01=priority,
                        S02=sum(preferences),S03=stability,S04=sum(overtime),S05=interruptions)

