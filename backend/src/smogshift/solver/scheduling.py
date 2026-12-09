"""Sparse scheduling and time-expanded occupational location paths (H04-H22, H24-H31)."""
from collections import defaultdict
import time
from dataclasses import dataclass, field
from ortools.sat.python import cp_model
from .execution import worker_prefix


STATES = ("on_task", "idle_paid", "travel", "break", "off_duty")


@dataclass
class Model:
    cp: cp_model.CpModel
    inputs: object
    policy: object
    x: dict = field(default_factory=dict)
    active: dict = field(default_factory=dict)
    selected: dict = field(default_factory=dict)
    segment: dict = field(default_factory=dict)
    roles: dict = field(default_factory=dict)
    state: dict = field(default_factory=dict)
    occupancy: dict = field(default_factory=dict)
    exposure: dict = field(default_factory=dict)
    earned: dict = field(default_factory=dict)
    preserved: dict = field(default_factory=dict)
    loss: dict = field(default_factory=dict)
    objectives: dict = field(default_factory=dict)
    deadline: float | None = None
    prefix: object = None

    def check_time(self):
        if self.deadline is not None and time.monotonic() >= self.deadline:
            raise TimeoutError("Model construction budget exhausted")


def build_scheduling(inputs, policy, deadline=None, *, prefix=None):
    m = Model(cp_model.CpModel(), inputs, policy, deadline=deadline, prefix=prefix)
    cp, horizon = m.cp, inputs.slot_count
    cut = prefix.current_slot if prefix else 0
    historical = {(w.worker_id,r.slot):r for w in prefix.workers for r in w.slots} if prefix else {}
    workers = {w.worker_id:w for w in inputs.workers}
    wp = {w.worker_id:w for w in policy.workers}
    tp = {t.task_id:t for t in policy.tasks}
    for task in inputs.tasks:
        m.check_time()
        tid = task.task_id
        m.selected[tid] = cp.new_bool_var(f"selected[{tid}]")
        for t in range(horizon):
            m.check_time()
            active = m.active[tid,t] = cp.new_bool_var(f"active[{tid},{t}]")
            if t < cut:
                rows = [(wid,row) for (wid,k),row in historical.items() if k==t and row.task_id==tid]
                cp.add(active == int(bool(rows)))
                m.segment[tid,t] = cp.new_constant(0) # Historical segments are not new interruptions.
                for wid,row in rows:
                    m.x[wid,tid,t] = cp.new_constant(1)
                    for role in row.roles:
                        m.roles[wid,tid,role,t] = cp.new_constant(1)
                continue
            eligible = (task.earliest_slot <= t < task.end_slot and task.eligibility[t] == "eligible"
                        and all(mask[t] for mask in tp[tid].scenario_eligibility.value.values()))
            if not eligible:
                cp.add(active == 0)
            assigned = []
            for worker in inputs.workers:
                wid = worker.worker_id
                if (eligible and wp[wid].duty.value.attendance[t] and task.required_skill in worker.skills
                        and task.zone_id not in worker.prohibited_zones):
                    m.x[wid,tid,t] = cp.new_bool_var(f"x[{wid},{tid},{t}]")
                    assigned.append(m.x[wid,tid,t])
            cp.add(sum(assigned) == task.required_workers*active)
            for skill, count in tp[tid].team_skills.value.items():
                # H11 qualifications can overlap on one worker. H30 role holders cannot.
                cp.add(sum(m.x.get((w.worker_id,tid,t),0) for w in inputs.workers if skill in w.skills) >= count*active)
            for role, count in task.role_requirements.items():
                holders = []
                for worker in inputs.workers:
                    key = worker.worker_id,tid,t
                    if key in m.x and role in worker.skills:
                        var = m.roles[worker.worker_id,tid,role,t] = cp.new_bool_var(f"role[{key},{role}]")
                        cp.add(var <= m.x[key])
                        holders.append(var)
                cp.add(sum(holders) == count*active)
            for worker in inputs.workers:
                cp.add(sum(m.roles.get((worker.worker_id,tid,role,t),0) for role in task.role_requirements)
                       <= m.x.get((worker.worker_id,tid,t),0))
            previous = m.active.get((tid,t-1),0)
            segment = m.segment[tid,t] = cp.new_bool_var(f"segment[{tid},{t}]")
            cp.add(segment >= active-previous)
            cp.add(segment <= active)
            cp.add(segment <= 1-previous)
            minimum = task.minimum_segment_slots
            if t+minimum > horizon:
                cp.add(segment == 0)

        duration = prefix.remaining_demand_slots[tid] if prefix else task.duration_minutes//30
        cp.add(sum(m.active[tid,t] for t in range(cut,horizon)) == duration*m.selected[tid])
        if duration == 0:
            cp.add(m.selected[tid] == 1)
        past_active = {t for (w,t),r in historical.items() if r.task_id==tid}
        past_segments = sum(t-1 not in past_active for t in past_active)
        cp.add(sum(m.segment[tid,t] for t in range(horizon)) <= max(0,tp[tid].maximum_segments.value-past_segments)*m.selected[tid])
        for t in range(cut,horizon-task.minimum_segment_slots+1):
            cp.add(sum(m.active[tid,k] for k in range(t,t+task.minimum_segment_slots))
                   >= task.minimum_segment_slots*m.segment[tid,t])
        if task.essential:
            cp.add(m.selected[tid] == 1)
        if tp[tid].backlog.mode == "authorized":
            backlog = tp[tid].backlog.value
            if duration and (not task.backlog_ready or backlog.consumed):
                cp.add(m.selected[tid] == 0)
        if task.fixed_crew and duration:
            crew = {}
            for worker in inputs.workers:
                wid = worker.worker_id
                crew[wid] = cp.new_bool_var(f"crew[{wid},{tid}]")
                cp.add(crew[wid] <= m.selected[tid])
                historical_crew = {w for (w,k),r in historical.items() if r.task_id==tid}
                if historical_crew:
                    cp.add(crew[wid] == (m.selected[tid] if wid in historical_crew else 0))
                for t in range(cut,horizon):
                    x = m.x.get((wid,tid,t),0)
                    cp.add(x <= crew[wid])
                    cp.add(x >= crew[wid]+m.active[tid,t]-1)
            cp.add(sum(crew.values()) == task.required_workers*m.selected[tid])
    for dependency in inputs.dependencies:
        pred, succ = dependency.predecessor_task_id, dependency.successor_task_id
        if not prefix or prefix.remaining_demand_slots[succ]:
            cp.add(m.selected[succ] <= m.selected[pred])
        for t in range(horizon):
            for k in range(cut,min(horizon,t+1+dependency.lag_slots)):
                cp.add(m.active[pred,t]+m.active[succ,k] <= 1)
    demands = defaultdict(list)
    remaining = {}
    for task in inputs.tasks:
        item = tp[task.task_id].backlog
        if item.mode == "authorized":
            key = item.value.demand_id
            if key in remaining and remaining[key] != item.value.remaining_slots:
                raise ValueError("H36 inconsistent shared remaining demand")
            remaining[key] = item.value.remaining_slots
            demands[key].append((prefix.remaining_demand_slots[task.task_id] if prefix else task.duration_minutes//30)*m.selected[task.task_id])
    for key, terms in demands.items():
        cp.add(sum(terms) <= remaining[key])
    for worker in inputs.workers:
        _worker_path(m, worker, wp[worker.worker_id])
    for zone in inputs.zones:
        for t in range(cut,horizon):
            cp.add(sum(m.occupancy[w.worker_id,zone.zone_id,t] for w in inputs.workers) <= zone.capacity)
    for resource, capacity in inputs.resources.items():
        for t in range(cut,horizon):
            cp.add(sum(task.resource_demand.get(resource,0)*m.active[task.task_id,t] for task in inputs.tasks) <= capacity)
    for key in policy.locked_assignments:
        cp.add(m.x.get(key,0) == 1)
    return m


def _worker_path(m, worker, policy):
    cp, inputs = m.cp, m.inputs
    wid, horizon = worker.worker_id, inputs.slot_count
    duty = policy.duty.value
    history = worker_prefix(m.prefix,wid)
    cut = m.prefix.current_slot if m.prefix else 0
    zones = [z.zone_id for z in inputs.zones]
    incoming, outgoing = defaultdict(list), defaultdict(list)
    state_terms, zone_terms = defaultdict(list), defaultdict(list)

    def arc(start, origin, end, destination, state, locations):
        var = cp.new_bool_var(f"path[{wid},{start},{origin},{end},{destination},{state}]")
        outgoing[start,origin].append(var)
        incoming[end,destination].append(var)
        for offset, t in enumerate(range(start,end)):
            state_terms[t,state].append(var)
            if state != "off_duty":
                zone_terms[t,locations[offset]].append(var)
        return var

    for t in range(cut,horizon):
        m.check_time()
        for zone in zones:
            if not duty.attendance[t]:
                arc(t,zone,t+1,zone,"off_duty",[zone])
                continue
            if zone in worker.prohibited_zones:
                continue
            arc(t,zone,t+1,zone,"on_task",[zone])
            if zone in duty.waiting_zones and "idle_paid" in policy.pay.value.payable_states:
                arc(t,zone,t+1,zone,"idle_paid",[zone])
            if zone in duty.rest_zones:
                arc(t,zone,t+1,zone,"break",[zone])
        for travel in m.policy.travel:
            duration = len(travel.exposure_zones)
            end = t+duration
            if (end <= horizon and all(duty.attendance[t:end])
                    and not (set(travel.exposure_zones) | {travel.destination}) & set(worker.prohibited_zones)):
                arc(t,travel.origin,end,travel.destination,"travel",travel.exposure_zones)
    for t in range(cut,horizon+1):
        for zone in zones:
            if t == cut and cut < horizon:
                cp.add(sum(outgoing[t,zone])-sum(incoming[t,zone]) == int(zone == (history.boundary_zone_id if history else worker.home_zone_id)))
            elif t < horizon:
                cp.add(sum(incoming[t,zone]) == sum(outgoing[t,zone]))
    if cut < horizon:
        cp.add(sum(sum(incoming[horizon,z]) for z in zones) == 1)
    for t in range(horizon):
        if t < cut:
            row = next(r for r in history.slots if r.slot==t)
            for state in STATES:
                m.state[wid,state,t] = cp.new_constant(int(row.state==state))
            for zone in zones:
                m.occupancy[wid,zone,t] = cp.new_constant(int(row.zone_id==zone))
            continue
        for state in STATES:
            var = m.state[wid,state,t] = cp.new_bool_var(f"state[{wid},{state},{t}]")
            cp.add(var == sum(state_terms[t,state]))
        cp.add(sum(m.state[wid,state,t] for state in STATES) == 1)
        for zone in zones:
            q = m.occupancy[wid,zone,t] = cp.new_bool_var(f"q[{wid},{zone},{t}]")
            cp.add(q == sum(zone_terms[t,zone]))
        assignments = [var for (w,j,k),var in m.x.items() if w == wid and k == t]
        cp.add(sum(assignments) == m.state[wid,"on_task",t])
        for task in inputs.tasks:
            cp.add(m.x.get((wid,task.task_id,t),0) <= m.occupancy[wid,task.zone_id,t])
    working = [cp.new_constant(int(t in history.worked_slots)) if t<cut else
               sum(m.state[wid,state,t] for state in duty.working_states) for t in range(horizon)]
    limit = worker.maximum_work_minutes//30
    if policy.overtime.mode == "authorized":
        limit = min(limit,policy.overtime.value.maximum_work_slots)
    cp.add(sum(working[cut:]) <= max(0,limit-(len(history.worked_slots) if history else 0)))
    _rest_automaton(m, worker, working)
    if any(duty.attendance[cut:]):
        triggered = cp.new_bool_var(f"break_trigger[{wid}]")
        cp.add(sum(working) >= duty.break_trigger_work_slots).only_enforce_if(triggered)
        cp.add(sum(working) < duty.break_trigger_work_slots).only_enforce_if(triggered.Not())
        cp.add(sum(m.state[wid,"break",t] for t in range(horizon)) >= duty.required_break_slots).only_enforce_if(triggered)
    if policy.outdoor_limit.mode == "authorized":
        length = policy.outdoor_limit.value
        outdoor = [int(t in history.outdoor_work_slots) if t<cut else
                   sum(m.x.get((wid,j.task_id,t),0) for j in inputs.tasks if j.zone_type == "outdoor") for t in range(horizon)]
        for t in range(max(0,cut-length),horizon-length):
            cp.add(sum(outdoor[t:t+length+1]) <= length)


def _rest_automaton(m, worker, working):
    """H16/H29: waiting does not reset continuous work; only a complete break does."""
    cp, horizon, wid = m.cp, m.inputs.slot_count, worker.worker_id
    history = worker_prefix(m.prefix,wid)
    cut = m.prefix.current_slot if m.prefix else 0
    initial_work = history.accumulated_work_slots if history else 0
    maximum = max(min(worker.maximum_continuous_slots,horizon),initial_work)
    minimum = min(worker.minimum_break_slots,horizon+1)
    # States are (work since full break, consecutive break length).
    states = [(count,rest) for count in range(maximum+1) for rest in range(minimum+1)]
    ids = {value:index for index,value in enumerate(states)}
    transitions = []
    for count,rest in states:
        source = ids[count,rest]
        if rest == 0 or rest == minimum:
            transitions.append((source,0,ids[count,0]))  # waiting retains accumulated work
            transitions.append((source,3,ids[0,0]))      # off-duty only at explicit shift boundaries
            if count < min(worker.maximum_continuous_slots,maximum):
                transitions.append((source,1,ids[count+1,0]))
        next_rest = min(minimum,rest+1)
        transitions.append((source,2,ids[0 if next_rest == minimum else count,next_rest]))
    labels = []
    for t in range(cut,horizon):
        code = cp.new_int_var(0,3,f"rest_code[{wid},{t}]")
        cp.add(code == working[t]+2*m.state[wid,"break",t]+3*m.state[wid,"off_duty",t])
        labels.append(code)
    final = [ids[c,r] for c,r in states if r == 0 or r == minimum]
    if labels:
        initial_rest = min(minimum,history.accumulated_rest_slots) if history else 0
        if history and any(t>=cut-history.accumulated_rest_slots for t in history.rest_reset_slots):
            initial_rest = minimum # A verified completed historical break is not reopened by a new rule.
        cp.add_automaton(labels,ids[initial_work,initial_rest],final,transitions)

