"""Deterministic and shared-schedule robust CP-SAT with bounded adaptive targets."""
import hashlib
import time
from ortools.sat.python import cp_model

from smogshift.solver.accounting import add_accounting
from smogshift.solver.contracts import Candidate, Slot, Stage, SolveResult, Target, TargetAttempt
from smogshift.solver.preflight import check_request
from smogshift.solver.scheduling import build_scheduling, STATES


def build_model(request, target=None, *, deadline=None):
    inputs, policy = check_request(request)
    model = build_scheduling(inputs, policy, deadline, prefix=request.execution_prefix)
    add_accounting(model,request.mode)
    if target is not None:
        model.cp.add(model.objectives["B"] >= target.b_paise)
        model.cp.add(model.objectives["U"] >= target.u_slots)
        model.cp.add(model.objectives["T"] >= target.t_score)
    return model


def _stage(model, name, direction, seconds, seed):
    if seconds <= 0:
        return None, Stage(name=name,status="UNKNOWN",incumbent=None,bound=None,
                           elapsed_seconds=0.,direction=direction,detail="Budget exhausted")
    objective = model.objectives[name]
    if direction == "min":
        model.cp.minimize(objective)
    else:
        model.cp.maximize(objective)
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = seconds
    solver.parameters.num_search_workers = 1
    solver.parameters.random_seed = seed
    # Zero gaps preserve exact OPTIMAL meaning.
    solver.parameters.absolute_gap_limit = 0.
    solver.parameters.relative_gap_limit = 0.
    started = time.monotonic()
    status = solver.solve(model.cp)
    has_solution = status in (cp_model.OPTIMAL,cp_model.FEASIBLE)
    record = Stage(name=name,status=solver.status_name(status),
        incumbent=int(solver.value(objective)) if has_solution else None,
        bound=float(solver.best_objective_bound) if status not in (cp_model.MODEL_INVALID,cp_model.UNKNOWN) else None,
        elapsed_seconds=time.monotonic()-started,direction=direction,
        detail=solver.solution_info() if status == cp_model.MODEL_INVALID else "")
    return solver if has_solution else None, record


def _extract(request, model, solver, target, stages):
    slots = []
    for worker in model.inputs.workers:
        wid = worker.worker_id
        for t in range(model.inputs.slot_count):
            state = next(s for s in STATES if solver.value(model.state[wid,s,t]))
            zone = next((z.zone_id for z in model.inputs.zones if solver.value(model.occupancy[wid,z.zone_id,t])),None)
            task = next((j.task_id for j in model.inputs.tasks if (wid,j.task_id,t) in model.x
                         and solver.value(model.x[wid,j.task_id,t])),None)
            roles = tuple(sorted(role for (w,j,role,k),var in model.roles.items()
                                 if w == wid and k == t and solver.value(var)))
            slots.append(Slot(worker_id=wid,slot=t,state=state,zone_id=zone,task_id=task,roles=roles))
    identity = request.fingerprint+target.model_dump_json()+"".join(s.model_dump_json() for s in slots)
    return Candidate(candidate_id=hashlib.sha256(identity.encode()).hexdigest()[:20],
        request_hash=request.fingerprint,target=target,slots=tuple(slots),
        selected_tasks=tuple(j.task_id for j in model.inputs.tasks if solver.value(model.selected[j.task_id])),
        exposure_scaled={w.worker_id:{s.scenario_name:int(solver.value(model.exposure[w.worker_id,s.scenario_name]))
                                     for s in model.inputs.scenarios} for w in model.inputs.workers},
        actual_pay_paise={w:int(solver.value(v)) for w,v in model.earned.items()},
        capped_pay_paise={w:int(solver.value(v)) for w,v in model.preserved.items()},
        income_loss_paise={w:int(solver.value(v)) for w,v in model.loss.items()},
        metrics={key:int(solver.value(v)) for key,v in model.objectives.items() if v is not None},
        stages=tuple(stages))


def solve_target(request, target, *, allocations=None):
    """Return an internal candidate for independent validation; never an operational release."""
    started = time.monotonic()
    budget = allocations or (request.budget.exposure_seconds,request.budget.fairness_seconds,
                             request.budget.refinement_seconds)
    # Model build consumes the exposure allocation, not validation reserve.
    exposure_deadline = started+budget[0]
    try:
        model = build_model(request,target,deadline=exposure_deadline)
    except TimeoutError:
        return None, (Stage(name="BUILD",status="UNKNOWN",incumbent=None,bound=None,
                            elapsed_seconds=time.monotonic()-started,direction="min",
                            detail="Construction budget exhausted"),)
    fairness_deadline = exposure_deadline+budget[1]
    refinement_deadline = fairness_deadline+budget[2]
    stages = []
    incumbent = None
    daily_reference_slots = ()
    hierarchy = [("Z","min"),("M","min"),("F","min"),("B","max"),("G","min"),
                 ("S01","max"),("S02","min"),("S03","min"),("S04","min"),("S05","min")]
    for name,direction in hierarchy:
        if model.objectives[name] is None:
            stages.append(Stage(name=name,status="SKIPPED",incumbent=None,bound=None,elapsed_seconds=0.,
                                direction=direction,detail="No comparable seven-day history"))
            continue
        deadline = exposure_deadline if name == "Z" else fairness_deadline if name in {"M","F","B","G"} else refinement_deadline
        solver, stage = _stage(model,name,direction,max(0.,deadline-time.monotonic()),request.seed)
        stages.append(stage)
        if stage.status == "MODEL_INVALID":
            raise ValueError(f"CP-SAT MODEL_INVALID: {stage.detail}")
        if solver is None:
            # UNKNOWN never erases an earlier feasible assignment or establishes infeasibility.
            break
        incumbent = _extract(request,model,solver,target,stages)
        if name == "M":
            daily_reference_slots = incumbent.slots
        incumbent = incumbent.model_copy(update={"daily_reference_slots": daily_reference_slots})
        objective = model.objectives[name]
        if stage.status == "OPTIMAL":
            model.cp.add(objective == stage.incumbent)
        elif direction == "min":
            model.cp.add(objective <= stage.incumbent)
        else:
            model.cp.add(objective >= stage.incumbent)
        if name == "M":
            # H33: protect unknown/incomparable workers in EVERY scenario after daily fairness.
            for policy in model.policy.workers:
                if not policy.comparable_history:
                    for scenario in model.inputs.scenarios:
                        var = model.exposure[policy.worker_id,scenario.scenario_name]
                        model.cp.add(var <= solver.value(var))
    if incumbent is not None:
        incumbent = incumbent.model_copy(update={"stages":tuple(stages)})
    return incumbent, tuple(stages)


