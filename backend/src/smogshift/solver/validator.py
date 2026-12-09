"""Independent integer/Decimal schedule reconstruction. No CP-SAT expressions or solver calls."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal
import hashlib
import time

from smogshift.solver.contracts import Candidate, Slot, Target, SolveRequest
from smogshift.solver.preflight import check_request
from .execution import worker_prefix, check_prefix


@dataclass(frozen=True)
class ValidatedCandidate:
    """Immutable serialized simulation result. Consumers revalidate the original candidate."""
    candidate_json: str
    request_hash: str
    validation_status: str = "validated_simulation"


@dataclass(frozen=True)
class ValidationResult:
    violations: tuple[str, ...]
    validated: ValidatedCandidate | None

    @property
    def is_valid(self):
        return self.validated is not None and not self.violations


def _check_time(deadline):
    if time.monotonic() > deadline:
        raise TimeoutError("Independent validation budget exhausted")


def _physical_path(rows, worker, policy, travel, deadline):
    """Replay all compatible route interpretations, including consecutive multi-slot journeys."""
    reached = defaultdict(set)
    reached[0].add(worker.home_zone_id)
    for t in range(len(rows)):
        _check_time(deadline)
        row = rows[t]
        for origin in reached[t]:
            if row.state == "off_duty":
                reached[t+1].add(origin)
            elif row.state != "travel":
                if row.zone_id == origin:
                    reached[t+1].add(origin)
            else:
                for route in travel:
                    length = len(route.exposure_zones)
                    if route.origin != origin or t+length > len(rows):
                        continue
                    segment = rows[t:t+length]
                    if route.destination in worker.prohibited_zones:
                        continue
                    if all(r.state == "travel" and r.zone_id == z
                           for r,z in zip(segment,route.exposure_zones)):
                        reached[t+length].add(route.destination)
    return bool(reached[len(rows)])


def reconstruct(request: SolveRequest, slots: tuple[Slot, ...], *, deadline=None):
    """Reconstruct feasibility and metrics from assignments alone, for validation and greedy trials."""
    deadline = deadline or time.monotonic()+request.budget.validation_seconds
    inputs, policy = check_request(request)  # Shared schema gates only; no model logic.
    workers = {w.worker_id:w for w in inputs.workers}
    tasks = {j.task_id:j for j in inputs.tasks}
    wp = {w.worker_id:w for w in policy.workers}
    tp = {j.task_id:j for j in policy.tasks}
    zones = {z.zone_id:z for z in inputs.zones}
    horizon = inputs.slot_count
    prefix = request.execution_prefix
    cut = prefix.current_slot if prefix else 0
    errors = []
    def fail(code, detail):
        errors.append(f"{code}: {detail}")

    grid = {}
    for row in slots:
        key = row.worker_id,row.slot
        if row.worker_id not in workers or not 0 <= row.slot < horizon or key in grid:
            fail("H04/H31","unknown, duplicate or out-of-range worker slot")
        grid[key] = row
    if len(grid) != len(workers)*horizon or any((w,t) not in grid for w in workers for t in range(horizon)):
        fail("H31","complete worker-slot coverage required")
    if errors:
        return {},tuple(errors)
    assignments = defaultdict(list)
    occupancy = Counter()
    exposure, actual, preserved, loss = {},{},{},{}
    work_count, preferences, overtime = {},0,0
    for wid,worker in workers.items():
        _check_time(deadline)
        config = wp[wid]
        duty, pay = config.duty.value, config.pay.value
        rows = [grid[wid,t] for t in range(horizon)]
        history = worker_prefix(prefix,wid)
        consecutive = history.accumulated_work_slots if history else 0
        break_run = history.accumulated_rest_slots if history else 0
        if history and any(t>=cut-history.accumulated_rest_slots for t in history.rest_reset_slots):
            break_run = max(break_run,worker.minimum_break_slots)
        total_work = len(history.worked_slots) if history else 0
        historical_work = total_work
        total_break = sum(r.state=="break" for r in history.slots) if history else 0
        outdoor_run = 0
        if history:
            for t in reversed(range(cut)):
                if t not in history.outdoor_work_slots:
                    break
                outdoor_run+=1
        paid = 0
        realized_exposure = sum(r.realized_exposure_scaled for r in history.slots) if history else 0
        exposure[wid] = {s.scenario_name:realized_exposure for s in inputs.scenarios}
        for row in rows:
            t = row.slot
            if t < cut:
                historical_row = next(r for r in history.slots if r.slot==t)
                if (row.state,row.zone_id,row.task_id,row.roles)!=(historical_row.state,historical_row.zone_id,historical_row.task_id,historical_row.roles):
                    fail("IMP-021","historical state changed")
                if row.state=="on_task" and row.task_id in tasks:
                    assignments[row.task_id,t].append(row)
                continue
            if (row.state != "off_duty") != duty.attendance[t]:
                fail("H05/H31",f"{wid} attendance mismatch at {t}")
            if row.state == "off_duty":
                if row.zone_id is not None or row.task_id is not None or row.roles:
                    fail("H31","off-duty occupancy or assignment")
            else:
                if row.zone_id not in zones or row.zone_id in worker.prohibited_zones:
                    fail("H07/H19","unsupported or prohibited occupational zone")
                    continue
                occupancy[row.zone_id,t] += 1
                for scenario in inputs.scenarios:
                    exposure[wid][scenario.scenario_name] += scenario.pm25_tenths_ug_m3[row.zone_id][t]*30
            if row.state == "on_task":
                task = tasks.get(row.task_id)
                if task is None:
                    fail("H06/H31","on-task state requires a known task")
                    continue
                if row.zone_id != task.zone_id or task.required_skill not in worker.skills:
                    fail("H06/H31","task qualification or location mismatch")
                if not task.earliest_slot <= t < task.end_slot:
                    fail("H12","task outside mandatory window")
                if task.eligibility[t] != "eligible" or not all(mask[t] for mask in tp[task.task_id].scenario_eligibility.value.values()):
                    fail("H01/H22","assignment is prohibited in an applicable scenario")
                assignments[task.task_id,t].append(row)
                if len(row.roles)>1 or len(set(row.roles)) != len(row.roles):
                    fail("H30","worker holds multiple exclusive roles")
                if any(role not in task.role_requirements or role not in worker.skills for role in row.roles):
                    fail("H30","unknown or unqualified role")
            elif row.task_id is not None or row.roles:
                fail("H31","non-task state carries a task or role")
            if row.state == "break" and row.zone_id not in duty.rest_zones:
                fail("H16","unsupported rest location")
            if row.state == "idle_paid" and (row.zone_id not in duty.waiting_zones or "idle_paid" not in pay.payable_states):
                fail("H23/H31","paid waiting lacks location or payable authorization")
            working = row.state in duty.working_states
            total_work += working
            paid += row.state in pay.payable_states
            if row.state == "break":
                total_break += 1
                break_run += 1
                if break_run >= worker.minimum_break_slots:
                    consecutive = 0
            else:
                if 0 < break_run < worker.minimum_break_slots:
                    fail("H16","incomplete minimum break")
                break_run = 0
                if row.state == "off_duty":
                    consecutive = 0
                elif working:
                    consecutive += 1
                    if consecutive > worker.maximum_continuous_slots:
                        fail("H16","continuous work exceeds policy")
            task = tasks.get(row.task_id)
            outdoor_run = outdoor_run+1 if row.state == "on_task" and task and task.zone_type=="outdoor" else 0
            if config.outdoor_limit.mode == "authorized" and outdoor_run > config.outdoor_limit.value:
                fail("H17","consecutive outdoor work exceeded")
            if config.preferred_slots.mode == "authorized" and row.state=="on_task" and t not in config.preferred_slots.value:
                preferences += 1
        if cut < horizon and 0 < break_run < worker.minimum_break_slots:
            fail("H16","trailing incomplete break")
        if total_work-historical_work > max(0,worker.maximum_work_minutes//30-historical_work):
            fail("H15","maximum working time exceeded")
        if config.overtime.mode == "authorized":
            if total_work-historical_work > max(0,config.overtime.value.maximum_work_slots-historical_work):
                fail("H15/S04","authorized overtime maximum exceeded")
            overtime += max(0,total_work-config.overtime.value.regular_work_slots)
        if any(r.state!="off_duty" for r in rows[cut:]) and total_work >= duty.break_trigger_work_slots and total_break < duty.required_break_slots:
            fail("H29","triggered mandatory break missing")
        if not _physical_path(rows[cut:],worker.model_copy(update={"home_zone_id":history.boundary_zone_id}) if history else worker,config,policy.travel,deadline):
            fail("H18/H31","occupational path teleports or lacks supported transit")
        for value in exposure[wid].values():
            if config.exposure_cap_scaled.mode=="authorized" and value-realized_exposure > max(0,config.exposure_cap_scaled.value-realized_exposure):
                fail("H20","individual scenario exposure cap exceeded")
        projected_units = sum(pay.projected_piece_units_per_task_slot[r.task_id] for r in rows[cut:] if r.state=="on_task" and r.task_id in tasks) if worker.pay_type=="piece" else 0
        try:
            earned = compute_decomposed_pay_paise(pay_type=worker.pay_type,hourly_rate_paise=worker.hourly_rate_paise,
                paid_future_slots=paid,guaranteed_pay_paise=worker.guaranteed_pay_paise,pay_policy=pay,
                realized_productive_pay_paise=history.realized_productive_pay_paise if history else 0,
                applied_guarantee_paise=history.applied_guarantee_paise if history else 0,
                applied_allowance_paise=history.applied_allowance_paise if history else 0,
                attended_day=any(r.state!="off_duty" for r in rows),projected_piece_units=projected_units)
            actual[wid] = earned["total_actual_pay_paise"]
        except ValueError as exc:
            fail("H23",str(exc))
            actual[wid] = 0
        preserved[wid] = min(actual[wid],worker.baseline_pay_paise)
        loss[wid] = worker.baseline_pay_paise-preserved[wid]
        work_count[wid] = total_work
    for (z,t),count in occupancy.items():
        if count > zones[z].capacity:
            fail("H14",f"zone capacity exceeded at {z}/{t}")
    active = {}
    segments = {}
    demand_use = Counter()
    demand_remaining = {}
    resource_use = Counter()
    selected = []
    for tid,task in tasks.items():
        _check_time(deadline)
        times = sorted(t for j,t in assignments if j==tid)
        active[tid] = times
        future_times = [t for t in times if t>=cut]
        remaining_slots = prefix.remaining_demand_slots[tid] if prefix else task.duration_minutes//30
        completed = remaining_slots==0 or len(future_times)==remaining_slots
        if completed:
            selected.append(tid)
        if task.essential and not completed:
            fail("H08",f"essential task missing: {tid}")
        if future_times and len(future_times) != remaining_slots:
            fail("H08",f"task duration mismatch: {tid}")
        runs = []
        for t in times:
            if not runs or t != runs[-1][-1]+1:
                runs.append([])
            runs[-1].append(t)
        future_runs = [run for run in runs if run[0]>=cut]
        past_runs = len(runs)-len(future_runs)
        segments[tid] = len(future_runs)
        if len(future_runs)>max(0,tp[tid].maximum_segments.value-past_runs):
            fail("H09/H28","task interruption count exceeded")
        if any(len(run)<task.minimum_segment_slots for run in future_runs):
            fail("H28","undersized task segment")
        crews=[]
        for t in times:
            crew=assignments[tid,t]
            if t<cut:
                crews.append({r.worker_id for r in crew})
                continue
            crews.append({r.worker_id for r in crew})
            if len(crew)!=task.required_workers:
                fail("H08","exact staffing mismatch")
            for skill,count in tp[tid].team_skills.value.items():
                if sum(skill in workers[r.worker_id].skills for r in crew)<count:
                    fail("H11","nonexclusive team skill coverage missing")
            roles=Counter(role for r in crew for role in r.roles)
            if dict(roles)!=task.role_requirements:
                fail("H30","exclusive role counts mismatch")
            for resource,amount in task.resource_demand.items():
                resource_use[resource,t]+=amount
            if tp[tid].preferred_slots.mode=="authorized" and t not in tp[tid].preferred_slots.value:
                preferences+=1
        if task.fixed_crew and future_times and crews and any(c!=crews[0] for c in crews):
            fail("H10","fixed crew changed")
        backlog=tp[tid].backlog
        if backlog.mode=="authorized":
            key=backlog.value.demand_id
            if key in demand_remaining and demand_remaining[key]!=backlog.value.remaining_slots:
                fail("H36","inconsistent shared remaining demand")
            demand_remaining[key]=backlog.value.remaining_slots
            demand_use[key]+=len(future_times)
            if future_times and (not task.backlog_ready or backlog.value.consumed):
                fail("H36","unready or already consumed backlog")
    for key,amount in demand_use.items():
        if amount>demand_remaining[key]:
            fail("H36","duplicate demand consumption")
    for (resource,t),amount in resource_use.items():
        if amount>inputs.resources[resource]:
            fail("H14","shared resource capacity exceeded")
    for dependency in inputs.dependencies:
        before=active[dependency.predecessor_task_id]
        after=[t for t in active[dependency.successor_task_id] if t>=cut]
        if after and (dependency.predecessor_task_id not in selected or not before or min(after)<max(before)+1+dependency.lag_slots):
            fail("H13","dependency completion or lag violated")
    assigned={(r.worker_id,r.task_id,r.slot) for r in slots if r.state=="on_task"}
    if not set(policy.locked_assignments)<=assigned:
        fail("H31","locked assignments missing")
    baseline={(a.worker_id,a.task_id,t) for a in inputs.baseline_assignments for t in range(max(cut,a.start_slot),a.end_slot)}
    scenario_names=[s.scenario_name for s in inputs.scenarios if request.mode=="robust" or s.is_base]
    metrics=dict(
        Z=max(sum(exposure[w][s] for w in workers) for s in scenario_names),
        M=max(exposure[w][s] for w in workers for s in scenario_names),
        B=sum(preserved.values()),
        G=max(((10000*loss[w]+workers[w].baseline_pay_paise-1)//workers[w].baseline_pay_paise
               for w in workers if workers[w].baseline_pay_paise>0),default=0),
        U=len(assigned),T=sum(tasks[j].priority for j in selected),
        S01=sum(tasks[j].priority for j in selected),S02=preferences,
        S03=len({key for key in assigned if key[2]>=cut}.symmetric_difference(baseline)),S04=overtime,
        S05=sum(segments.values())-sum(1 for tid in selected if not prefix or prefix.remaining_demand_slots[tid]==tasks[tid].duration_minutes//30))
    comparable=[w for w in workers if wp[w].comparable_history]
    if comparable:
        history={w:int(sum(Decimal(str(v)) for v in workers[w].history_ug_h_m3)*600) for w in comparable}
        metrics["F"]=max(history[w]+exposure[w][s] for w in comparable for s in scenario_names)
    result=dict(selected_tasks=tuple(selected),exposure_scaled=exposure,actual_pay_paise=actual,
                capped_pay_paise=preserved,income_loss_paise=loss,metrics=metrics)
    _check_time(deadline)
    return result,tuple(sorted(set(errors)))


def candidate_from_slots(request: SolveRequest, target: Target, slots: tuple[Slot, ...], *, deadline=None):
    """Build a proposal from reconstructed values; callers must still validate before delivery."""
    candidate_slots=tuple(sorted(slots,key=lambda r:(r.worker_id,r.slot)))
    values,errors=reconstruct(request,candidate_slots,deadline=deadline)
    if errors:
        return None,errors
    identity=request.fingerprint+target.model_dump_json()+"".join(s.model_dump_json() for s in candidate_slots)
    return Candidate(candidate_id=hashlib.sha256(identity.encode()).hexdigest()[:20],
                     request_hash=request.fingerprint,target=target,slots=candidate_slots,stages=(),**values),()


def validate_candidate(request: SolveRequest, candidate: Candidate, *, expected_target: Target | None=None,
                       timeout_seconds: float | None=None) -> ValidationResult:
    """Fail closed on malformed, altered, infeasible or unsubstantiated candidate output."""
    deadline=time.monotonic()+(request.budget.validation_seconds if timeout_seconds is None else timeout_seconds)
    try:
        # Reparse even model_copy/model_construct inputs, which may bypass Pydantic validation.
        candidate=Candidate.model_validate_json(candidate.model_dump_json())
        expected_target=expected_target or candidate.target
        errors=[]
        if candidate.request_hash!=request.fingerprint:
            errors.append("H32: request/policy binding mismatch")
        if candidate.target!=expected_target:
            errors.append("H25: target binding mismatch")
        values,feasibility=reconstruct(request,candidate.slots,deadline=deadline)
        errors.extend(feasibility)
        if not values:
            return ValidationResult(tuple(errors),None)
        for field,computed in values.items():
            if getattr(candidate,field)!=computed:
                errors.append(f"METRICS: reconstructed {field} mismatch")
        metrics=values["metrics"]
        if (metrics["B"]<expected_target.b_paise or metrics["U"]<expected_target.u_slots
                or metrics["T"]<expected_target.t_score):
            errors.append("H25: candidate target floors not met")
        directions={"Z":"min","M":"min","F":"min","B":"max","G":"min",
                    "S01":"max","S02":"min","S03":"min","S04":"min","S05":"min"}
        names=list(directions)
        if candidate.stages:
            if [s.name for s in candidate.stages]!=names[:len(candidate.stages)]:
                errors.append("STAGE: invalid lexicographic order")
            for index,stage in enumerate(candidate.stages):
                if stage.direction!=directions.get(stage.name) or stage.elapsed_seconds<0:
                    errors.append("STAGE: invalid direction or timing")
                if stage.status in {"OPTIMAL","FEASIBLE"}:
                    value=metrics.get(stage.name)
                    if value is None or stage.incumbent is None or stage.bound is None:
                        errors.append("STAGE: missing objective evidence")
                        continue
                    if ((stage.direction=="min" and value>stage.incumbent)
                            or (stage.direction=="max" and value<stage.incumbent)):
                        errors.append("STAGE: protected incumbent worsened")
                    if stage.status=="OPTIMAL" and (value!=stage.incumbent or abs(stage.bound-stage.incumbent)>0.01):
                        errors.append("STAGE: inconsistent optimal bound")
                    if ((stage.direction=="min" and stage.bound>stage.incumbent)
                            or (stage.direction=="max" and stage.bound<stage.incumbent)):
                        errors.append("STAGE: inconsistent bound direction")
                elif stage.status=="SKIPPED":
                    if stage.name!="F" or "F" in metrics:
                        errors.append("STAGE: unsupported skipped objective")
                elif stage.status=="UNKNOWN":
                    if index!=len(candidate.stages)-1:
                        errors.append("STAGE: continued after unknown stage")
                else:
                    errors.append("STAGE: candidate has invalid/infeasible status")
        inputs,policy=request.materialize()
        daily=next((s for s in candidate.stages if s.name=="M" and s.incumbent is not None),None)
        if daily is not None:
            if not candidate.daily_reference_slots:
                errors.append("H33: missing daily-fairness reference schedule")
            else:
                reference,issues=reconstruct(request,candidate.daily_reference_slots,deadline=deadline)
                errors.extend("H33 reference "+issue for issue in issues)
                if reference and reference["metrics"]["M"]!=daily.incumbent:
                    errors.append("H33: daily reference does not match stage incumbent")
                if reference:
                    rm = reference["metrics"]
                    if rm["B"] < expected_target.b_paise or rm["U"] < expected_target.u_slots or rm["T"] < expected_target.t_score:
                        errors.append("H33: reference target floors not met")
                    zstage = next((s for s in candidate.stages if s.name == "Z"), None)
                    if zstage and zstage.incumbent is not None and rm["Z"] > zstage.incumbent:
                        errors.append("H33: reference worsens protected aggregate exposure")
                    for worker in policy.workers:
                        if not worker.comparable_history:
                            for scenario in inputs.scenarios:
                                name=scenario.scenario_name
                                if values["exposure_scaled"][worker.worker_id][name]>reference["exposure_scaled"][worker.worker_id][name]:
                                    errors.append("H33: cold-start exposure worsened")
        _check_time(deadline)
        if errors:
            return ValidationResult(tuple(sorted(set(errors))),None)
        return ValidationResult((),ValidatedCandidate(candidate.model_dump_json(),request.fingerprint))
    except (ValueError,TypeError,KeyError,AttributeError,TimeoutError,OverflowError) as exc:
        return ValidationResult((f"VALIDATION: {exc}",),None)



from smogshift.solver.contracts import ExecutionPrefixContract, PayPolicy


def compute_decomposed_pay_paise(
    *,
    pay_type: str,
    hourly_rate_paise: int | None,
    paid_future_slots: int,
    guaranteed_pay_paise: int | None,
    pay_policy: PayPolicy,
    realized_productive_pay_paise: int = 0,
    applied_guarantee_paise: int = 0,
    applied_allowance_paise: int = 0,
    attended_day: bool = False,
    projected_piece_units: int | None = None,
) -> dict[str, int]:
    """Compute decomposed total pay across prefix + future without double-counting guarantees or allowances (H34)."""
    if guaranteed_pay_paise is None:
        raise ValueError("guaranteed_pay_paise is required; unknown terms rejected (H23).")

    if pay_type == "hourly":
        if hourly_rate_paise is None:
            raise ValueError("hourly_rate_paise required for hourly pay_type.")
        num = hourly_rate_paise * paid_future_slots + int(pay_policy.rounding in {"ceiling", "half_up"})
        future_productive = num // 2
        if pay_policy.rounding == "exact" and future_productive * 2 != hourly_rate_paise * paid_future_slots:
            raise ValueError("Exact rounding failed on half-hour grid.")
    elif pay_type == "daily":
        if pay_policy.daily_entitlement_paise is None:
            raise ValueError("daily_entitlement_paise required for daily pay_type (no automatic proration).")
        future_productive = max(0,pay_policy.daily_entitlement_paise-realized_productive_pay_paise) if attended_day else 0
    elif pay_type == "salaried":
        if pay_policy.salaried_attributable_paise is None:
            raise ValueError("salaried_attributable_paise required for salaried pay_type (no invented formulas).")
        future_productive = max(0, pay_policy.salaried_attributable_paise - realized_productive_pay_paise)
    elif pay_type == "piece":
        if pay_policy.piece_rate_paise is None or pay_policy.verified_piece_units is None:
            raise ValueError("piece_rate_paise and verified_piece_units required for piece pay_type.")
        if projected_piece_units is None:
            total_piece = pay_policy.piece_rate_paise * pay_policy.verified_piece_units
            future_productive = max(0,total_piece-realized_productive_pay_paise)
        else:
            future_productive = pay_policy.piece_rate_paise*projected_piece_units
    else:
        raise ValueError(f"Unsupported or unknown pay_type '{pay_type}' rejected (H23).")

    total_productive = realized_productive_pay_paise + future_productive
    total_floor = max(total_productive, guaranteed_pay_paise,realized_productive_pay_paise+applied_guarantee_paise)
    incremental_guarantee = max(0, total_floor - total_productive - applied_guarantee_paise)
    total_allowance = max(applied_allowance_paise, pay_policy.additive_allowance_paise)
    incremental_allowance = max(0, total_allowance - applied_allowance_paise)
    total_actual = total_floor + total_allowance

    return {
        "total_productive_paise": total_productive,
        "incremental_guarantee_paise": incremental_guarantee,
        "incremental_allowance_paise": incremental_allowance,
        "total_actual_pay_paise": total_actual,
    }


def validate_execution_prefix(request: SolveRequest, prefix: ExecutionPrefixContract) -> dict:
    check_prefix(request,prefix)
    return {"verified":True,"worker_count":len(prefix.workers),"remaining_demand_slots":dict(prefix.remaining_demand_slots)}
