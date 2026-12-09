"""Bounded constructive comparator; never interprets heuristic failure as infeasibility."""
from dataclasses import dataclass
from itertools import combinations, permutations, product
import time

from .contracts import Slot, SolveRequest, Target
from .preflight import check_request
from .validator import reconstruct, validate_candidate, candidate_from_slots, ValidatedCandidate


@dataclass(frozen=True)
class GreedyResult:
    status: str
    candidate: ValidatedCandidate | None
    detail: str


def greedy(request: SolveRequest, target: Target, *, timeout_seconds: float | None=None) -> GreedyResult:
    """Priority/deadline/scarcity ordering, then lowest nominal full-path exposure.

    Same mandatory validator and target as CP-SAT. Construction is incomplete:
    crews are fixed per task; occupational search has explicit breadth limits.
    """
    inputs, policy = check_request(request)
    seconds = timeout_seconds if timeout_seconds is not None else (
        request.budget.discovery_seconds+request.budget.exposure_seconds+
        request.budget.fairness_seconds+request.budget.refinement_seconds)
    deadline = time.monotonic()+seconds
    wp = {w.worker_id:w for w in policy.workers}
    tp = {j.task_id:j for j in policy.tasks}
    base = next(s.scenario_name for s in inputs.scenarios if s.is_base)
    def check():
        if time.monotonic() >= deadline:
            raise TimeoutError

    def paths(worker, fixed):
        """Generate physical paths; final independent reconstruction enforces all limits."""
        duty, pay = wp[worker.worker_id].duty.value, wp[worker.worker_id].pay.value
        def visit(t, location, rows, continuous=0, rest=0, worked=0):
            check()
            if t == inputs.slot_count:
                if not 0 < rest < worker.minimum_break_slots:
                    yield tuple(rows)
                return
            options = []
            if not duty.attendance[t]:
                options.append((location, [Slot(worker_id=worker.worker_id,slot=t,state="off_duty",zone_id=None,task_id=None)]))
            elif t in fixed:
                row = fixed[t]
                if row.zone_id == location:
                    options.append((location,[row]))
            else:
                if location in duty.rest_zones:
                    options.append((location,[Slot(worker_id=worker.worker_id,slot=t,state="break",zone_id=location,task_id=None)]))
                if location in duty.waiting_zones and "idle_paid" in pay.payable_states:
                    options.append((location,[Slot(worker_id=worker.worker_id,slot=t,state="idle_paid",zone_id=location,task_id=None)]))
                for route in policy.travel:
                    n = len(route.exposure_zones)
                    if (route.origin==location and t+n<=inputs.slot_count
                        and route.destination not in worker.prohibited_zones
                        and all(duty.attendance[k] and k not in fixed for k in range(t,t+n))):
                        options.append((route.destination,[Slot(worker_id=worker.worker_id,slot=t+k,
                            state="travel",zone_id=z,task_id=None) for k,z in enumerate(route.exposure_zones)]))
            for destination, segment in options:
                count, run, total = continuous,rest,worked
                okay = True
                for row in segment:
                    if row.zone_id in worker.prohibited_zones:
                        okay=False
                    if row.state=="break":
                        run+=1
                        if run>=worker.minimum_break_slots:
                            count=0
                    else:
                        if 0<run<worker.minimum_break_slots:
                            okay=False
                        run=0
                        if row.state=="off_duty":
                            count=0
                        elif row.state in duty.working_states:
                            count+=1
                    total+=row.state in duty.working_states
                    if count>worker.maximum_continuous_slots or total*30>worker.maximum_work_minutes:
                        okay=False
                if okay:
                    yield from visit(t+len(segment),destination,rows+segment,count,run,total)
        yield from visit(0,worker.home_zone_id,[])

    def complete(fixed):
        # Bounded exploration avoids unbounded products; failure is heuristic only.
        options=[]
        for worker in inputs.workers:
            choices=[]
            for path in paths(worker,{t:r for (w,t),r in fixed.items() if w==worker.worker_id}):
                choices.append(path)
                if len(choices)>=32:
                    break
            if not choices:
                return None
            options.append(choices)
        best = None
        best_exposure = None
        for index, combination in enumerate(product(*options)):
            check()
            if index>=512:
                break
            rows=tuple(row for path in combination for row in path)
            values, errors=reconstruct(request,rows,deadline=deadline)
            # Partial greedy construction may still lack an essential successor.
            if not any(not error.startswith("H08: essential task missing:") for error in errors):
                nominal = sum(v[base] for v in values["exposure_scaled"].values())
                if best_exposure is None or nominal < best_exposure:
                    best, best_exposure = rows, nominal
        return best

    fixed={}
    selected=set()
    remaining=list(inputs.tasks)
    try:
        while remaining:
            check()
            ready=[j for j in remaining if all(d.predecessor_task_id in selected
                for d in inputs.dependencies if d.successor_task_id==j.task_id)]
            if not ready:
                break
            task=min(ready,key=lambda j:(not j.essential,-j.priority,j.end_slot,
                sum(j.required_skill in w.skills for w in inputs.workers),j.task_id))
            remaining.remove(task)
            qualified=sorted((w for w in inputs.workers if task.required_skill in w.skills),
                key=lambda w:(sum(j.required_skill in w.skills for j in remaining),w.worker_id))
            best_placement = None
            best_exposure = None
            for crew in combinations(qualified,task.required_workers):
                check()
                if any(sum(skill in w.skills for w in crew)<n for skill,n in tp[task.task_id].team_skills.value.items()):
                    continue
                role_names=[role for role,n in task.role_requirements.items() for _ in range(n)]
                role_maps=[]
                for holders in permutations(crew,len(role_names)):
                    check()
                    if all(role in w.skills for w,role in zip(holders,role_names)):
                        role_maps.append({w.worker_id:(role,) for w,role in zip(holders,role_names)})
                for roles in role_maps:
                    duration = task.duration_minutes//30
                    placements = (combinations(range(task.earliest_slot,task.end_slot),duration) if task.splittable
                        else (tuple(range(start,start+duration)) for start in range(task.earliest_slot,task.end_slot-duration+1)))
                    for times in placements:
                        check()
                        proposed=dict(fixed)
                        valid=True
                        for w in crew:
                            for t in times:
                                if (w.worker_id,t) in fixed:
                                    valid=False
                                proposed[w.worker_id,t]=Slot(worker_id=w.worker_id,slot=t,state="on_task",
                                    zone_id=task.zone_id,task_id=task.task_id,roles=roles.get(w.worker_id,()))
                        rows = complete(proposed) if valid else None
                        if rows is not None:
                            values,_ = reconstruct(request,rows,deadline=deadline)
                            nominal = sum(v[base] for v in values["exposure_scaled"].values())
                            if best_exposure is None or nominal < best_exposure:
                                best_placement, best_exposure = proposed, nominal
            if best_placement is not None:
                fixed=best_placement
                selected.add(task.task_id)
        rows=complete(fixed)
        if rows is None:
            return GreedyResult("NO_VALIDATED_CANDIDATE",None,"Constructive search found no complete schedule")
        proposal, errors=candidate_from_slots(request,target,rows,deadline=deadline)
        if proposal is None:
            return GreedyResult("NO_VALIDATED_CANDIDATE",None,"; ".join(errors))
        validated=validate_candidate(request,proposal,expected_target=target)
        return GreedyResult("VALIDATED_SIMULATION" if validated.is_valid else "NO_VALIDATED_CANDIDATE",
                            validated.validated,"; ".join(validated.violations))
    except TimeoutError:
        return GreedyResult("TIMEOUT",None,"Constructive search budget exhausted; feasibility unknown")