def discover_targets(request):
    """Operational, livelihood and meaningful-coverage exposure anchors, then joint refinement."""
    deadline = time.monotonic()+request.budget.discovery_seconds
    targets, records = [], []
    anchors = {}
    _, policy = request.materialize()
    for name in ("T","B","Z"):
        try:
            model = build_model(request,policy.discovery_floor,deadline=deadline)
        except TimeoutError:
            records.append(Stage(name="BUILD",status="UNKNOWN",incumbent=None,bound=None,
                                 elapsed_seconds=0.,direction="max",detail="Discovery budget exhausted"))
            break
        solver, record = _stage(model,name,"min" if name == "Z" else "max",max(0.,deadline-time.monotonic())/3,request.seed)
        records.append(record)
        if record.status == "MODEL_INVALID":
            raise ValueError(record.detail)
        if solver is not None:
            target = Target(b_paise=int(solver.value(model.objectives["B"])),
                            u_slots=int(solver.value(model.objectives["U"])),
                            t_score=int(solver.value(model.objectives["T"])))
            anchors[name] = target
            if target not in targets:
                targets.append(target)
    anchor_count = len(targets)
    # Discrete interpolation is only a proposal. Prove joint feasibility before retaining it.
    proposals = []
    for left,right in zip(targets,targets[1:]):
        midpoint = Target(b_paise=(left.b_paise+right.b_paise)//2,
                          u_slots=(left.u_slots+right.u_slots)//2,
                          t_score=(left.t_score+right.t_score)//2)
        if midpoint not in targets and midpoint not in proposals:
            proposals.append(midpoint)
    for target in proposals[:request.max_targets]:
        if time.monotonic() >= deadline:
            break
        try:
            model = build_model(request,target,deadline=deadline)
        except TimeoutError:
            break
        solver, record = _stage(model,"Z","min",max(0.,deadline-time.monotonic()),request.seed)
        records.append(record)
        if record.status == "MODEL_INVALID":
            raise ValueError(record.detail)
        if solver is not None:
            targets.append(target)
    # Keep the livelihood and exposure anchors before selecting feasible interior tuples.
    ordered = []
    for target in [anchors.get("B"),anchors.get("Z"),*targets[anchor_count:],anchors.get("T"),*targets]:
        if target is not None and target not in ordered:
            ordered.append(target)
    return tuple(ordered[:request.max_targets]),tuple(records)



def solve(request):
    """Wave 1 job interface. All returned candidates require the Wave 2 independent validator."""
    started = time.monotonic()
    check_request(request)
    targets, discovery = discover_targets(request)
    candidates = []
    attempts = []
    budget = request.budget
    solve_deadline = started+budget.total_seconds-budget.validation_seconds
    for index,target in enumerate(targets):
        remaining = max(0.,solve_deadline-time.monotonic())
        if remaining <= 0:
            break
        count = len(targets)
        weights = (budget.exposure_seconds,budget.fairness_seconds,budget.refinement_seconds)
        scale = min(1.,remaining/(sum(weights)/count))
        allocations = tuple(scale*w/count for w in weights)
        candidate,stages = solve_target(request,target,allocations=allocations)
        attempts.append(TargetAttempt(target=target,candidate_id=candidate.candidate_id if candidate else None,
                                      stages=stages))
        if candidate is not None and all(candidate.slots != old.slots for old in candidates):
            candidates.append(candidate)
    elapsed = time.monotonic()-started
    status = "AWAITING_INDEPENDENT_VALIDATION" if candidates else "NO_CANDIDATE"
    return SolveResult(request_hash=request.fingerprint,candidates_for_validation=tuple(candidates),
        discovery=discovery,target_attempts=tuple(attempts),status=status,elapsed_seconds=elapsed,
        validation_reserve_seconds=min(budget.validation_seconds,max(0.,budget.total_seconds-elapsed)),
        notices=("Simulation only", "H27 superseded by F03", "H36 proposed identifier",
                 "Sampled targets; no global Pareto or recommendation claim"))

